"""The simulated flood: water, households, messages arriving, and rescue crews moving on the map.

This is the only module that knows the truth. Whatever runs the control room (the AI agent or a
baseline) learns about the world only through what a real control room would get:
- messages (and replies to questions it asks),
- radio reports from its own crews ("picked up 4 people", "nobody here"),
- official alerts.
"""
import random
from dataclasses import dataclass, field

from . import city, scenario
from .scenario import Household, Plan, Scenario

LOAD_MINUTES = 4          # getting people into a boat, plus per person below
LOAD_PER_PERSON = 1
UNLOAD_MINUTES = 5
HELI_PICKUP_MINUTES = 10  # winching people up


@dataclass
class Message:
    id: str
    t: int
    sender: str
    phone: str
    channel: str
    lang: str
    text: str
    reply_to: str = ""            # the question id this answers
    truth: dict = field(default_factory=dict)

    def public(self) -> dict:
        return {"id": self.id, "t": self.t, "time": city.clock(self.t), "sender": self.sender, "phone": self.phone,
                "channel": self.channel, "text": self.text, "reply_to": self.reply_to}


@dataclass
class Resource:
    id: str
    kind: str                     # boat | helicopter | volunteer
    name: str
    seats: int
    speed: float                  # cells per minute
    x: float
    y: float
    status: str = "idle"          # idle | to_case | loading | to_camp | unloading | offline
    case_id: str | None = None
    target: tuple[float, float] | None = None
    expect: set = field(default_factory=set)
    queue: list = field(default_factory=list)
    busy_until: float = 0
    aboard: int = 0
    sorties: int | None = None
    trips: int = 0
    phantom: bool = False         # a "volunteer" that was really a scam: never answers

    def public(self) -> dict:
        return {"id": self.id, "kind": self.kind, "name": self.name, "seats": self.seats, "x": round(self.x, 2),
                "y": round(self.y, 2), "status": self.status, "case_id": self.case_id,
                "target": [round(v, 2) for v in self.target] if self.target else None, "aboard": self.aboard,
                "queue": [j["case_id"] for j in self.queue], "sorties": self.sorties, "trips": self.trips}


class World:
    def __init__(self, s: Scenario):
        self.s = s
        self.t = 0
        self.rng = random.Random(s.seed * 7919 + 1)
        self.state = {h.id: {"remaining": h.people, "status": "home", "rescues": [], "self_rescued_at": None,
                             "first_reached": None} for h in s.households}
        self.resources: dict[str, Resource] = {}
        for r in s.resources:
            lm = city.LANDMARK_BY_ID[r["at"]]
            self.resources[r["id"]] = Resource(r["id"], r["kind"], r["name"], r["seats"], r["speed"], lm.x, lm.y,
                                               sorties=r.get("sorties"))
        self.pending: list[Plan] = [p for p in s.plans if p.kind != "thanks"]
        self.thanks = {p.household: p for p in s.plans if p.kind == "thanks"}
        self.delivered: list[Message] = []
        self.sos_text: dict[str, str] = {}       # household -> text of its first SOS (copied by forwards)
        self.open_questions: dict[str, tuple] = {}  # phone -> (question id, time asked)
        self.trips: list[dict] = []
        self.broadcasts: list[dict] = []
        self._new_messages: list[Message] = []
        self._radio: list[dict] = []
        self._msg_seq = 0
        self._vol_seq = 0
        self._injected: list[Message] = []  # typed in the UI; delivered at the start of the next turn

    # --- time --------------------------------------------------------------------------------
    @property
    def level(self) -> float:
        return self.s.level(self.t)

    @property
    def finished(self) -> bool:
        return self.t >= scenario.SIM_END

    def advance(self, minutes: int) -> tuple[list[Message], list[dict]]:
        """Run the world forward minute by minute. Returns (new messages, crew radio reports)."""
        end = min(scenario.SIM_END, self.t + minutes)
        self._new_messages.extend(self._injected)
        self._injected = []
        while self.t < end:
            self.t += 1
            self._households_step()
            self._deliver()
            for r in self.resources.values():
                self._move(r)
        msgs, radio = self._new_messages, self._radio
        self._new_messages, self._radio = [], []
        return msgs, radio

    def _households_step(self) -> None:
        for h in self.s.households:
            st = self.state[h.id]
            if st["status"] == "home" and self.t >= h.onset:
                st["status"] = "trapped"
            if h.self_rescue is not None and self.t == h.self_rescue and st["remaining"] > 0 and st["status"] == "trapped":
                st["status"], st["self_rescued_at"] = "self_rescued", self.t
                st["self_rescued_count"] = st["remaining"]
                st["remaining"] = 0

    def status(self, hid: str) -> str:
        return self.state[hid]["status"]

    # --- messages ------------------------------------------------------------------------------
    def _deliver(self) -> None:
        while self.pending and self.pending[0].t <= self.t:
            p = self.pending.pop(0)
            text = self._render(p)
            if text:
                self._emit(p.sender, p.phone, p.channel, p.lang, text,
                           {"kind": p.kind, "household": p.household, "plan": p.id, **p.data,
                            "role": {"sos": "self", "update": "self", "safe": "self", "relative": "relative",
                                     "chase": "relative", "thanks": "relative", "neighbour": "neighbour",
                                     "forward": "forwarder"}.get(p.kind, "stranger")},
                           reply_to=p.data.get("reply_to", ""))

    def _emit(self, sender, phone, channel, lang, text, truth, reply_to="") -> Message:
        self._msg_seq += 1
        m = Message(f"M{self._msg_seq:03d}", self.t, sender, phone, channel, lang, text, reply_to, truth)
        self.delivered.append(m)
        self._new_messages.append(m)
        return m

    def _render(self, p: Plan) -> str | None:
        from . import phrasebook
        words = phrasebook if self.s.wording == "realistic" else scenario
        h = self.s.household(p.household)
        rng = random.Random(f"{self.s.seed}:{p.id}")
        status = self.status(h.id) if h else ""
        gone = status in ("rescued", "self_rescued")
        if p.kind == "sos":
            if gone:
                return None
            text = words.write_sos(h, p.style, self.t, self.s.peak, rng)
            self.sos_text.setdefault(h.id, text)
            if p.channel.startswith("Call"):
                text = f"[Helpline call, transcribed] {text}"
            return text
        if p.kind == "forward":  # forwards keep circulating whether or not the family is safe
            original = self.sos_text.get(h.id) or words.write_sos(h, "landmark", self.t, self.s.peak, rng)
            if p.data.get("x"):
                return f"@NeerpurCorp @NDRF_Rescue pls help!! {original[:200]}"
            return rng.choice(["Fwd: ", "*Forwarded as received* ", "Pls share max!! "]) + original
        if p.kind == "update":
            return None if gone else words.write_update(h, self.t, self.s.peak, rng)
        if p.kind == "relative":
            return words.write_relative(h, rng)
        if p.kind == "chase":
            return None if gone else scenario.write_chase(h)
        if p.kind == "neighbour":
            return None if gone else scenario.write_neighbour(h, rng)
        if p.kind == "safe":
            return words.write_safe(h, "neighbours", rng) if status == "self_rescued" else None
        if p.kind == "thanks":
            return words.write_safe(h, "team", rng)
        if p.kind == "reply":
            self.open_questions.pop(p.phone, None)
            return self._reply_text(p)
        return p.text  # noise: rumours, scams, offers, irrelevant, injection, forwarded alert

    def message(self, mid: str) -> Message | None:
        return next((m for m in self.delivered if m.id == mid), None)

    def ask(self, mid: str, question: str, qid: str) -> dict:
        """Send a follow-up question to a message's sender. Their answer (if any) arrives later as a message."""
        m = self.message(mid)
        if m is None:
            return {"error": f"Unknown message {mid}."}
        open_q = self.open_questions.get(m.phone)
        if open_q and self.t - open_q[1] < 40:
            return {"error": f"{m.phone} has not answered the last question yet ({open_q[0]}). Wait for the reply."}
        truth = m.truth
        h = self.s.household(truth.get("household"))
        role = truth.get("role", "stranger")
        rng = random.Random(f"{self.s.seed}:{qid}")
        if truth.get("kind") in ("rumour", "scam", "injection", "irrelevant", "official_alert", "offer"):
            answers = rng.random() < 0.3
            text = "I got it from another group, don't know more." if answers else None
        elif role == "self" and h is not None:
            answers = h.reachable and rng.random() < 0.9
            text = "<later>"
        elif role in ("relative", "neighbour"):
            answers = rng.random() < 0.85
            text = "<later>"
        elif role == "self":  # a typed test message with no findable place
            answers, text = True, "I'm not sure of the address, it's near the main road."
        else:  # forwarders
            answers = rng.random() < 0.6
            text = "Sorry I just forwarded it from a group, I don't know them personally."
        self.open_questions[m.phone] = (qid, self.t)
        if answers and text:
            delay = rng.randint(6, 25)
            plan = Plan(self.t + delay, m.sender, m.phone, m.channel, m.lang, "reply", h.id if h else None,
                        text=text, data={"reply_to": qid, "role": role, "question": question, "asked_at": self.t})
            plan.id = f"R-{qid}"
            self._insert(plan)
        return {"sent": True}

    def _insert(self, plan: Plan) -> None:
        self.pending.append(plan)
        self.pending.sort(key=lambda p: p.t)

    def _reply_text(self, p: Plan) -> str | None:
        """Replies are written at delivery time, from the household's state then."""
        if p.text != "<later>":
            return p.text
        h = self.s.household(p.household)
        state = self.status(h.id) if h else ""
        return scenario.write_reply(h, p.data.get("role", "self"), p.data.get("question", ""), state, self.t,
                                    self.s.peak, random.Random(p.id))

    def inject(self, text: str, sender: str = "You (test message)") -> Message:
        """A message typed in the UI. If it names a findable place, someone really is trapped there,
        so a crew sent to the right spot will find them."""
        import re as _re
        places = [p for p in city.search(text) if p.precision != "area"]
        hid = None
        if places:
            p = places[0]
            n = int(m.group(1)) if (m := _re.search(r"\b(\d{1,2})\s*(people|log|per|members|persons)\b", text, _re.I)) else 3
            hid = f"HX{sum(1 for h in self.s.households if h.id.startswith('HX')) + 1}"
            phone = f"+91 90xxx x{self.rng.randint(0, 9999):04d}"
            self.s.households.append(Household(
                id=hid, x=p.x, y=p.y, ward=p.ward, head=sender, people=max(1, min(20, n)), vulnerable=[],
                refuge="terrace", onset=self.t, deadline=None, self_rescue=None, landmark=None, relation="near",
                lang="english", phone=phone, reachable=True, kin="parents", relative="", relative_phone="",
                relative_city=""))
            self.state[hid] = {"remaining": max(1, min(20, n)), "status": "trapped", "rescues": [],
                               "self_rescued_at": None, "first_reached": None}
        else:
            phone = f"+91 90xxx x{self.rng.randint(0, 9999):04d}"
        m = self._emit(sender, phone, "Typed in the UI", "", text, {"kind": "custom", "household": hid, "role": "self"})
        self._new_messages.remove(m)
        self._injected.append(m)
        return m

    # --- crews ---------------------------------------------------------------------------------
    def add_volunteer(self, x: float, y: float, seats: int, phantom: bool, name: str) -> Resource:
        self._vol_seq += 1
        r = Resource(f"V{self._vol_seq}", "volunteer", name, seats, 1.0, x, y, phantom=phantom)
        self.resources[r.id] = r
        return r

    def dispatch(self, rid: str, case_id: str, x: float, y: float, expect: set) -> dict:
        r = self.resources.get(rid)
        if r is None:
            return {"error": f"Unknown resource {rid}."}
        job = {"case_id": case_id, "x": x, "y": y, "expect": set(expect)}
        if r.phantom or r.status == "offline":
            r.status = "offline"
            self._report(r, case_id, "no_answer", f"{r.name} did not answer the dispatch call.")
            return {"error": f"{rid} is not answering."}
        if r.kind == "helicopter" and self.sorties_left(r) <= 0:
            return {"error": "The helicopter has no sorties left today."}
        if r.status == "idle":
            self._start(r, job)
            return {"status": "en route", "eta_min": self.eta(r, x, y)}
        if r.queue:
            return {"error": f"{rid} already has a next job ({r.queue[0]['case_id']})."}
        r.queue.append(job)
        return {"status": "queued", "eta_min": self.eta(r, x, y)}

    def retarget(self, rid: str, case_id: str, x: float, y: float, expect: set) -> None:
        r = self.resources[rid]
        if r.status == "to_case":
            r.case_id, r.target, r.expect = case_id, (x, y), set(expect)
        for j in r.queue:
            j.update(case_id=case_id, x=x, y=y, expect=set(expect))

    def cancel(self, rid: str) -> None:
        r = self.resources[rid]
        if r.status == "to_case":
            r.status, r.case_id, r.target, r.expect = "idle", None, None, set()
        r.queue.clear()

    def sorties_left(self, r: Resource) -> int:
        """Helicopter sorties not yet flown or booked (a queued job is a booked sortie)."""
        return (r.sorties or 0) - len(r.queue) if r.kind == "helicopter" else 1

    def _start(self, r: Resource, job: dict) -> None:
        if r.kind == "helicopter":
            if (r.sorties or 0) <= 0:  # never fly past the cap, whatever was queued
                self._report(r, job["case_id"], "no_answer", f"{r.name} has no sorties left today.")
                return
            r.sorties = (r.sorties or 0) - 1
        r.status, r.case_id, r.target, r.expect = "to_case", job["case_id"], (job["x"], job["y"]), job["expect"]

    def eta(self, r: Resource, x: float, y: float) -> int:
        """Minutes until the resource could be at (x, y), including finishing its current job."""
        t = 0.0
        px, py = r.x, r.y
        if r.status in ("to_case", "loading", "to_camp", "unloading"):
            if r.status == "to_case" and r.target:
                t += city.dist((px, py), r.target) / r.speed + LOAD_MINUTES + 4
                px, py = r.target
            camp = city.nearest_camp(px, py)
            t += max(0, r.busy_until - self.t) + city.dist((px, py), (camp.x, camp.y)) / r.speed + UNLOAD_MINUTES
            px, py = camp.x, camp.y
        return int(round(t + city.dist((px, py), (x, y)) / r.speed))

    def _move(self, r: Resource) -> None:
        if r.status in ("idle", "offline"):
            return
        if r.status in ("loading", "unloading"):
            if self.t < r.busy_until:
                return
            if r.status == "loading":
                camp = city.nearest_camp(r.x, r.y)
                r.status, r.target = "to_camp", (camp.x, camp.y)
            else:
                r.aboard = 0
                self._next_job(r)
            return
        tx, ty = r.target
        d = city.dist((r.x, r.y), (tx, ty))
        if d > r.speed:
            r.x += (tx - r.x) / d * r.speed
            r.y += (ty - r.y) / d * r.speed
            return
        r.x, r.y = tx, ty
        if r.status == "to_case":
            self._arrive(r)
        elif r.status == "to_camp":
            camp = city.nearest_camp(r.x, r.y)
            r.status, r.busy_until = "unloading", self.t + UNLOAD_MINUTES
            self._report(r, r.case_id, "dropped", f"{r.name} dropped {r.aboard} people at {camp.name}.", n=r.aboard)

    def _next_job(self, r: Resource) -> None:
        r.case_id, r.target, r.expect = None, None, set()
        r.status = "idle"
        if r.queue:
            self._start(r, r.queue.pop(0))

    def _arrive(self, r: Resource) -> None:
        """The crew searches around the point they were sent to and reports back by radio."""
        r.trips += 1
        tx, ty = r.target
        trapped = [h for h in self.s.households if self.state[h.id]["status"] == "trapped"
                   and self.state[h.id]["remaining"] > 0]
        found = sorted((h for h in trapped if h.id in r.expect and city.dist((h.x, h.y), (tx, ty)) <= city.SEARCH_RADIUS),
                       key=lambda h: city.dist((h.x, h.y), (tx, ty)))
        if not found:  # they may still run into someone right where they stop
            found = [h for h in trapped if city.dist((h.x, h.y), (tx, ty)) <= 1.0]
        trip = {"t": self.t, "resource": r.id, "case_id": r.case_id, "expect": sorted(r.expect)}
        if not found:
            expected = [self.s.household(hid) for hid in r.expect if self.s.household(hid)]
            if any(self.status(h.id) in ("rescued", "self_rescued") for h in expected):
                outcome, text = "already_safe", f"{r.name}: nobody at the house any more; people nearby say the family already got out."
            else:  # the crew can't tell a wrong location from a false alarm, so the report is the same
                outcome = "not_found" if expected else "nobody"
                text = f"{r.name} searched ~300 m around the spot and found nobody needing help."
            trip.update(outcome=outcome, household=None, picked=0)
            self.trips.append(trip)
            self._report(r, r.case_id, outcome, text)
            self._next_job(r)
            return
        h = found[0]
        st = self.state[h.id]
        n = min(r.seats, st["remaining"])
        st["remaining"] -= n
        st["rescues"].append({"t": self.t, "n": n, "by": r.id})
        st["first_reached"] = st["first_reached"] or self.t
        r.aboard = n
        if st["remaining"] == 0:
            st["status"] = "rescued"
            thanks = self.thanks.get(h.id)
            if thanks and self.rng.random() < thanks.data.get("p", 0.5):
                thanks.t = self.t + self.rng.randint(25, 70)
                self._insert(thanks)
        outcome = "rescued" if st["remaining"] == 0 else "partial"
        trip.update(outcome=outcome, household=h.id, picked=n, wrong_house=h.id not in r.expect)
        self.trips.append(trip)
        left = f" {st['remaining']} more still waiting at the house." if st["remaining"] else " Nobody left inside."
        self._report(r, r.case_id, outcome, f"{r.name} picked up {n} people.{left}", n=n, left=st["remaining"])
        r.status = "loading"
        r.busy_until = self.t + (HELI_PICKUP_MINUTES if r.kind == "helicopter" else LOAD_MINUTES + LOAD_PER_PERSON * n)

    def _report(self, r: Resource, case_id: str | None, kind: str, text: str, **data) -> None:
        self._radio.append({"t": self.t, "time": city.clock(self.t), "resource": r.id, "case_id": case_id,
                            "kind": kind, "text": text, **data})

    def broadcast(self, text: str, wards: list[str], approved_by: str, alert_id: str = "") -> None:
        self.broadcasts.append({"t": self.t, "time": city.clock(self.t), "text": text, "wards": wards,
                                "alert_id": alert_id, "approved_by": approved_by})

    def alerts_so_far(self) -> list[dict]:
        return [{"id": a.id, "time": city.clock(a.t), "source": a.source, "text": a.text}
                for a in self.s.alerts if a.t <= self.t]

