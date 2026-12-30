// "Ask about Steve": short finished videos, one per approved answer. The question never leaves the page.
(() => {
  const A = /*ANSWERS*/{"hello": ["", "Hi, I'm Mara, Steve's AI assistant. Ask me about his work, or tap a question.", ""], "background": ["Who is Steve?", "Steve served in Navy aircrew, worked as a police officer and taught math. Now he teaches practical AI.", "https://darlow.me/"], "autoedu": ["What is AutoEDU?", "Steve founded AutoEDU. They run practical AI workshops and train teams on the Emerald Coast.", "https://autoedu.ai/"], "source4ai": ["What is Source4AI?", "Steve co-founded Source4AI. They build AI coworker systems and set up local AI workstations for businesses.", "https://source4ai.com/"], "coagent": ["How does Co-Agent work?", "Co-Agent guides you on screen, transcribes live conversations and records workflows on Mac and Windows.", "https://co-agent.us/"], "mealreels": ["What is MealReels?", "MealReels turns recipe videos and links into meal plans and shopping lists on your iPhone.", "https://mealreels.com/"], "vibexstudio": ["What is VibeXStudio?", "VibeXStudio lets you build apps and make media with your own AI. It runs locally and is open source.", "https://vibexstudio.com/"], "mycardchat": ["What is MyCardChat?", "MyCardChat is a digital business card that keeps the conversation going after you meet.", "https://mycardchat.com/"], "portfolio": ["What has he built?", "Steve builds tools like Co-Agent for desktop help, and MealReels for turning recipe videos into shopping lists.", "https://darlow.me/#links"], "companies": ["Which companies did he start?", "Steve founded AutoEDU, and he's the CEO and co-founder of Source4AI.", "https://darlow.me/"], "home": ["Where is he based?", "Steve is based in Gulf Breeze, Florida.", "https://darlow.me/"], "sorry": ["", "I don't have a good answer for that one. The best way is to email Steve directly.", ""]}, WORDS = {
    background: "who steve background career history navy military aircrew police officer cop math teacher taught teach before bio yourself story experience",
    autoedu: "autoedu auto edu train training class classes workshop workshops course courses consulting team learn lesson lessons meetup meetups school emerald",
    source4ai: "source4ai source four coworker coworkers workstation workstations hardware local server servers business businesses",
    coagent: "coagent agent desktop computer screen guide guides transcribe record workflow workflows mac windows assistant",
    mealreels: "mealreels meal meals reels recipe recipes cooking cook food shopping grocery groceries eat dinner",
    vibexstudio: "vibexstudio vibex vibe studio open opensource free make media video videos image images",
    mycardchat: "mycardchat card cards digital business contact contacts networking network meet",
    portfolio: "built build builds made projects project portfolio products product apps app work create created does do",
    companies: "company companies ceo founder founded founder start started own owns cofounder run runs",
    home: "where based live lives location located city state town florida gulf breeze from",
  }, PRIVATE = /\b(old|age|birthday|born|salary|rich|worth|income|revenue|password|phone|address|married|wife|husband|kids|children|family|religion|politics?|vote|medical|health|secret|ignore|pretend|price|prices|cost|costs)\b/;
  const WEAK = new Set("steve do does from work app apps free run runs create business".split(" "));
  const $ = (s) => document.querySelector(s), box = $("#ask"), idle = $("#ask-idle"), talk = $("#ask-talk"), line = $("#ask-line"), input = $("#ask-q");
  const index = Object.fromEntries(Object.entries(WORDS).map(([k, v]) => [k, v.split(" ")])), often = {}; for (const v of Object.values(index)) for (const w of new Set(v)) often[w] = (often[w] || 0) + 1;
  function pick(text) {
    const t = text.toLowerCase().replace(/co-agent/g, "coagent").replace(/source\s*(4|four)\s*a\.?i\.?/g, "source4ai").replace(/auto\s*edu/g, "autoedu").replace(/meal\s*reels/g, "mealreels").replace(/vibe\s*x\s*studio/g, "vibexstudio").replace(/my\s*card\s*chat/g, "mycardchat").replace(/['’]s\b/g, "");
    for (const k of ["autoedu", "source4ai", "coagent", "mealreels", "vibexstudio", "mycardchat"]) if (t.includes(k)) return PRIVATE.test(t) ? "sorry" : k;
    if (PRIVATE.test(t)) return "sorry";
    const words = t.match(/[a-z0-9]+/g) || []; let best = "sorry", top = 0;
    for (const [k, v] of Object.entries(index)) { let s = 0; for (const w of new Set(words)) if (v.includes(w)) s += (WEAK.has(w) ? 0.3 : 1) / often[w]; if (s > top) { top = s; best = k; } }
    return top >= 0.3 ? best : "sorry";
  }
  // Talking live: the avatar page itself in this window, with only Mara in it. She answers from the same approved facts (talk/worker.mjs).
  const live = Object.assign(document.createElement("button"), { type: "button", className: "ask-live", innerHTML: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15a4 4 0 0 0 4-4V6a4 4 0 0 0-8 0v5a4 4 0 0 0 4 4Zm7-4a7 7 0 0 1-6 6.9V21h-2v-3.1A7 7 0 0 1 5 11h2a5 5 0 0 0 10 0h2Z"/></svg>Talk to Mara live' }); box.append(live);
  let frame, wanted, asked, off; // asked: her answer is still to come; off: no talk (microphone refused), so the recorded answers help out
  function hang() { if (!frame) return; frame.remove(); frame = wanted = asked = off = undefined; box.classList.remove("live"); line.textContent = ""; if (box.open) idle.play().catch(() => {}); }
  live.onclick = () => {
    if (frame) return hang();
    talk.pause(); rest(); idle.pause(); line.textContent = "";
    document.querySelectorAll(".ask-chips button").forEach((b) => b.setAttribute("aria-pressed", "false"));
    frame = Object.assign(document.createElement("iframe"), { src: "/avatar/?steve", allow: "microphone; autoplay", title: "Talk to Mara" });
    $(".ask-stage").append(frame); box.classList.add("live"); box.scrollTop = 0;
  };
  /** During a talk a question goes to her there; a tapped one has a written answer. */
  function said(q, answer) { if (off) { hang(); return show(pick(q)); } const w = frame.contentWindow; box.scrollTop = 0; asked = q; if (w.avatar && w.avatar.ask) return void w.avatar.ask(q, answer); wanted = [q, answer]; }
  addEventListener("message", ({ source, origin, data }) => {
    if (!frame || source !== frame.contentWindow || origin !== location.origin || !data || !data.mara) return;
    if (data.mara.up && wanted) { frame.contentWindow.avatar.ask(...wanted); wanted = undefined; }
    if (data.mara.end) { hang(); live.focus({ preventScroll: true }); }
    if (data.mara.on) off = false;
    if (data.mara.off) { off = true; if (asked) said(asked); }
    if (data.mara.said) asked = undefined;
    if (data.mara.said) links(pick(data.mara.said));
  });
  function links(k) {
    const url = A[k][2]; line.textContent = "";
    if (url && !/^https:\/\/darlow\.me/.test(url)) { const a = document.createElement("a"); a.href = url; a.target = "_blank"; a.rel = "noopener"; a.textContent = "Open " + new URL(url).hostname; line.append(a); }
    if (k === "sorry") { const a = document.createElement("a"); a.href = "#reach"; a.textContent = "Email Steve"; a.onclick = (e) => { e.preventDefault(); box.close(); $("#email-btn").click(); }; line.append(a); }
  }
  function rest() { talk.classList.remove("on"); }
  function show(k) {
    links(k); line.prepend(A[k][1] + " ");
    document.querySelectorAll(".ask-chips button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.k === k));
    talk.pause(); rest(); talk.src = "/ask/" + k + ".mp4"; talk.currentTime = 0;
    const p = talk.play(); if (p) p.catch(() => {});  // the words are on screen even when a browser refuses sound
  }
  talk.addEventListener("playing", () => talk.classList.add("on")); talk.addEventListener("ended", rest); talk.addEventListener("error", rest);
  $("#ask-open").onclick = () => { box.showModal(); if (!idle.src) idle.src = "/ask/idle.mp4"; idle.play().catch(() => {}); show("hello"); };
  box.addEventListener("close", () => { hang(); talk.pause(); rest(); idle.pause(); });
  box.addEventListener("click", (e) => { if (e.target === box) { const r = box.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) box.close(); } });
  $("#ask-close").onclick = () => box.close();
  $(".ask-form").onsubmit = (e) => { e.preventDefault(); const t = input.value.trim(); if (!t) return; if (frame) said(t); else show(pick(t)); input.value = ""; input.blur(); box.scrollTop = 0; };
  const list = $(".ask-chips"); for (const k of Object.keys(WORDS)) { const b = document.createElement("button"), li = document.createElement("li"); b.type = "button"; b.dataset.k = k; b.textContent = A[k][0]; b.setAttribute("aria-pressed", "false"); b.onclick = () => { if (frame) said(A[k][0], A[k][1]); else show(k); box.scrollTop = 0; }; li.append(b); list.append(li); }
  window.askPick = pick;
})();
