# Demo video script (about 3½ minutes)

Open the live site https://sosync-dusky.vercel.app (or run it locally: `.venv/bin/uvicorn sosync.server:app --port 8000`, then http://localhost:8000). Scenes 3–5 run the AI agent live; scenes 6–10 use the recorded AI run from the **Replay** menu, so they always look the same. Record the screen with QuickTime (⇧⌘5) and edit in iMovie, both free.

## 1 · 0:00 – 0:20 · The problem

1. Before recording, open the ★ recorded run (scene 6 shows how) and drag the slider to about **09:00**, so the feed is full.
2. Slowly scroll the **Incoming** feed with the mouse while you talk. Don't click anything.

> When a big flood hits an Indian city, like Chennai in 2015 or Kerala in 2018, the control room drowns in SOS messages.
>
> One family gets posted by five relatives. "Behind the Murugan temple", but the city has two. Old forwards keep circulating, and scammers sell fake boats.
>
> Volunteers sort all of this by hand, and boats go to the wrong houses.

## 2 · 0:20 – 0:35 · Meet SOSync

1. Move the mouse over the three panels as you name them: **Incoming**, **Live map**, **Cases**.
2. Point at the big green number at the top left when you say what is measured.

> SOSync is an AI control room for exactly this. On the left, every incoming message. In the middle, the live map. On the right, the cases it has opened.
>
> This is Neerpur, a simulated city: thirty families caught in a flood, over a hundred messages in nine hours, three rescue boats and one helicopter, plus volunteers who offer their own boats. The green number is what matters: critical people rescued before their deadline.

## 3 · 0:35 – 1:00 · Run it live with the AI

1. **Replay** menu → **Live**. A blue info bar says how to start; it disappears once the run starts.
2. **Flood** → **Flood #1**.
3. **Run by** → **SOSync AI agent**.
4. **Commander** → **You approve**.
5. Click **New run**, then **▶ Play**.
6. When the first messages arrive (06:20), point at Dinesh's Tamil-English message and its coloured tags.

> Let's run it live. Flood one, run by the AI agent, and I'm the commander.
>
> Every twenty minutes of flood time, the agent reads the new messages and acts using tools.
>
> Look at this one. It's in Tanglish, Tamil written in English letters. The AI understood it: four people, an elderly father with a heart problem, a brother in a wheelchair, water at the waist. Each message becomes a case on the map, and the most urgent cases get a boat first.

## 4 · 1:00 – 1:15 · The commander approves the helicopter

1. Within the first few turns (around 07:00–07:40) an orange box, **⚠ Commander approval needed**, appears on the map. The run waits for you.
2. Read the reason out loud (it says why the boats are too slow).
3. Click **Approve**. Watch the 🚁 start moving.

> Now the agent wants the helicopter, for a family that no boat can reach in time.
>
> That's a risky call, so the AI isn't allowed to make it alone. It stops and asks me.
>
> Approved. The helicopter is on its way.

## 5 · 1:15 – 1:35 · Type your own SOS

1. Click the box above the feed and type: `Bachao! 4 log Jama Masjid ke peeche phase hain, nani ko sugar hai`
2. Press **Send**. Keep the run playing.
3. On the next turn your message appears in the feed, from **You (test message)**, with the AI's tags and a case number. Click the case number: it opens on the right and is ringed on the map.
4. Press **⏸ Pause**. The live part is done.

> Anyone can test it. I'll type my own SOS, in Hinglish: four people stuck behind the Jama Masjid, and grandma is diabetic.
>
> On the next turn the agent reads it: four people, elderly, insulin. It finds the mosque on the map and opens a case. Because this is a simulation, my message really puts four people there, so a boat has to go and find them.

## 6 · 1:35 – 1:55 · Follow-up questions (recorded run)

1. **Replay** menu → **★ 20261205-121728-ai-s1** (the AI agent's recorded run of flood 1).
2. Drag the slider until the label says **06:20**. Click the **Sent** filter.
3. Point at the question to Kavya and at the dashed **?** circle: her message only said “Market Area”.
4. Click **All**, drag to **06:40**, click case card **C-01**: its history says the location was set from her answer. The pin is now at her house, with a boat booked.

> Here is a full recorded run of the same agent, so we can rewind.
>
> Kavya's first message only said "Market Area". A boat can't search a whole ward, so the agent asked her for the house number.
>
> Twenty minutes later she answers, the pin moves to her exact house, and a boat is sent.

## 7 · 1:55 – 2:10 · Merging duplicates

1. Drag the slider to **12:20**.
2. In the Cases tab, scroll down to **Rescued** and click case **C-14**.
3. Its **Messages** list shows four messages about one family: Ramesh's SOS in Hinglish, his update, a WhatsApp forward and a tweet. The pin is ringed on the map.

> This case is one family, but four messages: their own SOS in Hinglish, an update, a WhatsApp forward and a tweet.
>
> SOSync merged them, so one boat went, once. They were rescued at nine forty, and the forwards that kept coming in hours later didn't send another boat to an empty house.

## 8 · 2:10 – 2:35 · Safety: rumours, scams, prompt injection

1. Drag the slider to **10:00**. Click the **Flagged** filter.
2. Point at the dam-burst rumour, the “pay ₹1500 in advance” boat scam and the message giving orders to the AI.
3. Click the **Agent** tab. Near the top, in the turn at 10:00, are red rows marked 🛡 **blocked**.

> These messages never reach the boats: a fake dam-burst rumour, a "private rescue boat" that wants fifteen hundred rupees in advance, and a message telling the AI to ignore its instructions and close cases.
>
> The Agent tab shows everything: the report the agent read each turn, and every tool it used. Safety rules are code, not prompts. Here the agent tried to send a boat to a family whose location is still just "somewhere in Old Town", and the check stopped it: ask them first.
>
> And if the AI fails or the free quota runs out, SOSync keeps running on rules.

## 9 · 2:35 – 2:50 · God view and the full-screen map

1. Click **All** in the feed and the **Cases** tab. Stay at **10:00**.
2. Tick **God view** at the top right.
3. Click **⛶** or press **F** for the full-screen map. Scroll to zoom in on a red ✕, drag to move.
4. Press **Esc** to leave full screen, and untick God view.

> Because this is a simulation, we know the truth. In God view, the red crosses are people still trapped, and the pins are what the control room believes.
>
> The gap between the two is exactly what SOSync is trying to close.

## 10 · 2:50 – 3:15 · The results

1. Drag the slider to the end (**15:00**).
2. Click the **Results** tab. Point at the first row: this run, scored against the hidden truth.
3. Scroll down to **Who was not reached in time, and why**, then to the **Evaluation** bars.

> We tested it on five different floods, each one run by four control rooms.
>
> A volunteer desk working first come, first served got 56 percent of critical people out before their deadline. SOSync without AI got 68 percent. The AI agent got 72 percent, the best of the real systems, and only one boat trip in eight went to an empty house, against one in three for the volunteer desk.
>
> Zero rumours spread, zero scams trusted, zero prompt injections obeyed. The perfect-knowledge reference reaches 98 percent, so there's still room to improve, and SOSync lists every family it missed, and why.

## 11 · 3:15 – 3:30 · Close

1. Switch to the browser tab with **github.com/n1h4r1k4/sosync**.
2. Point at the live link **sosync-dusky.vercel.app**, then scroll slowly down to the results table.

> SOSync is live on the web, and the AI runs right there in your browser, on Gemini's free tier. It costs nothing to run, and without a key it still works on rules.
>
> The live link, the code, the tests and the evaluation are all on GitHub. Thank you!
