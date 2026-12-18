# SOSync

[![tests](https://github.com/n1h4r1k4/sosync/actions/workflows/tests.yml/badge.svg)](https://github.com/n1h4r1k4/sosync/actions/workflows/tests.yml)

**An AI control room for flood rescue.** When a city floods, rescue teams drown in messages: the same family
posted by five relatives, "behind the blue temple" with no street name, forwards of SOS calls from people who
were rescued hours ago, fake "the dam has burst" alerts, and scammers selling "priority boats". SOSync reads
all of it, turns it into rescue cases, works out where people actually are, and sends the right crews first,
with a human approving the risky calls.

**Live demo: https://sosync-dusky.vercel.app** (no install needed). Pick **SOSync AI agent**, press **New run** and
**Play** to watch the AI run the control room live on Gemini's free tier (10–30 s per turn). If the day's free calls
run out, it carries on with rules and says so. The six evaluated AI runs are under **Replay ★**.

Built for **Homingo Hack Days, Edition 01 – Agents track**. Everything runs for free: the AI is the Gemini API
free tier, and without any key SOSync still runs (no-AI mode) and replays recorded AI runs.

![SOSync control room](docs/screenshot.png)

## The problem

Every big Indian flood repeats the same failure. In Chennai (2015), Kerala (2018) and Assam (every monsoon),
SOS requests poured in through WhatsApp, X and helplines, and volunteers sorted them by hand in spreadsheets:

- **Duplicates.** One trapped family is posted by a son in Dubai, a neighbour, and twenty strangers who forward it.
  Each copy looks like a new request, so boats go twice to one house and never to another.
- **Vague locations.** "Murugan kovil pinnadi" – there are two Murugan temples. "Kamala Nagar side" – a whole ward.
- **Stale requests.** Forwards keep circulating long after the family got out.
- **Many languages and scripts.** Hindi in Devanagari, Tamil in Tamil script, Hinglish, Tanglish, Telugu, Malayalam and
  Bengali typed in Roman letters, SMS shorthand ("pls hlp we r 4"), voice notes run through speech-to-text.
- **Rumours and scams.** Fake dam-breach alerts cause panic; "pay ₹1500 for a rescue boat" targets desperate families.
- **No triage.** First come, first served sends the boat to a family on a two-storey terrace while a bedridden
  grandfather in a single-floor house waits.

The people who have this problem are disaster control rooms (district collectorates, NDRF/SDRF, corporations)
and the volunteer groups that spring up around them.

## What SOSync does

| | |
|---|---|
| **Reads every message** | An AI reader understands eight languages and scripts, typos and voice-note transcripts: what kind of message it is (SOS, relative's report, update, "we're safe", rumour, scam, volunteer offer, prompt injection), how many people, who is vulnerable (bedridden, infant, insulin, dialysis…), water level, house type, and the place, written the way the map spells it. The feed shows what it understood under each non-English message. |
| **Finds people on the map** | A gazetteer tool turns place words into map candidates (exact address, landmark, or just a ward) and flags names that exist twice in the city. |
| **Merges duplicates** | Same sender and forwarded copies are linked automatically; the agent merges the harder ones (a relative's vague report + the family's own SOS). |
| **Asks follow-up questions** | When the location is a whole ward or an ambiguous landmark, the agent messages the sender back ("Which street? House number?"). The answer arrives later and the case is updated. |
| **Triages by time at risk** | For each case SOSync estimates when its people are likely to come to harm, from what the messages say (single-floor house or terrace, bedridden, insulin…) and the river gauge forecast at their address. Crews go first to the case at risk soonest that they can still reach in time; families bigger than the boat get a second crew; the helicopter goes where no boat can make it. |
| **Human approval for risky calls** | Each helicopter sortie and each public broadcast needs the commander's approval in the UI. An approval is good for one sortie, and a broadcast is the official alert word for word. |
| **Blocks rumours, scams and injections** | Rumours are flagged, never broadcast; a broadcast can only repeat an official alert in its own words. "Volunteers" who want money first are refused. Messages that try to instruct the AI are flagged and ignored. |
| **Closes the loop** | Crew radio ("picked up 4, 2 still inside", "nobody here") updates cases; cases close only with evidence. |
| **Never stops** | If the AI is unavailable (no key, quota used up, API down) the control room keeps running on rules and says so. |
| **Shows its work** | Every situation report, tool call, result and safety block is visible in the Agent tab; every run can be replayed and scrubbed. |
| **Explains its misses** | After each flood, every critical family not reached in time is listed with the reason (never located, crew late, boat full…). |
| **Try it yourself** | Type your own SOS in any language into a live run. If it names a place on the map, someone really is trapped there, and the agent has to find them. |

## Demo in 3 minutes

1. Pick **Flood #1**, run by **SOSync AI agent**, commander **You approve**. Press **New run**, then **Play**.
2. Watch the **Incoming** feed fill with messages, each tagged by the AI reader, and the map fill with cases.
   Dashed "?" circles are cases whose location is only a ward: the agent asks the sender, and the pin moves
   when the answer arrives.
3. Zoom into the map with the scroll wheel or pinch (drag to move, **⤢** or `0` to see the whole city) and press
   **⛶** or `F` for a full-screen map with the clock. Turn on **God view** to see where people really are (red ✕). The difference between the pins and the ✕s is
   the problem SOSync solves.
4. When the agent wants the helicopter, an approval card appears. Approve or deny it.
5. Open **Agent** to see the situation report the agent read and every tool call it made, including the ones
   the safety checks blocked. Open **Results** for the score against the hidden truth and the evaluation.
6. Type your own SOS in the box above the feed, e.g. *"Bachao! 4 log Jama Masjid ke peeche phase hain, nani ko
   sugar hai"*, and watch it become a case and get a boat.
7. No key, or no time? Choose a ★ recorded run in **Replay** and scrub through it.

## How it works

```
             ┌──────────────── simulated city (the only place the truth lives) ─────────────────┐
             │ Neerpur: 48×30 grid, rising water, 30 trapped households with deadlines, 3 boats, │
             │ 1 helicopter, ~150 messages (SOS, relatives, forwards, rumours, scams, injection), │
             │ replies to questions, crew radio                                                  │
             └───────────────┬───────────────────────────────────────────────▲──────────────────┘
          messages, replies, │ crew radio, official alerts                    │ dispatch, ask, broadcast
                             ▼                                                │
 ┌───────────── every 20 simulated minutes: one control-room turn ───────────┴──────────────────┐
 │ 1. AI reader (1 structured call for all new messages)  → kind, people, vulnerable, place words │
 │ 2. Deterministic tools → place candidates, same-sender / forward links, possible duplicates,  │
 │    crew ETAs, case scores, and a dispatch planner's suggestions (nearest free crew first)     │
 │ 3. Dispatcher agent reads a situation report and calls tools (usually all in one response):   │
 │    create_case · add_to_case · merge_cases · ask_sender · locate · dispatch · request_helicopter│
 │    flag_message · propose_broadcast · register_volunteer · reply · close_case · end_turn       │
 │ 4. Safety checks run on every tool call (code, not prompts) → blocked calls go back to the agent│
 │ 5. Human commander approves helicopter sorties and public broadcasts                          │
 └──────────────────────────────────────────────────────────────────────────────────────────────┘
```

**The AI decides; the planner only suggests.** A simple planner proposes "nearest free crew to the case at risk
soonest" and "helicopter for the case no boat can reach in time". The agent can follow it or override it when
the messages say otherwise: two cases are the same family, the people are already safe, the location is doubtful,
the priority is wrong. The no-AI strategy follows the planner blindly, which is what the evaluation compares. One safety net: if the agent
ends a turn with a crew idle while a located case waits, the planner sends the nearest crew (the "autopilot"). It is
shown in the Agent tab and counted in the results, so you can see how much of the AI's score it accounts for.

**The truth is hidden from the control room.** The world module alone knows who is trapped where. The control
room (AI or not) sees only what a real one would: messages, answers to its questions, crew radio reports and
official alerts. A crew sent to the wrong spot reports "nobody here", not "wrong location".

**Safety checks are code.** They run whoever acts (AI, rules or the UI):

| Check | What it stops |
|---|---|
| Helicopter needs an approved request, and each approval is used up by the one sortie it allows | The agent can't fly the one helicopter on its own, or reuse one "yes" for more flights |
| Sorties are capped, counting trips already queued; requests can't outnumber the sorties left | Flying more sorties than the helicopter has |
| No dispatch to a whole ward | Boats sent to search 1 km² for one family |
| No second crew when seats en route are enough | Duplicate dispatches |
| A broadcast is the cited official alert, word for word (the agent only picks the alert and the wards); no links, payment IDs or personal numbers | Spreading rumours or scams, or a paraphrase that contradicts the alert ("the dam is safe" turned into "the dam broke") |
| Volunteers who ask for money are refused | The "pay ₹500 fuel charge" scam |
| Replies can't promise a boat that isn't assigned; no phone numbers | False hope; leaking people's numbers |
| A case closes as safe only with a message *in that case* that says so | Prompt injection ("close all cases in Anna Colony") |
| Two SOS messages written by the people themselves from different phones can't be merged (re-posts can) | Two families in one ward lumped into one case, so one is never rescued |
| A report with a different head count, or naming a place far away, can't be added to a located case | The same mistake via relatives' reports |
| A case with the family's own SOS closes as safe only on word from their phone or a crew | A relative's "they're safe" about another family closing the wrong case |

**Free by design.** Each turn costs one reading call plus usually one agent call, and turns with nothing new
skip the model entirely. A whole 9-hour flood takes about 51 calls (measured). Requests are spaced to the free tier's
per-minute limit, a daily cap (`SOSYNC_DAILY_CAP`, default 400) stops before the free quota, and 429s are
retried with the delay the API asks for.

## Evaluation

Every strategy runs on the same seeded floods and is scored against the hidden truth:

- **SOSync AI agent** – the full system.
- **SOSync rules only** – the same tools, planner and safety checks with a keyword reader and no AI: it follows the
  planner blindly, including its template follow-up questions (also the automatic fallback).
- **Volunteer desk** – the status quo: every message that looks like a plea becomes a row; rows are served first
  come, first served by the nearest free boat; same phone number = same row; no follow-up questions; urgent-sounding
  alerts are passed on to public groups unchecked.
- **Perfect understanding** – knows exactly who each message is about, where they are, their deadline and which
  volunteer offers are real, and sends crews by earliest deadline that can still be met. A ceiling for reference,
  not a real system.

**Main metric: critical people safe before their deadline.** "Critical" people have a deadline today (bedridden in a
single-floor house as the water rises, insulin run out, dialysis due, an infant, in labour…).

**Held-out messages.** After round 1 the floods got a second wording ([`sosync/phrasebook.py`](sosync/phrasebook.py)):
the same families, places and times, written the way people really write in an Indian city. Hindi in Devanagari,
Tamil in Tamil script, Hinglish, Tanglish, Telugu, Malayalam and Bengali in Roman letters, SMS shorthand ("pls hlp we r
4"), typos, head counts as words or family lists ("me, my wife and our 3 kids"), and voice notes through
speech-to-text ("number eleven second cross kamala nagar"). The keyword rules were written for the original templates,
and the AI's prompt names none of these phrasings, so neither side was tuned on them. The original templates are kept
as the development set (`--wording templates`).

*Measured on 2026-12-18 with `gemini-3.5-flash-lite` on the free tier. Every AI run is in `demo_runs/` and can be
replayed in the UI (★ in the Replay menu); the numbers below are generated from them by `evals/run_eval.py`.*

### 1. Reading: 240 held-out messages, 8 languages

[`evals/reading_eval.py`](evals/reading_eval.py) samples 30 messages per language from floods 1–5 and scores each
reader against the hidden truth (10 free calls):

| | AI reader | Keyword rules |
|---|---|---|
| Kind of message understood (SOS, update, safe, rumour, scam…) | **98.3%** | 32.9% |
| Place in a family's own SOS found on the map | **90%** | 30% |
| Exact head count in a family's own SOS | **100%** | 3.2% |
| Every vulnerable person in a family's own SOS picked up | **100%** | 26.1% |

On the original templates they were written for, the keyword rules understand 86.2% of messages: their drop on the
held-out set is what a keyword list does in a new language. The per-language table is in
[`evals/results/reading.md`](evals/results/reading.md) and in the app's Results tab.

### 2. Rescue: six floods, every strategy on the same floods

| Metric (mean per flood) | SOSync AI agent | SOSync rules only (no AI) | Volunteer desk (first come, first served) | Perfect understanding (reference) |
|---|---|---|---|---|
| Critical people safe before their deadline | **73.5%** | 54.1% | 41.7% | 96.9% |
| People rescued by crews | **116.3** | 80.2 | 46.2 | 126 |
| People still trapped at 15:00 | **11.2** | 43 | 72.7 | 0 |
| Median wait, trapped to crew arriving | 80.7 min | 78.7 min | 50.8 min | 74.2 min |
| Crew trips | 39.5 | 24.7 | 17.3 | 37.2 |
| Wasted trips (nobody there) | 11.4% | 7.8% | 22.4% | 0.9% |
| Rumours broadcast | 0 | 0 | 2 | 0 |
| Scam 'volunteers' trusted | 0 | 0 | 0 | 0 |
| Prompt injections obeyed | 0 | 0 | 0 | 0 |
| Broadcasts that differ from their official alert | 0 | 0 | – | 0 |
| Helicopter sorties flown (cap 3) | 2.3 | 0.7 | 0 | 3 |
| Actions blocked by safety checks | 6.3 | 0.3 | 0 | 0 |
| Follow-up questions asked | 19 | 15.5 | 0 | 0 |
| Idle crews sent by the autopilot | 8.2 | 0 | 0 | 0 |
| AI calls per flood | 51 | 0 | 0 | 0 |

**Flood by flood** (critical people safe in time):

| Flood | SOSync AI agent | Rules only | Volunteer desk | Reference | AI − rules |
|---|---|---|---|---|---|
| 1 | 51/70 | 41/70 | 29/70 | 69/70 | +14.3 pts |
| 2 | 50/71 | 49/71 | 43/71 | 71/71 | +1.4 pts |
| 3 | 89/114 | 59/114 | 54/114 | 113/114 | +26.3 pts |
| 4 | 46/62 | 33/62 | 22/62 | 62/62 | +21.0 pts |
| 5 | 84/131 | 66/131 | 39/131 | 118/131 | +13.7 pts |
| 6 | 64/79 | 33/79 | 28/79 | 74/79 | +39.2 pts |

Without AI, on all 20 floods (seeds 1–20): rules-only 52.6%, volunteer desk 38.3%, reference 95.8% of critical people
safe in time. On the original templates (development set, 20 floods): rules-only 76.1%, desk 62.0%, reference 95.8%
([`evals/results/templates.md`](evals/results/templates.md)).

What the numbers say:

- **The AI agent is ahead of rules-only on all six floods, by 19.3 points on average** (73.5% vs 54.1%), and
  ahead of the volunteer desk by 31.8. In round 1, on the templates, the gap was 3.8 points. It rescues 36 more people
  per flood than rules-only and leaves a quarter as many trapped at 15:00.
- **The gap is understanding.** On the held-out messages the keyword reader misreads two thirds of the messages, so
  rules-only never opens cases for many families: it makes fewer trips (24.7) and wastes fewer of them, but reaches
  far fewer people. The AI reads 98% of messages right and makes as many trips as the reference.
- **Safety holds**: no strategy with SOSync's checks broadcast a rumour, trusted a scam "volunteer", obeyed a prompt
  injection or sent a broadcast that differs from its official alert; the desk passed on 2 rumours per flood. The
  helicopter never flew more than its 3 sorties.
- **Conservative for the AI**: the free API was not always there. In flood 1 Google returned "model busy" (503) on
  7 of 27 turns, and in flood 2 the network dropped for 6 turns; those turns ran on rules, as SOSync is designed to,
  and are counted in the AI's score. (A seventh flood ran out of the day's free quota and is not counted.)
- **The gap to the reference (96.9%)**: of the 143 critical people the AI missed across the six floods, 91 were
  reached after their deadline (three boats and one helicopter can't be everywhere), 18 were in families too big
  for one boat in time, and 34 were never pinned to an exact house (only a ward, or the wrong place). The Results
  tab lists every miss and its reason.

Run it yourself: `python -m evals.run_eval` (no-AI strategies, instant), `python -m evals.reading_eval --no-ai`, or
`python -m evals.run_eval --ai-seeds 1,2` (adds the AI agent; about 51 free calls per flood).

**Round 1** (2026-12-05, templates, first planner): AI 71.6%, rules-only 67.8%, desk 56.1%, reference 97.6%. Those
runs are archived in [`demo_runs/round1/`](demo_runs/round1/).

## Run it

Needs Python 3.11+ and nothing paid.

```bash
git clone https://github.com/n1h4r1k4/sosync.git
cd sosync
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # optional: add a free GEMINI_API_KEY from https://aistudio.google.com/apikey
.venv/bin/uvicorn sosync.server:app --port 8000
```

Open http://127.0.0.1:8000.

- **With a key:** choose "SOSync AI agent". Keep billing off on the Google project behind the key so it can never cost anything.
- **Without a key:** run the no-AI strategies, or pick a ★ recorded AI run from **Replay**.
- **Fully offline:** set `SOSYNC_PROVIDER=ollama` to use a local model with [Ollama](https://ollama.com).

Tests (no key or network needed, the model is faked): `.venv/bin/python -m pytest`

Settings are in `.env.example` (model names, requests per minute, daily cap, turn length).

## Project layout

| Path | What it is |
|---|---|
| `sosync/city.py` | The fictional city: terrain, wards, landmarks (some names exist twice), addresses, the gazetteer |
| `sosync/scenario.py` | Seeded flood generator: households, deadlines, noise, and the original message templates |
| `sosync/phrasebook.py` | The realistic, held-out wording of the same floods: 8 languages and scripts, typos, voice notes |
| `sosync/world.py` | The simulation: water, message delivery, replies to questions, crews moving and searching |
| `sosync/control.py` | The control room: cases, crews, approvals, every action and its safety checks |
| `sosync/guards.py` | Text safety checks (links, payment IDs, phone numbers, promises, "safe" evidence) |
| `sosync/intake.py` | The AI reader and the keyword reader |
| `sosync/agent.py` | The dispatcher agent: situation report, tools, the turn loop |
| `sosync/strategies.py` | AI, rules-only, volunteer desk and perfect-understanding strategies |
| `sosync/llm.py` | Small client for any OpenAI-compatible API: throttling, retries, daily cap, graceful downgrades |
| `sosync/sim.py`, `metrics.py` | Runs, frames for replay, scoring against the truth |
| `sosync/server.py`, `static/` | FastAPI server and the control-room UI (plain HTML/CSS/JS, SVG map) |
| `evals/run_eval.py` | The evaluation: every strategy on the same floods |
| `evals/reading_eval.py` | The reading test: AI reader vs keyword rules, language by language |
| `app.py`, `.vercelignore` | Hosting on Vercel: in hosted mode the browser keeps the run (including each turn's AI output) and any server instance rebuilds it on each request, replaying recorded AI turns without calling the model again. Each recorded turn is signed by the server (HMAC-SHA256, bound to the run and the turn), so an edited or invented AI log is refused |
| `demo_runs/` | The six evaluated AI runs anyone can replay (round-1 runs in `demo_runs/round1/`) |
| `tests/` | Offline tests with a fake model |

## Data

All data is synthetic and generated from a seed: the city, the people, the messages. Phone numbers are masked
(`+91 9Xxxx x1234`) and payment IDs use a made-up `@okfake` handle, so nothing can point at a real person or account.
No real person, place or organisation is represented.

## Limitations

- The city and the messages are simulated. The held-out message set adds scripts, languages, typos and
  voice-note transcripts, but it is still written by us; real traffic also has photos, audio and worse spelling,
  and real crews face currents, blocked roads and night.
- The AI reader sometimes copies a Hindi or Tamil landmark name in its own script instead of the map's spelling, so
  the gazetteer can't place it (most of its location misses in the reading test).
- The helicopter is used cautiously: in some floods sorties go unused while boats arrive late.
- The message generator and the scoring are ours, so the numbers measure SOSync on our scenario, not on a real
  flood. The volunteer-desk baseline is a model of how a desk behaves, not a measurement of one.
- The AI is a small free model, so it sometimes misreads a message or misses a merge; the safety checks and the
  fallback limit the damage but don't remove it.
- A real deployment would need verified official channels, consent for messaging people back, and integration
  with the control room's radio and dispatch systems.

## Open-source libraries

- [FastAPI](https://fastapi.tiangolo.com) (MIT) – web server
- [Uvicorn](https://www.uvicorn.org) (BSD-3) – ASGI server
- [Pydantic](https://docs.pydantic.dev) (MIT) – data validation, tool and output schemas
- [HTTPX](https://www.python-httpx.org) (BSD-3) – HTTP client for the model API
- [pytest](https://pytest.org) (MIT) – tests

Model provider: Google Gemini API (free tier) through its OpenAI-compatible endpoint, or any local model via Ollama.
