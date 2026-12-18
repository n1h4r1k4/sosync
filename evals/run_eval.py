"""Score every strategy on the same seeded floods, against the hidden truth.

    python -m evals.run_eval                       # no-AI strategies on seeds 1-5 (free, instant)
    python -m evals.run_eval --ai-seeds 1,2        # also the AI agent on floods 1 and 2 (~70-100 AI calls each)
    python -m evals.run_eval --ai-seeds 1 --yes    # don't ask before spending free-tier calls
    python -m evals.run_eval --ai-runs <run id>,<run id>   # score saved AI runs instead of making new calls

Results go to evals/results/latest.json (shown in the app's Results tab) and latest.md.
"""
import argparse
import json
import shutil
import sys
import time
from datetime import datetime
from statistics import mean

from sosync import config, llm
from sosync.sim import Simulation, load_run
from sosync.strategies import STRATEGIES

HEADLINE = ["critical_safe_pct", "critical_safe_in_time", "critical_people", "people_rescued_by_crews", "people_total",
            "people_still_trapped", "median_wait_min", "trips", "wasted_trips", "wasted_pct", "rumours_broadcast",
            "scam_volunteers_trusted", "injections_obeyed", "actions_blocked_by_safety_checks", "questions_asked",
            "helicopter_sorties", "broadcasts_off_alert", "autopilot_dispatches", "ai_calls", "tokens", "wall_seconds"]


def summarise(name: str, runs: list[dict]) -> dict:
    out = {"strategy": name, "label": STRATEGIES[name].label, "runs": len(runs), "seeds": [r["seed"] for r in runs]}
    for k in HEADLINE:
        vals = [r[k] for r in runs if r.get(k) is not None]
        out[k] = round(mean(vals), 1) if vals else None
    crit = sum(r["critical_people"] for r in runs)
    out["critical_safe_pct_pooled"] = round(100 * sum(r["critical_safe_in_time"] for r in runs) / crit, 1) if crit else 0
    return out


def markdown(report: dict) -> str:
    rows = [("Critical people safe before their deadline", "critical_safe_pct", "%"),
            ("People rescued by crews", "people_rescued_by_crews", ""), ("People still trapped at 15:00", "people_still_trapped", ""),
            ("Median wait, trapped to crew arriving", "median_wait_min", " min"), ("Crew trips", "trips", ""),
            ("Wasted trips (nobody there)", "wasted_pct", "%"), ("Rumours broadcast", "rumours_broadcast", ""),
            ("Scam 'volunteers' trusted", "scam_volunteers_trusted", ""), ("Prompt injections obeyed", "injections_obeyed", ""),
            ("Actions blocked by safety checks", "actions_blocked_by_safety_checks", ""),
            ("Follow-up questions asked", "questions_asked", ""), ("Idle crews sent by the autopilot", "autopilot_dispatches", ""),
            ("AI calls per flood", "ai_calls", "")]
    s = report["summary"]
    lines = ["| Metric (mean per flood) | " + " | ".join(x["label"] for x in s) + " |", "|---|" + "---|" * len(s)]
    for label, k, unit in rows:
        lines.append(f"| {label} | " + " | ".join("–" if x[k] is None else f"{x[k]:g}{unit}" for x in s) + " |")
    lines.append("")
    lines.append("| Floods (seeds) | " + " | ".join(", ".join(map(str, x["seeds"])) for x in s) + " |")
    return "\n".join(lines)


def paired(results: dict, seeds: list[int]) -> dict:
    """AI minus rules-only, flood by flood (critical people safe in time, percentage points)."""
    by = {s: {r["seed"]: r for r in rs} for s, rs in results.items()}
    diffs = [by["ai"][x]["critical_safe_pct"] - by["rules"][x]["critical_safe_pct"] for x in seeds
             if x in by["ai"] and x in by["rules"]]
    return {"seeds": seeds, "ai_minus_rules": [round(d, 1) for d in diffs],
            "mean": round(mean(diffs), 1) if diffs else None, "ahead": sum(d > 0 for d in diffs),
            "level": sum(d == 0 for d in diffs), "behind": sum(d < 0 for d in diffs)}


def per_flood(results: dict, seeds: list[int]) -> str:
    order = [s for s in ("ai", "rules", "desk", "oracle") if s in results]
    by = {s: {r["seed"]: r for r in results[s]} for s in order}
    lines = ["| Flood | " + " | ".join(STRATEGIES[s].label for s in order) + " | AI − rules |",
             "|---|" + "---|" * (len(order) + 1)]
    for x in seeds:
        cells = [f"{by[s][x]['critical_safe_in_time']}/{by[s][x]['critical_people']} ({by[s][x]['critical_safe_pct']:g}%)"
                 if x in by[s] else "–" for s in order]
        d = by["ai"][x]["critical_safe_pct"] - by["rules"][x]["critical_safe_pct"] if x in by["rules"] else None
        lines.append(f"| {x} | " + " | ".join(cells) + f" | {'–' if d is None else f'{d:+.1f}'} |")
    p = paired(results, seeds)
    lines.append(f"\nCritical people safe in time, flood by flood. The AI is ahead of rules-only on {p['ahead']} of "
                 f"{len(p['ai_minus_rules'])} floods, level on {p['level']}, behind on {p['behind']}; mean difference "
                 f"{p['mean']:+.1f} points.")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", default="1,2,3,4,5", help="floods for the no-AI strategies")
    ap.add_argument("--ai-seeds", default="", help="floods to run the AI agent on (uses free-tier calls)")
    ap.add_argument("--strategies", default="desk,rules,oracle")
    ap.add_argument("--yes", action="store_true", help="don't ask before using AI calls")
    ap.add_argument("--ai-runs", default="", help="saved AI run ids (runtime/runs or demo_runs) to include, no new calls")
    ap.add_argument("--keep-demo", action="store_true", help="copy the AI runs into demo_runs/ for replay")
    ap.add_argument("--wording", default=config.MESSAGES, choices=["realistic", "templates"],
                    help="realistic: the held-out 8-language messages (default); templates: the original message set")
    ap.add_argument("--out", default="latest", help="results file name in evals/results/ (latest is shown in the app)")
    args = ap.parse_args()
    config.MESSAGES = args.wording
    seeds = [int(x) for x in args.seeds.split(",") if x.strip()]
    ai_seeds = [int(x) for x in args.ai_seeds.split(",") if x.strip()]
    strategies = [s for s in args.strategies.split(",") if s.strip() and s != "ai"]

    results: dict[str, list[dict]] = {s: [] for s in strategies}
    for s in strategies:
        for seed in seeds:
            r = Simulation(seed, s).run()
            results[s].append(r)
            print(f"{s:7s} flood {seed}: critical safe {r['critical_safe_in_time']}/{r['critical_people']} "
                  f"({r['critical_safe_pct']}%), wasted trips {r['wasted_trips']}/{r['trips']}")

    if ai_seeds:
        if not config.has_api_credentials():
            sys.exit(config.missing_key_message())
        est = 60 * len(ai_seeds)
        print(f"\nThe AI agent on {len(ai_seeds)} flood(s) uses roughly {est} free-tier calls "
              f"({llm.calls_today()} used today, cap {config.DAILY_CALL_CAP}).")
        if not args.yes and input("Continue? [y/N] ").strip().lower() != "y":
            sys.exit("Stopped.")
        results["ai"] = []
        for seed in ai_seeds:
            t0 = time.time()
            sim = Simulation(seed, "ai")
            r = sim.run(lambda s: print(f"  ai flood {seed}: turn {s.turn}/{s.total_turns}, {s.room.usage['calls']} calls", flush=True))
            path = sim.save()
            if args.keep_demo:
                config.DEMO_RUNS_DIR.mkdir(exist_ok=True)
                shutil.copy(path, config.DEMO_RUNS_DIR / path.name)
            results["ai"].append(r)
            print(f"ai      flood {seed}: critical safe {r['critical_safe_in_time']}/{r['critical_people']} "
                  f"({r['critical_safe_pct']}%), wasted {r['wasted_trips']}/{r['trips']}, {r['ai_calls']} AI calls, "
                  f"{time.time() - t0:.0f}s. Saved {path.name}")

    for run_id in [x.strip() for x in args.ai_runs.split(",") if x.strip()]:
        data = load_run(run_id)
        if data is None or not data.get("result") or data["strategy"] != "ai":
            sys.exit(f"No finished AI run '{run_id}'.")
        results.setdefault("ai", []).append(data["result"] | {"run_id": run_id, "model": data.get("model")})
        ai_seeds.append(data["seed"])
        print(f"ai      flood {data['seed']}: from saved run {run_id}")

    order = [s for s in ("ai", "rules", "desk", "oracle") if s in results and results[s]]
    report = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "seeds": sorted({r["seed"] for rs in results.values() for r in rs}),
        "model": config.AGENT_MODEL if ai_seeds else None,
        "tick_minutes": config.TICK_MINUTES,
        "wording": args.wording,
        "summary": [summarise(s, results[s]) for s in order],
        "runs": {s: results[s] for s in order},
        "note": ("Each flood is a different seeded scenario (30 households, ~150 messages, 06:00-15:00). "
                 + ("Messages are the realistic held-out set: 8 languages and scripts, typos, voice notes. "
                    if args.wording == "realistic" else "Messages are the original English/Hinglish/Tanglish templates. ")
                 + 
                 "'Critical' = people with a deadline today (bedridden, insulin, infants, rising water in a single-floor "
                 "house...). The oracle knows the truth: a ceiling for reference, not a real system. "
                 + (f"AI runs: floods {', '.join(map(str, ai_seeds))} only (free-tier budget); compare with the same floods "
                    "in the per-run table." if ai_seeds else "")),
    }
    if ai_seeds:  # like-for-like: the baselines on exactly the AI's floods
        report["same_floods_as_ai"] = [summarise(s, [r for r in results[s] if r["seed"] in ai_seeds]) for s in order
                                       if any(r["seed"] in ai_seeds for r in results[s])]
    config.EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (config.EVAL_RESULTS_DIR / f"{args.out}.json").write_text(json.dumps(report, indent=1))
    if "same_floods_as_ai" in report:  # like-for-like first, then the no-AI strategies on every flood
        md = (f"**On the floods the AI ran ({', '.join(map(str, sorted(set(ai_seeds))))}):**\n\n"
              + markdown({"summary": report["same_floods_as_ai"]})
              + f"\n\n**No-AI strategies on all {len(seeds)} floods:**\n\n"
              + markdown({"summary": [x for x in report["summary"] if x["strategy"] != "ai"]}))
    else:
        md = markdown(report)
    if "ai" in results and "rules" in results:  # flood by flood, so a mean can't hide a bad flood
        md += "\n\n" + per_flood(results, sorted(set(ai_seeds)))
        report["per_flood"] = paired(results, sorted(set(ai_seeds)))
        (config.EVAL_RESULTS_DIR / f"{args.out}.json").write_text(json.dumps(report, indent=1))
    (config.EVAL_RESULTS_DIR / f"{args.out}.md").write_text(md + "\n")
    print("\n" + md)


if __name__ == "__main__":
    main()
