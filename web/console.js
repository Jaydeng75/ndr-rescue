const $ = (x) => document.getElementById(x);
const REASONS = {CUSTOMER_NOT_REACHABLE: "Not reachable", ADDRESS_ISSUE: "Address issue", FUTURE_DELIVERY_REQUESTED: "Asked for later", CUSTOMER_REFUSED: "Refused", COD_NOT_READY: "Cash not ready"};
const LANG = {en: "English", hinglish: "Hinglish", hi: "Hindi", ta: "Tamil"};
const STATUS = {open: "Open", desk: "Needs the desk", resolved: "Resolved", closed: "Closed"};
const OUTCOME = {reattempt: "Re-attempt booked", address_update: "Address updated", prepaid: "Switched to prepaid", rto: "Return confirmed", opt_out: "Opted out", close_politely: "Closed politely", no_reply: "No reply", handled_by_desk: "Handled by the desk"};
const EVENT = {NDR_RECEIVED: "Failed delivery received", CONTACTED: "Customer contacted", CUSTOMER_REPLIED: "Customer replied", MODEL_READ: "Read by the language model", PINCODE_CHECKED: "Pincode checked", PINCODE_REJECTED: "Pincode rejected", PROMISE_DECLINED: "Discount or refund declined", WRITE_RETRY: "TMS write repeated", WRITE_WAITING: "TMS write waiting", WRITE_REFUSED: "TMS refused the write", REATTEMPT_BOOKED: "Re-attempt booked in TMS", ADDRESS_UPDATED: "Address updated in TMS", PREPAID_REQUESTED: "Payment link created in TMS", RTO_CONFIRMED: "Return confirmed in TMS", OPTED_OUT: "Customer said STOP", OPT_OUT_SAVED: "Opt-out saved in TMS", CLOSED_POLITELY: "Closed politely", HANDED_TO_DESK: "Handed to the desk", REMINDER_SENT: "Reminder sent", DESK_TOOK_OVER: "Desk took over", RETURNED_TO_AGENT: "Returned to the agent", DESK_MESSAGE: "Desk replied", DESK_BOOKED: "Desk chose a slot", RESOLVED_BY_DESK: "Resolved by the desk", CALL_STARTED: "Voice call started", CALL_ANSWERED: "Call answered", CALL_KEY: "Key pressed", CALL_MISSED: "Call missed", CALL_ENDED: "Call ended", NOT_CONTACTED: "Not contacted"};
let chosen = null, tab = "work", shown = "";

const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter((k) => k != null)); return e; };
const outcomes = (o) => o ? o.split("+").map((x) => OUTCOME[x] || x).join(", ") : "";
const time = (t) => t ? new Date(t).toLocaleString("en-IN", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata"}) : "";

async function api(path, options = {}) {
  if (options.body) options = {...options, headers: {"Content-Type": "application/json"}, body: JSON.stringify(options.body)};
  const r = await fetch("/api/desk/" + path, options);
  if (r.status === 401 && path !== "login") { show(false); throw new Error("Please sign in"); }
  const data = await r.json();
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That did not work");
  return data;
}
function show(inside) { $("login").hidden = inside; $("app").hidden = !inside; }

async function loadList() {
  const p = new URLSearchParams();
  for (const f of ["source", "status", "reason", "lang", "brand", "q"]) if ($(f).value) p.set(f, $(f).value);
  const data = await api("conversations?" + p);
  if ($("brand").options.length === 1) data.brands.forEach((b) => $("brand").append(new Option(b, b)));
  const c = data.counts;
  $("count").textContent = `${data.rows.length} shown. ${c.desk || 0} need the desk, ${c.open || 0} open, ${c.resolved || 0} resolved, ${c.closed || 0} closed.`;
  $("rows").replaceChildren(...data.rows.map((r) => {
    const b = el("button", {className: "row" + (r.id === chosen ? " on" : ""), onclick: () => { chosen = r.id; shown = ""; tick(); }},
      el("span", {className: "top"}, el("b", {textContent: `${r.name}, ${r.city}`}), el("span", {className: "pill " + r.status, textContent: r.controller === "human" && r.status !== "desk" ? "With a person" : STATUS[r.status]})),
      el("span", {className: "small", textContent: [r.brand, REASONS[r.reason] || r.reason, LANG[r.lang], r.source === "simulated" ? "simulated" : r.source === "demo" ? "demo" : null].filter(Boolean).join(" · ")}),
      el("span", {className: "last", textContent: outcomes(r.outcome) || r.handoff_reason || r.last_text || "Not contacted"}));
    return b;
  }));
  if (!data.rows.length) $("rows").append(el("p", {className: "muted empty", textContent: "No conversations match these filters."}));
}

async function act(path, body) {
  try { await api(`conversations/${chosen}/${path}`, {method: "POST", body}); shown = ""; await tick(); return true; }
  catch (e) { const box = $("err"); if (box) box.textContent = e.message; return false; }
}

async function loadDetail() {
  if (!chosen) return;
  const d = await api("conversations/" + chosen), c = d.conversation, s = d.shipment;
  const mark = JSON.stringify([d.messages.length, d.timeline.length, c.status, c.controller, d.writes]);
  if (mark === shown) return;
  const typed = $("say")?.value || "", oldTms = shown && $("tms")?.childNodes.length ? $("tms") : null;
  shown = mark;
  const human = c.controller === "human", stopped = s.opted_out;
  const head = el("div", {className: "head"}, el("div", {}, el("b", {textContent: `${s.name} · ${s.brand}`}), el("p", {className: "small muted", textContent: `${s.awb} · ${LANG[c.lang]}` + (c.handoff_reason && human ? ` · ${c.handoff_reason}` : "")})),
    stopped ? null : el("button", {textContent: "Call customer", onclick: () => act("call")}),
    human ? el("button", {textContent: "Return to agent", onclick: () => act("release")}) : stopped ? null : el("button", {className: "primary", textContent: "Take over", onclick: () => act("takeover")}),
    human || c.status === "desk" ? el("button", {textContent: "Mark resolved", onclick: () => act("resolve")}) : null);
  const log = el("div", {className: "log"}, ...d.messages.map((m) => el("div", {className: "bubble " + m.sender}, el("span", {className: "who", textContent: {customer: s.name, agent: "Agent", desk: "Desk"}[m.sender]}), m.text, el("time", {textContent: time(m.at)}))));
  const talk = el("div", {className: "talk"}, head, log);
  if (human && !stopped) {
    const input = el("input", {id: "say", value: typed, placeholder: "Write to the customer", autocomplete: "off"});
    input.setAttribute("aria-label", "Message to the customer");
    talk.append(el("form", {className: "reply", onsubmit: async (e) => { e.preventDefault(); const text = input.value; input.value = ""; if (!(await act("messages", {text}))) $("say").value = text; }}, input, el("button", {className: "primary", textContent: "Send"})));
    const day = el("select"), slot = el("select", {}, ...["morning", "afternoon", "evening"].map((x) => new Option(x, x)));
    day.setAttribute("aria-label", "Day"); slot.setAttribute("aria-label", "Time");
    for (let i = 0; i < 4; i++) { const t = new Date(Date.now() + 19800000 + i * 86400000); if (t.getUTCDay()) day.append(new Option(t.toLocaleDateString("en-IN", {weekday: "short", day: "numeric", month: "short", timeZone: "UTC"}), t.toISOString().slice(0, 10))); }
    if (s.status !== "RTO_CONFIRMED") talk.append(el("div", {className: "book"}, day, slot, el("button", {textContent: "Book re-attempt", onclick: () => act("plan", {day: day.value, slot: slot.value})})));
  }
  talk.append(el("p", {id: "err", className: "error small", role: "alert"}));
  const facts = [["Status", STATUS[c.status] + (c.outcome ? ": " + outcomes(c.outcome) : "")], ["TMS status", s.status], ["Next attempt", s.next_date ? `${s.next_date}, ${s.next_slot}` : "None"], ["Reason", REASONS[s.reason] || s.reason], ["Remark", s.remark], ["Attempt", s.attempt_no], ["Item", s.item], ["Payment", `${s.payment_mode}, ₹${s.cod_amount}`], ["Phone", s.phone], ["Address", `${s.line1}, ${s.city} ${s.pincode}`]];
  const tms = oldTms || el("div", {id: "tms"});
  const side = el("div", {className: "side"}, el("div", {}, el("h3", {textContent: "Shipment"}), el("dl", {}, ...facts.flatMap(([k, v]) => [el("dt", {textContent: k}), el("dd", {textContent: v ?? ""})]))),
    el("div", {}, el("h3", {textContent: "Timeline"}), el("ul", {className: "line"}, ...d.timeline.map((t) => el("li", {className: /BOOKED|UPDATED|CONFIRMED|SAVED|REQUESTED/.test(t.kind) ? "good" : /RETRY|WAITING|REFUSED|REJECTED|DESK$/.test(t.kind) ? "bad" : ""}, el("b", {textContent: EVENT[t.kind] || t.kind}), t.detail ? el("span", {textContent: (REASONS[t.detail] || t.detail) + " "}) : null, el("span", {className: "muted", textContent: time(t.at)}))))),
    el("div", {}, el("button", {textContent: "Compare with the TMS", onclick: async () => { tms.textContent = "Asking the TMS…"; try { const x = await api(`conversations/${chosen}/tms`); tms.replaceChildren(el("p", {className: "small", textContent: `TMS says ${x.status}`}), el("ul", {className: "line"}, ...(x.timeline || []).map((t) => el("li", {className: "good"}, el("b", {textContent: t.event}), el("span", {textContent: (t.detail || "") + " "}), el("span", {className: "muted", textContent: time(t.at)}))))); } catch (e) { tms.textContent = e.message; } }}), tms));
  $("detail").replaceChildren(talk, side);
  log.scrollTop = log.scrollHeight;
  if (typed) $("say")?.focus();
}

async function loadNumbers() {
  const m = await api("metrics?source=" + $("source").value);
  const stat = (n, t, note) => el("div", {className: "card stat"}, el("b", {textContent: n ?? "–"}), el("span", {textContent: t}), note ? el("p", {className: "small muted", textContent: note}) : null);
  const top = Math.max(1, ...Object.values(m.outcomes));
  $("numbers").replaceChildren(el("h1", {textContent: "Results"}),
    el("p", {className: "muted", textContent: "Most pilot customers here are simulated: they replay the client's sample conversations against real sandbox shipments. The numbers show that the system works, not what real customers will do."}),
    el("div", {className: "stats"}, stat(m.contacted, "Contacted", `${m.replied} replied`), stat(m.resolved, "Resolved", `${m.returned} returned`), stat(m.rescued_pct + "%", "Rescued", `${m.rescued} shipments, ${m.rescued_of_replied_pct}% of those who replied`), stat(m.median_minutes_to_resolve == null ? null : m.median_minutes_to_resolve + " min", "Median time to resolve", "Target: under 120 min"), stat(m.cost_per_rescue_inr == null ? null : "₹" + m.cost_per_rescue_inr, "Cost per rescue", `₹${m.message_cost_inr} messages, ₹${m.model_cost_inr} model. Limit: ₹10`), stat(m.needs_desk, "Need the desk", `${m.pending_writes} TMS writes waiting`)),
    el("div", {className: "card"}, el("h2", {textContent: "Outcomes"}), ...Object.entries(m.outcomes).map(([k, n]) => { const i = el("i"); i.style.width = 100 * n / top + "%"; return el("div", {className: "bar"}, el("span", {textContent: outcomes(k)}), i, el("span", {textContent: n})); })),
    el("p", {className: "small muted", textContent: `Rescued means a re-attempt, a corrected address or an online payment was written to the TMS. ${m.backlog} older open NDRs from before the pilot are loaded but not contacted.`}));
}

async function loadBrands() {
  const data = await api("brands");
  const NAMES = {reattempt: "Book re-attempts", address: "Change address", prepaid: "Switch to prepaid", rto: "Confirm returns"};
  const box = (name, value, label, on) => el("label", {}, el("input", {type: "checkbox", name, value, checked: on}), label);
  $("brands").replaceChildren(el("h1", {textContent: "Brands"}), el("p", {className: "muted", textContent: "What the agent may do for each brand. When something is switched off, the conversation goes to the desk."}), ...Object.entries(data.brands).map(([name, b]) => {
    const note = el("span", {className: "small muted", role: "status"});
    return el("form", {className: "card brand", onsubmit: async (e) => { e.preventDefault(); const f = new FormData(e.target); try { await api("brands/" + encodeURIComponent(name), {method: "PUT", body: {tone: f.get("tone"), actions: f.getAll("actions"), languages: f.getAll("languages"), voice_call: f.has("voice_call")}}); note.textContent = "Saved"; } catch (x) { note.textContent = x.message; } }},
      el("h2", {textContent: name}), el("label", {}, "Tone", el("select", {name: "tone"}, new Option("Warm", "warm", false, b.tone === "warm"), new Option("Formal", "formal", false, b.tone === "formal"))),
      el("fieldset", {}, el("legend", {textContent: "The agent may"}), ...data.actions.map((a) => box("actions", a, NAMES[a], b.actions.includes(a))), box("voice_call", "1", "Call after no reply", b.voice_call)),
      el("fieldset", {}, el("legend", {textContent: "Languages"}), ...data.languages.map((l) => box("languages", l, LANG[l], b.languages.includes(l)))),
      el("div", {}, el("button", {className: "primary", textContent: "Save"}), " ", note));
  }));
}

async function tick() {
  try {
    if (tab === "work") { await loadList(); await loadDetail(); }
    if (tab === "numbers") await loadNumbers();
    const h = await (await fetch("/healthz")).json();
    $("sync").textContent = h.last_sync ? "Feed checked " + time(h.last_sync) : "First feed sync is running";
    show(true);
  } catch (e) { if (!$("app").hidden) $("sync").textContent = e.message; }
}
$("lf").addEventListener("submit", async (e) => { e.preventDefault(); $("le").textContent = ""; try { await api("login", {method: "POST", body: Object.fromEntries(new FormData(e.target))}); show(true); tick(); } catch (x) { $("le").textContent = x.message; } });
$("out").onclick = async () => { await api("logout", {method: "POST"}); chosen = null; show(false); };
document.querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => { tab = b.dataset.tab; document.querySelectorAll("[data-tab]").forEach((x) => { x.classList.toggle("on", x === b); $(x.dataset.tab).hidden = x !== b; }); tab === "brands" ? loadBrands() : tick(); });
for (const f of ["source", "status", "reason", "lang", "brand", "q"]) $(f).addEventListener("input", tick);
for (const [k, v] of Object.entries(REASONS)) $("reason").append(new Option(v, k));
show(false); tick(); setInterval(() => { if (!$("app").hidden && !document.hidden) tick(); }, 3000);
