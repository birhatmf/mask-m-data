"use strict";
/* Kayıtlar: maskeleme geçmişi. app.js'teki $, el, api, fail, say, saveFile, names, reportOf kullanılır. */
const WAY = { belge: "Belge ekranı", studyo: "Elle stüdyo", sagtik: "Sağ tık menüsü", komut: "Komut satırı", toplu: "Toplu maskeleme" };
let records = [], recDays = "29", recHit = 0;
const total = (o) => Object.values(o).reduce((n, v) => n + v[1], 0);
const day = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const since = () => { if (recDays === "") return ""; const d = new Date(); d.setDate(d.getDate() - recDays); return day(d); };
const moment = (r) => new Date(r.zaman).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" });

async function loadRecords() {
  try {
    const d = await api("records"); records = d.records;
    const c = $("rec-check"); c.classList.toggle("bad", !d.check.ok);
    c.textContent = !d.check.ok ? `Kayıt zinciri ${d.check.at}. kayıtta bozuk. Bir kayıt değişmiş, silinmiş ya da yarım kalmış.` : records.length ? `${d.check.count} kayıt, zincirde kopukluk yok` : "";
    drawRecords();
  } catch (e) { fail(e.message); }
}
function drawRecords() {
  const from = since(), list = records.filter((r) => day(new Date(r.zaman)) >= from);
  $("rec-wrap").hidden = !list.length; $("rec-excel").disabled = !list.length; $("rec-empty").hidden = !!list.length;
  $("rec-empty").textContent = records.length ? "Bu dönemde kayıt yok." : "Henüz kayıt yok. Bir belgeyi maskeleyip indirince burada görünür.";
  $("rec-rows").replaceChildren(...list.map((r) => {
    const tr = el("tr", r.no === recHit ? "hitrow" : ""), doc = el("td"), shut = el("td"), open = el("td"), act = el("td"), b = el("button", "act", "Rapor");
    tr.dataset.no = r.no;
    const name = r.dosya || names.get(r.no), size = r.bicim + (r.sayfa ? `, ${r.sayfa} sayfa` : "");
    doc.append(el("strong", "", name || size), el("small", "", (name ? size + ", " : "") + WAY[r.yol].toLocaleLowerCase("tr")));
    const kinds = Object.entries(r.kapali).sort((a, b) => b[1][1] - a[1][1]).map(([k, v]) => `${k} ${v[1]}`);
    shut.append(el("strong", "", `${total(r.kapali)} yer`), el("small", "", kinds.slice(0, 3).join(", ") + (kinds.length > 3 ? ` ve ${kinds.length - 3} tür daha` : ""))); shut.title = kinds.join(", ");
    const chosen = total(r.acik) + r.bakildi;
    if (r.bakilmadi) open.append(el("strong", "bad", `${r.bakilmadi} yere bakılmadı`));
    if (chosen) open.append(el(r.bakilmadi ? "small" : "span", "", `${chosen} yer bilerek`));
    if (!r.bakilmadi && !chosen) open.append(r.yol === "studyo" ? "Tarama yok" : "Yok");
    b.type = "button"; b.setAttribute("aria-label", `Kayıt ${r.no} raporunu indir`); b.onclick = () => reportOf(r.no); act.append(b);
    tr.append(el("td", "", r.no), el("td", "", moment(r)), el("td", "", r.kullanici), doc, shut, open, act); return tr;
  }));
}
/* Dosya sunucuya gitmez; parmak izi tarayıcıda çıkarılıp kayıtlarla karşılaştırılır. */
async function findRecord(file) {
  if (!file) return;
  fail(""); await loadRecords();
  const sha = [...new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()))].map((x) => x.toString(16).padStart(2, "0")).join("");
  const out = records.find((r) => r.cikti === sha), src = records.find((r) => r.kaynak === sha), hit = out || src, p = $("rec-found");
  p.hidden = false; p.classList.toggle("none", !hit); recHit = hit?.no || 0;
  p.textContent = out ? `Bu dosya ${out.no} numaralı kaydın maskeli çıktısı. İndirildiğinden beri değişmemiş.`
    : src ? `Bu dosya maskelenmemiş asıl belge. Son maskelemesi ${src.no} numaralı kayıtta.`
    : "Bu dosyanın kaydı yok. Başka bir bilgisayarda maskelenmiş ya da sonradan değiştirilmiş olabilir.";
  if (hit && day(new Date(hit.zaman)) < since()) setRange(""); else drawRecords();
  $("rec-rows").querySelector(".hitrow")?.scrollIntoView({ block: "center" });
}
function setRange(v) { recDays = v; for (const b of $("rec-range").children) b.setAttribute("aria-pressed", b.dataset.days === v); drawRecords(); }
for (const b of $("rec-range").children) b.onclick = () => setRange(b.dataset.days);
$("rec-find").onclick = () => $("rec-file").click();
$("rec-file").onchange = (e) => { findRecord(e.target.files[0]); e.target.value = ""; };
$("rec-excel").onclick = async () => {
  fail("");
  try { const r = await api("records/excel" + (since() ? "?start=" + since() : ""), { blob: true }), name = fileName(r); saveFile(await r.blob(), name); say(`${name} indirildi`); }
  catch (e) { fail(e.message); }
};
