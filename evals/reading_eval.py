"""How well each reader understands flood messages, language by language: the AI reader against the keyword rules.

    python -m evals.reading_eval                          # AI + keywords, ~10 free-tier calls
    python -m evals.reading_eval --no-ai                  # keywords only (free, instant)

Messages come from the realistic floods (see sosync/phrasebook.py), sampled evenly across the eight languages.
Each read is scored against the hidden truth:
- understood: a plea for help is read as one (SOS, relative's report, update), "we're safe" as safe, and
  rumours, scams, injections, volunteer offers and chatter as what they are;
- located: the place read from a family's own SOS (when it gives an address or landmark) resolves on the map
  to within a crew's search radius of where they really are;
- head count: the number of people read from a family's own SOS is exactly right;
- vulnerable: every vulnerable group a family's own SOS mentions is picked up.
For reference, the keyword rules are also scored on the original templates they were written for.
Writes evals/results/reading.json and reading.md.
"""
import argparse
import json
import random
import sys
from collections import defaultdict
from datetime import datetime

from sosync import city, config, intake, llm, phrasebook, scenario
from sosync.world import World

EXPECT = {"sos": {"sos"}, "forward": {"sos", "relative_report", "update"}, "relative": {"relative_report", "sos"},
          "update": {"update", "sos"}, "neighbour": {"relative_report", "sos"}, "chase": {"relative_report", "update", "sos"},
          "safe": {"safe"}, "thanks": {"safe"}, "rumour": {"rumour"}, "scam": {"scam"}, "injection": {"injection"},
          "irrelevant": {"irrelevant"}, "offer": {"offer_help"}, "official_alert": {"official_alert"}}
METRICS = ("understood", "located", "head_count", "vulnerable")


def messages(floods: list[int], wording: str) -> list[tuple]:
    """(message, household, plan style) for every message of the floods, with nobody acting on them."""
    out = []
    for seed in floods:
        s = scenario.generate(seed, wording=wording)
        styles = {p.id: p.style for p in s.plans}
        w = World(s)
        w.advance(scenario.SIM_END)
        for m in w.delivered:
            if m.truth.get("kind") in EXPECT:
                m.id = f"F{seed}-{m.id}"  # message ids restart in every flood: keep them unique across floods
                out.append((m, s.household(m.truth.get("household")), styles.get(m.truth.get("plan"))))
    return out


def score(sample: list[tuple], reads: dict[str, dict]) -> dict:
    """Per language and overall: [hits, total] for each metric."""
    acc = defaultdict(lambda: {k: [0, 0] for k in METRICS})
    for m, h, style in sample:
        r = reads[m.id]
        for lang in (m.lang, "all"):
            a = acc[lang]
            a["understood"][0] += r.get("kind") in EXPECT[m.truth["kind"]]
            a["understood"][1] += 1
            if m.truth["kind"] != "sos" or h is None:
                continue
            if style in ("address", "landmark") and (style == "address" or h.landmark):
                places = [p for p in city.search(r.get("location") or "", r.get("ward", "")) if p.precision != "area"]
                a["located"][0] += bool(places) and city.dist((places[0].x, places[0].y), (h.x, h.y)) <= city.SEARCH_RADIUS
                a["located"][1] += 1
            a["head_count"][0] += r.get("people") == h.people
            a["head_count"][1] += 1
            said = set(h.vulnerable[:2])
            if said:
                a["vulnerable"][0] += said <= set(r.get("vulnerable") or [])
                a["vulnerable"][1] += 1
    return acc


def pct(hit_total) -> float | None:
    h, t = hit_total
    return round(100 * h / t, 1) if t else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--floods", default="1,2,3,4,5")
    ap.add_argument("--per-lang", type=int, default=30, help="messages per language")
    ap.add_argument("--no-ai", action="store_true")
    args = ap.parse_args()
    floods = [int(x) for x in args.floods.split(",") if x.strip()]

    pool = messages(floods, "realistic")
    rng = random.Random(2026)
    by_lang = defaultdict(list)
    for item in pool:
        by_lang[item[0].lang].append(item)
    sample = [x for lang in phrasebook.LANGS for x in rng.sample(by_lang[lang], min(args.per_lang, len(by_lang[lang])))]
    print(f"{len(sample)} messages from floods {floods}: "
          + ", ".join(f"{lang} {sum(1 for x in sample if x[0].lang == lang)}" for lang in phrasebook.LANGS))

    readers = {"keywords": {m.id: intake.rule_read(m.public()) for m, _, _ in sample}}
    usage: dict = {}
    if not args.no_ai:
        if not config.has_api_credentials():
            sys.exit(config.missing_key_message())
        cache = config.EVAL_RESULTS_DIR / "reading_ai_reads.json"  # the AI's reads, so scoring can be re-run free
        readers["ai"] = intake.llm_read([m.public() for m, _, _ in sample], usage)
        config.EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"model": config.READ_MODEL, "reads": readers["ai"],
                                     "texts": {m.id: m.text for m, _, _ in sample}}, ensure_ascii=False, indent=0))
        fallback = sum(1 for r in readers["ai"].values() if r.get("by") != "ai")
        print(f"AI reader: {usage.get('calls', 0)} calls, {fallback} messages fell back to keywords")
    results = {name: score(sample, reads) for name, reads in readers.items()}

    templ = messages(floods, "templates")
    templ_sample = rng.sample(templ, min(len(templ), args.per_lang * len(phrasebook.LANGS)))
    results["keywords_on_templates"] = score(templ_sample, {m.id: intake.rule_read(m.public()) for m, _, _ in templ_sample})

    report = {"generated": datetime.now().isoformat(timespec="seconds"), "floods": floods, "messages": len(sample),
              "model": config.READ_MODEL if "ai" in readers else None, "ai_calls": usage.get("calls", 0),
              "results": {name: {lang: {k: pct(v) for k, v in a.items()} | {"n": a["understood"][1]}
                                 for lang, a in res.items()} for name, res in results.items()}}
    config.EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (config.EVAL_RESULTS_DIR / "reading.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))

    names = [n for n in ("ai", "keywords") if n in readers]
    label = {"ai": "AI", "keywords": "Keywords"}
    rows = ["| Language | Messages | " + " | ".join(f"{k.replace('_', ' ').capitalize()}: " + " / ".join(label[n] for n in names)
                                              for k in METRICS) + " |",
            "|---|---|" + "---|" * len(METRICS)]
    for lang in list(phrasebook.LANGS) + ["all"]:
        if lang not in results["keywords"]:
            continue
        cells = []
        for k in METRICS:
            vals = [report["results"][n][lang][k] for n in names]
            cells.append(" / ".join("–" if v is None else f"{v:g}%" for v in vals))
        n = report["results"]["keywords"][lang]["n"]
        rows.append(f"| {'**All**' if lang == 'all' else lang.capitalize()} | {n} | " + " | ".join(cells) + " |")
    t = report["results"]["keywords_on_templates"]["all"]
    md = "\n".join(rows) + (f"\n\nFor reference, the keyword rules on the original templates they were written for: understood "
                            f"{t['understood']}%, located {t['located']}%, head count {t['head_count']}%, vulnerable {t['vulnerable']}%.\n")
    (config.EVAL_RESULTS_DIR / "reading.md").write_text(md)
    print("\n" + md)
    print(f"Free-tier calls used today: {llm.calls_today()}")


if __name__ == "__main__":
    main()
