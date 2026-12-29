"use strict";
const $ = (id) => document.getElementById(id);
const TOKEN = document.querySelector("meta[name=maskdata]").content;
const ROLE = { Hasta: "hasta", Doktor: "doktor", "Hasta Yakını": "yakin", "Sağlık Çalışanı": "saglik", Kişi: "kisi", Patient: "hasta", Doctor: "doktor", Relative: "yakin", Staff: "saglik", Person: "kisi" };
let state = null, jobs = [], cur = null, view = "found", drag = null;

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const colour = (s) => s.suspect ? "r-supheli" : "r-" + (s.kind === "PERSON" ? ROLE[s.label.replace(/ \d+$/, "")] || "kisi" : "veri");
const key = (s) => s.start + "-" + s.end;
const isOff = (s) => cur.off.has(key(s));

const calm = () => matchMedia("(prefers-reduced-motion:reduce)").matches;
const typing = () => /INPUT|TEXTAREA/.test(document.activeElement?.tagName) && !/checkbox|file/.test(document.activeElement.type);

/* Alttaki siyah bant: ne olduğunu söyler, gerekiyorsa geri aldırır. */
let toastTimer = 0;
function say(text, label, act) {
  clearTimeout(toastTimer);
  const t = $("toast"); t.hidden = true; void t.offsetWidth;
  $("toast-text").textContent = text; $("toast-act").hidden = !act; $("toast-act").textContent = label || "";
  $("toast-act").onclick = () => { t.hidden = true; act(); };
  t.hidden = false; toastTimer = setTimeout(() => { t.hidden = true; }, act ? 7000 : 4000);
}
function saveFile(blob, name) { const a = el("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 30000); }
const fileName = (r) => decodeURIComponent(r.headers.get("Content-Disposition").split("''")[1]);

function fail(msg) { $("error").textContent = msg || ""; $("error").hidden = !msg; }

async function api(path, opt = {}) {
  const headers = { "X-Maskdata": TOKEN };
  if (opt.json) { headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(opt.json); }
  let r;
  try { r = await fetch("/api/" + path, { method: opt.method || (opt.body ? "POST" : "GET"), headers, body: opt.body }); }
  catch { throw new Error("Uygulamaya ulaşılamıyor. Maskingmydata'yı yeniden açın."); }
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    // Sayfa yeni, arkada çalışan uygulama eski: güncellemeden sonra yeniden başlatılmamış.
    if (r.status === 404 && d.detail === "Not Found") throw new Error("Uygulama güncellendi ama eski hali hâlâ açık. Terminal penceresini kapatıp Maskingmydata'yı yeniden açın.");
    throw new Error(typeof d.detail === "string" ? d.detail : "İşlem tamamlanamadı. Yeniden deneyin.");
  }
  return opt.blob ? r : r.json();
}

/* ---------- belge açma ---------- */
let runs = 0;
async function openFiles(list) {
  if (!list.length || !$("busy").hidden) return;
  fail(""); $("toast").hidden = true;
  $("busy").classList.toggle("fast", runs > 0);
  const bad = [];
  let since = performance.now();
  for (const [i, f] of [...list].entries()) {
    $("busy-text").textContent = list.length > 1 ? `${i + 1} / ${list.length}: ${f.name} okunuyor` : `${f.name} okunuyor`;
    $("busy").hidden = false;
    let password = "";
    for (;;) {
      const body = new FormData();
      body.append("file", f); body.append("password", password);
      try {
        const d = await api("open", { body });
        jobs.push(cur = { ...d, off: new Set(), extra: [], dismissed: new Set(), undo: [], zoom: 1, at: 0, had: d.suspects.length > 0 });
        break;
      } catch (e) {
        if (e.message.includes("parola korumalı. Doğru")) {
          $("busy").hidden = true; password = await askPassword(f.name, !!password); $("busy").hidden = false; since = performance.now();
          if (password) continue;
        }
        bad.push(`${f.name}: ${e.message}`); break;
      }
    }
  }
  // Küçük dosya anında okunur; makineden maskeli sayfanın çıktığı görülsün.
  const left = (runs++ ? 1000 : 2200) - (performance.now() - since);
  if (bad.length < list.length && left > 0 && !calm()) await new Promise((ok) => setTimeout(ok, left));
  $("busy").hidden = true;
  if (bad.length) fail(bad.join(" "));
  render();
  window.rain?.();
}
function askPassword(name, wrong) {
  $("pw-title").textContent = wrong ? "Parola tutmadı, yeniden deneyin" : `${name} parola korumalı`;
  $("pw-input").value = ""; $("pw").returnValue = ""; $("pw").showModal();
  return new Promise((ok) => $("pw").addEventListener("close", () => ok($("pw").returnValue === "ok" ? $("pw-input").value : ""), { once: true }));
}
$("pick").onclick = () => $("file").click();
$("file").onchange = (e) => { openFiles([...e.target.files]); e.target.value = ""; };
let depth = 0;
const inBatch = () => !$("batch-view").hidden, inStudio = () => !$("studio-view").hidden, inRecords = () => !$("records-view").hidden;
function dragState(on) {
  const open = inRecords() || (inBatch() ? !$("ba-work").hidden : inStudio() ? !!st : !!cur);
  $("ba-drop").classList.toggle("over", on); $("ba-title").textContent = on ? "Şimdi bırakın" : "Toplu maskeleme";
  $("veil").hidden = !on || !open; $("veil").firstElementChild.textContent = inRecords() ? "Bırakın, kaydı bulunsun" : inBatch() ? "Bırakın, listeye eklensin" : inStudio() ? "Bırakın, bu belge açılsın" : "Bırakın, belgelerin yanına eklensin";
  $("drop").classList.toggle("over", on); $("st-drop").classList.toggle("over", on);
  $("drop-title").textContent = on ? "Şimdi bırakın" : "Belgeyi buraya bırakın"; $("st-title").textContent = on ? "Şimdi bırakın" : "Elle maskeleme";
}
const take = (files) => { if (!files.length) return; inRecords() ? findRecord(files[0]) : inBatch() ? addBatch(files) : inStudio() ? openStudio(files[0]) : openFiles(files); };
const carries = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
addEventListener("dragenter", (e) => { e.preventDefault(); if (carries(e) && !depth++) dragState(true); });
addEventListener("dragleave", (e) => { if (carries(e) && --depth <= 0) { depth = 0; dragState(false); } });
addEventListener("dragover", (e) => e.preventDefault());
addEventListener("drop", (e) => { e.preventDefault(); depth = 0; dragState(false); inBatch() ? dropBatch(e.dataTransfer) : take([...e.dataTransfer.files]); });
addEventListener("paste", (e) => { const files = [...(e.clipboardData?.files || [])]; if (files.length && !typing() && !document.querySelector("dialog[open]")) { e.preventDefault(); take(files); } });

/* ---------- belge ekranı ---------- */
let shown = null;
function render() {
  if (shown !== cur) { shown = cur; $("toast").hidden = true; }   // "Geri al" yalnızca kendi belgesine ait
  $("start").hidden = !!cur; $("work").hidden = !cur;
  if (!cur) return;
  const tabs = jobs.map((j) => {
    const b = el("button", "", j.name), n = asks(j).length; b.type = "button"; b.setAttribute("role", "tab"); b.setAttribute("aria-selected", j === cur); b.title = j.name;
    if (j.saved) b.append(el("small", "", "indirildi")); else if (n) b.append(el("small", "ask", `${n} yere bakın`));
    b.onclick = () => { cur = j; render(); }; return b;
  });
  const add = el("button", "", "Belge ekle"); add.type = "button"; add.onclick = () => $("file").click();
  const shut = el("button", "", "Bu belgeyi kapat"); shut.type = "button"; shut.onclick = closeJob;
  $("files").replaceChildren(...tabs, add, shut);
  drawDesk(); drawPanel(); drawRail();
  if (!cur.seen) { cur.seen = true; sweep(); }
}
async function closeJob() {
  const j = cur; jobs = jobs.filter((x) => x !== j); cur = jobs.at(-1) || null; render();
  api("job/" + j.id, { method: "DELETE" }).catch(() => {});
}

function drawDesk() {
  const desk = $("desk"), top = desk.dataset.id === cur.id ? desk.scrollTop : 0;
  desk.dataset.id = cur.id;
  desk.style.setProperty("--zoom", cur.zoom); $("zoom").textContent = `%${Math.round(cur.zoom * 100)}`;
  const shut = new Set(cur.spans.filter((s) => !isOff(s)).map(key)), was = cur.shut || shut; cur.shut = shut;
  const fresh = (s) => shut.has(key(s)) && !was.has(key(s)) ? " fresh" : "";
  desk.classList.toggle("result", view === "result"); desk.classList.toggle("named", $("labels").checked);
  $("fake-row").hidden = !cur.table || cur.sql; $("fake-note").hidden = !cur.sql;
  if (cur.visual) {
    if (!cur.nodes) cur.nodes = cur.pages.map((p, n) => {
      const d = el("div", "page"), img = el("img");
      img.width = p.w; img.height = p.h; img.alt = `${cur.name}, sayfa ${n + 1}`; img.loading = "lazy"; img.draggable = false; img.src = `/api/page/${cur.id}/${n}`;
      d.append(img); d.dataset.n = n; return d;
    });
    cur.nodes.forEach((d) => d.querySelectorAll(".hit").forEach((h) => h.remove()));
    const place = (r, cls, name, act) => {
      const b = el("button", "hit " + cls); b.type = "button"; b.title = name; b.setAttribute("aria-label", name); b.append(el("span", "", name.split(":")[0]));
      Object.assign(b.style, { left: r[1] * 100 + "%", top: r[2] * 100 + "%", width: (r[3] - r[1]) * 100 + "%", height: (r[4] - r[2]) * 100 + "%" });
      b.onclick = act; cur.nodes[r[0]].append(b); return b;
    };
    for (const s of all()) for (const r of s.rects) place(r, colour(s) + (isOff(s) ? " off" : "") + fresh(s), s.suspect ? "Emin değil: " + s.text : s.label + ": " + s.text, () => toggle(s)).dataset.k = key(s);
    for (const r of cur.code_rects) place(r.slice(0, 5), "r-veri", r[5], () => {});
    cur.extra.forEach((r, i) => place(r, "r-kisi", "Kapatıldı: elle çizildi, kaldırmak için tıklayın", () => { snap(); cur.extra.splice(i, 1); refresh(); say("Çizdiğiniz kutu kaldırıldı", "Geri al", undo); }));
    // Bantlar okuma sırasıyla çekilsin.
    for (const d of cur.nodes) [...d.querySelectorAll(".hit")].sort((a, b) => parseFloat(a.style.top) - parseFloat(b.style.top) || parseFloat(a.style.left) - parseFloat(b.style.left)).forEach((h, i, l) => h.style.setProperty("--d", wait(i, l.length)));
    if (desk.firstChild !== cur.nodes[0]) desk.replaceChildren(...cur.nodes);
  } else {
    const box = el("div", "plaintext"); let p = 0;
    for (const s of all().sort((a, b) => a.start - b.start)) {
      if (s.start < p) continue;
      box.append(cur.text.slice(p, s.start));
      const hide = view === "result" && !isOff(s) && !s.suspect;
      const m = el("mark", colour(s) + (isOff(s) ? " off" : "") + fresh(s), hide ? ($("labels").checked ? s.label : "██████") : s.text);
      m.title = s.suspect ? "Emin değil" : s.label; m.dataset.k = key(s); m.onclick = () => toggle(s); box.append(m); p = s.end;
    }
    box.append(cur.text.slice(p)); desk.replaceChildren(box);
    box.querySelectorAll("mark").forEach((m, i, l) => { m.style.setProperty("--d", wait(i, l.length)); m.classList.toggle("wrap", m.getClientRects().length > 1); });
  }
  desk.scrollTop = top;
}
const looks = () => cur.suspects.filter((s) => !cur.dismissed.has(s.text));
const all = () => [...cur.spans, ...looks()];
const refresh = () => { render(); };
const asks = (j) => [...new Set(j.suspects.filter((s) => !j.dismissed.has(s.text)).map((s) => s.text))];
const wait = (i, n) => Math.round(i * Math.min(60, 800 / n)) + "ms";
function sweep() {
  const d = $("desk"); d.classList.remove("sweep"); void d.offsetWidth; d.classList.add("sweep");
  clearTimeout(sweep.t); sweep.t = setTimeout(() => d.classList.remove("sweep"), 1300);
}

/* Her değişiklikten önce çağrılır; geri al bu listeye döner. */
function snap(server = false, j = cur) { j.undo.push({ off: [...j.off], extra: [...j.extra], dismissed: [...j.dismissed], server }); j.saved = false; }
async function undo() {
  const j = cur, u = j?.undo.at(-1);
  if (!u || j.wait) return;
  if (u.server) {
    j.wait = true;
    try { Object.assign(j, await api(`term/${j.id}/undo`, { method: "POST" })); } catch (e) { fail(e.message); return; } finally { j.wait = false; }
  }
  j.undo.pop(); Object.assign(j, { off: new Set(u.off), extra: u.extra, dismissed: new Set(u.dismissed), saved: false });
  $("toast").hidden = true; if (j === cur) refresh();
}
function toggle(s) {
  if (s.suspect) { cur.at = Math.max(0, asks(cur).indexOf(s.text)); drawPanel(); flash([s]); return; }
  setOff([s], !isOff(s));
}
function setOff(list, off) {
  snap(); list.forEach((s) => off ? cur.off.add(key(s)) : cur.off.delete(key(s))); refresh();
  say(`${list[0].label} ${off ? "açık bırakıldı" : "yeniden kapatıldı"}${list.length > 1 ? `, ${list.length} yerde` : ""}`, "Geri al", undo);
}
function flash(list) {
  const nodes = list.flatMap((s) => [...$("desk").querySelectorAll(`[data-k="${key(s)}"]`)]);
  document.querySelectorAll(".now").forEach((n) => n.classList.remove("now"));
  nodes.forEach((n) => n.classList.add("now"));
  nodes[0]?.scrollIntoView({ block: "center", behavior: calm() ? "auto" : "smooth" });
}

/* ---------- sayfa şeridi ---------- */
function drawRail() {
  const rail = $("rail"); rail.hidden = !cur.visual || cur.pages.length < 2;
  if (rail.hidden) return;
  const marks = cur.pages.map(() => []), ask = cur.pages.map(() => 0);
  const put = (r, cls) => { const i = el("i", cls); Object.assign(i.style, { left: r[1] * 100 + "%", top: r[2] * 100 + "%", width: (r[3] - r[1]) * 100 + "%", height: (r[4] - r[2]) * 100 + "%" }); marks[r[0]].push(i); };
  for (const s of all()) if (!isOff(s)) for (const r of s.rects) { put(r, s.suspect ? "ask" : ""); if (s.suspect) ask[r[0]]++; }
  for (const r of [...cur.code_rects, ...cur.extra]) put(r, "");
  const at = rail.dataset.id === cur.id ? rail.scrollTop : 0; rail.dataset.id = cur.id;
  rail.replaceChildren(...cur.pages.map((p, n) => {
    const b = el("button"), leaf = el("span", "leaf"); b.type = "button";
    leaf.style.aspectRatio = `${p.w} / ${p.h}`; leaf.append(...marks[n]); b.append(leaf, el("small", ask[n] ? "ask" : "", n + 1));
    b.setAttribute("aria-label", `Sayfa ${n + 1}, ${marks[n].length - ask[n]} alan kapalı` + (ask[n] ? `, ${ask[n]} yere bakın` : ""));
    b.onclick = () => cur.nodes[n].scrollIntoView({ block: "start", behavior: calm() ? "auto" : "smooth" });
    return b;
  }));
  rail.scrollTop = at; whichPage();
}
function whichPage() {
  if (!cur?.visual || $("rail").hidden) return;
  const d = $("desk"), mid = d.getBoundingClientRect().top + d.clientHeight * .4;
  const n = Math.max(0, cur.nodes.findLastIndex((x) => x.getBoundingClientRect().top <= mid));
  [...$("rail").children].forEach((b, i) => {
    if (i !== n) { b.removeAttribute("aria-current"); return; }
    if (b.hasAttribute("aria-current")) return;
    b.setAttribute("aria-current", "true"); b.scrollIntoView({ block: "nearest" });
  });
}
let scrollFrame = 0;
$("desk").addEventListener("scroll", () => { if (!scrollFrame) scrollFrame = requestAnimationFrame(() => { scrollFrame = 0; whichPage(); }); }, { passive: true });

/* ---------- emin olunmayan yerler, tek tek ---------- */
function peek(s) {
  const box = el("button", "peek"); box.type = "button"; box.setAttribute("aria-label", `${s.text}, belgede göster`);
  if (cur.visual && s.rects.length) {
    // Sayfanın o parçası, okunacak boyda.
    const [p, x0, y0, x1, y1] = s.rects[0], page = cur.pages[p], W = 302, H = 96;
    const h = Math.min(2200, Math.max(W * page.h / page.w, 22 / (y1 - y0))), w = h * page.w / page.h;
    const left = Math.min(0, Math.max(W - w, W * .4 - (x0 + x1) / 2 * w)), top = Math.min(0, Math.max(H - h, H / 2 - (y0 + y1) / 2 * h));
    const img = el("img"), i = el("i"); img.src = `/api/page/${cur.id}/${p}`; img.alt = "";
    Object.assign(img.style, { width: w + "px", height: h + "px", left: left + "px", top: top + "px" });
    Object.assign(i.style, { left: left + x0 * w + "px", top: top + y0 * h + "px", width: (x1 - x0) * w + "px", height: (y1 - y0) * h + "px" });
    box.append(img, i);
  } else if (!cur.visual) {
    const a = cur.text.slice(Math.max(0, s.start - 45), s.start), b = cur.text.slice(s.end, s.end + 45), q = el("p");
    q.append(a, el("mark", "r-supheli", s.text), b); box.append(q); box.classList.add("words");
  }
  return box;
}
function drawLook() {
  const card = $("look"), list = asks(cur); card.hidden = !cur.had; card.classList.toggle("ok", !list.length);
  if (card.hidden) return;
  if (!list.length) { card.replaceChildren(el("h3", "", "Bakılacak yer kalmadı")); return; }
  cur.at = Math.min(cur.at, list.length - 1);
  const text = list[cur.at], group = looks().filter((s) => s.text === text), head = el("div", "lookhead"), step = el("div", "steps");
  const btn = (cls, name, act, hint) => { const b = el("button", cls, name); b.type = "button"; b.onclick = act; if (hint) b.append(el("kbd", "", hint)); return b; };
  const go = (d) => { cur.at = (cur.at + d + list.length) % list.length; drawLook(); flash(looks().filter((s) => s.text === list[cur.at])); };
  if (list.length > 1) {
    const a = btn("plain", "‹", () => go(-1)), b = btn("plain", "›", () => go(1)); a.setAttribute("aria-label", "Önceki"); b.setAttribute("aria-label", "Sonraki");
    step.append(a, el("span", "", `${cur.at + 1} / ${list.length}`), b);
  }
  head.append(el("h3", "", "Bu bir kişi adı mı?"), step);
  const view = peek(group[0]); view.onclick = () => flash(group);
  const row = el("div", "row"); row.append(btn("main", "Kapat", () => decide(text, true), "K"), btn("second", "Açık kalsın", () => decide(text, false), "B"));
  card.replaceChildren(head, view, el("strong", "", text), el("p", "small", `${group.length > 1 ? `${group.length} yerde geçiyor. ` : ""}Siz kapatmazsanız açık kalır.`), row);
  if (list.length > 2) card.append(btn("act rest", `Kalan ${list.length} yerin hepsi açık kalsın`, () => {
    snap(); list.forEach((t) => cur.dismissed.add(t)); refresh(); say(`${list.length} yer açık kalacak`, "Geri al", undo);
  }));
}
async function decide(text, shut) {
  const j = cur, n = looks().filter((s) => s.text === text).length;
  if (shut) { if (!await term(text, false, false)) return; } else { snap(); j.dismissed.add(text); refresh(); say(`${text} açık kalacak`, "Geri al", undo); }
  if (j !== cur) return;
  const next = asks(cur)[cur.at]; if (next) flash(looks().filter((s) => s.text === next));
}
/* Listedeki satır ile belgedeki yeri birbirini gösterir. */
const twins = (keys, on) => keys.forEach((k) => document.querySelectorAll(`#desk [data-k="${k}"]`).forEach((n) => n.classList.toggle("lit", on)));
$("desk").addEventListener("pointerover", (e) => { const k = e.target.closest("[data-k]")?.dataset.k; document.querySelectorAll("#lists .item").forEach((li) => li.classList.toggle("lit", !!k && li.dataset.keys.split(" ").includes(k))); });


/* Sütun onayı: anlaşılamayan sütun, biri açık demedikçe kapalı çıkar. */
function drawColumns() {
  const all = cur.columns || [], wait = all.filter((c) => c.waiting), rest = all.filter((c) => !c.waiting);
  $("columns").hidden = !all.length;
  $("cols-title").textContent = wait.length ? `${wait.length} sütun onay bekliyor` : "Bekleyen sütun yok";
  const row = (c) => {
    const li = el("li"), acts = el("div", "row"), now = c.waiting ? "Onaylanana kadar kapalı" : (c.open ? "Açık" : "Kapalı") + (c.chosen ? ", onaylı" : "");
    const btn = (name, open) => { const b = el("button", "second", name); b.type = "button"; b.setAttribute("aria-label", `${c.name}: ${name}`); b.onclick = () => column(c, open); acts.append(b); };
    if (c.waiting || !c.open) btn("Açık onayla", true);
    if (c.waiting || c.open) btn(c.waiting ? "Kapalı kalsın" : "Kapat", false);
    li.append(el("strong", "", c.name), el("p", "small", `${now}. Örnek: ${c.examples.join(" | ")}`), acts); return li;
  };
  $("cols-wait").replaceChildren(...wait.map(row)); $("cols-rest").replaceChildren(...rest.map(row)); $("cols-more").hidden = !rest.length;
}
async function column(c, open) {
  const j = cur; if (j.wait) return;
  fail(""); j.wait = true;
  try {
    await api("column/" + j.id, { json: { key: c.key, open } });
    // Aynı sütun açık duran başka belgede de olabilir; hepsi sunucudaki haliyle yenilenir.
    for (const o of jobs.filter((x) => x.columns?.some((y) => y.key === c.key))) { Object.assign(o, await api("job/" + o.id)); o.saved = false; o.had = o.had || o.suspects.length > 0; }
    refresh(); say(`${c.name} ${open ? "açık" : "kapalı"} onaylandı`);
  } catch (e) { fail(e.message); } finally { j.wait = false; }
}

function drawPanel() {
  const on = cur.spans.filter((s) => !isOff(s)).length + cur.codes;
  const total = on + cur.extra.length, look = looks();
  $("summary").textContent = `${total} alan kapatılacak`;
  $("notes").replaceChildren(...cur.notes.map((n) => el("p", "note", n)));
  drawLook(); drawColumns();
  const boxes = [];
  const groups = new Map();
  for (const s of cur.spans) groups.set(s.label, [...(groups.get(s.label) || []), s]);
  for (const [title, test] of [["Kişiler", (g) => g[0].kind === "PERSON"], ["Diğer bilgiler", (g) => g[0].kind !== "PERSON"]]) {
    const rows = [...groups.values()].filter(test);
    if (!rows.length) continue;
    const d = el("section"), ul = el("ul");
    d.append(el("h3", "", title), ul);
    for (const g of rows) {
      const off = g.every(isOff), li = el("li", "item" + (off ? " off" : "")), i = el("i", colour(g[0]));
      const go = el("button", "go"), act = el("button", "act", off ? "Kapat" : "Açık bırak"), long = g.reduce((a, s) => s.text.length > a.length ? s.text : a, "");
      go.type = act.type = "button"; go.title = long;
      go.append(el("strong", "", g[0].label), el("small", "", `${long}${g.length > 1 ? `, ${g.length} yerde` : ""}`));
      go.onclick = () => flash(g);
      act.setAttribute("aria-label", `${g[0].label}: ${act.textContent}`);
      act.onclick = () => setOff(g, !off);
      const keys = g.map(key); li.dataset.keys = keys.join(" "); li.onpointerenter = () => twins(keys, true); li.onpointerleave = () => twins(keys, false);
      li.append(i, go, act); ul.append(li);
    }
    boxes.push(d);
  }
  if (cur.visual) boxes.push(el("p", "small", "Eksik kalan yeri sayfada sürükleyerek kapatabilirsiniz."));
  $("lists").replaceChildren(...boxes);
  $("save").textContent = !state.ner ? "Eksik tarandı, yine de indir" : look.length ? "Bakmadan indir" : "Maskeli kopyayı indir";
  $("save").classList.toggle("warn", !state.ner || look.length > 0);
  $("to-batch").hidden = !cur.batch;
  $("undo").disabled = !cur.undo.length; $("report").hidden = !cur.saved || !cur.record;
  const open = jobs.filter((j) => asks(j).length).length;
  $("save-all").hidden = jobs.length < 2; $("save-all").textContent = `${jobs.length} belgeyi birden indir (zip)`;
  $("save-all-note").hidden = jobs.length < 2 || !open; $("save-all-note").textContent = `${open} belgede bakılmamış yer var, oralar açık kalır.`;
}

async function term(text, keep, remember) {
  const j = cur; if (j.wait) return false;
  fail(""); j.wait = true;
  try {
    const d = await api("term/" + j.id, { json: { text, keep, remember } });
    snap(true, j); Object.assign(j, d);
    if (j === cur) refresh();
    const n = j.spans.filter((s) => s.text.toLocaleLowerCase("tr").includes(text.toLocaleLowerCase("tr"))).length;
    say(n ? `${text} kapatıldı` + (n > 1 ? `, ${n} yerde` : "") : `${text} bu belgede geçmiyor`, "Geri al", undo);
    return true;
  } catch (e) { fail(e.message); return false; } finally { j.wait = false; }
}
$("term").onsubmit = (e) => { e.preventDefault(); const v = $("term-text").value.trim(); if (v) term(v, false, $("term-keep-memory").checked).then((ok) => { if (ok) $("term-text").value = ""; }); };
$("desk").addEventListener("mouseup", () => { const t = String(getSelection()).trim(); if (cur && !cur.visual && t.length > 1 && t.length < 80 && !t.includes("\n")) $("term-text").value = t; });

$("desk").addEventListener("pointerdown", (e) => {
  const page = e.target.closest(".page");
  if (!page || e.target.closest(".hit") || e.button || e.pointerType === "touch") return;
  const b = page.getBoundingClientRect(), box = el("div", "draw");
  drag = { page, b, box, x: (e.clientX - b.left) / b.width, y: (e.clientY - b.top) / b.height }; page.append(box);
});
addEventListener("pointermove", (e) => {
  if (!drag) return;
  const c = (v) => Math.min(1, Math.max(0, v)), x = c((e.clientX - drag.b.left) / drag.b.width), y = c((e.clientY - drag.b.top) / drag.b.height);
  drag.r = [Math.min(x, drag.x), Math.min(y, drag.y), Math.max(x, drag.x), Math.max(y, drag.y)];
  Object.assign(drag.box.style, { left: drag.r[0] * 100 + "%", top: drag.r[1] * 100 + "%", width: (drag.r[2] - drag.r[0]) * 100 + "%", height: (drag.r[3] - drag.r[1]) * 100 + "%" });
});
addEventListener("pointerup", () => {
  if (!drag) return;
  const { r, page, box } = drag; drag = null; box.remove();
  if (r && r[2] - r[0] > 0.008 && r[3] - r[1] > 0.004) { snap(); cur.extra.push([+page.dataset.n, ...r]); refresh(); cur.nodes[+page.dataset.n].querySelectorAll(".r-kisi[title^=Kapat]").forEach((h, i, l) => { if (i === l.length - 1) h.classList.add("fresh"); }); }
});

function setView(v) { view = v; $("show-found").setAttribute("aria-pressed", v === "found"); $("show-result").setAttribute("aria-pressed", v === "result"); drawDesk(); sweep(); }
$("show-found").onclick = () => view !== "found" && setView("found");
$("show-result").onclick = () => view !== "result" && setView("result");
$("undo").onclick = undo;
const zoom = (d) => { const k = $("desk"), at = k.scrollTop / k.scrollHeight; cur.zoom = Math.min(2.5, Math.max(.5, cur.zoom + d)); drawDesk(); k.scrollTop = at * k.scrollHeight; whichPage(); };
$("zoom-in").onclick = () => zoom(.25); $("zoom-out").onclick = () => zoom(-.25);
addEventListener("keydown", (e) => {
  if (!cur || $("doc-view").hidden || !$("busy").hidden || typing() || document.querySelector("dialog[open]")) return;
  const k = e.key.toLowerCase();
  if (e.ctrlKey || e.metaKey) {
    if (k === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
    if (k === "s") { e.preventDefault(); if (!e.repeat) $("save").click(); }
    return;
  }
  if (e.altKey || e.repeat) return;
  const ask = asks(cur)[cur.at];
  if (k === "v") setView(view === "found" ? "result" : "found");
  else if (k === "k" && ask) decide(ask, true);
  else if (k === "b" && ask) decide(ask, false);
});
$("labels").onchange = drawDesk;

const wish = (j) => ({ skip: j.spans.filter((s) => j.off.has(key(s))).map((s) => [s.start, s.end]), extra: j.extra, labels: $("labels").checked, fake: $("fake").checked, looked: [...j.dismissed] });
/* Sunucu her çıktı için kayıt numarası döner; 0, kayıt yazılamadı demek. */
const names = new Map();
const recordsOf = (r) => (r.headers.get("X-Records") || "0").split(",").map(Number);
const reportOf = async (no) => { fail(""); try { const r = await api(`records/${no}/pdf`, { blob: true }), name = fileName(r); saveFile(await r.blob(), name); say(`${name} indirildi`); } catch (e) { fail(e.message); } };
const LOST = " ama kaydı tutulamadı. Diskte yer ve yazma izni olduğuna bakın.";
async function download(btn, list, path, json) {
  fail(""); btn.disabled = true; btn.classList.add("working");
  try {
    const r = await api(path, { blob: true, json }), name = fileName(r);
    const nos = recordsOf(r); saveFile(await r.blob(), name);
    list.forEach((j, i) => { j.saved = true; j.record = nos[i]; names.set(nos[i], j.name); });
    if (cur) render();
    const next = jobs.find((j) => !j.saved);
    if (nos.includes(0)) fail(`${name} indirildi` + LOST);
    say(`${name} indirildi`, "Sıradaki belge", next && (() => { cur = next; render(); }));
  } catch (e) { fail(e.message); }
  btn.disabled = false; btn.classList.remove("working");
}
$("report").onclick = () => reportOf(cur.record);
$("save").onclick = () => download($("save"), [cur], "save/" + cur.id, wish(cur));
$("save-all").onclick = () => download($("save-all"), [...jobs], "save-all", jobs.map((j) => ({ id: j.id, ...wish(j) })));

/* ---------- ayarlar ---------- */
function mode(m) {
  for (const x of ["doc", "batch", "studio", "records"]) { $(x + "-view").hidden = m !== x; $("mode-" + x).setAttribute("aria-pressed", m === x); }
  fail(""); $("toast").hidden = true;
  if (m === "records") loadRecords();
}
$("mode-records").onclick = () => mode("records");
$("mode-doc").onclick = () => mode("doc");
$("mode-batch").onclick = () => mode("batch");
$("mode-studio").onclick = () => mode("studio");
$("settings-open").onclick = () => {
  const s = state.settings;
  $("s-always").value = s.always.join("\n"); $("s-keep").value = s.keep.join("\n"); $("s-dates").checked = s.all_dates;
  $("s-user").value = s.record_user; $("s-user").placeholder = state.user; $("s-names").checked = s.record_names;
  $("s-kinds").replaceChildren(...Object.entries(state.kinds).filter(([k]) => !["CUSTOM", "BARCODE", "DATE"].includes(k)).map(([k, n]) => {
    const l = el("label", "check"), c = el("input"); c.type = "checkbox"; c.value = k; c.checked = s.show_kinds.includes(k); l.append(c, n); return l;
  }));
  $("settings").showModal();
  api("sagtik").then(drawMenu).catch((e) => fail(e.message));
};
function drawMenu(m) {
  $("s-menu").hidden = !m.supported; $("s-menu").dataset.on = m.installed ? "1" : "";
  $("s-menu-text").textContent = m.installed ? "Kurulu. Dosyaya sağ tıklayıp \"Maskingmydata ile filtrele\" deyin; maskeli kopya aynı klasöre yazılır." : "Dosyaya sağ tıklayınca maskeli kopya aynı klasöre yazılsın.";
  $("s-menu-btn").textContent = m.installed ? "Sağ tık menüsünü kaldır" : "Sağ tık menüsünü kur";
}
$("s-menu-btn").onclick = async () => {
  try { drawMenu(await api("sagtik", { json: { on: !$("s-menu").dataset.on } })); }
  catch (e) { $("s-menu-text").textContent = e.message; }
};
$("settings").addEventListener("close", async () => {
  if ($("settings").returnValue !== "ok") return;
  const lines = (id) => $(id).value.split("\n").map((x) => x.trim()).filter(Boolean);
  try {
    state.settings = await api("settings", { method: "PUT", json: { always: lines("s-always"), keep: lines("s-keep"), all_dates: $("s-dates").checked, record_user: $("s-user").value, record_names: $("s-names").checked, show_kinds: [...document.querySelectorAll("#s-kinds input:checked")].map((c) => c.value) } });
    say("Ayarlar kaydedildi");
  } catch (e) { fail(e.message); }
});

(async () => {
  try {
    state = await api("state"); $("file").accept = $("ba-file").accept = state.formats.join(",");
    $("engine").textContent = state.ner ? "Bu bilgisayarda çalışıyor" : "Ad tanıma modeli yüklü değil, adlar kaçabilir";
    $("engine").classList.toggle("bad", !state.ner);
  } catch (e) { fail(e.message); }
})();
