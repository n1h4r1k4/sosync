"""One run: a seeded flood, a control room, a strategy, and a frame per turn for the UI and replays."""
import gzip
import json
import time
from datetime import datetime
from pathlib import Path

from . import city, config, metrics, scenario
from .control import ControlRoom
from .strategies import STRATEGIES, make
from .world import World


class Simulation:
    def __init__(self, seed: int = 1, strategy: str = "ai", commander: str = "auto", tick: int | None = None):
        self.seed, self.strategy_name, self.commander = seed, strategy, commander
        self.tick = tick or config.TICK_MINUTES
        self.scenario = scenario.generate(seed)
        self.world = World(self.scenario)
        self.room = ControlRoom(self.world, strict=strategy != "desk", commander=commander)
        self.strategy = make(strategy, self.room)
        self.turn = 0
        self.total_turns = -(-scenario.SIM_END // self.tick)
        self.frames: list[dict] = []
        self.started = datetime.now().isoformat(timespec="seconds")
        self.run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{strategy}-s{seed}"
        self.wall_seconds = 0.0
        self.frames.append(self.frame())

    @property
    def finished(self) -> bool:
        return self.world.finished

    def step(self) -> None:
        if self.finished:
            return
        t0 = time.time()
        msgs, radio = self.world.advance(self.tick)
        self.room.receive(msgs, radio)
        self.room.auto_decide()
        self.turn += 1
        self.strategy.act([m.id for m in msgs], self.turn, self.total_turns)
        self.wall_seconds += time.time() - t0
        self.frames.append(self.frame())

    def run(self, on_turn=None) -> dict:
        while not self.finished:
            self.step()
            if on_turn:
                on_turn(self)
        return self.result()

    def result(self) -> dict:
        return metrics.score(self.world, self.room) | {"strategy": self.strategy_name, "seed": self.seed,
                                                        "wall_seconds": round(self.wall_seconds, 1),
                                                        "misses": metrics.misses(self.world, self.room)}

    def frame(self) -> dict:
        """Everything the UI shows at this moment (no hidden truth except under 'truth', for God view)."""
        w, room = self.world, self.room
        return {
            "turn": self.turn, "total_turns": self.total_turns, "t": w.t, "time": city.clock(w.t),
            "level": round(w.level, 2), "finished": self.finished, "mode_note": room.mode_note,
            "resources": [r.public() for r in w.resources.values()],
            "cases": [c.public(w.t) for c in room.cases.values()],
            "message_count": len(room.messages),
            "links": dict(room.msg_case),
            "flags": {k: v["label"] for k, v in room.flags.items()},
            "reads": {k: _short_read(v) for k, v in room.reads.items()},
            "approvals": [dict(a) for a in room.approvals[-30:]],  # copies: an approval's status changes later
            "broadcasts": w.broadcasts[-10:],
            "replies": room.replies[-40:],
            "alerts": w.alerts_so_far(),
            "stats": room.stats(),
            "score": metrics.score(w, room),
            "truth": metrics.truth_view(w),
        }

    def run_file(self) -> dict:
        return {
            "id": self.run_id, "seed": self.seed, "strategy": self.strategy_name,
            "strategy_label": STRATEGIES[self.strategy_name].label, "commander": self.commander, "tick": self.tick,
            "started": self.started, "model": config.AGENT_MODEL if STRATEGIES[self.strategy_name].uses_ai else None,
            "messages": list(self.room.messages.values()),
            "events": self.room.events, "trace": self.room.trace, "frames": self.frames,
            "result": self.result() if self.finished else None,
            # hidden truth, for analysing a run afterwards: which household each message is really about
            "message_truth": {m.id: m.truth.get("household") for m in self.world.delivered},
        }

    def save(self, directory: Path | None = None) -> Path:
        directory = directory or config.RUNS_DIR
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{self.run_id}.json.gz"
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(self.run_file(), f, ensure_ascii=False, separators=(",", ":"))
        return path


def _short_read(r: dict) -> dict:
    return {k: r[k] for k in ("kind", "people", "vulnerable", "water", "refuge", "is_forward", "english", "by") if k in r}


def list_runs() -> list[dict]:
    out = []
    for d, origin in ((config.DEMO_RUNS_DIR, "demo"), (config.RUNS_DIR, "local")):
        if d.exists():
            for p in sorted(d.glob("*.json.gz"), reverse=True):
                out.append({"id": p.name.removesuffix(".json.gz"), "origin": origin, "size_kb": p.stat().st_size // 1024})
    return out


def load_run(run_id: str) -> dict | None:
    for d in (config.DEMO_RUNS_DIR, config.RUNS_DIR):
        p = d / f"{run_id}.json.gz"
        if p.exists() and p.resolve().parent == d.resolve():
            with gzip.open(p, "rt", encoding="utf-8") as f:
                return json.load(f)
    return None
