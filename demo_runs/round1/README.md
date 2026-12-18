# Round-1 runs (2026-12-05)

The five AI runs behind the first submission's numbers (AI 71.6%, rules-only 67.8%, volunteer desk 56.1%,
reference 97.6% of critical people safe in time), on the original English/Hinglish/Tanglish message templates and
the first version of the dispatch planner. Kept so those numbers stay checkable; the app's Replay menu lists the
current runs in `demo_runs/`. To score them: check out commit 4dc752f and run
`python -m evals.run_eval --ai-runs <run id>,...` with these files in `demo_runs/`.
