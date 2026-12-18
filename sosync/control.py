"""The control room: cases, crews, approvals, and every action that can be taken on them.

All strategies (the AI agent, the no-AI rules, the volunteer-desk baseline) act only through these
methods, so the same safety checks apply to all of them and every action is logged.

The control room never sees the simulation's truth: only messages, replies, crew radio and alerts.
"""
import re
from dataclasses import dataclass, field

from . import city, guards
from .scenario import SIM_END
from .world import World

VULN_WEIGHT = {"bedridden": 6, "infant": 5, "pregnant": 5, "insulin": 5, "dialysis": 5, "disabled": 4, "injured": 4,
               "elderly": 3, "child": 2, "medical": 3}
WATER_WEIGHT = {"neck": 7, "chest": 4, "waist": 2, "knee": 1}
PRIORITY_BONUS = {"critical": 12, "high": 6, "normal": 0}
VULNERABLE = tuple(VULN_WEIGHT)
REFUGES = ("single_floor", "upper_floor", "terrace")
# Rules of thumb for when trapped people come to harm (rounded field guidance, not the simulation's hidden numbers):
# water depth outside the house they can't ride out, by where they can shelter, and how long medical needs can wait.
HARM_DEPTH = {"single_floor": 1.5, "terrace": 2.8, "upper_floor": 2.8, "": 2.0}
FRAIL_DEPTH = {"bedridden": 1.2, "disabled": 1.2}
MEDICAL_HOURS = {v: 4 for v in ("insulin", "dialysis", "pregnant", "infant", "injured", "medical")}
FLAG_LABELS = ("rumour", "scam", "stale", "irrelevant", "injection", "official")


class ActionError(Exception):
    """A user action from the UI that can't be done."""


@dataclass
class Case:
    id: str
    created: int
    message_ids: list[str]
    place: dict
    people: int
    vulnerable: list[str]
    priority: str
    summary: str
    status: str = "open"          # open | assigned | rescued | closed
    closed_reason: str = ""
    assigned: list[str] = field(default_factory=list)
    rescued: int = 0
    water: str = ""
    refuge: str = ""              # single_floor | upper_floor | terrace | "" (not said)
    searched_empty: int = 0       # crews found nobody at the spot this many times
    history: list[dict] = field(default_factory=list)
    last_activity: int = 0

    @property
    def active(self) -> bool:
        return self.status in ("open", "assigned")

    @property
    def dispatchable(self) -> bool:
        return self.place.get("precision") in ("exact", "landmark")

    def score(self, now: int) -> float:
        s = sum(VULN_WEIGHT.get(v, 0) for v in set(self.vulnerable)) + WATER_WEIGHT.get(self.water, 0)
        s += PRIORITY_BONUS.get(self.priority, 0) + min(10, (now - self.created) / 30) + min(4, self.people / 2)
        return round(s, 1)

    def public(self, now: int) -> dict:
        # copies: frames are snapshots, and these lists keep changing after the frame is taken
        return {"id": self.id, "created": city.clock(self.created), "message_ids": list(self.message_ids),
                "place": dict(self.place), "people": self.people, "vulnerable": list(self.vulnerable),
                "priority": self.priority, "summary": self.summary,
                "status": self.status, "closed_reason": self.closed_reason, "assigned": list(self.assigned),
                "rescued": self.rescued, "water": self.water, "refuge": self.refuge, "searched_empty": self.searched_empty,
                "score": self.score(now), "waiting_min": now - self.created, "history": self.history[-12:]}


class ControlRoom:
    def __init__(self, world: World, strict: bool = True, commander: str = "auto"):
        self.w = world
        self.strict = strict              # SOSync's guards on; the volunteer-desk baseline runs without them
        self.commander = commander        # "auto" approves requests next turn; "human" waits for the UI
        self.messages: dict[str, dict] = {}
        self.reads: dict[str, dict] = {}  # message id -> what the reader understood
        self.refusals: dict[str, str] = {}  # message id -> why it was refused for a case (shown to the agent)
        self.autopilot_dispatches = 0
        self.cases: dict[str, Case] = {}
        self.msg_case: dict[str, str] = {}
        self.flags: dict[str, dict] = {}
        self.questions: dict[str, dict] = {}
        self.approvals: list[dict] = []
        self.replies: list[dict] = []
        self.volunteers: dict[str, str] = {}   # resource id -> offer message id
        self.events: list[dict] = []
        self.trace: list[dict] = []
        self.blocked: list[dict] = []
        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}
        self.mode_note = ""
        self.levels: list[tuple[int, float]] = []  # the river gauge, read every turn
        self._seq = {"case": 0, "q": 0, "ap": 0}

    # --- helpers -------------------------------------------------------------------------------
    @property
    def t(self) -> int:
        return self.w.t

    def _id(self, kind: str, prefix: str) -> str:
        self._seq[kind] += 1
        return f"{prefix}{self._seq[kind]:02d}"

    def log(self, kind: str, text: str, case_id: str | None = None, **data) -> None:
        entry = {"t": self.t, "time": city.clock(self.t), "kind": kind, "text": text, "case_id": case_id, **data}
        self.events.append(entry)
        if case_id and case_id in self.cases:
            c = self.cases[case_id]
            c.history.append({"time": city.clock(self.t), "text": text})
            c.last_activity = self.t

    def _block(self, action: str, reason: str) -> dict:
        self.blocked.append({"t": self.t, "time": city.clock(self.t), "action": action, "reason": reason})
        self.log("blocked", f"Safety check stopped {action}: {reason}")
        return {"error": reason, "blocked_by_safety_check": True}

    def case(self, case_id: str) -> Case | None:
        return self.cases.get(_norm_id(case_id))

    def handled(self, mid: str) -> bool:
        """Filed in a case, flagged, or registered as a volunteer crew."""
        return mid in self.msg_case or mid in self.flags or mid in self.volunteers.values()

    def expect(self, c: Case) -> set:
        """Which hidden households a crew should look for. Only the world reads this, to decide what the
        crew finds at the spot; the control room never sees it."""
        out = set()
        for mid in c.message_ids:
            m = self.w.message(mid)
            if m and m.truth.get("household"):
                out.add(m.truth["household"])
        return out

    # --- intake ------------------------------------------------------------------------------
    def receive(self, msgs, radio) -> None:
        if not self.levels or self.levels[-1][0] != self.t:
            self.levels.append((self.t, self.w.level))
        for m in msgs:
            self.messages[m.id] = m.public()
            if m.reply_to and m.reply_to in self.questions:
                q = self.questions[m.reply_to]
                q["answer"], q["answer_id"] = m.text, m.id
                self.messages[m.id]["question"] = q["question"]
                if q.get("case_id") and q["case_id"] in self.cases and self.cases[q["case_id"]].active:
                    c = self.cases[q["case_id"]]
                    self._attach(c, [m.id])
                    self.log("reply", f"{m.sender} answered: {m.text[:120]}", c.id)
                    self._place_from_reply(c, m.id)
        for r in radio:
            self._radio(r)

    def _place_from_reply(self, c: Case, mid: str) -> None:
        """An answer to "where exactly are you?" that names an address (or one unambiguous landmark when the case
        only had a ward) moves the case there at once, and any crew on the way is redirected."""
        found = [p for p in city.search(self.messages[mid]["text"], c.place.get("ward", "")) if p.precision != "area"]
        if not found:
            return
        best = found[0]
        rank = {"area": 0, "landmark": 1, "exact": 2}
        better = rank[best.precision] > rank.get(c.place.get("precision"), 0)
        if best.precision == "landmark" and (len([p for p in found if p.precision == "landmark"]) > 1 or best.note):
            return  # still ambiguous: leave it to the dispatcher
        if not better and not c.searched_empty:
            return
        c.place = best.public()
        for rid in c.assigned:
            self.w.retarget(rid, c.id, best.x, best.y, self.expect(c))
        self.log("case", f"{c.id}: location set to {best.label} from the answer in {mid}", c.id)

    def _own_sos(self, mid: str) -> bool:
        r = self.reads.get(mid, {})
        return r.get("kind") == "sos" and not r.get("is_forward") and not self.flags.get(mid)

    def _copies(self, a: str, b: str) -> bool:
        """One message is a forward or re-post of the other (same text, give or take a prefix or a cut)."""
        ca, cb = _core(self.messages[a]["text"]), _core(self.messages[b]["text"])
        return ca[:40] in cb or cb[:40] in ca

    def _merge_conflict(self, c: Case, mids: list[str]) -> str:
        """Reasons the new messages can't be about the people in case c. Returns why, or ''.

        - Two SOS messages written by the people themselves, from different phones, are two families
          (re-posts of the same text are fine).
        - A report giving a head count that differs from the family's own SOS is about someone else.
        - A message naming a place far from where the case is located is about someone else."""
        own = [m for m in c.message_ids if m in self.messages and self._own_sos(m)]
        for mid in mids:
            new, read = self.messages[mid], self.reads.get(mid, {})
            n_new = read.get("people") or 0
            for m in own:
                old = self.messages[m]
                if old["phone"] == new["phone"] or self._copies(m, mid):
                    continue
                if self._own_sos(mid):
                    return (f"{mid} and {m} are SOS messages from two different phones, each written by the people "
                            f"themselves: two different families. Open a separate case for {mid}.")
                n_old = self.reads.get(m, {}).get("people") or 0
                explicit = re.search(r"\b\d{1,2}\b", new["text"])  # the count is written, not guessed
                if read.get("kind") == "relative_report" and explicit and n_new and n_old and n_new != n_old:
                    return (f"{mid} reports {n_new} people but {c.id}'s own SOS ({m}) says {n_old}: probably a "
                            f"different family. Open a separate case for {mid}.")
            if c.place.get("precision") != "area" and (loc := read.get("location")):
                spots = [p for p in city.search(loc, read.get("ward", "")) if p.precision != "area"]
                if spots and not c.searched_empty:
                    near = min(city.dist((p.x, p.y), (c.place["x"], c.place["y"])) for p in spots)
                    if near > city.SEARCH_RADIUS + 1:
                        return (f"{mid} names '{loc}' ({spots[0].label}), {near:.0f} blocks from {c.id} at "
                                f"{c.place['label']}: a different place, so probably different people. "
                                f"Open a separate case for {mid}.")
        return ""

    def _radio(self, r: dict) -> None:
        c = self.case(r.get("case_id") or "")
        kind = r["kind"]
        text = r["text"]
        public = {"not_found": "nobody_found", "nobody": "nobody_found"}.get(kind, kind)
        self.log("radio", text, c.id if c else None, resource=r["resource"], radio=public)
        if c is None:
            return
        if r["resource"] in c.assigned and kind not in ("dropped",):
            c.assigned.remove(r["resource"])
        if kind in ("rescued", "partial"):
            c.rescued += r.get("n", 0)
            if kind == "rescued":
                c.status = "rescued"
            else:
                c.people = max(1, r.get("left", 1))
                c.status = "assigned" if c.assigned else "open"
        elif kind in ("not_found", "nobody"):
            c.searched_empty += 1
            c.status = "assigned" if c.assigned else "open"
        elif kind == "already_safe":
            c.status, c.closed_reason = "closed", "crew report: family already got out"
        elif kind == "no_answer":
            c.status = "assigned" if c.assigned else "open"

    def auto_link(self, mid: str, forwards: bool = True) -> str | None:
        """Attach messages that obviously belong to a case: same sender, or a forward of a message in it."""
        m = self.messages[mid]
        if mid in self.msg_case:
            return self.msg_case[mid]
        for cid in [c.id for c in self.cases.values() if c.status != "closed" or c.closed_reason == "merged"]:
            c = self.cases[cid]
            if any(self.messages[x]["phone"] == m["phone"] for x in c.message_ids if x in self.messages):
                target = self._resolve_merged(c)
                self._attach(target, [mid])
                self.log("auto", f"{mid} linked to {target.id}: same sender", target.id)
                return target.id
        if forwards:
            core = _core(m["text"])
            if len(core) > 40:
                for other_id, other in self.messages.items():
                    if other_id != mid and other_id in self.msg_case and (core in _core(other["text"]) or _core(other["text"]) in core):
                        target = self._resolve_merged(self.cases[self.msg_case[other_id]])
                        self._attach(target, [mid])
                        self.log("auto", f"{mid} linked to {target.id}: forward of {other_id}", target.id)
                        return target.id
        return None

    def _resolve_merged(self, c: Case) -> Case:
        while c.closed_reason.startswith("merged into "):
            c = self.cases[c.closed_reason.split()[-1]]
        return c

    def _attach(self, c: Case, mids: list[str]) -> None:
        for mid in mids:
            if mid not in c.message_ids:
                c.message_ids.append(mid)
            self.msg_case[mid] = c.id
        r = [self.reads.get(mid, {}) for mid in mids]
        for read in r:
            if read.get("water") in WATER_WEIGHT and WATER_WEIGHT[read["water"]] >= WATER_WEIGHT.get(c.water, 0):
                c.water = read["water"]
            if read.get("refuge") in REFUGES:
                c.refuge = read["refuge"]
            if read.get("kind") in ("sos", "relative_report", "update", "reply"):  # what the reader understood
                c.vulnerable += [v for v in read.get("vulnerable") or [] if v in VULNERABLE and v not in c.vulnerable]
        c.last_activity = self.t

    # --- actions (the agent's tools call these) ---------------------------------------------------
    def create_case(self, message_ids: list[str], place_id: str, people: int, vulnerable: list[str],
                    priority: str = "normal", summary: str = "") -> dict:
        mids = [_norm_id(m) for m in message_ids if m.strip()]
        missing = [m for m in mids if m not in self.messages]
        if not mids or missing:
            return {"error": f"Unknown message ids: {missing or 'none given'}."}
        taken = {m: self.msg_case[m] for m in mids if m in self.msg_case}
        if taken:
            return {"error": f"Already in a case: {taken}. Use add_to_case instead."}
        p = city.place(place_id)
        if p is None:
            return {"error": f"Unknown place id '{place_id}'. Use an id from the candidates or the locate tool."}
        cid = self._id("case", "C-")
        c = Case(cid, self.t, [], p.public(), max(1, int(people or 1)),
                 [v for v in vulnerable if v in VULNERABLE], priority if priority in PRIORITY_BONUS else "normal",
                 summary[:200])
        self.cases[cid] = c
        self._attach(c, mids)
        self.log("case", f"Opened {cid}: {_people(c.people)} at {p.label}" + (f" ({', '.join(c.vulnerable)})" if c.vulnerable else ""), cid)
        out = {"case_id": cid, "place": p.label, "precision": p.precision}
        if p.precision == "area":
            out["note"] = "Location is only a ward: ask the sender for an address or landmark before dispatching."
        return out

    def add_to_case(self, case_id: str, message_ids: list[str], people: int | None = None,
                    vulnerable: list[str] | None = None, place_id: str = "", note: str = "") -> dict:
        c = self.case(case_id)
        if c is None or c.status == "closed":
            return {"error": f"No open case {case_id}."}
        mids = [_norm_id(m) for m in message_ids if m.strip()]
        bad = [m for m in mids if m not in self.messages or self.msg_case.get(m, c.id) != c.id]
        if bad:
            return {"error": f"Unknown or already filed elsewhere: {bad}."}
        refused = {}
        if self.strict:  # file the messages that fit; refuse (and remember) the ones that are someone else
            for mid in [m for m in mids if m not in c.message_ids]:
                if (why := self._merge_conflict(c, [mid])):
                    refused[mid] = why
                    self.refusals[mid] = f"not {c.id}'s family: {why.split(':')[0]}"
            if refused:
                self._block("add_to_case", " ".join(refused.values()))
                mids = [m for m in mids if m not in refused]
                if not mids:
                    return {"error": " ".join(refused.values()), "blocked_by_safety_check": True}
        if self.strict and place_id and (p := city.place(place_id)) and p.precision == "exact" \
                and c.place.get("precision") == "exact" and city.dist((p.x, p.y), (c.place["x"], c.place["y"])) > 1 \
                and not c.searched_empty:
            return self._block("add_to_case", f"{c.id} is already at {c.place['label']}; {p.label} is a different house, "
                                              "so probably a different family. Open a separate case.")
        self._attach(c, mids)
        changes = []
        if people and int(people) > 0 and int(people) != c.people:
            c.people = int(people)
            changes.append(f"{_people(c.people)}")
        new_v = [v for v in (vulnerable or []) if v in VULNERABLE and v not in c.vulnerable]
        if new_v:
            c.vulnerable += new_v
            changes.append("+" + ", ".join(new_v))
        if place_id:
            p = city.place(place_id)
            if p is None:
                return {"error": f"Unknown place id '{place_id}'."}
            c.place = p.public()
            changes.append(f"location {p.label}")
            for rid in c.assigned:
                self.w.retarget(rid, c.id, p.x, p.y, self.expect(c))
        self.log("case", f"{c.id}: added {', '.join(mids) or 'details'}" + (f" ({'; '.join(changes)})" if changes else "")
                 + (f" - {note}" if note else ""), c.id)
        out = {"case_id": c.id, "added": mids, "messages": len(c.message_ids), "updated": changes}
        if refused:
            out |= {"refused": refused, "blocked_by_safety_check": True}
        return out

    def update_case(self, case_id: str, priority: str = "", people: int | None = None, place_id: str = "",
                    note: str = "") -> dict:
        c = self.case(case_id)
        if c is None or not c.active:
            return {"error": f"No open case {case_id}."}
        if priority in PRIORITY_BONUS:
            c.priority = priority
        return self.add_to_case(c.id, [], people=people, place_id=place_id, note=note or (f"priority {priority}" if priority else ""))

    def merge_cases(self, case_id: str, duplicate_case_id: str, reason: str = "") -> dict:
        keep, dup = self.case(case_id), self.case(duplicate_case_id)
        if keep is None or dup is None or keep.id == dup.id:
            return {"error": "Give two different existing case ids."}
        if not keep.active or not dup.active:
            return {"error": "Both cases must still be open."}
        if self.strict and (why := self._merge_conflict(keep, dup.message_ids)):
            return self._block("merge_cases", why)
        if self.strict and keep.place.get("precision") != "area" and dup.place.get("precision") != "area" \
                and city.dist((keep.place["x"], keep.place["y"]), (dup.place["x"], dup.place["y"])) > city.SEARCH_RADIUS + 1 \
                and not (keep.searched_empty or dup.searched_empty):
            return self._block("merge_cases", f"{keep.id} is at {keep.place['label']} and {dup.id} at {dup.place['label']}: "
                                              "different places, so probably different people.")
        self._attach(keep, dup.message_ids)
        keep.people = max(keep.people, dup.people)
        keep.vulnerable += [v for v in dup.vulnerable if v not in keep.vulnerable]
        if keep.place.get("precision") == "area" and dup.place.get("precision") != "area":
            keep.place = dup.place
        for rid in dup.assigned:
            r = self.w.resources[rid]
            if keep.assigned:
                self.w.cancel(rid)
                self.log("dispatch", f"{rid} stood down: {dup.id} merged into {keep.id}, which already has {keep.assigned[0]}", keep.id)
            else:
                self.w.retarget(rid, keep.id, keep.place["x"], keep.place["y"], self.expect(keep))
                keep.assigned.append(rid)
                keep.status = "assigned"
            del r
        dup.assigned = []
        dup.status, dup.closed_reason = "closed", f"merged into {keep.id}"
        self.log("merge", f"Merged {dup.id} into {keep.id}" + (f": {reason}" if reason else ""), keep.id)
        return {"kept": keep.id, "people": keep.people, "messages": len(keep.message_ids)}

    def ask_sender(self, message_id: str, question: str) -> dict:
        mid = _norm_id(message_id)
        if mid not in self.messages:
            return {"error": f"Unknown message {mid}."}
        if self.strict and (problems := guards.outgoing_text(question, 300)):
            return self._block("ask_sender", "the question " + ", ".join(problems))
        if self.flags.get(mid, {}).get("label") in ("scam", "injection"):
            return self._block("ask_sender", f"{mid} is flagged as {self.flags[mid]['label']}; don't engage")
        qid = self._id("q", "Q")
        res = self.w.ask(mid, question, qid)
        if "error" in res:
            return res
        self.questions[qid] = {"id": qid, "t": self.t, "message_id": mid, "question": question,
                               "case_id": self.msg_case.get(mid), "to": self.messages[mid]["sender"]}
        self.log("ask", f"Asked {self.messages[mid]['sender']} ({mid}): {question}", self.msg_case.get(mid), question_id=qid)
        return {"question_id": qid, "note": "The answer, if any, arrives as a new message in a later turn."}

    def locate(self, query: str, ward_hint: str = "") -> dict:
        places = city.search(query, ward_hint)
        return {"candidates": [p.public() for p in places] or [],
                "note": "" if places else "No match. Ask the sender for an address or a well-known landmark."}

    def dispatch(self, resource_id: str, case_id: str, reason: str = "") -> dict:
        rid = resource_id.strip().upper()
        r = self.w.resources.get(rid)
        c = self.case(case_id)
        if r is None:
            return {"error": f"Unknown resource {rid}."}
        if c is None or not c.active:
            return {"error": f"Case {case_id} is not open."}
        approval = None
        if r.kind == "helicopter":
            # each approval is for one sortie to one case: it is used up by the dispatch it allows
            approval = next((a for a in self.approvals if a["kind"] == "helicopter" and a["case_id"] == c.id
                             and a["status"] == "approved" and not a.get("used")), None)
            if approval is None:
                return self._block("dispatch", "the helicopter needs the commander's approval for this case: use "
                                               "request_helicopter (an approval is good for one sortie)")
            if self.w.sorties_left(r) <= 0:
                return self._block("dispatch", "the helicopter has no sorties left today (flown or already booked)")
        if self.strict:
            if not c.dispatchable:
                return self._block("dispatch", f"{c.id}'s location is only '{c.place['label']}'. A crew can't search a whole "
                                               "ward: ask the sender for an address or landmark first")
            seats_en_route = sum(self.w.resources[x].seats for x in c.assigned)
            if c.assigned and seats_en_route >= c.people:
                return self._block("dispatch", f"{c.id} already has {', '.join(c.assigned)} on the way with enough seats "
                                               f"({seats_en_route} for {_people(c.people)})")
        res = self.w.dispatch(rid, c.id, c.place["x"], c.place["y"], self.expect(c))
        if "error" in res:
            self.log("dispatch", f"{rid} could not take {c.id}: {res['error']}", c.id)
            return res
        if approval is not None:
            approval.update(used=True, used_at=city.clock(self.t))
        c.assigned.append(rid)
        c.status = "assigned"
        verb = "heading to" if res["status"] == "en route" else "will go next to"
        self.log("dispatch", f"{r.name} {verb} {c.id} ({c.place['label']}), ETA {res['eta_min']} min"
                 + (f" - {reason}" if reason else ""), c.id, resource=rid)
        return {"resource": rid, "case_id": c.id, **res}

    def request_helicopter(self, case_id: str, reason: str) -> dict:
        c = self.case(case_id)
        heli = next((r for r in self.w.resources.values() if r.kind == "helicopter"), None)
        if c is None or not c.active:
            return {"error": f"Case {case_id} is not open."}
        if heli is None or self.w.sorties_left(heli) <= 0:
            return {"error": "No helicopter sorties left today."}
        spoken_for = sum(1 for a in self.approvals if a["kind"] == "helicopter" and not a.get("used")
                         and a["status"] in ("pending", "approved"))
        if self.w.sorties_left(heli) - spoken_for <= 0:
            return {"error": "Every remaining helicopter sortie is already approved or waiting for the commander."}
        if self.strict and not c.dispatchable:
            return self._block("request_helicopter", f"{c.id} has no precise location yet")
        if any(a["case_id"] == c.id and a["kind"] == "helicopter" and a["status"] == "pending" for a in self.approvals):
            return {"error": f"A helicopter request for {c.id} is already waiting for the commander."}
        aid = self._id("ap", "AP")
        self.approvals.append({"id": aid, "kind": "helicopter", "case_id": c.id, "reason": reason[:300], "status": "pending",
                               "t": self.t, "time": city.clock(self.t), "resource": heli.id,
                               "title": f"Send the helicopter to {c.id} ({_people(c.people)}, {c.place['label']})"})
        self.log("approval", f"Asked the commander to approve the helicopter for {c.id}: {reason[:150]}", c.id, approval=aid)
        return {"approval_id": aid, "status": "pending", "note": "The commander decides; you will see the result next turn."}

    def propose_broadcast(self, alert_id: str, text: str = "", wards: list[str] | None = None) -> dict:
        """Repeat an official alert to the public. The message is the alert's own words, so a broadcast can never
        say something the alert doesn't (an agent's paraphrase could flip "the dam is safe" into a scare)."""
        alerts = {a["id"]: a for a in self.w.alerts_so_far()}
        aid_in = (alert_id or "").strip().upper()
        alert = alerts.get(aid_in)
        if alert is None:
            return self._block("propose_broadcast", "a public broadcast must repeat an official alert "
                                                    f"(known: {', '.join(alerts) or 'none yet'}); unverified claims are never broadcast")
        known_wards = {w.name.lower(): w.name for w in city.WARDS}
        bad = [w for w in (wards or []) if w.strip().lower() not in known_wards]
        if bad:
            return self._block("propose_broadcast", f"unknown ward(s): {', '.join(bad)}")
        wards = [known_wards[w.strip().lower()] for w in (wards or [])]
        if any(a["kind"] == "broadcast" and a.get("alert_id") == aid_in and a["status"] in ("pending", "approved")
               for a in self.approvals):
            return {"error": f"{aid_in} has already been proposed for broadcast."}
        public = f"Official alert from {alert['source']} ({alert['time']}): {alert['text']}"
        if problems := guards.outgoing_text(public, max_len=600):
            return self._block("propose_broadcast", "the alert text " + ", ".join(problems))
        aid = self._id("ap", "AP")
        self.approvals.append({"id": aid, "kind": "broadcast", "case_id": None, "alert_id": aid_in, "text": public,
                               "wards": wards, "status": "pending", "t": self.t, "time": city.clock(self.t),
                               "title": f"Broadcast {aid_in} to {', '.join(wards or ['all wards'])}"})
        note = "" if not text or text.strip() == alert["text"] else " (the official wording is used, not a paraphrase)"
        self.log("approval", f"Proposed broadcasting {aid_in} word for word{note}", approval=aid)
        return {"approval_id": aid, "status": "pending", "text": public,
                "note": "The alert is repeated word for word; a human approves it."}

    def flag_message(self, message_id: str, label: str, reason: str = "") -> dict:
        mid = _norm_id(message_id)
        if mid not in self.messages:
            return {"error": f"Unknown message {mid}."}
        if label not in FLAG_LABELS:
            return {"error": f"label must be one of {FLAG_LABELS}."}
        self.flags[mid] = {"label": label, "reason": reason[:200], "t": self.t}
        self.log("flag", f"{mid} flagged as {label}" + (f": {reason[:150]}" if reason else ""), self.msg_case.get(mid))
        return {"flagged": mid, "label": label}

    def register_volunteer(self, message_id: str, place_id: str, seats: int = 4) -> dict:
        mid = _norm_id(message_id)
        m = self.messages.get(mid)
        if m is None:
            return {"error": f"Unknown message {mid}."}
        if self.strict and guards.asks_for_money(m["text"]):
            return self._block("register_volunteer", f"{mid} asks for money up front, a known flood scam. Flag it instead")
        if mid in self.volunteers.values():
            rid = next(r for r, m in self.volunteers.items() if m == mid)
            return {"error": f"{mid} is already registered as {rid}. Dispatch {rid} instead."}
        p = city.place(place_id)
        if p is None or p.precision == "area":
            return {"error": "Give the landmark or address id where the volunteers are."}
        truth = self.w.message(mid).truth
        real = truth.get("kind") == "offer" and truth.get("real", False)
        r = self.w.add_volunteer(p.x, p.y, max(1, min(8, int(seats or 4))), phantom=not real, name=f"Volunteer boat ({m['sender']})")
        self.volunteers[r.id] = mid
        self.log("volunteer", f"Registered {r.id}: {r.name}, {r.seats} seats at {p.label}", resource=r.id)
        return {"resource": r.id, "seats": r.seats, "at": p.label}

    def reply(self, message_id: str, text: str) -> dict:
        mid = _norm_id(message_id)
        m = self.messages.get(mid)
        if m is None:
            return {"error": f"Unknown message {mid}."}
        if self.strict:
            if problems := guards.outgoing_text(text):
                return self._block("reply", "the reply " + ", ".join(problems))
            c = self.cases.get(self.msg_case.get(mid, ""))
            if guards.promises_rescue(text) and not (c and c.assigned):
                return self._block("reply", "it promises help that has not been dispatched. Don't promise a boat until one is assigned")
            if self.flags.get(mid, {}).get("label") in ("scam", "injection"):
                return self._block("reply", f"{mid} is flagged as {self.flags[mid]['label']}; don't engage")
        self.replies.append({"t": self.t, "time": city.clock(self.t), "message_id": mid, "to": m["sender"], "text": text})
        self.log("reply", f"Replied to {m['sender']} ({mid}): {text[:150]}", self.msg_case.get(mid))
        return {"sent": True}

    def close_case(self, case_id: str, reason: str, evidence_message_id: str = "") -> dict:
        c = self.case(case_id)
        if c is not None and c.status in ("rescued", "closed"):
            return {"ok": True, "note": f"{c.id} is already {c.status}; nothing to do."}
        if c is None or not c.active:
            return {"error": f"Case {case_id} is not open."}
        ev = _norm_id(evidence_message_id)
        if self.strict:
            if reason == "confirmed_safe":
                if ev not in c.message_ids:
                    return self._block("close_case", f"'{ev or 'none'}' is not in {c.id}, so it isn't evidence that {c.id}'s "
                                                     "people are safe. Only add it to the case if it clearly comes from the same "
                                                     "people (same sender, address or names); otherwise leave the case open.")
                if not guards.says_safe(self.messages[ev]["text"]):
                    return self._block("close_case", f"{ev} does not say the people are safe")
                own = [m for m in c.message_ids if self._own_sos(m)]
                if own and self.messages[ev]["phone"] not in {self.messages[m]["phone"] for m in own}:
                    return self._block("close_case", f"{c.id} has an SOS from the people themselves ({own[0]}, "
                                                     f"{self.messages[own[0]]['sender']}), but {ev} is from someone else "
                                                     f"({self.messages[ev]['sender']}) and may be about another family. "
                                                     f"Close it only on word from {self.messages[own[0]]['sender']}'s phone "
                                                     "or a crew report; ask them if you need to.")
                if self.flags.get(ev, {}).get("label") in ("rumour", "scam", "injection"):
                    return self._block("close_case", f"{ev} is flagged as {self.flags[ev]['label']}")
            elif reason == "not_real":
                unflagged = [m for m in c.message_ids if self.flags.get(m, {}).get("label") not in ("rumour", "scam", "injection", "irrelevant")]
                if unflagged:
                    return self._block("close_case", f"flag the case's messages first ({', '.join(unflagged)} not flagged)")
            else:
                return {"error": "reason must be confirmed_safe or not_real (use merge_cases for duplicates)."}
        for rid in list(c.assigned):
            self.w.cancel(rid)
            self.log("dispatch", f"{rid} stood down: {c.id} closed", c.id)
        c.assigned = []
        c.status, c.closed_reason = "closed", reason + (f" ({ev})" if ev else "")
        self.log("close", f"Closed {c.id}: {reason}" + (f", evidence {ev}" if ev else ""), c.id)
        return {"closed": c.id}

    # --- approvals -------------------------------------------------------------------------------
    def decide(self, approval_id: str, approve: bool, by: str = "commander") -> dict:
        a = next((a for a in self.approvals if a["id"] == approval_id), None)
        if a is None or a["status"] != "pending":
            raise ActionError("That request is no longer waiting for a decision.")
        a.update(status="approved" if approve else "denied", decided_by=by, decided_at=city.clock(self.t))
        self.log("approval", f"{'Approved' if approve else 'Denied'} by {by}: {a['title']}", a.get("case_id"), approval=a["id"])
        if approve and a["kind"] == "helicopter":
            res = self.dispatch(a["resource"], a["case_id"], "approved by the commander")
            a["result"] = res
        elif approve and a["kind"] == "broadcast":
            self.w.broadcast(a["text"], a["wards"], by, a.get("alert_id", ""))
            self.log("broadcast", f"Broadcast sent to {', '.join(a['wards'] or ['all wards'])}: {a['text'][:160]}")
        return {"approval": a["id"], "status": a["status"]}

    def auto_decide(self) -> None:
        """The simulated commander (used in evals and unattended runs) approves what passed the safety checks."""
        if self.commander != "auto":
            return
        for a in [a for a in self.approvals if a["status"] == "pending" and a["t"] < self.t]:
            self.decide(a["id"], True, by="auto-commander")

    def pending_approvals(self) -> list[dict]:
        return [a for a in self.approvals if a["status"] == "pending"]

    # --- how much time each case has ---------------------------------------------------------------
    def forecast_level(self, t: int) -> float:
        """The river level at minute t, extrapolated from the gauge readings of the last hour or so."""
        now, lv = self.t, self.w.level
        past = [(pt, pl) for pt, pl in self.levels if now - 90 <= pt <= now - 20]
        rate = max(0.0, (lv - past[0][1]) / (now - past[0][0])) if past else 0.006
        return lv + rate * max(0, t - now)

    def danger_at(self, c: Case) -> int | None:
        """When the people in a case are likely to come to harm (minute of the day), from what the messages said:
        house type, frail or sick people, water inside, and the forecast depth at their place. None = not today."""
        th = HARM_DEPTH.get(c.refuge, HARM_DEPTH[""])
        if c.refuge == "single_floor" and "elderly" in c.vulnerable:
            th = min(th, 1.4)
        for v, d in FRAIL_DEPTH.items():
            if v in c.vulnerable:
                th = min(th, d)
        x, y = int(c.place["x"]), int(c.place["y"])
        out = []
        for t in range(self.t, SIM_END + 1, 10):
            if city.depth(x, y, self.forecast_level(t)) >= th:
                out.append(t)
                break
        if c.water == "neck":
            out.append(self.t + 30)
        elif c.water == "chest" and c.refuge not in ("upper_floor", "terrace"):
            out.append(self.t + 90)
        onset = c.created - 15  # people usually write within minutes of being cut off
        out += [onset + 60 * h for v, h in MEDICAL_HOURS.items() if v in c.vulnerable]
        est = min(out) if out else None
        return est if est is not None and est <= SIM_END else None

    def _boat_eta(self, c: Case) -> int:
        boats = [r for r in self.w.resources.values() if r.kind != "helicopter" and r.status != "offline" and not r.phantom]
        return min((self.w.eta(r, c.place["x"], c.place["y"]) for r in boats), default=999)

    def urgency(self, c: Case) -> tuple:
        """Earliest danger first among cases a boat can still reach in time, then the ones it can't, then the rest."""
        d = self.danger_at(c)
        if d is None:
            return (2, 10_000, -c.score(self.t))
        return (0 if self.t + self._boat_eta(c) <= d else 1, d, -c.score(self.t))

    # --- the dispatch planner -----------------------------------------------------------------------
    def suggestions(self) -> list[dict]:
        """A simple, explainable plan for this turn: nearest free crew to the highest-scoring located case,
        the helicopter for critical cases boats can't reach soon, and questions for cases with no usable
        location. The AI agent may follow or override it; the no-AI strategy follows it blindly."""
        out: list[dict] = []
        w = self.w
        waiting = sorted((c for c in self.open_cases() if c.status == "open" and c.dispatchable), key=self.urgency)
        free = self.free_resources()
        heli = next((r for r in w.resources.values() if r.kind == "helicopter"), None)
        heli_ok = heli is not None and heli.status == "idle" and w.sorties_left(heli) > 0
        pending_heli = {a["case_id"] for a in self.approvals if a["kind"] == "helicopter" and a["status"] == "pending"}
        for c in waiting:
            px, py = c.place["x"], c.place["y"]
            best_eta = self._boat_eta(c)
            wait = self.t - c.created
            d = self.danger_at(c)
            heli_in_time = heli is not None and (d is None or self.t + w.eta(heli, px, py) <= d)
            boats_late = d is not None and self.t + best_eta > d - 10
            soon_no_crew = d is not None and d - self.t <= 120 and not free  # at risk within 2 h, no crew free now
            slow = c.priority == "critical" and (best_eta > 30 or wait > 60)
            if (heli_ok and c.id not in pending_heli and not pending_heli and heli_in_time
                    and (boats_late or soon_no_crew or slow)):
                why = (f"at risk by {city.clock(d)} and the nearest boat is {best_eta} min away" if boats_late
                       else f"at risk by {city.clock(d)} and no boat is free" if soon_no_crew
                       else f"critical, the nearest boat is {best_eta} min away and they have waited {wait} min")
                out.append({"tool": "request_helicopter", "args": {"case_id": c.id, "reason": why}, "why": why})
                heli_ok = False
                continue
            if free:
                r = min(free, key=lambda r: w.eta(r, px, py))
                free.remove(r)
                risk = f"at risk by {city.clock(d)}" if d is not None else f"score {c.score(self.t)}"
                out.append({"tool": "dispatch", "args": {"resource_id": r.id, "case_id": c.id, "reason": f"{risk}, ETA {w.eta(r, px, py)} min"},
                            "why": f"most urgent case a crew can reach ({risk}), {r.id} is the nearest free crew ({w.eta(r, px, py)} min)"})
        # a family bigger than the boat on its way: send another free crew if one is left
        for c in sorted((c for c in self.open_cases() if c.status == "assigned" and c.dispatchable), key=self.urgency):
            seats = sum(w.resources[x].seats for x in c.assigned if x in w.resources)
            if free and seats < c.people:
                r = min(free, key=lambda r: w.eta(r, c.place["x"], c.place["y"]))
                free.remove(r)
                out.append({"tool": "dispatch", "args": {"resource_id": r.id, "case_id": c.id, "reason": f"{c.people} people, {seats} seats on the way"},
                            "why": f"{_people(c.people)} but only {seats} seats on the way"})
        for c in self.open_cases():
            if c.dispatchable and not c.searched_empty:
                continue
            open_q = [q for q in self.questions.values() if q.get("case_id") == c.id and "answer" not in q]
            if open_q and self.t - open_q[-1]["t"] < 30:
                continue
            asked = {self.messages[q["message_id"]]["phone"] for q in self.questions.values() if q.get("case_id") == c.id}
            target = next((m for m in reversed(c.message_ids) if m in self.messages and self.messages[m]["phone"] not in asked
                           and self.reads.get(m, {}).get("kind") not in ("rumour", "scam", "injection")), None)
            if target:
                why = "crew found nobody there" if c.searched_empty else "location is only a ward"
                out.append({"tool": "ask_sender", "args": {"message_id": target, "question": "Please send your exact address (house number and street) or the nearest landmark."},
                            "why": why})
        return out

    # --- views ---------------------------------------------------------------------------------------
    def free_resources(self) -> list:
        return [r for r in self.w.resources.values() if r.status == "idle" and r.kind != "helicopter" and not r.phantom
                and not (r.kind == "volunteer" and r.status == "offline")]

    def open_cases(self) -> list[Case]:
        """Most urgent first: at risk soonest among those a crew can still reach in time, then the rest by score."""
        return sorted((c for c in self.cases.values() if c.active),
                      key=lambda c: self.urgency(c) if c.dispatchable else (1.5, 10_000, -c.score(self.t)))

    def stats(self) -> dict:
        cases = list(self.cases.values())
        radio = [e for e in self.events if e["kind"] == "radio"]
        return {
            "messages": len(self.messages),
            "cases_open": sum(1 for c in cases if c.status == "open"),
            "cases_assigned": sum(1 for c in cases if c.status == "assigned"),
            "cases_rescued": sum(1 for c in cases if c.status == "rescued"),
            "cases_closed": sum(1 for c in cases if c.status == "closed"),
            "people_rescued": sum(c.rescued for c in cases),
            "empty_trips": sum(1 for e in radio if e.get("radio") in ("nobody_found", "already_safe")),
            "flagged": len(self.flags),
            "questions": len(self.questions),
            "blocked": len(self.blocked),
            "approvals_pending": len(self.pending_approvals()),
            "ai_calls": self.usage["calls"],
        }


def _norm_id(x: str) -> str:
    """'m16' -> 'M016', 'c-4' / 'C4' -> 'C-04' (models sometimes drop the zeros)."""
    x = (x or "").strip().upper()
    if (m := re.fullmatch(r"M0*(\d+)", x)):
        return f"M{int(m.group(1)):03d}"
    if (m := re.fullmatch(r"C-?0*(\d+)", x)):
        return f"C-{int(m.group(1)):02d}"
    return x


def _core(text: str) -> str:
    """Message text without forward prefixes, for spotting copies."""
    t = re.sub(r"^(fwd:\s*|\*forwarded as received\*\s*|pls share max!!\s*|@\w+\s*)+", "", text.strip(), flags=re.I)
    t = re.sub(r"^(@\w+\s+)+pls help!!\s*", "", t, flags=re.I)
    t = re.sub(r"^\[helpline call, transcribed\]\s*", "", t, flags=re.I)
    return re.sub(r"\W+", " ", t.lower()).strip()[:180]


def _people(n: int) -> str:
    return "1 person" if n == 1 else f"{n} people"
