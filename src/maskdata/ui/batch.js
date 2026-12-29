"use strict";
/* Toplu maskeleme: dosyalar sırayla işlenir, maskeli kopyalar sunucuda bekler, tek zip olarak iner.
   app.js'teki $, el, api, fail, say, saveFile, fileName, openFiles, askPassword, wish, mode, state, jobs, cur kullanılır. */
let rows = [], batchId = "", running = false, stopped = false, skipped = 0;

const known = (f) => !f.name.startsWith(".") && (state?.formats || []).includes(f.name.slice(f.name.lastIndexOf(".")).toLowerCase());
const where = (f) => f.path || f.webkitRelativePath || f.name;

function addBatch(files) {
  const good = [...files].filter(known);
  skipped += [...files].filter((f) => !f.name.startsWith(".")).length - good.length;
  for (const f of good) if (!rows.some((r) => where(r.file) === where(f) && r.file.size === f.size && r.file.lastModified === f.lastModified)) rows.push({ file: f, status: "wait" });
  stopped = false; drawBatch(); run();
}
/* Bırakılan klasörün içi; girişler olay sürerken alınmalı, gezme sonra yapılabilir. */
async function dropBatch(data) {
  const entries = [...data.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.some((e) => e.isDirectory)) { addBatch(data.files); return; }
  const out = [];
  const walk = async (e) => {
    if (e.isFile) { const f = await new Promise((ok, no) => e.file(ok, no)); f.path = e.fullPath.slice(1); out.push(f); return; }
    const reader = e.createReader();
    for (;;) {      // her okuma en çok 100 giriş döner
      const part = await new Promise((ok, no) => reader.readEntries(ok, no));
      if (!part.length) return;
      for (const x of part) await walk(x);
    }
  };
  try { for (const e of entries) await walk(e); } catch { fail("Klasör okunamadı. Klasör seç düğmesini deneyin."); }
  addBatch(out);
}

async function run() {
  if (running) return;
  running = true; fail("");
  let row;
  while (!stopped && (row = rows.find((r) => r.status === "wait"))) {
    row.status = "work"; drawBatch();
    const since = performance.now(), list = rows;
    try {
      if (!batchId) batchId = (await api("batch", { method: "POST" })).id;
      const body = new FormData();
      body.append("file", row.file); body.append("password", row.password || ""); body.append("path", where(row.file)); body.append("labels", $("ba-labels").checked); body.append("fake", $("ba-fake").checked);
      const d = await api(`batch/${batchId}/file`, { body });
      Object.assign(row, d, { status: "done", password: "" });
    } catch (e) {
      row.status = e.message.includes("parola korumalı") ? "locked" : "bad"; row.error = e.message;
    }
    const left = 500 - (performance.now() - since);      // hızlı dosyada satırlar göz kırpmasın
    if (left > 0 && !calm()) await new Promise((ok) => setTimeout(ok, left));
    if (list !== rows) break;      // liste bu sırada temizlendi
    drawBatch();
  }
  running = false; drawBatch();
  if (!stopped && rows.some((r) => r.status === "wait")) run();
}

function drawBatch() {
  $("ba-start").hidden = !!rows.length; $("ba-work").hidden = !rows.length;
  if (!rows.length) return;
  const count = (s) => rows.filter((r) => r.status === s).length;
  const done = count("done"), bad = count("bad") + count("locked"), wait = count("wait"), busy = running && count("work") > 0;
  const now = rows.find((r) => r.status === "work");
  $("ba-summary").textContent = busy || (wait && !stopped) ? `${done + bad} / ${rows.length} dosya işlendi` : `${done} dosya maskelendi`;
  $("ba-skipped").textContent = skipped ? `${skipped} desteklenmeyen dosya listeye alınmadı.` : "";
  $("ba-progress").max = rows.length; $("ba-progress").value = done + bad;
  const stage = $("ba-run"); stage.hidden = !busy;
  if (busy && !stage.querySelector(".machine")) stage.prepend($("busy").querySelector(".machine").cloneNode(true));
  $("ba-now").textContent = now ? `${now.file.name} maskeleniyor` : "";
  $("ba-stop").hidden = !busy && !wait; $("ba-stop").textContent = stopped && wait ? `Devam et (${wait} dosya)` : "Durdur";
  $("ba-stop").disabled = stopped && busy && !wait;

  const text = { wait: "Sırada", work: "Maskeleniyor", done: "Maskelendi", locked: "Parola gerekiyor", bad: "Maskelenemedi" };
  $("ba-rows").replaceChildren(...rows.map((r) => {
    const tr = el("tr", "st-" + r.status), name = el("td"), status = el("td"), act = el("td");
    const path = where(r.file);
    name.append(el("strong", "", r.file.name)); if (path !== r.file.name) name.append(el("small", "", path.slice(0, -r.file.name.length - 1)));
    status.append(el("span", "tag", r.reviewed ? "İncelendi" : text[r.status]));
    if (r.status === "bad") status.append(el("small", "", r.error));
    for (const n of r.notes || []) status.append(el("small", "", n));
    const btn = (label, fn) => { const b = el("button", "act", label); b.type = "button"; b.setAttribute("aria-label", `${r.file.name}: ${label}`); b.onclick = fn; act.append(b); };
    if (r.status === "done") btn("İncele", () => review(r));
    if (r.status === "locked") btn("Parola gir", async () => { const p = await askPassword(r.file.name, !!r.password); if (p) { r.password = p; r.status = "wait"; stopped = false; drawBatch(); run(); } });
    if (r.status === "bad") btn("Yeniden dene", () => { r.status = "wait"; stopped = false; drawBatch(); run(); });
    const asks = r.status === "done" && !r.reviewed && r.asks;
    tr.append(name, status, el("td", "", r.status === "done" ? `${r.count} yer` : ""), el("td", asks ? "bad" : "", asks ? `${r.asks} yer açık` : ""), act);
    return tr;
  }));

  const open = rows.filter((r) => r.status === "done" && !r.reviewed && r.asks).length;
  const warns = [];
  if (!state.ner) warns.push("Ad tanıma modeli yüklü değil, dosyalarda adlar açık kalmış olabilir.");
  if (bad) warns.push(`${bad} dosya maskelenemedi, zipe girmeyecek.`);
  if (open) warns.push(`${open} dosyada emin olunmayan yerler açık kaldı. İncele ile bakabilirsiniz.`);
  $("ba-warn").hidden = !warns.length; $("ba-warn").textContent = warns.join(" ");
  $("ba-save").disabled = !done || busy || (wait > 0 && !stopped);
  $("ba-save").textContent = done && !busy && !(wait && !stopped) ? `${done} maskeli kopyayı indir (zip)` : "Maskeli kopyaları indir (zip)";
}

/* Dosyayı Belge ekranında açar; "Toplu listeye geri koy" listedeki kopyayı yeniler. */
async function review(row) {
  mode("doc");
  const old = jobs.find((j) => j.batch?.row === row);
  if (old) { cur = old; render(); return; }
  const before = jobs.length;
  await openFiles([row.file]);
  if (jobs.length > before) { cur.batch = { id: batchId, row }; render(); }
}
$("to-batch").onclick = async () => {
  const j = cur, b = j.batch; fail("");
  if (b.id !== batchId || !rows.includes(b.row)) { fail("Toplu liste temizlenmiş. Kopyayı buradan indirebilirsiniz."); return; }
  $("to-batch").disabled = true;
  try {
    const d = await api(`batch/${b.id}/${b.row.n}`, { json: { id: j.id, ...wish(j) } });
    Object.assign(b.row, { count: d.count, reviewed: true });
    cur = j; await closeJob(); mode("batch"); drawBatch(); say(`${b.row.file.name} listede güncellendi`);
  } catch (e) { fail(e.message); }
  $("to-batch").disabled = false;
};

$("ba-pick").onclick = $("ba-more").onclick = () => $("ba-file").click();
$("ba-folder").onclick = $("ba-more-dir").onclick = () => $("ba-dir").click();
$("ba-file").onchange = $("ba-dir").onchange = (e) => { addBatch(e.target.files); e.target.value = ""; };
$("ba-stop").onclick = () => { stopped = !stopped; drawBatch(); if (!stopped) run(); };
$("ba-clear").onclick = () => {
  if (batchId) api("batch/" + batchId, { method: "DELETE" }).catch(() => {});
  rows = []; batchId = ""; stopped = false; skipped = 0; fail(""); drawBatch();
};
$("ba-save").onclick = async () => {
  const b = $("ba-save"); fail(""); b.disabled = true; b.classList.add("working");
  try {
    const r = await api(`batch/${batchId}/zip`, { blob: true }), name = fileName(r), nos = recordsOf(r);
    saveFile(await r.blob(), name);
    if (nos.includes(0)) fail(`${name} indirildi` + LOST);
    say(`${name} indirildi`);
  } catch (e) { fail(e.message); }
  b.classList.remove("working"); drawBatch();
};
