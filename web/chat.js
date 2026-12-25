const id = location.pathname.split("/").pop(), api = "/api/chat/" + id;
const $ = (x) => document.getElementById(x);
let last = 0, phone = "idle", busy = false;

function bubble(m) {
  const b = document.createElement("div"), t = document.createElement("time");
  b.className = "bubble " + m.sender;
  if (m.sender === "desk") { const w = document.createElement("span"); w.className = "who"; w.textContent = "Dellivery team member"; b.append(w); }
  b.append(m.text);
  t.textContent = new Date(m.at).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
  b.append(t); $("log").append(b);
}

async function refresh() {
  if (busy) return;
  busy = true;
  try {
    const r = await fetch(`${api}?after=${last}`);
    if (r.status === 404) { $("note").textContent = "This chat does not exist."; $("f").hidden = true; clearInterval(timer); return; }
    const data = await r.json();
    for (const m of data.messages) { bubble(m); last = m.id; }
    if (data.messages.length) $("log").scrollTop = $("log").scrollHeight;
    document.title = "Dellivery, your " + data.brand + " order";
    $("sub").textContent = data.with_person ? "You are talking to our team" : "Delivery assistant for your " + data.brand + " order";
    if (data.opted_out) { $("note").textContent = "You have stopped messages for this order."; }
    if (data.call === "ringing" && phone === "idle") showRing();
    if (data.call === "missed" && phone === "ringing") closeCall();
  } catch { $("note").textContent = "No connection. Trying again…"; } finally { busy = false; }
}

$("f").addEventListener("submit", async (event) => {
  event.preventDefault();
  const text = $("t").value.trim();
  if (!text) return;
  $("t").value = ""; $("note").textContent = "Dellivery is typing…";
  const r = await fetch(api, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({text})}).catch(() => null);
  $("note").textContent = "";
  if (!r || !r.ok) { $("t").value = text; $("note").textContent = r && r.status === 429 ? "Too many messages, please wait a moment." : "Not sent. Please try again."; }
  refresh();
});

/* The voice call. The browser reads the text aloud with a voice installed on the device, so nothing is
   sent to a speech service. Without a voice for the language, the text on the screen is the fallback. */
function speak(text, lang) {
  if (!("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const code = {en: "en", hinglish: "hi", hi: "hi", ta: "ta"}[lang];
  const voice = speechSynthesis.getVoices().find((v) => v.localService && v.lang.toLowerCase().startsWith(code));
  if (!voice) return;
  const u = new SpeechSynthesisUtterance(text); u.voice = voice; u.lang = voice.lang; u.rate = 0.95;
  speechSynthesis.speak(u);
}
function showRing() { phone = "ringing"; $("said").textContent = "Incoming call…"; $("ring").hidden = false; $("ring").style.display = ""; $("talk").hidden = true; $("call").hidden = false; $("call").querySelector(".answer").focus(); }
function closeCall() { phone = "idle"; $("call").hidden = true; if ("speechSynthesis" in window) speechSynthesis.cancel(); }
async function act(action) {
  const r = await fetch(api + "/call", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({action})});
  if (!r.ok || action === "hangup") { closeCall(); return refresh(); }
  const data = await r.json();
  phone = "talking"; $("ring").hidden = true; $("talk").hidden = false; $("said").textContent = data.say; speak(data.say, data.lang);
  if (data.over) setTimeout(() => { closeCall(); refresh(); }, 7000);
}
for (const k of "1234567890") { const b = document.createElement("button"); b.textContent = k; b.dataset.a = k; $("keys").append(b); }
$("call").addEventListener("click", (e) => { if (e.target.dataset.a) act(e.target.dataset.a); });
if ("speechSynthesis" in window) speechSynthesis.getVoices();

refresh();
const timer = setInterval(() => { if (!document.hidden) refresh(); }, 2000);
