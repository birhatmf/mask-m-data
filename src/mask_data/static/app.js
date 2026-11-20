const form = document.querySelector("#mask-form");
const input = document.querySelector("#file-input");
const dropzone = document.querySelector("#dropzone");
const selected = document.querySelector("#selected-file");
const fileName = document.querySelector("#file-name");
const fileSize = document.querySelector("#file-size");
const clearButton = document.querySelector("#clear-file");
const submitButton = document.querySelector("#submit-button");
const inspectButton = document.querySelector("#inspect-button");
const processing = document.querySelector("#processing");
const result = document.querySelector("#result");
const errorSummary = document.querySelector("#error-summary");
const errorText = document.querySelector("#error-text");
const downloadLink = document.querySelector("#download-link");
const editorPanel = document.querySelector("#editor-panel");
const pageImage = document.querySelector("#page-image");
const overlaySvg = document.querySelector("#overlay-svg");
const pageNav = document.querySelector("#page-nav");
const prevPageBtn = document.querySelector("#prev-page");
const nextPageBtn = document.querySelector("#next-page");
const pageIndicator = document.querySelector("#page-indicator");
const findingsList = document.querySelector("#findings-list");
const selectedCount = document.querySelector("#selected-count");
const thresholdSlider = document.querySelector("#threshold-slider");
const thresholdValue = document.querySelector("#threshold-value");
const manualKindSelect = document.querySelector("#manual-kind");
const cancelEditorBtn = document.querySelector("#cancel-editor");
const applyEditorBtn = document.querySelector("#apply-editor");

const labels = {
  TCKN: "T.C. kimlik numarası",
  EMAIL: "E-posta",
  PHONE: "Telefon",
  PERSON: "Ad-soyad / yakını",
  BIRTH_DATE: "Doğum tarihi",
  BIRTH_PLACE: "Doğum yeri",
  SEX: "Cinsiyet",
  AGE: "Yaş",
  DEMOGRAPHIC: "Birleşik doğum / cinsiyet / yaş alanı",
  NATIONALITY: "Uyruk",
  MARITAL_STATUS: "Medeni durum",
  BARCODE: "QR / barkod",
  ADDRESS: "Adres",
  PATIENT_ID: "Hasta / protokol numarası",
  IDENTIFIER: "Resmî kimlik / sigorta numarası",
  LABELLED_VALUE: "Etiketli kişisel alan",
};

let chosenFile = null;
let downloadUrl = null;
let supportedExtensions = new Set(["pdf", "xlsx", "docx", "jpg", "jpeg", "png", "tiff", "tif", "bmp", "webp", "txt", "md", "csv", "tsv", "json", "html", "xml", "rtf"]);

fetch("/formats")
  .then((response) => response.json())
  .then((data) => {
    supportedExtensions = new Set(data.extensions.map((extension) => extension.replace(/^\./, "")));
    input.accept = data.accept;
  })
  .catch(() => {});

function humanSize(bytes) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function showError(message) {
  errorText.textContent = message;
  errorSummary.hidden = false;
  errorSummary.focus();
}

function clearError() {
  errorSummary.hidden = true;
  errorText.textContent = "";
}

function validate(file) {
  const extension = file.name.toLowerCase().split(".").pop();
  if (!supportedExtensions.has(extension)) return "Desteklenmeyen dosya biçimi.";
  if (file.size === 0) return "Boş dosya işlenemez.";
  if (file.size > 50 * 1024 * 1024) return "Dosya 50 MB sınırını aşıyor.";
  return null;
}

function choose(file) {
  clearError();
  result.hidden = true;
  const problem = validate(file);
  if (problem) {
    chosenFile = null;
    input.value = "";
    selected.hidden = true;
    submitButton.disabled = true;
    showError(problem);
    return;
  }
  chosenFile = file;
  fileName.textContent = file.name;
  fileSize.textContent = humanSize(file.size);
  selected.hidden = false;
  submitButton.disabled = false;
  inspectButton.disabled = false;
}

input.addEventListener("change", () => {
  if (input.files[0]) choose(input.files[0]);
});

clearButton.addEventListener("click", () => {
  chosenFile = null;
  input.value = "";
  selected.hidden = true;
  submitButton.disabled = true;
  inspectButton.disabled = true;
  clearError();
});

["dragenter", "dragover"].forEach((eventName) => {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.add("is-dragging");
  });
});

["dragleave", "drop"].forEach((eventName) => {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.classList.remove("is-dragging");
  });
});

dropzone.addEventListener("drop", (event) => {
  const file = event.dataTransfer.files[0];
  if (file) choose(file);
});

function decodeCounts(value) {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, "=");
  return JSON.parse(atob(padded));
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();
  if (!chosenFile) {
    showError("Önce işlenecek hastane raporunu seçin.");
    return;
  }

  submitButton.disabled = true;
  processing.hidden = false;
  result.hidden = true;
  const body = new FormData();
  body.append("file", chosenFile);

  try {
    const response = await fetch("/mask", { method: "POST", body });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || "Belge işlenirken beklenmeyen bir hata oluştu.");
    }

    const blob = await response.blob();
    if (downloadUrl) URL.revokeObjectURL(downloadUrl);
    downloadUrl = URL.createObjectURL(blob);
    downloadLink.href = downloadUrl;
    downloadLink.download = response.headers.get("X-Mask-Filename") || "guvenli-belge";

    const counts = decodeCounts(response.headers.get("X-Mask-Counts") || "e30=");
    document.querySelector("#redacted-count").textContent = response.headers.get("X-Mask-Redacted") || "0";
    document.querySelector("#entity-count").textContent = Object.keys(counts).length;
    const entityList = document.querySelector("#entity-list");
    entityList.replaceChildren();
    Object.entries(counts).forEach(([kind, count]) => {
      const item = document.createElement("li");
      item.textContent = `${labels[kind] || kind}: ${count}`;
      entityList.append(item);
    });
    result.hidden = false;
    result.focus();
  } catch (error) {
    showError(error.message);
  } finally {
    processing.hidden = true;
    submitButton.disabled = false;
  }
});


// --- Interactive Review & Redaction Studio ---
let editorSession = null;
let currentPage = 0;
let manualBoxes = [];
let manualCounter = 0;
let dragStart = null;
let draftRect = null;

function showResultFromResponse(response, blob) {
  if (downloadUrl) URL.revokeObjectURL(downloadUrl);
  downloadUrl = URL.createObjectURL(blob);
  downloadLink.href = downloadUrl;
  downloadLink.download = response.headers.get("X-Mask-Filename") || "guvenli-belge";

  const counts = decodeCounts(response.headers.get("X-Mask-Counts") || "e30=");
  document.querySelector("#redacted-count").textContent = response.headers.get("X-Mask-Redacted") || "0";
  document.querySelector("#entity-count").textContent = Object.keys(counts).length;
  const entityList = document.querySelector("#entity-list");
  entityList.replaceChildren();
  Object.entries(counts).forEach(([kind, count]) => {
    const item = document.createElement("li");
    item.textContent = `${labels[kind] || kind}: ${count}`;
    entityList.append(item);
  });
  result.hidden = false;
  result.focus();
}

function renderEditor() {
  if (!editorSession) return;
  const hasPages = editorSession.pages.length > 0;
  pageNav.hidden = editorSession.pages.length <= 1;
  pageIndicator.textContent = `Sayfa ${currentPage + 1} / ${Math.max(1, editorSession.pages.length)}`;
  prevPageBtn.disabled = currentPage <= 0;
  nextPageBtn.disabled = currentPage >= editorSession.pages.length - 1;

  if (hasPages) {
    const pageMeta = editorSession.pages[currentPage];
    pageImage.hidden = false;
    pageImage.src = pageMeta.url;
    overlaySvg.setAttribute("viewBox", "0 0 1000 1000");
    overlaySvg.setAttribute("preserveAspectRatio", "none");
  } else {
    pageImage.hidden = true;
  }

  overlaySvg.replaceChildren();
  if (hasPages) {
    editorSession.findings
      .filter((item) => item.page === currentPage)
      .forEach((item) => {
        item.rects.forEach(([x0, y0, x1, y1]) => {
          const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
          rect.setAttribute("x", String(x0 * 1000));
          rect.setAttribute("y", String(y0 * 1000));
          rect.setAttribute("width", String(Math.max(4, (x1 - x0) * 1000)));
          rect.setAttribute("height", String(Math.max(4, (y1 - y0) * 1000)));
          rect.setAttribute("class", `finding-box band-${item.band}${item.selected ? "" : " is-rejected"}`);
          rect.setAttribute("data-fid", item.id);
          const title = document.createElementNS("http://www.w3.org/2000/svg", "title");
          title.textContent = `${labels[item.kind] || item.kind} (%${Math.round(item.confidence * 100)}) — ${item.selected ? "Kaldırmak için tıklayın" : "Eklemek için tıklayın"}`;
          rect.append(title);
          rect.addEventListener("click", (ev) => {
            ev.stopPropagation();
            item.selected = !item.selected;
            renderEditor();
          });
          overlaySvg.append(rect);
        });
      });

    manualBoxes
      .filter((box) => box.page === currentPage)
      .forEach((box) => {
        const [x0, y0, x1, y1] = box.rect;
        const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        rect.setAttribute("x", String(x0 * 1000));
        rect.setAttribute("y", String(y0 * 1000));
        rect.setAttribute("width", String(Math.max(4, (x1 - x0) * 1000)));
        rect.setAttribute("height", String(Math.max(4, (y1 - y0) * 1000)));
        rect.setAttribute("class", "finding-box band-manual");
        const title = document.createElementNS("http://www.w3.org/2000/svg", "title");
        title.textContent = `Elle çizilen (${labels[box.kind] || box.kind}) — Silmek için tıklayın`;
        rect.append(title);
        rect.addEventListener("click", (ev) => {
          ev.stopPropagation();
          manualBoxes = manualBoxes.filter((m) => m.id !== box.id);
          renderEditor();
        });
        overlaySvg.append(rect);
      });
  }

  findingsList.replaceChildren();
  const pageFindings = editorSession.findings.filter((item) => !hasPages || item.page === currentPage);
  pageFindings.forEach((item) => {
    const li = document.createElement("li");
    li.className = `finding-row${item.selected ? "" : " is-rejected"}`;
    const left = document.createElement("div");
    left.className = "finding-row-left";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = item.selected;
    cb.addEventListener("change", () => {
      item.selected = cb.checked;
      renderEditor();
    });
    const info = document.createElement("div");
    const title = document.createElement("div");
    title.className = "finding-row-title";
    title.textContent = labels[item.kind] || item.kind;
    const meta = document.createElement("div");
    meta.className = "finding-row-meta";
    meta.textContent = `${item.location} · ${item.source}`;
    info.append(title, meta);
    left.append(cb, info);

    const badge = document.createElement("span");
    badge.className = `conf-badge ${item.band}`;
    badge.textContent = `%${Math.round(item.confidence * 100)}`;
    li.append(left, badge);
    li.addEventListener("click", (ev) => {
      if (ev.target !== cb) {
        item.selected = !item.selected;
        renderEditor();
      }
    });
    findingsList.append(li);
  });

  manualBoxes
    .filter((box) => !hasPages || box.page === currentPage)
    .forEach((box) => {
      const li = document.createElement("li");
      li.className = "finding-row";
      const left = document.createElement("div");
      left.className = "finding-row-left";
      const info = document.createElement("div");
      const title = document.createElement("div");
      title.className = "finding-row-title";
      title.textContent = `${labels[box.kind] || box.kind} (Elle)`;
      const meta = document.createElement("div");
      meta.className = "finding-row-meta";
      meta.textContent = `Sayfa ${box.page + 1} · Silmek için tıklayın`;
      info.append(title, meta);
      left.append(info);
      const badge = document.createElement("span");
      badge.className = "conf-badge manual";
      badge.textContent = "ELLE";
      li.append(left, badge);
      li.addEventListener("click", () => {
        manualBoxes = manualBoxes.filter((m) => m.id !== box.id);
        renderEditor();
      });
      findingsList.append(li);
    });

  const activeAuto = editorSession.findings.filter((item) => item.selected).length;
  selectedCount.textContent = String(activeAuto + manualBoxes.length);
}

function svgNormPoint(event) {
  const box = overlaySvg.getBoundingClientRect();
  const x = Math.max(0, Math.min(1, (event.clientX - box.left) / Math.max(1, box.width)));
  const y = Math.max(0, Math.min(1, (event.clientY - box.top) / Math.max(1, box.height)));
  return [x, y];
}

overlaySvg.addEventListener("mousedown", (event) => {
  if (!editorSession || editorSession.pages.length === 0) return;
  if (event.target !== overlaySvg) return;
  dragStart = svgNormPoint(event);
  draftRect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  draftRect.setAttribute("class", "draft-box");
  overlaySvg.append(draftRect);
});

window.addEventListener("mousemove", (event) => {
  if (!dragStart || !draftRect) return;
  const [cx, cy] = svgNormPoint(event);
  const x0 = Math.min(dragStart[0], cx);
  const y0 = Math.min(dragStart[1], cy);
  const w = Math.abs(cx - dragStart[0]);
  const h = Math.abs(cy - dragStart[1]);
  draftRect.setAttribute("x", String(x0 * 1000));
  draftRect.setAttribute("y", String(y0 * 1000));
  draftRect.setAttribute("width", String(w * 1000));
  draftRect.setAttribute("height", String(h * 1000));
});

window.addEventListener("mouseup", (event) => {
  if (!dragStart) return;
  const [cx, cy] = svgNormPoint(event);
  const x0 = Math.min(dragStart[0], cx);
  const y0 = Math.min(dragStart[1], cy);
  const x1 = Math.max(dragStart[0], cx);
  const y1 = Math.max(dragStart[1], cy);
  if (draftRect) draftRect.remove();
  dragStart = null;
  draftRect = null;
  if (x1 - x0 > 0.008 && y1 - y0 > 0.008) {
    manualCounter += 1;
    manualBoxes.push({
      id: `m_${manualCounter}`,
      page: currentPage,
      rect: [x0, y0, x1, y1],
      kind: manualKindSelect.value || "MANUAL",
    });
    renderEditor();
  }
});

prevPageBtn.addEventListener("click", () => {
  if (currentPage > 0) {
    currentPage -= 1;
    renderEditor();
  }
});

nextPageBtn.addEventListener("click", () => {
  if (editorSession && currentPage < editorSession.pages.length - 1) {
    currentPage += 1;
    renderEditor();
  }
});

thresholdSlider.addEventListener("input", () => {
  const pct = Number(thresholdSlider.value);
  thresholdValue.textContent = `%${pct}`;
  if (!editorSession) return;
  const cutoff = pct / 100;
  editorSession.findings.forEach((item) => {
    item.selected = item.confidence >= cutoff;
  });
  renderEditor();
});

inspectButton.addEventListener("click", async () => {
  clearError();
  if (!chosenFile) {
    showError("Önce incelenecek belgeyi seçin.");
    return;
  }
  inspectButton.disabled = true;
  submitButton.disabled = true;
  processing.hidden = false;
  result.hidden = true;
  const body = new FormData();
  body.append("file", chosenFile);

  try {
    const response = await fetch("/api/inspect", { method: "POST", body });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || "Belge incelenirken hata oluştu.");
    }
    editorSession = await response.json();
    currentPage = 0;
    manualBoxes = [];
    thresholdSlider.value = "55";
    thresholdValue.textContent = "%55";
    editorPanel.hidden = false;
    renderEditor();
    editorPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    showError(error.message);
  } finally {
    processing.hidden = true;
    inspectButton.disabled = false;
    submitButton.disabled = false;
  }
});

cancelEditorBtn.addEventListener("click", async () => {
  if (editorSession) {
    fetch(`/api/session/${editorSession.session_id}`, { method: "DELETE" }).catch(() => {});
  }
  editorSession = null;
  manualBoxes = [];
  editorPanel.hidden = true;
});

applyEditorBtn.addEventListener("click", async () => {
  if (!editorSession) return;
  clearError();
  applyEditorBtn.disabled = true;
  processing.hidden = false;
  try {
    const approvedIds = editorSession.findings.filter((item) => item.selected).map((item) => item.id);
    const response = await fetch("/api/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: editorSession.session_id,
        approved_ids: approvedIds,
        manual_boxes: manualBoxes.map(({ page, rect, kind }) => ({ page, rect, kind })),
      }),
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || "Maskeleme uygulanırken hata oluştu.");
    }
    const blob = await response.blob();
    editorPanel.hidden = true;
    editorSession = null;
    manualBoxes = [];
    showResultFromResponse(response, blob);
  } catch (error) {
    showError(error.message);
  } finally {
    processing.hidden = true;
    applyEditorBtn.disabled = false;
  }
});
