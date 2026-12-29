"use strict";
/* Elle stüdyo: tarama yok, yalnızca kullanıcının çizdiği kutular. app.js'teki $, el, api, fail kullanılır. */
const ST_KINDS = [["Ad-Soyad", "r-hasta"], ["TCKN", "r-doktor"], ["Telefon", "r-saglik"], ["Adres", "r-kisi"], ["Plaka", "r-yakin"], ["İmza / Kaşe", "r-saglik"], ["IBAN / Kart", "r-doktor"], ["Özel", "r-veri"]];
let st = null, stKind = "Ad-Soyad", stDrag = null;
const stColour = (label) => (ST_KINDS.find(([n]) => n === label) || ST_KINDS.at(-1))[1];

async function openStudio(file) {
  if (!file) return;
  if (st?.boxes.length && !confirm("Açık belgedeki çizimler silinecek. Yeni belge açılsın mı?")) return;
  fail("");
  let password = "";
  for (;;) {
    const body = new FormData();
    body.append("file", file); body.append("password", password);
    try {
      const d = await api("studio", { body });
      stShut();
      st = { ...d, boxes: [], undo: [], zoom: 1, picked: null, seq: 0 };
      break;
    } catch (e) {
      if (e.message.includes("parola korumalı. Doğru")) { password = await askPassword(file.name, !!password); if (password) continue; }
      fail(e.message); return;
    }
  }
  $("st-desk").replaceChildren(...st.pages.map((p, n) => {
    const d = el("div", "page"), img = el("img");
    img.width = p.w; img.height = p.h; img.alt = `${st.name}, sayfa ${n + 1}`; img.loading = "lazy"; img.draggable = false; img.src = `/api/page/${st.id}/${n}`;
    d.append(img); d.dataset.n = n; return d;
  }));
  $("st-desk").scrollTop = 0; $("st-report").hidden = true;
  stDraw();
}
function stShut() { if (st) api("job/" + st.id, { method: "DELETE" }).catch(() => {}); st = null; }

/* Her değişiklikten önce çağrılır; geri al bu listeye döner. */
function stKeep() { $("st-report").hidden = true; st.undo.push(JSON.stringify(st.boxes)); if (st.undo.length > 50) st.undo.shift(); }
function stDelete(id) { stKeep(); st.boxes = st.boxes.filter((b) => b.id !== id); stDraw(); say("Kutu silindi", "Geri al", stUndo); }
/* Antet, imza ve sayfa altı gibi yinelenen yerler için. */
function stEvery(b) {
  stKeep(); let n = 0;
  st.pages.forEach((_, p) => {
    if (st.boxes.some((x) => x.page === p && x.rect.every((v, i) => Math.abs(v - b.rect[i]) < .002))) return;
    st.boxes.push({ ...b, rect: [...b.rect], id: ++st.seq, page: p }); n++;
  });
  if (!n) { st.undo.pop(); say("Bu yer tüm sayfalarda zaten kapalı"); return; }
  stDraw(); say(`${n} sayfaya daha kondu`, "Geri al", stUndo);
}
function stUndo() { if (st?.undo.length) { st.boxes = JSON.parse(st.undo.pop()); st.picked = null; $("st-report").hidden = true; stDraw(); } }
function stShow(b) { st.picked = b.id; stDraw(); $("st-desk").querySelector(`[data-id="${b.id}"]`)?.scrollIntoView({ block: "center" }); }

function stDraw() {
  $("st-start").hidden = !!st; $("st-work").hidden = !st;
  if (!st) return;
  $("st-desk").style.setProperty("--zoom", st.zoom); $("st-zoom").textContent = `%${Math.round(st.zoom * 100)}`;
  $("st-desk").querySelectorAll(".hit").forEach((h) => h.remove());
  for (const b of st.boxes) {
    const x = el("button", "hit " + stColour(b.kind) + (b.id === st.picked ? " now" : ""));
    x.type = "button"; x.dataset.id = b.id; if (b.id === st.fresh) x.classList.add("fresh"); x.title = b.label; x.setAttribute("aria-label", `${b.label}, sayfa ${b.page + 1}`);
    const [x0, y0, x1, y1] = b.rect;
    Object.assign(x.style, { left: x0 * 100 + "%", top: y0 * 100 + "%", width: (x1 - x0) * 100 + "%", height: (y1 - y0) * 100 + "%" });
    x.onclick = () => { st.picked = b.id; stDraw(); $("st-desk").focus({ preventScroll: true }); };
    $("st-desk").children[b.page].append(x);
  }
  $("st-summary").textContent = st.boxes.length ? `${st.boxes.length} kutu kapatılacak` : "Henüz kutu yok";
  $("st-undo").disabled = !st.undo.length; $("st-save").disabled = $("st-json").disabled = !st.boxes.length;
  const rows = [];
  for (const n of [...new Set(st.boxes.map((b) => b.page))].sort((a, b) => a - b)) {
    const head = el("li", "pagehead"), clear = el("button", "act", "Sayfayı temizle");
    clear.type = "button"; clear.onclick = () => { stKeep(); st.boxes = st.boxes.filter((b) => b.page !== n); stDraw(); };
    head.append(el("h3", "", `Sayfa ${n + 1}`), clear); rows.push(head);
    for (const b of st.boxes.filter((x) => x.page === n)) {
      const li = el("li", "item box" + (b.id === st.picked ? " picked" : "")), sw = el("button", stColour(b.kind)), name = el("input"), del = el("button", "act", "Sil");
      sw.type = del.type = "button"; sw.setAttribute("aria-label", "Sayfada göster"); sw.onclick = () => stShow(b);
      name.value = b.label; name.maxLength = 28; name.setAttribute("aria-label", "Kutu etiketi");
      name.onchange = () => { stKeep(); b.label = name.value.trim() || b.kind; stDraw(); };
      del.onclick = () => stDelete(b.id);
      li.append(sw, name, del); rows.push(li);
      if (b.id === st.picked && st.pages.length > 1) {
        const every = el("button", "act every", "Aynı yeri tüm sayfalarda kapat"); every.type = "button"; every.onclick = () => stEvery(b); li.append(every);
      }
    }
  }
  $("st-list").replaceChildren(...rows); st.fresh = null;
}

$("st-chips").append(...ST_KINDS.map(([name, cls]) => {
  const b = el("button", "chip-pick " + cls, name); b.type = "button"; b.setAttribute("aria-pressed", name === stKind);
  b.onclick = () => {
    stKind = name; [...$("st-chips").children].forEach((c) => c.setAttribute("aria-pressed", c === b));
    $("st-custom").hidden = name !== "Özel"; if (name === "Özel") $("st-custom").focus();
  };
  return b;
}));

$("st-desk").addEventListener("pointerdown", (e) => {
  const page = e.target.closest(".page");
  if (!page || e.target.closest(".hit") || e.button || e.pointerType === "touch") return;
  e.preventDefault(); $("st-desk").focus({ preventScroll: true });
  const b = page.getBoundingClientRect(), box = el("div", "draw");
  stDrag = { page, b, box, x: (e.clientX - b.left) / b.width, y: (e.clientY - b.top) / b.height }; page.append(box);
});
addEventListener("pointermove", (e) => {
  if (!stDrag) return;
  const c = (v) => Math.min(1, Math.max(0, v)), x = c((e.clientX - stDrag.b.left) / stDrag.b.width), y = c((e.clientY - stDrag.b.top) / stDrag.b.height);
  const r = stDrag.r = [Math.min(x, stDrag.x), Math.min(y, stDrag.y), Math.max(x, stDrag.x), Math.max(y, stDrag.y)];
  Object.assign(stDrag.box.style, { left: r[0] * 100 + "%", top: r[1] * 100 + "%", width: (r[2] - r[0]) * 100 + "%", height: (r[3] - r[1]) * 100 + "%" });
});
addEventListener("pointerup", () => {
  if (!stDrag) return;
  const { r, page, box } = stDrag; stDrag = null; box.remove();
  if (!r || r[2] - r[0] <= 0.008 || r[3] - r[1] <= 0.004) return;
  stKeep();
  const label = stKind === "Özel" ? $("st-custom").value.trim() || "Özel" : stKind;
  st.boxes.push({ id: ++st.seq, page: +page.dataset.n, rect: r, kind: stKind, label }); st.picked = st.fresh = st.seq; stDraw();
});

addEventListener("keydown", (e) => {
  if ($("studio-view").hidden || !st || /INPUT|TEXTAREA/.test(document.activeElement?.tagName)) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); stUndo(); }
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); $("st-save").click(); }
  else if ((e.key === "Delete" || e.key === "Backspace") && st.boxes.some((b) => b.id === st.picked)) { e.preventDefault(); stDelete(st.picked); }
});

$("st-pick").onclick = () => $("st-file").click();
$("st-file").onchange = (e) => { openStudio(e.target.files[0]); e.target.value = ""; };
$("st-undo").onclick = stUndo;
$("st-report").onclick = () => reportOf(st.record);
$("st-in").onclick = () => { st.zoom = Math.min(2.5, st.zoom + 0.25); stDraw(); };
$("st-out").onclick = () => { st.zoom = Math.max(0.5, st.zoom - 0.25); stDraw(); };
$("st-close").onclick = () => { if (st.boxes.length && !confirm("Çizimler silinecek. Belge kapatılsın mı?")) return; stShut(); $("st-desk").replaceChildren(); stDraw(); };
$("st-json").onclick = () => {
  const boxes = st.boxes.map((b) => ({ sayfa: b.page + 1, tur: b.kind, etiket: b.label, kutu: b.rect.map((v) => +v.toFixed(5)) }));
  saveFile(new Blob([JSON.stringify({ belge: st.name, kutular: boxes }, null, 2)], { type: "application/json" }), "elle-etiketler.json");
};
$("st-save").onclick = async () => {
  fail(""); $("st-save").disabled = true;
  try {
    const r = await api("studio/save/" + st.id, { blob: true, json: { boxes: st.boxes.map(({ page, rect, label }) => ({ page, rect, label })), labels: $("st-labels").checked } });
    const name = fileName(r);
    saveFile(await r.blob(), name); [st.record] = recordsOf(r); names.set(st.record, st.name); $("st-report").hidden = !st.record;
    if (!st.record) fail(`${name} indirildi` + LOST);
    say(`${name} indirildi`);
  } catch (e) { fail(e.message); }
  $("st-save").disabled = false;
};
