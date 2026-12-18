"""Web server for the SOSync control room. Run: .venv/bin/uvicorn sosync.server:app --port 8000"""
import hashlib
import hmac
import json
import threading
import time
from collections import OrderedDict

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import city, config, llm, scenario
from .control import ActionError
from .sim import Simulation, list_runs, load_run
from .strategies import STRATEGIES, RecordedAI

app = FastAPI(title="SOSync")


class Runner:
    """Owns the current simulation and steps it in a background thread."""

    def __init__(self):
        self.lock = threading.RLock()
        self.sim: Simulation | None = None
        self.playing = False
        self.busy = False
        self.error = ""
        self.pause_for_approvals = True
        self.delay = 1.0  # seconds between turns for no-AI strategies, so the map can be watched
        self.saved = ""
        if not config.SERVERLESS:
            threading.Thread(target=self._loop, daemon=True).start()

    def new(self, seed: int, strategy: str, commander: str) -> None:
        with self.lock:
            if self.busy:
                raise ActionError("Wait for the current turn to finish.")
            if STRATEGIES[strategy].uses_ai and not config.has_api_credentials():
                raise ActionError(config.missing_key_message())
            self.sim = Simulation(seed, strategy, commander)
            self.playing, self.error, self.saved = False, "", ""

    def _loop(self) -> None:
        while True:
            time.sleep(0.2)
            sim = self.sim
            if sim is None or not self.playing or sim.finished:
                continue
            if self.pause_for_approvals and sim.room.commander == "human" and sim.room.pending_approvals():
                continue
            self.step()
            if not sim.strategy.uses_ai:
                time.sleep(self.delay)

    def step(self) -> None:
        with self.lock:
            if self.sim is None or self.busy or self.sim.finished:
                return
            self.busy = True
        try:
            self.sim.step()
            if self.sim.finished:
                self.playing = False
                self.saved = self.sim.save().name.removesuffix(".json.gz")
        except Exception as e:  # never let the background thread die
            self.error, self.playing = f"{type(e).__name__}: {e}", False
        finally:
            self.busy = False


runner = Runner()


@app.exception_handler(ActionError)
def _action_error(_request, exc: ActionError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# --- static ----------------------------------------------------------------------------------------

@app.get("/")
def index():
    return FileResponse(config.STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")


# --- read ------------------------------------------------------------------------------------------

@app.get("/api/city")
def get_city():
    return city.city_json()


@app.get("/api/config")
def get_config():
    return {"has_key": config.has_api_credentials(), "key_help": config.missing_key_message(),
            "provider": config.PROVIDER_LABEL, "model": config.AGENT_MODEL, "calls_today": llm.calls_today(),
            "daily_cap": config.DAILY_CALL_CAP, "tick": config.TICK_MINUTES, "sim_end": city.clock(scenario.SIM_END),
            "serverless": config.SERVERLESS,
            "strategies": [{"name": s.name, "label": s.label, "uses_ai": s.uses_ai} for s in STRATEGIES.values()
                           if not (config.SERVERLESS and s.uses_ai and not config.has_api_credentials())]}


@app.get("/api/state")
def get_state(since_message: int = 0, since_event: int = 0, since_trace: int = 0):
    """The live run. Messages, events and trace are sent incrementally (pass the counts you already have)."""
    sim = runner.sim
    base = {"playing": runner.playing, "busy": runner.busy, "error": runner.error, "saved": runner.saved,
            "calls_today": llm.calls_today(), "has_key": config.has_api_credentials()}
    if sim is None:
        return base | {"run": None}
    room = sim.room
    msgs = list(room.messages.values())
    return base | {
        "run": {"id": sim.run_id, "seed": sim.seed, "strategy": sim.strategy_name,
                "strategy_label": STRATEGIES[sim.strategy_name].label, "commander": room.commander},
        "frame": sim.frames[-1],
        "messages": msgs[since_message:], "message_total": len(msgs),
        "events": room.events[since_event:], "event_total": len(room.events),
        "trace": room.trace[since_trace:], "trace_total": len(room.trace),
        "result": sim.result() if sim.finished else None,
    }


@app.get("/api/runs")
def get_runs():
    return list_runs()


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    data = load_run(run_id)
    if data is None:
        raise HTTPException(404, "No such run.")
    return data


@app.get("/api/eval")
def get_eval():
    path = config.EVAL_RESULTS_DIR / "latest.json"
    if not path.exists():
        return {"available": False}
    return {"available": True, **json.loads(path.read_text())}


@app.get("/api/eval/reading")
def get_reading_eval():
    path = config.EVAL_RESULTS_DIR / "reading.json"
    if not path.exists():
        return {"available": False}
    return {"available": True, **json.loads(path.read_text())}


# --- act -------------------------------------------------------------------------------------------

class NewRun(BaseModel):
    seed: int = 1
    strategy: str = "ai"
    commander: str = "human"


@app.post("/api/run")
def new_run(body: NewRun):
    if body.strategy not in STRATEGIES:
        raise ActionError(f"Unknown strategy {body.strategy}.")
    if not 1 <= body.seed <= 999:
        raise ActionError("Seed must be between 1 and 999.")
    runner.new(body.seed, body.strategy, "auto" if body.commander == "auto" else "human")
    return {"ok": True}


class Play(BaseModel):
    playing: bool


@app.post("/api/play")
def play(body: Play):
    if runner.sim is None:
        raise ActionError("Start a run first.")
    runner.playing = body.playing
    return {"playing": runner.playing}


@app.post("/api/step")
def step():
    if runner.sim is None:
        raise ActionError("Start a run first.")
    if runner.busy:
        raise ActionError("A turn is already running.")
    threading.Thread(target=runner.step, daemon=True).start()
    return {"ok": True}


class Inject(BaseModel):
    text: str


@app.post("/api/inject")
def inject(body: Inject):
    """Type your own SOS (any language). It arrives with the next turn; if it names a place on the map,
    someone really is trapped there in the simulation."""
    text = body.text.strip()
    if not 3 <= len(text) <= 500:
        raise ActionError("Write a message between 3 and 500 characters.")
    if runner.sim is None or runner.sim.finished:
        raise ActionError("Start a run first.")
    with runner.lock:
        m = runner.sim.world.inject(text)
    return {"id": m.id, "note": "It arrives at the control room with the next turn."}


class Decision(BaseModel):
    approve: bool


@app.post("/api/approvals/{approval_id}")
def decide(approval_id: str, body: Decision):
    if runner.sim is None:
        raise ActionError("No run.")
    with runner.lock:
        return runner.sim.room.decide(approval_id, body.approve, by="you (commander)")


# --- hosted (serverless) mode ----------------------------------------------------------------------
# The browser keeps the run as a small log: flood, strategy, commander, how many turns, and what the user did
# after which turn (approvals, typed messages). The no-AI strategies are deterministic, so the server rebuilds
# exactly the same state from that log. For the AI agent the log also holds each turn's AI output (RecordedAI),
# which is replayed instead of asking the model again. A warm instance keeps recent runs to step on from.

class SessionAction(BaseModel):
    at: int
    kind: str           # decide | inject
    approval_id: str = ""
    approve: bool = False
    text: str = ""


class Session(BaseModel):
    nonce: str
    seed: int = 1
    strategy: str = "rules"
    commander: str = "human"
    turns: int = 0
    actions: list[SessionAction] = []
    since_message: int = 0
    since_event: int = 0
    since_trace: int = 0
    ai_log: dict[int, dict] = {}


# Each AI turn the browser keeps is signed by the server (HMAC-SHA256 over the run's nonce, flood, commander, turn
# and the record). Replaying runs the recorded tool calls, so a record the browser edited or made up is refused.
def _log_key() -> bytes:
    secret = config.LOG_SECRET or config.API_KEY  # server-side only; never sent to the browser
    return hmac.new(secret.encode(), b"sosync-ai-log-v1", hashlib.sha256).digest()


def _canon(o):
    """JSON as the browser will send it back: 2.0 comes back as 2, so integral floats are written as ints."""
    if isinstance(o, float) and o.is_integer():
        return int(o)
    if isinstance(o, dict):
        return {str(k): _canon(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_canon(v) for v in o]
    return o


def _sign(nonce: str, seed: int, commander: str, turn: int, rec: dict) -> str:
    body = {k: v for k, v in rec.items() if k != "sig"}
    msg = json.dumps(_canon([nonce, seed, commander, int(turn), body]), sort_keys=True, separators=(",", ":"),
                     ensure_ascii=True)
    return hmac.new(_log_key(), msg.encode(), hashlib.sha256).hexdigest()


def _signed(nonce: str, seed: int, commander: str, turn: int, rec: dict) -> bool:
    sig = rec.get("sig")
    return isinstance(sig, str) and hmac.compare_digest(sig, _sign(nonce, seed, commander, turn, rec))


class _Built:
    def __init__(self, sim: Simulation):
        self.sim, self.applied = sim, set()


_cache: "OrderedDict[str, _Built]" = OrderedDict()
_cache_lock = threading.Lock()


def _apply(b: _Built, actions: list[SessionAction]) -> None:
    sim = b.sim
    done = False
    for i, a in enumerate(actions):
        if a.at != sim.turn or i in b.applied:
            continue
        b.applied.add(i)
        done = True
        try:
            if a.kind == "decide":
                sim.room.decide(a.approval_id, a.approve, by="you (commander)")
            elif a.kind == "inject" and 3 <= len(a.text.strip()) <= 500 and not sim.finished:
                sim.world.inject(a.text.strip())
        except ActionError:
            pass  # e.g. an approval already decided: ignore, as the live server would refuse it
    if done:
        sim.frames[-1] = sim.frame()


@app.post("/api/session")
def session(body: Session):
    if body.strategy not in STRATEGIES:
        raise ActionError("Unknown strategy.")
    ai = STRATEGIES[body.strategy].uses_ai
    if ai and not config.has_api_credentials():
        raise ActionError("This site has no AI key, so it runs the no-AI strategies live; AI runs can be watched "
                          "under Replay.")
    if not 1 <= body.seed <= 999 or len(body.actions) > 300 or len(body.nonce) > 40 or len(body.ai_log) > 40:
        raise ActionError("Invalid run.")
    commander = "auto" if body.commander == "auto" else "human"
    key = json.dumps([body.nonce, body.seed, body.strategy, commander])
    actions = sorted(body.actions, key=lambda a: a.at)
    with _cache_lock:  # held only to take the run out: an AI turn takes seconds, other visitors shouldn't wait
        b = _cache.pop(key, None)
    # reuse a warm run only if it hasn't gone past the requested turn and saw the same actions so far
    if b is not None and (b.sim.turn > body.turns or any(
            i not in b.applied for i, a in enumerate(actions) if a.at < b.sim.turn)
            or len(b.applied) > len(actions)):
        b = None
    if b is None:
        b = _Built(Simulation(body.seed, body.strategy, commander))
        b.sim.run_id = key
        if ai:
            b.sim.strategy = RecordedAI(b.sim.room)
    sim = b.sim
    if ai:
        for t, rec in body.ai_log.items():
            if not _signed(body.nonce, body.seed, commander, t, rec):
                raise ActionError("This run's recorded AI turns failed the server's signature check, so they can't "
                                  "be replayed. Press New run to start again.")
            sim.strategy.log.setdefault(t, rec)
        live_before = sim.strategy.live_turns
    target = max(0, min(body.turns, sim.total_turns))
    _apply(b, actions)
    while sim.turn < target and not sim.finished:
        sim.step()
        _apply(b, actions)
        if ai and sim.strategy.live_turns > live_before:
            break  # at most one turn with model calls per request
    with _cache_lock:
        _cache[key] = b
        while len(_cache) > 6:
            _cache.popitem(last=False)
    room = sim.room
    msgs = list(room.messages.values())
    return {
        "playing": False, "busy": False, "error": "", "saved": "", "calls_today": llm.calls_today(),
        "has_key": config.has_api_credentials(),
        # the AI output of turns the browser doesn't have yet, for it to send back next time
        "ai_log": {t: r | {"sig": _sign(body.nonce, body.seed, commander, t, r)}
                   for t, r in sim.strategy.log.items() if t not in body.ai_log} if ai else {},
        "run": {"id": f"{body.nonce}-{body.seed}-{body.strategy}-{commander}", "seed": sim.seed,
                "strategy": sim.strategy_name, "strategy_label": STRATEGIES[sim.strategy_name].label,
                "commander": commander},
        "frame": sim.frames[-1],
        "messages": msgs[body.since_message:], "message_total": len(msgs),
        "events": room.events[body.since_event:], "event_total": len(room.events),
        "trace": room.trace[body.since_trace:], "trace_total": len(room.trace),
        "result": sim.result() if sim.finished else None,
    }
