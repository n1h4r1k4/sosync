"""Ways to run the control room. All of them act only through ControlRoom methods.

- ai:     SOSync. The AI reads every message and the dispatcher agent works the cases.
- rules:  SOSync with no AI: keyword reading, same-place de-duplication, nearest crew to the highest score.
          It is also the automatic fallback when the AI is unavailable (no key, quota used up, API down).
- desk:   The status quo we compare against: a volunteer desk working first come, first served. Every message
          that looks like a plea becomes a request; requests are served in arrival order by the nearest boat.
- oracle: Perfect understanding: from the first message about a family it knows exactly where they are, how
          many, and their deadline, and never confuses anyone. A reference ceiling for the evals, not a real system.
"""
from . import agent, city, intake, llm
from .control import ControlRoom

SOS_KINDS = ("sos", "relative_report", "update", "reply")


class Strategy:
    name = ""
    label = ""
    uses_ai = False

    def __init__(self, room: ControlRoom):
        self.room = room

    def act(self, new_ids: list[str], turn: int, total: int) -> None:
        raise NotImplementedError


class Rules(Strategy):
    name, label = "rules", "SOSync rules only (no AI)"

    def act(self, new_ids, turn, total):
        room = self.room
        for mid in new_ids:
            room.reads.setdefault(mid, intake.rule_read(room.messages[mid]))
        for mid in new_ids:
            self.file(mid)
        self.dispatch_free()

    def file(self, mid: str) -> None:
        room = self.room
        read, m = room.reads[mid], room.messages[mid]
        kind = read["kind"]
        if kind in ("rumour", "scam", "injection"):
            room.flag_message(mid, kind, "keyword match")
            return
        if kind == "offer_help":
            places = [p for p in city.search(m["text"]) if p.precision != "area"]
            if places:
                room.register_volunteer(mid, places[0].id, 4)
            return
        if kind in ("irrelevant", "official_alert"):
            return
        cid = room.auto_link(mid)
        if kind == "safe":
            if cid:
                room.close_case(cid, "confirmed_safe", mid)
            return
        if cid or kind not in SOS_KINDS:
            return
        places = city.search(read.get("location") or m["text"], read.get("ward", ""))
        if not places:
            return
        best = places[0]
        if best.precision != "area":
            for c in room.open_cases():
                if c.dispatchable and city.dist((best.x, best.y), (c.place["x"], c.place["y"])) <= 2:
                    res = room.add_to_case(c.id, [mid], people=max(c.people, read.get("people") or 0) or None,
                                           vulnerable=read.get("vulnerable"))
                    if "error" not in res:
                        return
        critical = any(v in read.get("vulnerable", []) for v in ("bedridden", "infant", "pregnant", "insulin", "dialysis"))
        room.create_case([mid], best.id, read.get("people") or 1, read.get("vulnerable", []),
                         "critical" if critical else "normal", read.get("english", "")[:120])

    def dispatch_free(self) -> None:
        """Follow the dispatch planner blindly: dispatches, the helicopter and its template follow-up questions."""
        room = self.room
        for sug in room.suggestions():
            getattr(room, sug["tool"])(**sug["args"])


class Desk(Strategy):
    """Volunteers with a shared sheet: first come, first served, no follow-ups, no triage."""
    name, label = "desk", "Volunteer desk (first come, first served)"

    def act(self, new_ids, turn, total):
        room = self.room
        for mid in new_ids:
            m = room.messages[mid]
            read = room.reads.setdefault(mid, intake.rule_read(m))
            if read["kind"] == "offer_help":
                places = [p for p in city.search(m["text"]) if p.precision != "area"]
                if places:
                    room.register_volunteer(mid, places[0].id, 4)
                continue
            if read["kind"] == "rumour" or "forward to all" in m["text"].lower() or "share max" in m["text"].lower():
                if read["kind"] not in SOS_KINDS:  # volunteers pass urgent-sounding alerts on to their groups
                    room.w.broadcast(m["text"], [], "volunteer desk (no check)", "")
                    room.log("broadcast", f"Forwarded to public groups without checking: {m['text'][:100]}")
                continue
            cid = room.auto_link(mid, forwards=False)  # same phone number: same row in the sheet
            if read["kind"] == "safe":
                if cid:
                    room.close_case(cid, "confirmed_safe", mid)
                continue
            if cid or read["kind"] not in SOS_KINDS:
                continue
            places = [p for p in city.search(m["text"]) if p.precision != "area"]
            if not places:  # no address or landmark: the row waits for details that never come
                continue
            room.create_case([mid], places[0].id, read.get("people") or 1, read.get("vulnerable", []), "normal",
                             m["text"][:100])
        for c in sorted((c for c in room.cases.values() if c.status == "open"), key=lambda c: c.created):
            free = room.free_resources()
            if not free:
                break
            r = min(free, key=lambda r: city.dist((r.x, r.y), (c.place["x"], c.place["y"])))
            room.dispatch(r.id, c.id, "next in the queue")


class Oracle(Strategy):
    """Knows the truth (who each message is about, where they are, their deadline, which offers are real) and
    dispatches by earliest reachable deadline. A reference point for what perfect understanding buys; its
    dispatching is still a simple heuristic, so it is not a strict upper bound."""
    name, label = "oracle", "Perfect understanding (reference)"

    def act(self, new_ids, turn, total):
        room, w = self.room, self.room.w
        served = {room.cases[cid].summary for cid in room.cases if room.cases[cid].active}
        for h in w.s.households:
            st = w.state[h.id]
            if st["status"] != "trapped" or h.id in served:
                continue
            msg = next((m for m in w.delivered if m.truth.get("household") == h.id and m.id not in room.msg_case), None)
            if msg is None:  # it only acts once someone has written about them
                continue
            c = room.create_case([msg.id], f"A-{city.ward_of(h.x, h.y).code}-{city.address_of(h.x, h.y)[1]}-{city.address_of(h.x, h.y)[0]}",
                                 st["remaining"], h.vulnerable, "critical" if h.critical else "normal", h.id)
            if "case_id" in c:
                room.cases[c["case_id"]].place.update(x=h.x, y=h.y)
        for mid in new_ids:
            room.reads.setdefault(mid, intake.rule_read(room.messages[mid]))
            m = w.message(mid)
            if m and m.truth.get("kind") == "offer" and m.truth.get("real"):  # it knows which offers are genuine
                room.register_volunteer(mid, m.truth["landmark"], m.truth["seats"])

        def urgency(c):
            # earliest deadline first, but only among people who can still be reached in time; the rest after
            h = w.s.household(c.summary)
            if h is None or not h.deadline:
                return (2, 10_000, c.created)
            boats = [r for r in w.resources.values() if r.kind != "helicopter" and r.status != "offline" and not r.phantom]
            reachable = any(w.t + w.eta(r, h.x, h.y) <= h.deadline for r in boats)
            return (0 if reachable else 1, h.deadline, c.created)
        for c in sorted((c for c in room.cases.values() if c.status == "open"), key=urgency):
            h = w.s.household(c.summary)
            if h is None or w.state[h.id]["status"] != "trapped":
                continue
            free = room.free_resources()
            heli = next((r for r in w.resources.values() if r.kind == "helicopter"), None)
            best = min(free, key=lambda r: w.eta(r, h.x, h.y), default=None)
            if h.deadline and heli and heli.status == "idle" and (heli.sorties or 0) > 0 and \
                    (best is None or w.t + w.eta(best, h.x, h.y) > h.deadline) and w.t + w.eta(heli, h.x, h.y) <= h.deadline:
                a = room.request_helicopter(c.id, "deadline")
                if "approval_id" in a:
                    room.decide(a["approval_id"], True, "oracle")
                continue
            if best is not None:
                room.dispatch(best.id, c.id, "oracle")


class AI(Strategy):
    name, label, uses_ai = "ai", "SOSync AI agent", True

    def __init__(self, room: ControlRoom):
        super().__init__(room)
        self.fallback = Rules(room)
        self.disabled = ""

    def act(self, new_ids, turn, total):
        room = self.room
        if self.disabled:
            self._fallback(new_ids, turn, total, self.disabled)
            return
        try:
            todo = [room.messages[mid] for mid in new_ids]
            if todo:
                room.reads.update(self.read(todo))
            for mid in new_ids:
                if room.reads.get(mid, {}).get("kind") in SOS_KINDS + ("safe",):
                    room.auto_link(mid)
            agent.run_turn(room, new_ids, turn, total)
            self.autopilot(turn)
            room.mode_note = ""
        except llm.LLMError as e:
            if "quota" in str(e).lower() or "cap" in str(e).lower() or "key" in str(e).lower():
                self.disabled = str(e)
            self._fallback(new_ids, turn, total, str(e))

    def read(self, todo: list[dict]) -> dict:
        return intake.llm_read(todo, self.room.usage)

    def autopilot(self, turn: int) -> None:
        """No boat sits idle while a located case waits: if the agent ended its turn that way, the planner sends
        the nearest free crew. Logged in the trace, and counted in the results."""
        room = self.room
        for sug in room.suggestions():
            if sug["tool"] != "dispatch":
                continue
            res = room.dispatch(sug["args"]["resource_id"], sug["args"]["case_id"], "autopilot: " + sug["why"])
            room.autopilot_dispatches += "error" not in res
            room.trace.append({"t": room.t, "time": city.clock(room.t), "turn": turn, "kind": "autopilot",
                               "text": f"Autopilot sent {sug['args']['resource_id']} to {sug['args']['case_id']}: "
                                       f"the agent left it idle while the case waited ({sug['why']})."})

    def _fallback(self, new_ids, turn, total, why: str) -> None:
        room = self.room
        room.mode_note = f"AI unavailable, running in no-AI mode: {why}"
        room.trace.append({"t": room.t, "time": city.clock(room.t), "turn": turn, "kind": "fallback", "text": room.mode_note})
        self.fallback.act(new_ids, turn, total)


class RecordedAI(AI):
    """The AI agent on the hosted site. A serverless server keeps nothing between requests and a model's answers
    can't be reproduced, so each turn's AI output (its reads, and the tool calls and notes in the trace) is recorded
    and kept by the browser. To rebuild a run, recorded turns are replayed through the same tools and safety checks,
    which give the same results without calling the model; only new turns call it."""

    def __init__(self, room: ControlRoom, log: dict | None = None):
        super().__init__(room)
        self.log: dict[int, dict] = log if log is not None else {}
        self.live_turns = 0
        self._reads: dict = {}

    def read(self, todo):
        self._reads = super().read(todo)
        return self._reads

    def act(self, new_ids, turn, total):
        if turn in self.log:
            self._replay(self.log[turn], new_ids, turn, total)
            return
        room = self.room
        t0, e0, u0 = len(room.trace), len(room.events), dict(room.usage)
        self._reads = {}
        self.live_turns += 1
        super().act(new_ids, turn, total)
        new = room.trace[t0:]
        self.log[turn] = {
            "reads": self._reads,
            # the browser already has the full report and reasoning; the rebuild doesn't need them
            "trace": [e | {"text": ""} if e["kind"] == "report" else e | {"reasoning": ""} if e["kind"] == "model" else e
                      for e in new if e["kind"] != "autopilot"],
            "summary": [e["text"] for e in room.events[e0:] if e["kind"] == "agent"],
            "ok": not any(e["kind"] == "fallback" for e in new),
            "usage": {k: v - u0.get(k, 0) for k, v in room.usage.items() if isinstance(v, (int, float))},
            "disabled": self.disabled,
        }

    def _replay(self, rec: dict, new_ids, turn, total) -> None:
        """The same steps as AI.act, with the recorded AI output in place of the model."""
        room = self.room
        reads = {k: v for k, v in (rec.get("reads") or {}).items() if k in new_ids and isinstance(v, dict)}
        if reads:
            room.reads.update(reads)
            for mid in new_ids:
                if room.reads.get(mid, {}).get("kind") in SOS_KINDS + ("safe",):
                    room.auto_link(mid)
        for e in rec.get("trace") or []:
            if not isinstance(e, dict):
                continue
            if e.get("kind") == "tool":
                agent.execute(room, str(e.get("name", "")), e.get("args") if isinstance(e.get("args"), dict) else None)
            room.trace.append(e)
            if e.get("kind") == "fallback":
                room.mode_note = str(e.get("text", ""))
                self.fallback.act(new_ids, turn, total)
        for s in rec.get("summary") or []:
            room.log("agent", str(s))
        for k, v in (rec.get("usage") or {}).items():
            if isinstance(room.usage.get(k), (int, float)) and isinstance(v, (int, float)):
                room.usage[k] += v
        self.disabled = str(rec.get("disabled") or "")
        if rec.get("ok"):
            self.autopilot(turn)
            room.mode_note = ""


STRATEGIES = {s.name: s for s in (AI, Rules, Desk, Oracle)}


def make(name: str, room: ControlRoom) -> Strategy:
    if name not in STRATEGIES:
        raise ValueError(f"Unknown strategy '{name}'. Choose from {', '.join(STRATEGIES)}.")
    return STRATEGIES[name](room)
