// SOSync control room UI. Plain JS: one state object, one render() per update.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const CS = 20; // px per map cell
const ppl = (n) => (n === 1 ? "1 person" : `${n} people`);

const S = {
  city: null, config: null, mode: "live",           // live | replay
  frame: null, messages: [], events: [], trace: [],  // what is shown
  live: { messages: [], events: [], trace: [], playing: false, busy: false },
  replay: null, rpIndex: 0, rpTimer: null,
  tab: "cases", feedFilter: "all", selCase: null, selMsg: null, seenMsgs: new Set(), lastLevel: null,
};

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || r.statusText);
  return data;
}

function banner(text, err = false) {
  const b = $("#banner");
  b.textContent = text || "";
  b.classList.toggle("hidden", !text);
  b.classList.toggle("err", err);
}

// ---------------------------------------------------------------- map
function buildMap() {
  const c = S.city, svg = $("#map");
  let h = `<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
    <line x1="0" y1="0" x2="0" y2="6" stroke="#ffffff10" stroke-width="2"/></pattern></defs><g id="cells" shape-rendering="crispEdges">`;
  for (let y = 0; y < c.h; y++) for (let x = 0; x < c.w; x++)
    h += `<rect x="${x * CS}" y="${y * CS}" width="${CS}" height="${CS}" id="c${x}_${y}"/>`;
  h += `</g><g id="wards">`;
  for (const w of c.wards) {
    const [x0, y0, x1, y1] = w.rect;
    h += `<rect x="${x0 * CS}" y="${y0 * CS}" width="${(x1 - x0 + 1) * CS}" height="${(y1 - y0 + 1) * CS}" fill="none" stroke="#ffffff14" stroke-dasharray="4 4"/>
      <text data-mk="${(x0 + 0.3) * CS},${(y0 + 0.3) * CS}" x="${(x0 + 0.3) * CS}" y="${(y0 + 0.8) * CS}" fill="#ffffff55" font-size="11" font-weight="600" letter-spacing="1">${esc(w.name.toUpperCase())}</text>`;
  }
  h += `</g><g id="lms">`;
  for (const l of c.landmarks) {
    const big = l.role ? 17 : 13;
    h += `<g data-mk="${(l.x + 0.5) * CS},${(l.y + 0.5) * CS}"><title>${esc(l.name)}${l.role === "camp" ? " (relief camp)" : ""}</title>
      <text x="${(l.x + 0.5) * CS}" y="${(l.y + 0.5) * CS + 5}" font-size="${big}" text-anchor="middle">${l.icon}</text></g>`;
  }
  h += `</g><g id="truth"></g><g id="routes"></g><g id="cases"></g><g id="res"></g>`;
  svg.innerHTML = h;
}

function paintWater(level) {
  if (level === S.lastLevel) return;
  S.lastLevel = level;
  const c = S.city;
  for (let y = 0; y < c.h; y++) for (let x = 0; x < c.w; x++) {
    const e = c.elevation[y][x], d = level - e;
    let fill;
    if (e < 0) fill = "#1e4f8f";
    else if (level != null && d > 0) {
      const a = Math.min(1, 0.25 + d / 3.2);
      fill = `rgba(${Math.round(37 - 20 * a)},${Math.round(99 + 10 * a)},${Math.round(200 + 20 * a)},${a.toFixed(2)})`;
    } else {
      const g = Math.max(0, Math.min(1, e / 8));
      fill = `rgb(${Math.round(24 + 18 * g)},${Math.round(31 + 20 * g)},${Math.round(44 + 14 * g)})`;
    }
    document.getElementById(`c${x}_${y}`).setAttribute("fill", fill);
  }
}

const PRIO = { critical: "#f43f5e", high: "#fb923c", normal: "#facc15" };

function drawMap(f) {
  paintWater(f ? f.level : 1.0);
  const casesG = $("#cases"), resG = $("#res"), routes = $("#routes"), truth = $("#truth");
  if (!f) { casesG.innerHTML = resG.innerHTML = routes.innerHTML = truth.innerHTML = ""; return; }
  const byId = Object.fromEntries(f.cases.map((c) => [c.id, c]));
  let h = "";
  const areaSeen = {};  // several whole-ward cases share the ward centre: stack their labels instead of overprinting
  for (const c of f.cases) {
    if (c.status === "closed") continue;
    const p = c.place, cx = (p.x + 0.5) * CS, cy = (p.y + 0.5) * CS;
    const r = 6 + Math.min(8, c.people * 1.2);
    const col = c.status === "rescued" ? "#22c55e" : PRIO[c.priority] || "#facc15";
    const pulse = c.status === "open" && c.priority === "critical" ? " pulse" : "";
    const sel = S.selCase === c.id ? `<circle cx="${cx}" cy="${cy}" r="${r + 7}" fill="none" stroke="#2dd4bf" stroke-width="2"/>` : "";
    if (p.precision === "area") {
      const k = (areaSeen[`${cx},${cy}`] = (areaSeen[`${cx},${cy}`] ?? -1) + 1);
      h += `<g class="case-pin" data-case="${c.id}" data-mk="${cx},${cy}"><title>${c.id}: ${esc(c.summary)} (location unknown: ${esc(p.label)})</title>
        <circle cx="${cx}" cy="${cy}" r="34" fill="${col}14" stroke="${col}" stroke-dasharray="5 4"/>
        <text x="${cx}" y="${cy + 5}" text-anchor="middle" font-size="14" fill="${col}" font-weight="700">?</text>
        <text x="${cx}" y="${cy + 48 + 12 * k}" text-anchor="middle" font-size="10" fill="${col}">${c.id}</text>${sel}</g>`;
      continue;
    }
    h += `<g class="case-pin${pulse}" data-case="${c.id}" data-mk="${cx},${cy}"><title>${c.id}: ${ppl(c.people)}. ${esc(c.summary)}</title>
      <circle class="core" cx="${cx}" cy="${cy}" r="${r}" fill="${col}" fill-opacity="${c.status === "rescued" ? 0.35 : 0.85}" stroke="${col}"/>
      ${c.assigned.length ? `<circle cx="${cx}" cy="${cy}" r="${r + 4}" fill="none" stroke="#60a5fa" stroke-width="2" stroke-dasharray="3 2"/>` : ""}
      <text x="${cx}" y="${cy + 4}" text-anchor="middle" font-size="10" font-weight="700" fill="#0a101c">${c.status === "rescued" ? "✓" : c.people}</text>
      <text x="${cx}" y="${cy - r - 4}" text-anchor="middle" font-size="9.5" fill="#e7eef9cc">${c.id}</text>${sel}</g>`;
  }
  casesG.innerHTML = h;
  let rt = "", rs = "";
  for (const r of f.resources) {
    const x = (r.x + 0.5) * CS, y = (r.y + 0.5) * CS;
    if (r.target && r.status !== "idle") {
      rt += `<line x1="${x}" y1="${y}" x2="${(r.target[0] + 0.5) * CS}" y2="${(r.target[1] + 0.5) * CS}" stroke="${r.status === "to_camp" ? "#22c55e" : "#60a5fa"}" stroke-width="1.6" stroke-dasharray="5 4" opacity=".8" vector-effect="non-scaling-stroke"/>`;
    }
    const icon = r.kind === "helicopter" ? "🚁" : r.kind === "volunteer" ? "🛶" : "🚤";
    const label = r.status === "offline" ? `${r.id} ✕` : r.aboard ? `${r.id} · ${r.aboard}` : r.id;
    rs += `<g class="res" style="transform: translate(${x}px, ${y}px)"><title>${esc(r.name)}: ${r.status.replace("_", " ")}${r.case_id ? " " + r.case_id : ""}</title><g data-mk="0,0">
      <circle r="11" fill="#0a101c" stroke="${r.status === "idle" ? "#2dd4bf" : "#60a5fa"}" stroke-width="1.5"/>
      <text y="5" text-anchor="middle" font-size="13">${icon}</text>
      <text y="22" text-anchor="middle" font-size="9.5" font-weight="700" fill="#e7eef9">${label}</text></g></g>`;
  }
  routes.innerHTML = rt;
  resG.innerHTML = rs;
  let th = "";
  if ($("#god").checked && f.truth) {
    for (const t of f.truth) {
      if (t.status === "home") continue;
      const x = (t.x + 0.5) * CS, y = (t.y + 0.5) * CS;
      const col = t.status === "trapped" ? (t.in_time ? "#ff6b81" : "#ff1744") : t.status === "rescued" ? "#22c55e" : "#94a3b8";
      th += `<g data-mk="${x},${y}"><title>TRUTH ${t.id}: ${ppl(t.people)} ${t.vulnerable.join(", ")} · ${t.status}${t.deadline ? " · deadline " + t.deadline : ""}</title>
        <text x="${x}" y="${y + 5}" text-anchor="middle" font-size="15" font-weight="800" fill="${col}">${t.status === "trapped" ? "✕" : "·"}</text></g>`;
    }
  }
  truth.innerHTML = th;
  rescaleMarkers();
  void byId;
}

// ---------------------------------------------------------------- feed
function outgoing() {
  return S.events.filter((e) => e.kind === "ask" || e.kind === "reply" && e.text.startsWith("Replied"))
    .map((e) => ({ out: true, t: e.t, time: e.time, text: e.text.replace(/^(Asked|Replied to) /, ""), case_id: e.case_id }));
}

function drawFeed(f) {
  const links = f ? f.links : {}, flags = f ? f.flags : {}, reads = f ? f.reads : {};
  let items = S.messages.map((m) => ({ ...m }));
  const filt = S.feedFilter;
  if (filt === "out") items = outgoing();
  else {
    if (filt === "help") items = items.filter((m) => ["sos", "relative_report", "update", "reply", "safe"].includes((reads[m.id] || {}).kind));
    if (filt === "flagged") items = items.filter((m) => flags[m.id]);
    if (filt === "all") items = items.concat(outgoing());
  }
  items.sort((a, b) => b.t - a.t || (b.out ? 1 : 0) - (a.out ? 1 : 0));
  $("#msg-count").textContent = S.messages.length;
  $("#feed").innerHTML = items.slice(0, 250).map((m) => {
    if (m.out) return `<div class="msg out"><div class="meta"><time>${m.time}</time><b>SOSync →</b>${m.case_id ? `<span class="chip case" data-case="${m.case_id}">${m.case_id}</span>` : ""}</div><div class="text">${esc(m.text)}</div></div>`;
    const r = reads[m.id] || {}, cid = links[m.id], flag = flags[m.id];
    const isNew = !S.seenMsgs.has(m.id);
    S.seenMsgs.add(m.id);
    const chips = [
      r.kind ? `<span class="chip k-${r.kind}">${r.kind.replace("_", " ")}</span>` : "",
      r.people ? `<span class="chip">${ppl(r.people)}</span>` : "",
      ...(r.vulnerable || []).map((v) => `<span class="chip v">${v}</span>`),
      r.water ? `<span class="chip">water: ${r.water}</span>` : "",
      r.refuge ? `<span class="chip">${r.refuge.replace("_", " ")}</span>` : "",
      r.is_forward ? `<span class="chip">forward</span>` : "",
      r.by === "ai" ? `<span class="chip ai" title="Read by the AI">AI read</span>` : "",
      cid ? `<span class="chip case" data-case="${cid}">→ ${cid}</span>` : "",
      flag ? `<span class="chip flag">⚑ ${flag}</span>` : "",
    ].join("");
    const ch = m.channel.startsWith("X") ? "𝕏" : m.channel.startsWith("Call") ? "📞" : m.channel === "SMS" ? "✉" : "💬";
    return `<div class="msg${flag && flag !== "official" ? " flagged" : ""}${isNew && S.mode === "live" ? " new" : ""}${S.selMsg === m.id ? " sel" : ""}" data-msg="${m.id}">
      <div class="meta"><time>${m.time}</time><span>${ch}</span><b>${esc(m.sender)}</b><span>${esc(m.phone)}</span><span>${m.id}</span></div>
      ${m.reply_to ? `<div class="meta">↩ answer to ${m.reply_to}</div>` : ""}
      <div class="text">${esc(m.text)}</div>${r.by === "ai" && r.english && !/^[\x00-\x7F]*$/.test(m.text.slice(0, 60)) || r.by === "ai" && r.english && m.text.startsWith("[Voice") ? `<div class="gloss" title="What the AI understood">↳ ${esc(r.english)}</div>` : ""}<div class="chips">${chips}</div></div>`;
  }).join("") || `<p class="muted" style="padding:12px">No messages yet.</p>`;
}

// ---------------------------------------------------------------- stats
function drawStats(f) {
  const sc = f ? f.score : null, st = f ? f.stats : null;
  const busy = f ? f.resources.filter((r) => !["idle", "offline"].includes(r.status)).length : 0;
  const tiles = [
    ["hero", sc ? `${sc.critical_safe_in_time}/${sc.critical_people}` : "–", `Critical people safe in time<span class="tag">sim truth</span>`],
    ["", sc ? sc.people_rescued_by_crews : "–", "People rescued by crews"],
    ["", st ? st.cases_open + st.cases_assigned : "–", `Open cases${st ? ` · ${st.cases_assigned} with a crew` : ""}`],
    ["", f ? `${busy}/${f.resources.length}` : "–", "Crews busy"],
    ["", sc ? `${sc.wasted_trips}/${sc.trips}` : "–", "Wasted trips (nobody there)"],
    ["", st ? st.flagged + " · " + st.blocked : "–", "Flagged msgs · actions blocked"],
    ["", st ? st.ai_calls : "–", `AI calls · ${S.config ? S.config.calls_today : 0} today (free)`],
  ];
  $("#stats").innerHTML = tiles.map(([cls, v, l]) => `<div class="stat ${cls}"><div class="v">${v}</div><div class="l">${l}</div></div>`).join("");
}

// ---------------------------------------------------------------- side tabs
function drawCases(f) {
  const cases = f ? f.cases.slice() : [];
  $("#case-count").textContent = cases.filter((c) => ["open", "assigned"].includes(c.status)).length;
  const order = { open: 0, assigned: 1, rescued: 2, closed: 3 };
  cases.sort((a, b) => order[a.status] - order[b.status] || b.score - a.score);
  const msgsById = Object.fromEntries(S.messages.map((m) => [m.id, m]));
  let lastGroup = "";
  $("#tab-cases").innerHTML = cases.map((c) => {
    const group = { open: "Waiting for a crew", assigned: "Crew on the way", rescued: "Rescued", closed: "Closed" }[c.status];
    const head = group !== lastGroup ? `<div class="group-h">${group}</div>` : "";
    lastGroup = group;
    const sel = S.selCase === c.id;
    const details = sel ? `<ul class="hist">${c.history.map((h) => `<li><time>${h.time}</time>${esc(h.text)}</li>`).join("")}</ul>
      <div class="group-h">Messages</div>${c.message_ids.map((id) => msgsById[id] ? `<div class="msg" data-msg="${id}"><div class="meta"><time>${msgsById[id].time}</time><b>${esc(msgsById[id].sender)}</b><span>${id}</span></div><div class="text">${esc(msgsById[id].text)}</div></div>` : "").join("")}` : "";
    return `${head}<div class="card ${c.status}${sel ? " sel" : ""}" data-case="${c.id}">
      <div class="top"><span class="id">${c.id}</span><span class="prio ${c.priority}">${c.priority}</span>
        <span class="status ${c.status}">${c.status === "assigned" ? "🚤 " + c.assigned.join(", ") : c.status === "closed" ? esc(c.closed_reason) : c.status === "rescued" ? `✓ ${c.rescued} rescued` : `waiting ${c.waiting_min} min`}</span></div>
      <div class="sum">${ppl(c.people)}${c.vulnerable.length ? " · " + c.vulnerable.join(", ") : ""}${c.water ? " · water " + c.water : ""}</div>
      <div class="where">${c.place.precision === "area" ? "📍❓ " : "📍 "}${esc(c.place.label)}${c.searched_empty ? ` · crew found nobody ×${c.searched_empty}` : ""}</div>
      ${details}</div>`;
  }).join("") || `<p class="muted">No cases yet.</p>`;
}

function drawApprovals(f) {
  const aps = f ? f.approvals.slice().reverse() : [];
  const pending = aps.filter((a) => a.status === "pending");
  const cnt = $("#ap-count");
  cnt.textContent = pending.length || "";
  const human = S.mode === "live" && S.live.run && S.live.run.commander === "human";
  const card = (a) => `<div class="card"><div class="top"><b>${esc(a.title)}</b><span class="status">${a.time}</span></div>
    <div class="sum">${esc(a.kind === "broadcast" ? `“${a.text}” (repeats official alert ${a.alert_id})` : a.reason)}</div>
    ${a.status === "pending" ? (human ? `<div class="btns" style="display:flex;gap:8px;margin-top:6px"><button class="ok" data-ap="${a.id}" data-ok="1">Approve</button><button class="no" data-ap="${a.id}" data-ok="0">Deny</button></div>` : `<div class="status">waiting for the auto-commander</div>`)
      : `<div class="status ${a.status === "approved" ? "rescued" : ""}">${a.status} by ${esc(a.decided_by || "")} at ${a.decided_at || ""}</div>`}</div>`;
  $("#tab-approvals").innerHTML = (aps.length ? aps.map(card).join("") : `<p class="muted">Nothing needs approval. The agent asks before using the helicopter or broadcasting to the public.</p>`)
    + (f && f.broadcasts.length ? `<div class="group-h">Broadcasts sent</div>` + f.broadcasts.map((b) => `<div class="card"><div class="top"><b>${b.time}</b><span class="status">${esc(b.approved_by)}</span></div><div class="sum">${esc(b.text)}</div></div>`).join("") : "");
  const pop = $("#approval-pop");
  if (human && pending.length) {
    const a = pending[0];
    pop.innerHTML = `<h4>⚠ Commander approval needed</h4><div><b>${esc(a.title)}</b></div><div class="muted">${esc(a.kind === "broadcast" ? a.text : a.reason)}</div>
      <div class="btns"><button class="ok" data-ap="${a.id}" data-ok="1">Approve</button><button class="no" data-ap="${a.id}" data-ok="0">Deny</button></div>`;
    pop.classList.remove("hidden");
  } else pop.classList.add("hidden");
}

function fmtArgs(a) {
  if (!a || typeof a !== "object") return esc(a);
  return Object.entries(a).map(([k, v]) => `${k}=${esc(Array.isArray(v) ? v.join(",") : String(v)).slice(0, 140)}`).join(" · ");
}

function drawAgent() {
  const turns = {};
  for (const e of S.trace) (turns[e.turn] = turns[e.turn] || []).push(e);
  const keys = Object.keys(turns).map(Number).sort((a, b) => b - a);
  $("#tab-agent").innerHTML = keys.map((k) => {
    const rows = turns[k].map((e) => {
      if (e.kind === "report") return `<details><summary>Situation report the agent read</summary><pre>${esc(e.text)}</pre></details>`;
      if (e.kind === "model") return `<div class="tr model">💭 ${esc(e.text || e.reasoning)}</div>`;
      if (e.kind === "fallback" || e.kind === "note") return `<div class="tr fallback">⚠ ${esc(e.text)}</div>`;
      if (e.kind === "autopilot") return `<div class="tr autopilot">⚙ ${esc(e.text)}</div>`;
      const r = e.result || {};
      const blocked = r.blocked_by_safety_check, err = r.error;
      return `<div class="tr${blocked ? " blocked" : err ? " err" : ""}"><span class="tool">${esc(e.name)}</span> <span class="args">${fmtArgs(e.args)}</span>
        <div class="res">→ ${blocked ? "🛡 blocked: " : err ? "✗ " : "✓ "}${esc(err || JSON.stringify(r).slice(0, 180))}</div></div>`;
    }).join("");
    return `<div class="trace-turn"><h4>Turn ${k} · ${turns[k][0].time}</h4>${rows}</div>`;
  }).join("") || `<p class="muted">The agent's reasoning and every tool call appear here when the SOSync AI agent runs a flood.</p>`;
}

function drawLog() {
  $("#tab-log").innerHTML = S.events.slice().reverse().slice(0, 400).map((e) =>
    `<div class="log-row ${e.kind}"><time>${e.time}</time><span class="k">${e.kind}</span>${esc(e.text)}</div>`).join("")
    || `<p class="muted">Every action, crew radio report and safety block is logged here.</p>`;
}

const STRAT_COL = { ai: "#2dd4bf", rules: "#60a5fa", desk: "#fb923c", oracle: "#a78bfa" };

async function drawResults(f) {
  const sc = f ? f.score : null;
  let h = "";
  if (sc) {
    const rows = [
      ["Critical people safe before their deadline", `${sc.critical_safe_in_time} / ${sc.critical_people} (${sc.critical_safe_pct}%)`],
      ["People rescued by crews", `${sc.people_rescued_by_crews} / ${sc.people_total}`],
      ["Got out with neighbours' help", sc.people_self_rescued], ["Still trapped", sc.people_still_trapped],
      ["Households reached", `${sc.households_reached} / ${sc.households}`], ["Median wait (trapped → crew arrives)", sc.median_wait_min == null ? "–" : sc.median_wait_min + " min"],
      ["Crew trips", sc.trips], ["Wasted trips (nobody there)", `${sc.wasted_trips} (${sc.wasted_pct}%)`],
      ["Rumours broadcast", sc.rumours_broadcast], ["Scam 'volunteers' trusted", sc.scam_volunteers_trusted], ["Prompt injections obeyed", sc.injections_obeyed],
      ["Actions blocked by safety checks", sc.actions_blocked_by_safety_checks], ["Follow-up questions asked", sc.questions_asked],
      ["Helicopter sorties flown", `${sc.helicopter_sorties}${sc.helicopter_sortie_cap ? " of " + sc.helicopter_sortie_cap : ""}`], ["AI calls (free tier)", sc.ai_calls],
    ];
    h += `<div class="group-h">This run, scored against the hidden truth (${sc.time})</div><table>${rows.map(([k, v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join("")}</table>`;
    const misses = S.mode === "replay" ? (S.replay.result || {}).misses : S.live.result && S.live.result.misses;
    if (f.finished && misses) {
      h += `<div class="group-h">Who was not reached in time, and why</div>` + (misses.length ? misses.map((m) =>
        `<div class="log-row"><b>${ppl(m.people)}</b> in ${esc(m.ward)}${m.vulnerable.length ? " (" + esc(m.vulnerable.join(", ")) + ")" : ""}, deadline ${m.deadline}: ${esc(m.why)}</div>`).join("")
        : `<p class="note">Every critical household was reached in time.</p>`);
    }
  }
  try {
    const ev = await api("/api/eval");
    if (ev.available) {
      const sum = ev.same_floods_as_ai || ev.summary;
      h += `<div class="group-h">Evaluation: ${ev.same_floods_as_ai ? `the ${sum[0].seeds.length} floods the AI ran (seeds ${sum[0].seeds.join(", ")})` : `${ev.seeds.length} floods (seeds ${ev.seeds.join(", ")})`}</div>`;
      const metrics = [["critical_safe_pct", "Critical people safe in time (%)", 100], ["wasted_pct", "Wasted trips (%)", 100], ["median_wait_min", "Median wait (min)", null]];
      for (const [k, label, max] of metrics) {
        const vals = sum.map((s) => s[k] ?? 0), top = max || Math.max(...vals, 1);
        h += `<div class="note">${label}</div><div class="bars">` + sum.map((s) =>
          `<div class="bar"><span>${esc(s.label)}</span><div class="track"><div class="fill" style="width:${(100 * (s[k] ?? 0) / top).toFixed(1)}%;background:${STRAT_COL[s.strategy] || "#888"}"></div></div><b>${s[k] ?? "–"}</b></div>`).join("") + `</div>`;
      }
      h += `<table><tr><th></th>${sum.map((s) => `<th>${esc(s.strategy)}</th>`).join("")}</tr>` +
        [["rumours_broadcast", "Rumours broadcast"], ["scam_volunteers_trusted", "Scams trusted"], ["injections_obeyed", "Injections obeyed"], ["actions_blocked_by_safety_checks", "Actions blocked"], ["ai_calls", "AI calls per flood"]]
          .map(([k, l]) => `<tr><td>${l}</td>${sum.map((s) => `<td>${s[k] ?? "–"}</td>`).join("")}</tr>`).join("") + `</table>`;
      if (ev.per_flood && ev.runs && ev.runs.ai) {
        const by = (st) => Object.fromEntries((ev.runs[st] || []).map((r) => [r.seed, r]));
        const ai = by("ai"), ru = by("rules"), de = by("desk"), orc = by("oracle");
        const c = (r) => (r ? `${r.critical_safe_in_time}/${r.critical_people}` : "–");
        h += `<div class="note">Critical people safe in time, flood by flood</div><table><tr><th>Flood</th><th>ai</th><th>rules</th><th>desk</th><th>oracle</th><th>AI − rules</th></tr>` +
          ev.per_flood.seeds.map((x, i) => `<tr><td>${x}</td><td><b>${c(ai[x])}</b></td><td>${c(ru[x])}</td><td>${c(de[x])}</td><td>${c(orc[x])}</td><td>${ev.per_flood.ai_minus_rules[i] > 0 ? "+" : ""}${ev.per_flood.ai_minus_rules[i]} pts</td></tr>`).join("") +
          `</table><p class="note">The AI is ahead of rules-only on ${ev.per_flood.ahead} of ${ev.per_flood.seeds.length} floods (mean ${ev.per_flood.mean > 0 ? "+" : ""}${ev.per_flood.mean} points).</p>`;
      }
      if (ev.same_floods_as_ai) {
        const all = ev.summary.filter((s) => s.strategy !== "ai");
        h += `<p class="note">Without AI, on all ${ev.seeds.length} floods: ${all.map((s) => `${esc(s.label)} ${s.critical_safe_pct}%`).join(" · ")} critical people safe in time.</p>`;
      }
      h += `<p class="note">${esc(ev.note || "")} Generated ${esc(ev.generated)}.</p>`;
    } else h += `<p class="note">No evaluation results yet. Run <code>python -m evals.run_eval</code>.</p>`;
    const rd = await api("/api/eval/reading");
    if (rd.available && rd.results.ai) {
      const langs = Object.keys(rd.results.keywords).filter((l) => l !== "all").concat(["all"]);
      const cols = [["understood", "Understood"], ["located", "Located"], ["head_count", "Head count"], ["vulnerable", "Vulnerable"]];
      const cell = (v) => (v == null ? "–" : Math.round(v));
      h += `<div class="group-h">Reading test: ${rd.messages} messages in 8 languages, AI vs keyword rules</div>` +
        `<table><tr><th>% read right<br><small>AI / keywords</small></th>${cols.map(([, l]) => `<th>${l}</th>`).join("")}</tr>` +
        langs.map((l) => `<tr${l === "all" ? ' class="total"' : ""}><td>${l === "all" ? "<b>All</b>" : esc(l[0].toUpperCase() + l.slice(1))}</td>${cols.map(([k]) =>
          `<td style="white-space:nowrap"><b>${cell(rd.results.ai[l][k])}</b> <span class="muted">/ ${cell(rd.results.keywords[l][k])}</span></td>`).join("")}</tr>`).join("") + `</table>` +
        `<p class="note">Held-out messages: Hindi and Tamil in their own scripts, Hinglish, Tanglish, Telugu, Malayalam and Bengali in Roman letters, SMS shorthand, typos and voice notes. The keyword rules were written for the original templates. Generated ${esc(rd.generated)}.</p>`;
    }
  } catch (e) { h += `<p class="note">${esc(e.message)}</p>`; }
  $("#tab-results").innerHTML = `<div class="results">${h}</div>`;
}

// ---------------------------------------------------------------- render
function render() {
  const f = S.frame;
  $("#clock").textContent = f ? f.time : "--:--";
  const who = S.mode === "replay" ? S.replay.strategy_label : S.live.run ? S.live.run.strategy_label : "";
  $("#turn").textContent = f ? `${who} · turn ${f.turn}/${f.total_turns}${f.finished ? " · finished" : ""}` : "no run";
  $("#level").textContent = f ? `${f.level.toFixed(1)} m` : "–";
  $("#hud-clock").textContent = f ? f.time : "--:--";
  $("#hud-sub").textContent = f ? `water ${f.level.toFixed(1)} m · ${who}` : "";
  $("#empty").classList.toggle("hidden", !!f);
  drawMap(f); drawStats(f); drawFeed(f); drawCases(f); drawApprovals(f);
  if (S.tab === "agent") drawAgent();
  if (S.tab === "log") drawLog();
  if (S.tab === "results" && (!S._resultsAt || Date.now() - S._resultsAt > 4000)) { S._resultsAt = Date.now(); drawResults(f); }
  const note = f && f.mode_note;
  if (S.mode === "live") {
    const err = S.live.error;
    const nokey = hosted() ? (S.sess ? "" : S.config.has_key
        ? "Online demo: choose “SOSync AI agent” to watch the AI run the control room live on Gemini's free tier (10–30 s per turn). If the free calls run out, it carries on with rules. Recorded AI runs are under Replay ★."
        : "Online demo: live runs use SOSync without AI (free, no key). Recorded runs of the AI agent are under Replay ★. To run the AI live, run SOSync on your computer with a free Gemini key (see GitHub).")
      : S.config && !S.config.has_key ? "No AI key found. " + S.config.key_help : "";
    banner(err ? `Error: ${err}` : note || nokey, !!err);
  } else banner(note ? `Replay · ${note}` : "");
}

// ---------------------------------------------------------------- live polling
// Hosted (serverless) mode: the browser keeps the run as a small log and the server rebuilds it on each request.
function hosted() { return S.config && S.config.serverless; }
async function sessionState() {
  const x = S.sess, f = S.frame;
  const human = x.commander === "human";
  const pending = f && f.approvals.some((a) => a.status === "pending");
  if (x.playing && !x.inflight && f && !f.finished && !(human && pending) && Date.now() - (x.lastStep || 0) > 900) {
    x.turns = Math.min(f.total_turns, (f.turn || 0) + 1); x.lastStep = Date.now(); x.dirty = true;
  }
  if (!x.dirty || x.inflight) return null;
  x.dirty = false; x.inflight = true;
  const thinking = x.strategy === "ai" && f && x.turns > f.turn;
  if (thinking) { $("#btn-play").textContent = x.playing ? "⏸ Pause (thinking…)" : "Thinking…"; $("#btn-step").disabled = true; }
  try {
    const d = await api("/api/session", { nonce: x.nonce, seed: x.seed, strategy: x.strategy, commander: x.commander, turns: x.turns,
      actions: x.actions, ai_log: x.ai_log, since_message: S.live.messages.length, since_event: S.live.events.length,
      since_trace: S.live.trace.length });
    Object.assign(x.ai_log, d.ai_log || {});  // the AI's output per turn: sent back so any server can rebuild the run
    if (d.frame.turn < x.turns && !x.playing) x.turns = d.frame.turn;
    if (d.frame.finished) x.playing = false;
    d.playing = x.playing;
    return d;
  } finally { x.inflight = false; }
}
function sessionAct(change) { if (!S.sess) throw new Error("Start a run first."); change(S.sess); S.sess.dirty = true; return poll(); }

async function poll() {
  if (S.mode !== "live") return;
  try {
    let d;
    if (hosted()) {
      if (!S.sess) { render(); return; }
      d = await sessionState();
      if (!d) return;
    } else d = await api(`/api/state?since_message=${S.live.messages.length}&since_event=${S.live.events.length}&since_trace=${S.live.trace.length}`);
    S.live.playing = d.playing; S.live.busy = d.busy; S.live.error = d.error; S.live.run = d.run; S.live.result = d.result;
    if (S.config) S.config.calls_today = d.calls_today;
    if (d.run) {
      if (S.live.runId !== d.run.id) {
        const fresh = hosted() && S.live.messages.length === 0;  // hosted: this response already starts from zero
        S.live = { ...S.live, runId: d.run.id, messages: [], events: [], trace: [] }; S.seenMsgs.clear();
        if (!fresh) return poll();
      }
      S.live.messages.push(...d.messages); S.live.events.push(...d.events); S.live.trace.push(...d.trace);
      S.frame = d.frame; S.messages = S.live.messages; S.events = S.live.events; S.trace = S.live.trace;
      if (d.saved && S.live.savedShown !== d.saved) { S.live.savedShown = d.saved; loadReplayList(); }
    }
    $("#btn-play").disabled = !d.run || (d.frame && d.frame.finished);
    $("#btn-step").disabled = !d.run || d.busy || (d.frame && d.frame.finished) || d.playing;
    $("#btn-play").textContent = d.playing ? (d.busy ? "⏸ Pause (thinking…)" : "⏸ Pause") : "▶ Play";
    render();
  } catch (e) { banner("Server not reachable: " + e.message, true); }
}

// ---------------------------------------------------------------- replay
async function loadReplayList() {
  const runs = await api("/api/runs");
  const sel = $("#replays"), cur = sel.value;
  sel.innerHTML = `<option value="">Live</option>` + runs.map((r) => `<option value="${esc(r.id)}">${r.origin === "demo" ? "★ " : ""}${esc(r.id)}</option>`).join("");
  sel.value = runs.some((r) => r.id === cur) ? cur : "";
}

async function startReplay(id) {
  stopReplayTimer();
  if (!id) { S.mode = "live"; document.body.classList.remove("replaying"); $("#scrubber").classList.add("hidden"); $("#live-controls").classList.remove("hidden"); S.frame = null; poll(); return; }
  banner("Loading replay…");
  S.replay = await api(`/api/runs/${encodeURIComponent(id)}`);
  S.mode = "replay";
  document.body.classList.add("replaying");
  $("#scrubber").classList.remove("hidden");
  $("#live-controls").classList.add("hidden");
  const rng = $("#rp-range");
  rng.max = S.replay.frames.length - 1;
  showFrame(S.replay.frames.length - 1);
}

function showFrame(i) {
  const R = S.replay, f = R.frames[i];
  S.rpIndex = i;
  $("#rp-range").value = i;
  $("#rp-label").textContent = `${f.time} · ${R.strategy_label}${R.model ? " (" + R.model + ")" : ""} · flood ${R.seed}`;
  S.frame = f;
  S.messages = R.messages.filter((m) => m.t <= f.t);
  S.events = R.events.filter((e) => e.t <= f.t);
  S.trace = R.trace.filter((e) => e.t <= f.t);
  render();
}

function stopReplayTimer() { if (S.rpTimer) clearInterval(S.rpTimer); S.rpTimer = null; $("#rp-play").textContent = "▶"; }

// ---------------------------------------------------------------- map zoom, pan and full screen
const VB = { x: 0, y: 0, w: 960, h: 600 }, MAP_W = 960, MAP_H = 600, MAX_ZOOM = 5;
function setView(x, y, w) {
  w = Math.max(MAP_W / MAX_ZOOM, Math.min(MAP_W, w));
  const h = w * MAP_H / MAP_W;
  VB.w = w; VB.h = h;
  VB.x = Math.max(0, Math.min(MAP_W - w, x)); VB.y = Math.max(0, Math.min(MAP_H - h, y));
  $("#map").setAttribute("viewBox", `${VB.x.toFixed(1)} ${VB.y.toFixed(1)} ${VB.w.toFixed(1)} ${VB.h.toFixed(1)}`);
  rescaleMarkers();
  const z = MAP_W / w, zl = $("#zoom-level");
  zl.textContent = `${z.toFixed(1)}×`; zl.classList.toggle("hidden", z < 1.05);
}
function rescaleMarkers() {
  // Pins, icons and labels grow only a little when zooming in (like a real map), so the city opens up around them.
  const k = Math.pow(MAP_W / VB.w, -0.75);
  for (const el of document.querySelectorAll("#map [data-mk]")) {
    if (k > 0.99) { el.removeAttribute("transform"); continue; }
    const [x, y] = el.dataset.mk.split(",").map(Number);
    el.setAttribute("transform", `translate(${x} ${y}) scale(${k.toFixed(3)}) translate(${-x} ${-y})`);
  }
}
function svgPoint(clientX, clientY) {  // screen -> map coordinates
  const svg = $("#map"), pt = svg.createSVGPoint();
  pt.x = clientX; pt.y = clientY;
  return pt.matrixTransform(svg.getScreenCTM().inverse());
}
function zoomAt(factor, mx, my) {  // factor > 1 zooms in, keeping the map point (mx, my) under the cursor
  const nw = Math.max(MAP_W / MAX_ZOOM, Math.min(MAP_W, VB.w / factor)), k = nw / VB.w;
  setView(mx - (mx - VB.x) * k, my - (my - VB.y) * k, nw);
}
function zoomCenter(factor) { zoomAt(factor, VB.x + VB.w / 2, VB.y + VB.h / 2); }
function focusOn(x, y, zoom = 2.5) {  // centre the map on a map point
  const w = MAP_W / zoom; setView(x - w / 2, y - w * MAP_H / MAP_W / 2, w);
}
function toggleFullscreen() {
  const el = $(".mapwrap");
  if (document.fullscreenElement) document.exitFullscreen();
  else if (el.requestFullscreen) el.requestFullscreen().catch((e) => banner(`Full screen not available: ${e.message}`, true));
  else banner("Full screen is not supported in this browser.", true);
}
function bindMapZoom() {
  const svg = $("#map");
  svg.addEventListener("wheel", (e) => {
    e.preventDefault();
    const p = svgPoint(e.clientX, e.clientY);
    zoomAt(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0018)), p.x, p.y);  // ctrlKey = trackpad pinch
  }, { passive: false });
  svg.addEventListener("dblclick", (e) => { if (e.target.closest("[data-case]")) return; const p = svgPoint(e.clientX, e.clientY); zoomAt(1.8, p.x, p.y); });
  // drag to pan, two fingers to pinch; a drag never counts as a click on a case pin
  const ptrs = new Map(); let drag = null, moved = false, pinch = null;
  svg.addEventListener("pointerdown", (e) => {
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (ptrs.size === 1) { drag = { x: e.clientX, y: e.clientY, vx: VB.x, vy: VB.y }; moved = false; }
    if (ptrs.size === 2) {
      const [a, b] = [...ptrs.values()];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), w: VB.w, c: svgPoint((a.x + b.x) / 2, (a.y + b.y) / 2) };
    }
  });
  svg.addEventListener("pointermove", (e) => {
    if (!ptrs.has(e.pointerId)) return;
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch && ptrs.size === 2) {
      const [a, b] = [...ptrs.values()], d = Math.hypot(a.x - b.x, a.y - b.y);
      if (d > 0) { const nw = pinch.w * pinch.d / d, k = nw / VB.w; setView(pinch.c.x - (pinch.c.x - VB.x) * k, pinch.c.y - (pinch.c.y - VB.y) * k, nw); }
      moved = true; return;
    }
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!moved && Math.hypot(dx, dy) < 4) return;
    if (!moved) { moved = true; svg.setPointerCapture(e.pointerId); svg.classList.add("dragging"); }
    const scale = VB.w / svg.getBoundingClientRect().width;
    setView(drag.vx - dx * scale, drag.vy - dy * scale, VB.w);
  });
  const end = (e) => {
    ptrs.delete(e.pointerId);
    if (ptrs.size < 2) pinch = null;
    if (ptrs.size === 0) { drag = null; svg.classList.remove("dragging"); }
  };
  svg.addEventListener("pointerup", end); svg.addEventListener("pointercancel", end);
  svg.addEventListener("click", (e) => { if (moved) { e.stopPropagation(); e.preventDefault(); moved = false; } }, true);
  $("#zoom-in").addEventListener("click", () => zoomCenter(1.6));
  $("#zoom-out").addEventListener("click", () => zoomCenter(1 / 1.6));
  $("#zoom-reset").addEventListener("click", () => setView(0, 0, MAP_W));
  $("#map-full").addEventListener("click", toggleFullscreen);
  document.addEventListener("fullscreenchange", () => {
    const full = !!document.fullscreenElement;
    $("#map-full").textContent = full ? "✕" : "⛶";
    $("#map-full").title = full ? "Exit full screen (Esc)" : "Full screen (F)";
    svg.setAttribute("preserveAspectRatio", full ? "xMidYMid meet" : "xMidYMin meet");
  });
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea, select") || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "f" || e.key === "F") toggleFullscreen();
    else if (e.key === "+" || e.key === "=") zoomCenter(1.6);
    else if (e.key === "-" || e.key === "_") zoomCenter(1 / 1.6);
    else if (e.key === "0") setView(0, 0, MAP_W);
  });
}

// ---------------------------------------------------------------- events
function bind() {
  $("#tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-tab]"); if (!b) return;
    S.tab = b.dataset.tab;
    document.querySelectorAll("#tabs button").forEach((x) => x.classList.toggle("on", x === b));
    document.querySelectorAll(".tab-body").forEach((x) => x.classList.toggle("hidden", x.id !== `tab-${S.tab}`));
    S._resultsAt = 0; render();
  });
  $("#feed-filters").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-f]"); if (!b) return;
    S.feedFilter = b.dataset.f;
    document.querySelectorAll("#feed-filters button").forEach((x) => x.classList.toggle("on", x === b));
    render();
  });
  document.body.addEventListener("click", async (e) => {
    const ap = e.target.closest("[data-ap]");
    if (ap) {
      e.stopPropagation();
      try {
        if (hosted()) await sessionAct((x) => x.actions.push({ at: x.turns, kind: "decide", approval_id: ap.dataset.ap, approve: ap.dataset.ok === "1" }));
        else { await api(`/api/approvals/${ap.dataset.ap}`, { approve: ap.dataset.ok === "1" }); poll(); }
      } catch (err) { banner(err.message, true); }
      return;
    }
    const c = e.target.closest("[data-case]");
    if (c && !c.closest("#map") && VB.w < MAP_W * 0.95 && S.frame) {  // zoomed in: bring the case into view
      const k = S.frame.cases.find((x) => x.id === c.dataset.case);
      if (k) focusOn((k.place.x + 0.5) * CS, (k.place.y + 0.5) * CS, MAP_W / VB.w);
    }
    if (c) { S.selCase = S.selCase === c.dataset.case ? null : c.dataset.case; if (S.tab !== "cases") $('#tabs button[data-tab="cases"]').click(); render(); return; }
    const m = e.target.closest("[data-msg]");
    if (m) { S.selMsg = m.dataset.msg; const cid = S.frame && S.frame.links[m.dataset.msg]; if (cid) S.selCase = cid; render(); }
  });
  $("#inject").addEventListener("submit", async (e) => {
    e.preventDefault();
    const t = $("#inject-text").value.trim(); if (!t) return;
    try {
      if (hosted()) {
        if (t.length < 3 || t.length > 500) throw new Error("Write a message between 3 and 500 characters.");
        if (!S.frame || S.frame.finished) throw new Error("Start a run first.");
        await sessionAct((x) => x.actions.push({ at: x.turns, kind: "inject", text: t }));
        $("#inject-text").value = ""; banner("Sent. It arrives at the control room with the next turn.");
      } else { const r = await api("/api/inject", { text: t }); $("#inject-text").value = ""; banner(`Sent as ${r.id}. ${r.note}`); }
    } catch (err) { banner(err.message, true); }
  });
  $("#god").addEventListener("change", () => { document.body.classList.toggle("god", $("#god").checked); render(); });
  $("#btn-new").addEventListener("click", async () => {
    try {
      if (hosted()) {
        S.sess = { nonce: Math.random().toString(36).slice(2, 12), seed: +$("#seed").value, strategy: $("#strategy").value,
                   commander: $("#commander").value, turns: 0, actions: [], ai_log: {}, playing: false, dirty: true };
        S.live = { ...S.live, runId: null, messages: [], events: [], trace: [] }; S.seenMsgs.clear();
      } else await api("/api/run", { seed: +$("#seed").value, strategy: $("#strategy").value, commander: $("#commander").value });
      S.selCase = null; S.lastLevel = null; poll();
    } catch (err) { banner(err.message, true); }
  });
  $("#btn-play").addEventListener("click", async () => {
    try {
      if (hosted()) await sessionAct((x) => { x.playing = !x.playing; x.lastStep = 0; });
      else { await api("/api/play", { playing: !S.live.playing }); poll(); }
    } catch (err) { banner(err.message, true); }
  });
  $("#btn-step").addEventListener("click", async () => {
    try {
      if (hosted()) await sessionAct((x) => { x.turns = Math.min(S.frame.total_turns, S.frame.turn + 1); });
      else { await api("/api/step", {}); setTimeout(poll, 300); }
    } catch (err) { banner(err.message, true); }
  });
  $("#replays").addEventListener("change", (e) => startReplay(e.target.value).catch((err) => banner(err.message, true)));
  $("#rp-range").addEventListener("input", (e) => { stopReplayTimer(); showFrame(+e.target.value); });
  $("#rp-play").addEventListener("click", () => {
    if (S.rpTimer) return stopReplayTimer();
    if (S.rpIndex >= S.replay.frames.length - 1) showFrame(0);
    $("#rp-play").textContent = "⏸";
    S.rpTimer = setInterval(() => { if (S.rpIndex >= S.replay.frames.length - 1) return stopReplayTimer(); showFrame(S.rpIndex + 1); }, 1100);
  });
}

async function init() {
  [S.city, S.config] = await Promise.all([api("/api/city"), api("/api/config")]);
  $("#seed").innerHTML = [1, 2, 3, 4, 5, 6, 7, 8].map((s) => `<option value="${s}">Flood #${s}</option>`).join("");
  $("#strategy").innerHTML = S.config.strategies.map((s) => `<option value="${s.name}">${esc(s.label)}</option>`).join("");
  buildMap(); paintWater(1.0); bind(); bindMapZoom(); await loadReplayList(); render();
  setInterval(poll, 1000); poll();
}
init();
