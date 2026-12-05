/* Mask Data — Calcite Enterprise Web App & Independent Manual Redaction Studio */

const LABELS = {
  TCKN: "T.C. Kimlik No",
  EMAIL: "E-posta",
  PHONE: "Telefon",
  PERSON: "Ad-Soyad",
  PROVIDER: "Hekim / Personel",
  ORGANIZATION: "Kurum / Şirket",
  BIRTH_DATE: "Doğum Tarihi",
  BIRTH_PLACE: "Doğum Yeri",
  SEX: "Cinsiyet",
  AGE: "Yaş",
  DEMOGRAPHIC: "Doğum / Cinsiyet / Yaş",
  NATIONALITY: "Uyruk",
  MARITAL_STATUS: "Medeni Durum",
  BARCODE: "QR / Barkod",
  ADDRESS: "Adres",
  PATIENT_ID: "Protokol / Dosya No",
  IDENTIFIER: "Kimlik / Poliçe / Sicil No",
  IBAN: "IBAN",
  CREDIT_CARD: "Kredi Kartı",
  PLATE: "Araç Plakası",
  VIN: "Şasi No (VIN)",
  MRZ: "Kimlik MRZ",
  DATE: "Tarih",
  SIGNATURE: "İmza / Kaşe",
  FINANCIAL: "IBAN / Kart",
  CUSTOM: "Özel Etiket",
  MANUAL: "Manuel Alan",
  LABELLED_VALUE: "Etiketli Alan",
};

const MANUAL_KINDS = [
  ["PERSON", "Ad-Soyad"],
  ["TCKN", "TCKN"],
  ["PHONE", "Telefon"],
  ["ADDRESS", "Adres"],
  ["PLATE", "Plaka / Şasi"],
  ["SIGNATURE", "İmza / Kaşe"],
  ["FINANCIAL", "IBAN / Kart"],
  ["CUSTOM", "Özel"],
];

// --- Shared DOM & Alerts ----------------------------------------------------
const tabAuto = document.querySelector("#tab-auto");
const tabManual = document.querySelector("#tab-manual");
const tabSystem = document.querySelector("#tab-system");
const panelAuto = document.querySelector("#panel-auto");
const panelManual = document.querySelector("#panel-manual");
const panelSystem = document.querySelector("#panel-system");
const engineHealth = document.querySelector("#engine-health");
const errorSummary = document.querySelector("#error-summary");
const errorText = document.querySelector("#error-text");
const dismissErrorBtn = document.querySelector("#dismiss-error");

function showError(message) {
  errorText.textContent = message;
  errorSummary.hidden = false;
  errorSummary.focus();
}

function clearError() {
  errorSummary.hidden = true;
  errorText.textContent = "";
}

dismissErrorBtn.addEventListener("click", clearError);

function humanSize(bytes) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function decodeBase64Json(value) {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, "=");
  return JSON.parse(atob(padded));
}

// --- Mode Tab Switching -----------------------------------------------------
function switchMode(mode) {
  clearError();
  const modes = [
    ["auto", tabAuto, panelAuto],
    ["manual", tabManual, panelManual],
    ["system", tabSystem, panelSystem],
  ];
  modes.forEach(([key, tabEl, panelEl]) => {
    const active = mode === key;
    tabEl.classList.toggle("is-active", active);
    tabEl.setAttribute("aria-selected", String(active));
    panelEl.hidden = !active;
  });
  if (mode === "system") loadSystemStatus();
}

tabAuto.addEventListener("click", () => switchMode("auto"));
tabManual.addEventListener("click", () => switchMode("manual"));
tabSystem.addEventListener("click", () => switchMode("system"));

// --- Engine Health, Formats & Presets Boot ----------------------------------
let supportedExtensions = new Set([
  "pdf", "xlsx", "xlsm", "xls", "docx",
  "jpg", "jpeg", "png", "tiff", "tif", "bmp", "webp",
  "txt", "md", "csv", "tsv", "json", "html", "xml", "rtf",
]);
let selectedPreset = "medical";

fetch("/health")
  .then((r) => r.json())
  .then((data) => {
    const parts = ["Yerel"];
    if (data.ner_available) parts.push("NER Hazır");
    if (data.ocr_available) parts.push("OCR Hazır");
    engineHealth.querySelector("span:last-child").textContent = parts.join(" · ");
  })
  .catch(() => {});

fetch("/formats")
  .then((r) => r.json())
  .then((data) => {
    supportedExtensions = new Set(data.extensions.map((ext) => ext.replace(/^\./, "")));
    autoInput.accept = data.accept;
  })
  .catch(() => {});

const presetList = document.querySelector("#preset-list");
fetch("/api/presets")
  .then((r) => r.json())
  .then((data) => {
    if (!data.presets || !data.presets.length) return;
    presetList.replaceChildren();
    data.presets.forEach((preset, idx) => {
      const label = document.createElement("label");
      label.className = `preset-item${idx === 0 ? " is-selected" : ""}`;
      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = "preset";
      radio.value = preset.id;
      radio.checked = idx === 0;
      radio.addEventListener("change", () => {
        selectedPreset = preset.id;
        presetList.querySelectorAll(".preset-item").forEach((el) => el.classList.remove("is-selected"));
        label.classList.add("is-selected");
      });
      const body = document.createElement("span");
      body.className = "preset-body";
      const strong = document.createElement("strong");
      strong.textContent = preset.name;
      const small = document.createElement("small");
      small.textContent = preset.description;
      body.append(strong, small);
      label.append(radio, body);
      presetList.append(label);
    });
  })
  .catch(() => {});

// ============================================================================
// PANEL 1: OTOMATİK & ÇOKLU BELGE FİLTRELEME (SINGLE + MULTI-PDF BATCH)
// ============================================================================
const maskForm = document.querySelector("#mask-form");
const autoInput = document.querySelector("#file-input");
const autoDropzone = document.querySelector("#dropzone");
const queueBox = document.querySelector("#queue-box");
const queueSummary = document.querySelector("#queue-summary");
const fileQueueList = document.querySelector("#file-queue");
const addMoreBtn = document.querySelector("#add-more-btn");
const clearFilesBtn = document.querySelector("#clear-files-btn");
const submitButton = document.querySelector("#submit-button");
const submitLabel = document.querySelector("#submit-label");
const inspectButton = document.querySelector("#inspect-button");
const batchHint = document.querySelector("#batch-hint");
const processingBox = document.querySelector("#processing");
const processingTitle = document.querySelector("#processing-title");
const processingDesc = document.querySelector("#processing-desc");
const resultBox = document.querySelector("#result");
const resultHeading = document.querySelector("#result-heading");
const downloadLink = document.querySelector("#download-link");
const downloadLabel = document.querySelector("#download-label");
const entityMetricLabel = document.querySelector("#entity-metric-label");

const optStampLabels = document.querySelector("#opt-stamp-labels");
const optPassword = document.querySelector("#opt-password");
const optAllowlist = document.querySelector("#opt-allowlist");
const optDenylist = document.querySelector("#opt-denylist");

let queuedFiles = [];
let autoDownloadUrl = null;

function validateFile(file, allowedSet = supportedExtensions) {
  const ext = (file.name.toLowerCase().split(".").pop() || "").trim();
  if (!allowedSet.has(ext)) return `${file.name}: Desteklenmeyen dosya biçimi.`;
  if (file.size === 0) return `${file.name}: Boş dosya işlenemez.`;
  if (file.size > 50 * 1024 * 1024) return `${file.name}: 50 MB sınırını aşıyor.`;
  return null;
}

function isKvkkApproved() {
  const el = document.querySelector("#kvkk-consent-ack");
  return !el || el.checked;
}

function isTrainingConsentGiven() {
  const el = document.querySelector("#kvkk-training-consent");
  return Boolean(el && el.checked);
}

function renderFileQueue() {
  fileQueueList.replaceChildren();
  const count = queuedFiles.length;
  const approved = isKvkkApproved();
  queueBox.hidden = count === 0;
  submitButton.disabled = count === 0 || !approved;
  // Ön inceleme stüdyosu tekli PDF/görsel için aktiftir
  const canInspectSingle = count === 1 && ["pdf", "jpg", "jpeg", "png", "tiff", "tif", "bmp", "webp"].includes(
    (queuedFiles[0].name.toLowerCase().split(".").pop() || "")
  );
  inspectButton.disabled = !canInspectSingle || !approved;
  batchHint.hidden = count <= 1;

  if (count === 0) {
    submitLabel.textContent = "Kimlik verilerini maskele";
    queueSummary.textContent = "0 belge seçildi";
    return;
  }

  const totalBytes = queuedFiles.reduce((acc, f) => acc + f.size, 0);
  queueSummary.textContent = `${count} belge seçildi · Toplam ${humanSize(totalBytes)}`;
  submitLabel.textContent = count > 1 ? `${count} Belgeyi Toplu Maskele (ZIP)` : "Kimlik verilerini maskele";

  queuedFiles.forEach((file, index) => {
    const li = document.createElement("li");
    li.className = "file-queue-item";
    const meta = document.createElement("div");
    meta.className = "file-queue-meta";
    const ext = document.createElement("span");
    ext.className = "ext-tag";
    ext.textContent = (file.name.split(".").pop() || "?").toUpperCase();
    const name = document.createElement("span");
    name.className = "file-queue-name";
    name.textContent = file.name;
    name.title = file.name;
    const size = document.createElement("span");
    size.className = "file-queue-size";
    size.textContent = humanSize(file.size);
    meta.append(ext, name, size);

    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "remove-file-btn";
    rm.setAttribute("aria-label", `${file.name} dosyasını listeden çıkar`);
    rm.textContent = "×";
    rm.addEventListener("click", () => {
      queuedFiles.splice(index, 1);
      renderFileQueue();
    });
    li.append(meta, rm);
    fileQueueList.append(li);
  });
}

function addFilesToQueue(fileList) {
  clearError();
  resultBox.hidden = true;
  const errors = [];
  for (const file of Array.from(fileList)) {
    if (queuedFiles.length >= 50) {
      errors.push("Tek seferde en fazla 50 belge eklenebilir.");
      break;
    }
    const err = validateFile(file);
    if (err) {
      errors.push(err);
      continue;
    }
    const dup = queuedFiles.some((existing) => existing.name === file.name && existing.size === file.size);
    if (!dup) queuedFiles.push(file);
  }
  autoInput.value = "";
  renderFileQueue();
  if (errors.length) showError(errors.join(" "));
}

autoInput.addEventListener("change", () => {
  if (autoInput.files && autoInput.files.length) addFilesToQueue(autoInput.files);
});

addMoreBtn.addEventListener("click", () => autoInput.click());
clearFilesBtn.addEventListener("click", () => {
  queuedFiles = [];
  autoInput.value = "";
  resultBox.hidden = true;
  clearError();
  renderFileQueue();
});

["dragenter", "dragover"].forEach((ev) => {
  autoDropzone.addEventListener(ev, (e) => {
    e.preventDefault();
    autoDropzone.classList.add("is-dragging");
  });
});
["dragleave", "drop"].forEach((ev) => {
  autoDropzone.addEventListener(ev, (e) => {
    e.preventDefault();
    autoDropzone.classList.remove("is-dragging");
  });
});
autoDropzone.addEventListener("drop", (e) => {
  if (e.dataTransfer.files && e.dataTransfer.files.length) addFilesToQueue(e.dataTransfer.files);
});

function appendPolicyFormData(body) {
  body.append("preset", selectedPreset);
  body.append("stamp_labels", optStampLabels.checked ? "true" : "false");
  body.append("training_consent", isTrainingConsentGiven() ? "true" : "false");
  if (optPassword.value) body.append("password", optPassword.value);
  if (optAllowlist.value.trim()) body.append("allowlist", optAllowlist.value.trim());
  if (optDenylist.value.trim()) body.append("denylist", optDenylist.value.trim());
}

let lastConsentId = null;

function updateConsentResultState(response) {
  const consentId = response.headers.get("X-Consent-Id") || "";
  lastConsentId = consentId || null;
  const delBtn = document.querySelector("#delete-consent-btn");
  const note = document.querySelector("#result-privacy-note");
  if (delBtn) delBtn.hidden = !lastConsentId;
  if (note) {
    note.textContent = lastConsentId
      ? "Açık rızanız doğrultusunda maskelenmiş çıktı model eğitimi için kaydedildi. Dilediğiniz an 'Eğitim Verimi Sunucudan Sil' düğmesiyle geri çekip silebilirsiniz."
      : "Sunucu tarafındaki geçici dosya indirme sonrası otomatik silinmiştir. Paylaşmadan önce maskelenen alanları gözle kontrol edin.";
  }
}

function showSingleResult(response, blob) {
  if (autoDownloadUrl) URL.revokeObjectURL(autoDownloadUrl);
  autoDownloadUrl = URL.createObjectURL(blob);
  downloadLink.href = autoDownloadUrl;
  downloadLink.download = response.headers.get("X-Mask-Filename") || "guvenli-belge";
  downloadLabel.textContent = "Güvenli dosyayı indir";
  resultHeading.textContent = "Maskelenmiş kopya hazır";

  const counts = decodeBase64Json(response.headers.get("X-Mask-Counts") || "e30=");
  document.querySelector("#redacted-count").textContent = response.headers.get("X-Mask-Redacted") || "0";
  document.querySelector("#entity-count").textContent = String(Object.keys(counts).length);
  entityMetricLabel.textContent = "Veri kategorisi";

  const entityList = document.querySelector("#entity-list");
  entityList.replaceChildren();
  Object.entries(counts).forEach(([kind, count]) => {
    const li = document.createElement("li");
    li.textContent = `${LABELS[kind] || kind}: ${count}`;
    entityList.append(li);
  });
  updateConsentResultState(response);
  resultBox.hidden = false;
  resultBox.focus();
}

function showBatchResult(response, blob) {
  if (autoDownloadUrl) URL.revokeObjectURL(autoDownloadUrl);
  autoDownloadUrl = URL.createObjectURL(blob);
  downloadLink.href = autoDownloadUrl;
  downloadLink.download = response.headers.get("X-Mask-Filename") || "maskelenmis-belgeler.zip";
  downloadLabel.textContent = "Toplu ZIP arşivini indir";
  resultHeading.textContent = "Toplu maskeleme tamamlandı";

  const summary = decodeBase64Json(response.headers.get("X-Mask-Batch-Summary") || "e30=");
  document.querySelector("#redacted-count").textContent = String(summary.redacted ?? 0);
  document.querySelector("#entity-count").textContent = `${summary.succeeded ?? 0} / ${(summary.succeeded ?? 0) + (summary.failed ?? 0)}`;
  entityMetricLabel.textContent = "Başarılı belge";

  const entityList = document.querySelector("#entity-list");
  entityList.replaceChildren();
  const sItem = document.createElement("li");
  sItem.textContent = `Başarılı: ${summary.succeeded ?? 0} belge`;
  entityList.append(sItem);
  if ((summary.failed ?? 0) > 0) {
    const fItem = document.createElement("li");
    fItem.textContent = `Hatalı: ${summary.failed} (ZIP içi rapor.json'a bakın)`;
    entityList.append(fItem);
  }
  const rItem = document.createElement("li");
  rItem.textContent = "ZIP içinde ham PII içermeyen rapor.json mevcut";
  entityList.append(rItem);

  updateConsentResultState(response);
  resultBox.hidden = false;
  resultBox.focus();
}

maskForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();
  if (!isKvkkApproved()) {
    showError("Devam etmek için önce KVKK Aydınlatma Metni ve Veri Saklama Politikası onay kutusunu işaretlemelisiniz.");
    return;
  }
  if (!queuedFiles.length) {
    showError("Önce en az bir belge seçin.");
    return;
  }

  const isBatch = queuedFiles.length > 1;
  submitButton.disabled = true;
  inspectButton.disabled = true;
  processingBox.hidden = false;
  resultBox.hidden = true;
  processingTitle.textContent = isBatch
    ? `${queuedFiles.length} belge paralel olarak maskeleniyor`
    : "Belge taranıyor ve güvenli kopya hazırlanıyor";
  processingDesc.textContent = isBatch
    ? "Tüm dosyalar seçili kurumsal profille işlenip rapor.json ile tek ZIP arşivinde toplanıyor."
    : "Kişisel veriler tespit ediliyor, kalıcı olarak kaldırılıyor ve çıktı doğrulanıyor.";

  const body = new FormData();
  appendPolicyFormData(body);
  if (isBatch) {
    queuedFiles.forEach((f) => body.append("files", f));
  } else {
    body.append("file", queuedFiles[0]);
  }

  try {
    const endpoint = isBatch ? "/api/mask-batch" : "/mask";
    const response = await fetch(endpoint, { method: "POST", body });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || "Belge işlenirken beklenmeyen bir hata oluştu.");
    }
    const blob = await response.blob();
    if (isBatch) {
      showBatchResult(response, blob);
    } else {
      showSingleResult(response, blob);
    }
  } catch (error) {
    showError(error.message);
  } finally {
    processingBox.hidden = true;
    renderFileQueue();
  }
});

// --- Panel 1: Auto Review & Confirmation Studio -----------------------------
const autoEditorPanel = document.querySelector("#auto-editor-panel");
const autoPageImage = document.querySelector("#auto-page-image");
const autoOverlaySvg = document.querySelector("#auto-overlay-svg");
const autoPageNav = document.querySelector("#auto-page-nav");
const autoPrevPageBtn = document.querySelector("#auto-prev-page");
const autoNextPageBtn = document.querySelector("#auto-next-page");
const autoPageIndicator = document.querySelector("#auto-page-indicator");
const autoFindingsList = document.querySelector("#auto-findings-list");
const autoSelectedCount = document.querySelector("#auto-selected-count");
const thresholdSlider = document.querySelector("#threshold-slider");
const thresholdValue = document.querySelector("#threshold-value");
const autoManualKind = document.querySelector("#auto-manual-kind");
const autoStampLabels = document.querySelector("#auto-stamp-labels");
const autoCancelBtn = document.querySelector("#auto-cancel-btn");
const autoApplyBtn = document.querySelector("#auto-apply-btn");

let autoSession = null;
let autoPage = 0;
let autoExtraBoxes = [];
let autoExtraSeq = 0;
let autoDragStart = null;
let autoDraftRect = null;

function svgNormPoint(svgEl, event) {
  const rect = svgEl.getBoundingClientRect();
  const x = Math.max(0, Math.min(1, (event.clientX - rect.left) / Math.max(1, rect.width)));
  const y = Math.max(0, Math.min(1, (event.clientY - rect.top) / Math.max(1, rect.height)));
  return [x, y];
}

function renderAutoEditor() {
  if (!autoSession) return;
  const pages = autoSession.pages || [];
  autoPageNav.hidden = pages.length <= 1;
  autoPageIndicator.textContent = `Sayfa ${autoPage + 1} / ${Math.max(1, pages.length)}`;
  autoPrevPageBtn.disabled = autoPage <= 0;
  autoNextPageBtn.disabled = autoPage >= pages.length - 1;

  if (pages.length) {
    autoPageImage.hidden = false;
    autoPageImage.src = pages[autoPage].url;
    autoOverlaySvg.setAttribute("viewBox", "0 0 1000 1000");
    autoOverlaySvg.setAttribute("preserveAspectRatio", "none");
  }

  autoOverlaySvg.replaceChildren();
  autoSession.findings
    .filter((f) => f.page === autoPage)
    .forEach((item) => {
      item.rects.forEach(([x0, y0, x1, y1]) => {
        const r = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        r.setAttribute("x", String(x0 * 1000));
        r.setAttribute("y", String(y0 * 1000));
        r.setAttribute("width", String(Math.max(4, (x1 - x0) * 1000)));
        r.setAttribute("height", String(Math.max(4, (y1 - y0) * 1000)));
        r.setAttribute("class", `finding-box band-${item.band}${item.selected ? "" : " is-rejected"}`);
        const t = document.createElementNS("http://www.w3.org/2000/svg", "title");
        t.textContent = `${LABELS[item.kind] || item.kind} (%${Math.round(item.confidence * 100)})`;
        r.append(t);
        r.addEventListener("click", (ev) => {
          ev.stopPropagation();
          item.selected = !item.selected;
          renderAutoEditor();
        });
        autoOverlaySvg.append(r);
      });
    });

  autoExtraBoxes
    .filter((b) => b.page === autoPage)
    .forEach((box) => {
      const [x0, y0, x1, y1] = box.rect;
      const r = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      r.setAttribute("x", String(x0 * 1000));
      r.setAttribute("y", String(y0 * 1000));
      r.setAttribute("width", String(Math.max(4, (x1 - x0) * 1000)));
      r.setAttribute("height", String(Math.max(4, (y1 - y0) * 1000)));
      r.setAttribute("class", "finding-box band-manual");
      r.addEventListener("click", (ev) => {
        ev.stopPropagation();
        autoExtraBoxes = autoExtraBoxes.filter((m) => m.id !== box.id);
        renderAutoEditor();
      });
      autoOverlaySvg.append(r);
    });

  autoFindingsList.replaceChildren();
  autoSession.findings
    .filter((f) => f.page === autoPage)
    .forEach((item) => {
      const li = document.createElement("li");
      li.className = `finding-row${item.selected ? "" : " is-rejected"}`;
      const left = document.createElement("div");
      left.className = "finding-row-left";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = item.selected;
      cb.addEventListener("change", () => {
        item.selected = cb.checked;
        renderAutoEditor();
      });
      const info = document.createElement("div");
      const title = document.createElement("div");
      title.className = "finding-row-title";
      title.textContent = LABELS[item.kind] || item.kind;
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
          renderAutoEditor();
        }
      });
      autoFindingsList.append(li);
    });

  autoExtraBoxes
    .filter((b) => b.page === autoPage)
    .forEach((box) => {
      const li = document.createElement("li");
      li.className = "finding-row is-active-row";
      const left = document.createElement("div");
      left.className = "finding-row-left";
      const info = document.createElement("div");
      const title = document.createElement("div");
      title.className = "finding-row-title";
      title.textContent = `${LABELS[box.kind] || box.kind} (Elle)`;
      const meta = document.createElement("div");
      meta.className = "finding-row-meta";
      meta.textContent = `Sayfa ${box.page + 1} · Kaldırmak için tıklayın`;
      info.append(title, meta);
      left.append(info);
      const badge = document.createElement("span");
      badge.className = "conf-badge manual";
      badge.textContent = "ELLE";
      li.append(left, badge);
      li.addEventListener("click", () => {
        autoExtraBoxes = autoExtraBoxes.filter((m) => m.id !== box.id);
        renderAutoEditor();
      });
      autoFindingsList.append(li);
    });

  const activeAuto = autoSession.findings.filter((f) => f.selected).length;
  autoSelectedCount.textContent = String(activeAuto + autoExtraBoxes.length);
}

autoOverlaySvg.addEventListener("mousedown", (ev) => {
  if (!autoSession || !autoSession.pages.length || ev.target !== autoOverlaySvg) return;
  autoDragStart = svgNormPoint(autoOverlaySvg, ev);
  autoDraftRect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  autoDraftRect.setAttribute("class", "draft-box");
  autoOverlaySvg.append(autoDraftRect);
});

window.addEventListener("mousemove", (ev) => {
  if (autoDragStart && autoDraftRect) {
    const [cx, cy] = svgNormPoint(autoOverlaySvg, ev);
    autoDraftRect.setAttribute("x", String(Math.min(autoDragStart[0], cx) * 1000));
    autoDraftRect.setAttribute("y", String(Math.min(autoDragStart[1], cy) * 1000));
    autoDraftRect.setAttribute("width", String(Math.abs(cx - autoDragStart[0]) * 1000));
    autoDraftRect.setAttribute("height", String(Math.abs(cy - autoDragStart[1]) * 1000));
  }
  if (manualDragStart && manualDraftRect) {
    const [cx, cy] = svgNormPoint(manualOverlaySvg, ev);
    manualDraftRect.setAttribute("x", String(Math.min(manualDragStart[0], cx) * 1000));
    manualDraftRect.setAttribute("y", String(Math.min(manualDragStart[1], cy) * 1000));
    manualDraftRect.setAttribute("width", String(Math.abs(cx - manualDragStart[0]) * 1000));
    manualDraftRect.setAttribute("height", String(Math.abs(cy - manualDragStart[1]) * 1000));
  }
});

window.addEventListener("mouseup", (ev) => {
  if (autoDragStart) {
    const [cx, cy] = svgNormPoint(autoOverlaySvg, ev);
    const [x0, y0] = [Math.min(autoDragStart[0], cx), Math.min(autoDragStart[1], cy)];
    const [x1, y1] = [Math.max(autoDragStart[0], cx), Math.max(autoDragStart[1], cy)];
    if (autoDraftRect) autoDraftRect.remove();
    autoDragStart = null;
    autoDraftRect = null;
    if (x1 - x0 > 0.008 && y1 - y0 > 0.008) {
      autoExtraSeq += 1;
      autoExtraBoxes.push({ id: `ae_${autoExtraSeq}`, page: autoPage, rect: [x0, y0, x1, y1], kind: autoManualKind.value });
      renderAutoEditor();
    }
  }
  if (manualDragStart) {
    const [cx, cy] = svgNormPoint(manualOverlaySvg, ev);
    const [x0, y0] = [Math.min(manualDragStart[0], cx), Math.min(manualDragStart[1], cy)];
    const [x1, y1] = [Math.max(manualDragStart[0], cx), Math.max(manualDragStart[1], cy)];
    if (manualDraftRect) manualDraftRect.remove();
    manualDragStart = null;
    manualDraftRect = null;
    if (x1 - x0 > 0.006 && y1 - y0 > 0.006) {
      addManualBox(manualPage, [x0, y0, x1, y1]);
    }
  }
});

autoPrevPageBtn.addEventListener("click", () => { if (autoPage > 0) { autoPage -= 1; renderAutoEditor(); } });
autoNextPageBtn.addEventListener("click", () => { if (autoSession && autoPage < autoSession.pages.length - 1) { autoPage += 1; renderAutoEditor(); } });

thresholdSlider.addEventListener("input", () => {
  const pct = Number(thresholdSlider.value);
  thresholdValue.textContent = `%${pct}`;
  if (!autoSession) return;
  autoSession.findings.forEach((f) => { f.selected = f.confidence >= pct / 100; });
  renderAutoEditor();
});

inspectButton.addEventListener("click", async () => {
  clearError();
  if (queuedFiles.length !== 1) return;
  inspectButton.disabled = true;
  submitButton.disabled = true;
  processingBox.hidden = false;
  resultBox.hidden = true;
  processingTitle.textContent = "Ön inceleme hazırlanıyor";
  processingDesc.textContent = "Belge sayfaları taranıp etkileşimli onay stüdyosunda açılıyor.";

  const body = new FormData();
  body.append("file", queuedFiles[0]);
  body.append("mode", "auto");
  body.append("preset", selectedPreset);
  if (optPassword.value) body.append("password", optPassword.value);

  try {
    const resp = await fetch("/api/inspect", { method: "POST", body });
    if (!resp.ok) {
      const p = await resp.json().catch(() => ({}));
      throw new Error(p.detail || "Belge incelenirken hata oluştu.");
    }
    autoSession = await resp.json();
    autoPage = 0;
    autoExtraBoxes = [];
    autoStampLabels.checked = optStampLabels.checked;
    thresholdSlider.value = "55";
    thresholdValue.textContent = "%55";
    autoEditorPanel.hidden = false;
    renderAutoEditor();
    autoEditorPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    showError(err.message);
  } finally {
    processingBox.hidden = true;
    renderFileQueue();
  }
});

autoCancelBtn.addEventListener("click", async () => {
  if (autoSession && autoSession.session_id) {
    await deleteServerSession(autoSession.session_id);
  }
  autoSession = null;
  autoExtraBoxes = [];
  autoEditorPanel.hidden = true;
});

autoApplyBtn.addEventListener("click", async () => {
  if (!autoSession) return;
  clearError();
  autoApplyBtn.disabled = true;
  processingBox.hidden = false;
  try {
    const approvedIds = autoSession.findings.filter((f) => f.selected).map((f) => f.id);
    const resp = await fetch("/api/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: autoSession.session_id,
        approved_ids: approvedIds,
        manual_boxes: autoExtraBoxes.map(({ page, rect, kind }) => ({ page, rect, kind })),
        stamp_labels: autoStampLabels.checked,
        training_consent: isTrainingConsentGiven(),
      }),
    });
    if (!resp.ok) {
      const p = await resp.json().catch(() => ({}));
      throw new Error(p.detail || "Maskeleme uygulanırken hata oluştu.");
    }
    const blob = await resp.blob();
    autoEditorPanel.hidden = true;
    autoSession = null;
    autoExtraBoxes = [];
    showSingleResult(resp, blob);
  } catch (err) {
    showError(err.message);
  } finally {
    processingBox.hidden = true;
    autoApplyBtn.disabled = false;
  }
});

// ============================================================================
// PANEL 2: BAĞIMSIZ ELLE MANUEL FİLTRELEME & ETİKETLEME STÜDYOSU
// ============================================================================
const manualEmptyState = document.querySelector("#manual-empty-state");
const manualWorkspace = document.querySelector("#manual-workspace");
const manualDropzone = document.querySelector("#manual-dropzone");
const manualFileInput = document.querySelector("#manual-file-input");
const manualPassword = document.querySelector("#manual-password");
const manualDocName = document.querySelector("#manual-doc-name");
const manualLabelChips = document.querySelector("#manual-label-chips");
const manualCustomLabel = document.querySelector("#manual-custom-label");
const manualStampLabels = document.querySelector("#manual-stamp-labels");
const manualCanvasStage = document.querySelector("#manual-canvas-stage");
const manualPageImage = document.querySelector("#manual-page-image");
const manualOverlaySvg = document.querySelector("#manual-overlay-svg");
const manualPrevPage = document.querySelector("#manual-prev-page");
const manualNextPage = document.querySelector("#manual-next-page");
const manualPageIndicator = document.querySelector("#manual-page-indicator");
const manualZoomOut = document.querySelector("#manual-zoom-out");
const manualZoomIn = document.querySelector("#manual-zoom-in");
const manualZoomReset = document.querySelector("#manual-zoom-reset");
const manualZoomVal = document.querySelector("#manual-zoom-val");
const manualUndoBtn = document.querySelector("#manual-undo-btn");
const manualClearPageBtn = document.querySelector("#manual-clear-page-btn");
const manualExportJsonBtn = document.querySelector("#manual-export-json-btn");
const manualCloseBtn = document.querySelector("#manual-close-btn");
const manualApplyBtn = document.querySelector("#manual-apply-btn");
const manualBoxCount = document.querySelector("#manual-box-count");
const manualBoxesList = document.querySelector("#manual-boxes-list");
const manualResultBanner = document.querySelector("#manual-result-banner");
const manualDownloadLink = document.querySelector("#manual-download-link");

const MANUAL_ALLOWED = new Set(["pdf", "jpg", "jpeg", "png", "tiff", "tif", "bmp", "webp"]);

let manualSession = null;
let manualPage = 0;
let manualZoom = 1.0;
let activeManualKind = "PERSON";
let manualStudioBoxes = [];
let manualUndoStack = [];
let manualBoxSeq = 0;
let selectedManualId = null;
let manualDragStart = null;
let manualDraftRect = null;
let manualDownloadUrl = null;
let manualSourceFilename = "";

manualLabelChips.addEventListener("click", (ev) => {
  const chip = ev.target.closest(".label-chip");
  if (!chip) return;
  activeManualKind = chip.dataset.kind || "CUSTOM";
  manualLabelChips.querySelectorAll(".label-chip").forEach((c) => c.classList.remove("is-active"));
  chip.classList.add("is-active");
});

function defaultStampText(kind) {
  const custom = manualCustomLabel.value.trim();
  if (custom) return custom.startsWith("[") ? custom : `[${custom}]`;
  return `[${kind}]`;
}

function pushUndoState() {
  manualUndoStack.push(JSON.parse(JSON.stringify(manualStudioBoxes)));
  if (manualUndoStack.length > 40) manualUndoStack.shift();
}

function addManualBox(page, rect) {
  pushUndoState();
  manualBoxSeq += 1;
  const id = `mb_${manualBoxSeq}`;
  manualStudioBoxes.push({
    id,
    page,
    rect,
    kind: activeManualKind,
    label: defaultStampText(activeManualKind),
  });
  selectedManualId = id;
  renderManualStudio();
}

function applyManualZoom() {
  manualZoomVal.textContent = `%${Math.round(manualZoom * 100)}`;
  manualCanvasStage.style.width = `${Math.round(manualZoom * 100)}%`;
  manualCanvasStage.style.maxWidth = `${Math.round(820 * manualZoom)}px`;
}

function renderManualStudio() {
  if (!manualSession) return;
  const pages = manualSession.pages || [];
  manualPageIndicator.textContent = `Sayfa ${manualPage + 1} / ${Math.max(1, pages.length)}`;
  manualPrevPage.disabled = manualPage <= 0;
  manualNextPage.disabled = manualPage >= pages.length - 1;
  applyManualZoom();

  if (pages.length) {
    manualPageImage.src = pages[manualPage].url;
    manualOverlaySvg.setAttribute("viewBox", "0 0 1000 1000");
    manualOverlaySvg.setAttribute("preserveAspectRatio", "none");
  }

  manualOverlaySvg.replaceChildren();
  const pageBoxes = manualStudioBoxes.filter((b) => b.page === manualPage);
  pageBoxes.forEach((box, idx) => {
    const [x0, y0, x1, y1] = box.rect;
    const isSel = box.id === selectedManualId;

    const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    const r = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    r.setAttribute("x", String(x0 * 1000));
    r.setAttribute("y", String(y0 * 1000));
    r.setAttribute("width", String(Math.max(6, (x1 - x0) * 1000)));
    r.setAttribute("height", String(Math.max(6, (y1 - y0) * 1000)));
    r.setAttribute("class", `finding-box ${isSel ? "is-selected-manual" : "band-manual"}`);
    r.addEventListener("click", (ev) => {
      ev.stopPropagation();
      selectedManualId = box.id;
      renderManualStudio();
    });
    g.append(r);

    // Kutu üstünde okunaklı küçük etiket etiketi
    const badgeW = Math.min(180, Math.max(46, box.label.length * 8 + 14));
    const badgeY = Math.max(2, y0 * 1000 - 18);
    const bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    bg.setAttribute("x", String(x0 * 1000));
    bg.setAttribute("y", String(badgeY));
    bg.setAttribute("width", String(badgeW));
    bg.setAttribute("height", "18");
    bg.setAttribute("rx", "3");
    bg.setAttribute("fill", isSel ? "#111315" : "#3C4044");
    bg.style.pointerEvents = "none";

    const txt = document.createElementNS("http://www.w3.org/2000/svg", "text");
    txt.setAttribute("x", String(x0 * 1000 + 6));
    txt.setAttribute("y", String(badgeY + 13));
    txt.setAttribute("class", "box-svg-label");
    txt.textContent = `${idx + 1}. ${box.label}`;
    g.append(bg, txt);

    manualOverlaySvg.append(g);
  });

  // Sağ panel kutu & etiket düzenleyici listesi (WCAG 2.2 tek tık alternatifi)
  manualBoxesList.replaceChildren();
  manualBoxCount.textContent = String(manualStudioBoxes.length);
  manualUndoBtn.disabled = manualUndoStack.length === 0;
  manualClearPageBtn.disabled = pageBoxes.length === 0;
  manualExportJsonBtn.disabled = manualStudioBoxes.length === 0;
  manualApplyBtn.disabled = manualStudioBoxes.length === 0 || !manualSession.session_id;

  if (!manualStudioBoxes.length) {
    const empty = document.createElement("li");
    empty.className = "manual-empty-list";
    empty.textContent = "Henüz kutu çizilmedi. Üstten etiket seçip belge üzerinde sürükleyerek alan çizin.";
    manualBoxesList.append(empty);
    return;
  }

  manualStudioBoxes.forEach((box, globalIdx) => {
    const li = document.createElement("li");
    li.className = `manual-box-row${box.id === selectedManualId ? " is-active-row" : ""}`;

    const top = document.createElement("div");
    top.className = "manual-box-top";
    const titleBtn = document.createElement("button");
    titleBtn.type = "button";
    titleBtn.className = "link-btn";
    titleBtn.textContent = `#${globalIdx + 1} · Sayfa ${box.page + 1}`;
    titleBtn.addEventListener("click", () => {
      manualPage = box.page;
      selectedManualId = box.id;
      renderManualStudio();
    });

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "remove-file-btn";
    delBtn.setAttribute("aria-label", `${globalIdx + 1}. kutuyu sil`);
    delBtn.textContent = "Sil";
    delBtn.addEventListener("click", () => {
      pushUndoState();
      manualStudioBoxes = manualStudioBoxes.filter((m) => m.id !== box.id);
      if (selectedManualId === box.id) selectedManualId = null;
      renderManualStudio();
    });
    top.append(titleBtn, delBtn);

    const editRow = document.createElement("div");
    editRow.className = "manual-box-edit";
    const sel = document.createElement("select");
    sel.setAttribute("aria-label", "Kutu kategorisi");
    MANUAL_KINDS.forEach(([k, labelText]) => {
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = labelText;
      opt.selected = box.kind === k;
      sel.append(opt);
    });
    sel.addEventListener("change", () => {
      box.kind = sel.value;
      if (box.label.startsWith("[") && box.label.endsWith("]")) {
        box.label = `[${box.kind}]`;
      }
      renderManualStudio();
    });

    const lblInput = document.createElement("input");
    lblInput.type = "text";
    lblInput.value = box.label;
    lblInput.maxLength = 28;
    lblInput.setAttribute("aria-label", "Özel kutu etiketi");
    lblInput.addEventListener("change", () => {
      box.label = lblInput.value.trim() || `[${box.kind}]`;
      renderManualStudio();
    });
    editRow.append(sel, lblInput);

    li.append(top, editRow);
    manualBoxesList.append(li);
  });
}

async function openManualDocument(file) {
  clearError();
  const err = validateFile(file, MANUAL_ALLOWED);
  if (err) {
    showError(err);
    return;
  }
  const body = new FormData();
  body.append("file", file);
  body.append("mode", "manual");
  if (manualPassword.value) body.append("password", manualPassword.value);

  try {
    const resp = await fetch("/api/inspect", { method: "POST", body });
    if (!resp.ok) {
      const p = await resp.json().catch(() => ({}));
      throw new Error(p.detail || "Belge manuel stüdyoda açılamadı.");
    }
    if (manualSession && manualSession.session_id) {
      fetch(`/api/session/${manualSession.session_id}`, { method: "DELETE" }).catch(() => {});
    }
    manualSession = await resp.json();
    manualSourceFilename = file.name;
    manualDocName.textContent = file.name;
    manualPage = 0;
    manualZoom = 1.0;
    manualStudioBoxes = [];
    manualUndoStack = [];
    selectedManualId = null;
    manualResultBanner.hidden = true;
    manualEmptyState.hidden = true;
    manualWorkspace.hidden = false;
    renderManualStudio();
  } catch (error) {
    showError(error.message);
  }
}

manualFileInput.addEventListener("change", () => {
  if (manualFileInput.files[0]) openManualDocument(manualFileInput.files[0]);
  manualFileInput.value = "";
});

["dragenter", "dragover"].forEach((ev) => {
  manualDropzone.addEventListener(ev, (e) => { e.preventDefault(); manualDropzone.classList.add("is-dragging"); });
});
["dragleave", "drop"].forEach((ev) => {
  manualDropzone.addEventListener(ev, (e) => { e.preventDefault(); manualDropzone.classList.remove("is-dragging"); });
});
manualDropzone.addEventListener("drop", (e) => {
  if (e.dataTransfer.files[0]) openManualDocument(e.dataTransfer.files[0]);
});

manualOverlaySvg.addEventListener("mousedown", (ev) => {
  if (!manualSession || !manualSession.pages.length || ev.target !== manualOverlaySvg) return;
  manualDragStart = svgNormPoint(manualOverlaySvg, ev);
  manualDraftRect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  manualDraftRect.setAttribute("class", "draft-box");
  manualOverlaySvg.append(manualDraftRect);
});

manualPrevPage.addEventListener("click", () => { if (manualPage > 0) { manualPage -= 1; renderManualStudio(); } });
manualNextPage.addEventListener("click", () => { if (manualSession && manualPage < manualSession.pages.length - 1) { manualPage += 1; renderManualStudio(); } });
manualZoomIn.addEventListener("click", () => { manualZoom = Math.min(2.0, +(manualZoom + 0.25).toFixed(2)); applyManualZoom(); });
manualZoomOut.addEventListener("click", () => { manualZoom = Math.max(0.75, +(manualZoom - 0.25).toFixed(2)); applyManualZoom(); });
manualZoomReset.addEventListener("click", () => { manualZoom = 1.0; applyManualZoom(); });

manualUndoBtn.addEventListener("click", () => {
  if (!manualUndoStack.length) return;
  manualStudioBoxes = manualUndoStack.pop();
  selectedManualId = null;
  renderManualStudio();
});

manualClearPageBtn.addEventListener("click", () => {
  pushUndoState();
  manualStudioBoxes = manualStudioBoxes.filter((b) => b.page !== manualPage);
  selectedManualId = null;
  renderManualStudio();
});

manualExportJsonBtn.addEventListener("click", () => {
  const payload = {
    source_name: manualSourceFilename,
    mode: "manual",
    total_boxes: manualStudioBoxes.length,
    annotations: manualStudioBoxes.map(({ page, kind, label, rect }) => ({
      page: page + 1,
      kind,
      label,
      rect: rect.map((v) => Number(v.toFixed(5))),
    })),
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "manuel-etiketler.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

manualCloseBtn.addEventListener("click", () => {
  if (manualSession && manualSession.session_id) {
    fetch(`/api/session/${manualSession.session_id}`, { method: "DELETE" }).catch(() => {});
  }
  manualSession = null;
  manualStudioBoxes = [];
  manualUndoStack = [];
  selectedManualId = null;
  manualWorkspace.hidden = true;
  manualEmptyState.hidden = false;
  manualResultBanner.hidden = true;
});

manualApplyBtn.addEventListener("click", async () => {
  if (!manualSession || !manualSession.session_id || !manualStudioBoxes.length) return;
  clearError();
  manualApplyBtn.disabled = true;
  try {
    const resp = await fetch("/api/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: manualSession.session_id,
        approved_ids: [],
        manual_boxes: manualStudioBoxes.map(({ page, rect, kind, label }) => ({ page, rect, kind, label })),
        stamp_labels: manualStampLabels.checked,
      }),
    });
    if (!resp.ok) {
      const p = await resp.json().catch(() => ({}));
      throw new Error(p.detail || "Manuel maskeleme uygulanamadı.");
    }
    const blob = await resp.blob();
    if (manualDownloadUrl) URL.revokeObjectURL(manualDownloadUrl);
    manualDownloadUrl = URL.createObjectURL(blob);
    manualDownloadLink.href = manualDownloadUrl;
    manualDownloadLink.download = resp.headers.get("X-Mask-Filename") || "guvenli-belge";
    manualSession.session_id = null; // Oturum güvenlik gereği silindi
    manualResultBanner.hidden = false;
    renderManualStudio();
  } catch (err) {
    showError(err.message);
  } finally {
    manualApplyBtn.disabled = !manualSession || !manualSession.session_id || manualStudioBoxes.length === 0;
  }
});

// Klavye kısayolları (Manuel Stüdyo: Ctrl+Z geri al, Delete/Backspace seçili kutuyu sil)
window.addEventListener("keydown", (ev) => {
  if (panelManual.hidden || !manualSession) return;
  const tag = (document.activeElement && document.activeElement.tagName) || "";
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "z") {
    ev.preventDefault();
    manualUndoBtn.click();
  } else if ((ev.key === "Delete" || ev.key === "Backspace") && selectedManualId) {
    ev.preventDefault();
    pushUndoState();
    manualStudioBoxes = manualStudioBoxes.filter((m) => m.id !== selectedManualId);
    selectedManualId = null;
    renderManualStudio();
  }
});

// ============================================================================
// PANEL 3: TEK TIKLA KURULUM & SAĞ TIK ENTEGRASYONU (AUTO OS DETECTION)
// ============================================================================
const sysOsLabel = document.querySelector("#sys-os-label");
const sysOsPlatform = document.querySelector("#sys-os-platform");
const sysContextHint = document.querySelector("#sys-context-hint");
const sysCtxBadge = document.querySelector("#sys-ctx-badge");
const sysCtxInstallBtn = document.querySelector("#sys-ctx-install-btn");
const sysCtxUninstallBtn = document.querySelector("#sys-ctx-uninstall-btn");
const sysCtxFeedback = document.querySelector("#sys-ctx-feedback");
const sysScBadge = document.querySelector("#sys-sc-badge");
const sysScInstallBtn = document.querySelector("#sys-sc-install-btn");
const sysScUninstallBtn = document.querySelector("#sys-sc-uninstall-btn");
const sysScFeedback = document.querySelector("#sys-sc-feedback");
const sysCommand = document.querySelector("#sys-command");
const sysRefreshBtn = document.querySelector("#sys-refresh-btn");
const sysShutdownBtn = document.querySelector("#sys-shutdown-btn");
const sysShutdownFeedback = document.querySelector("#sys-shutdown-feedback");
const auditTotalRuns = document.querySelector("#audit-total-runs");
const auditTotalFiles = document.querySelector("#audit-total-files");
const auditTotalRedacted = document.querySelector("#audit-total-redacted");
const auditRecentBody = document.querySelector("#audit-recent-body");

const CHANNEL_LABELS = {
  web_single: "Web · Tekli",
  web_batch: "Web · Toplu ZIP",
  web_review: "Web · Ön İnceleme",
  web_manual: "Manuel Stüdyo",
  context_menu: "Sağ Tık",
  cli: "Komut Satırı",
};

const PLATFORM_NAMES = {
  linux: "Linux Masaüstü · Dolphin, GNOME Files & Nemo",
  windows: "Windows · Yönetici yetkisi gerekmeden HKCU kaydı",
  macos: "macOS · Finder Hızlı Eylemi & ~/Applications",
};

function renderSystemStatus(status) {
  if (!status || !status.os) return;
  sysOsLabel.textContent = status.os.label || status.os.platform || "Bilinmeyen";
  sysOsPlatform.textContent = PLATFORM_NAMES[status.os.platform] || "Otomatik algılama";
  if (status.os.context_hint) sysContextHint.textContent = status.os.context_hint;
  sysCommand.textContent = status.command || "—";

  const ctxInstalled = Boolean(status.context_menu_installed);
  sysCtxBadge.textContent = ctxInstalled ? "Kurulu" : "Kurulu Değil";
  sysCtxBadge.classList.toggle("is-installed", ctxInstalled);
  sysCtxBadge.classList.toggle("is-missing", !ctxInstalled);
  sysCtxInstallBtn.querySelector("span").textContent = ctxInstalled
    ? "Sağ Tık Menüsünü Güncelle"
    : "Sağ Tık Menüsünü Otomatik Kur";
  sysCtxUninstallBtn.disabled = !ctxInstalled;

  const scInstalled = Boolean(status.shortcut_installed);
  sysScBadge.textContent = scInstalled ? "Kurulu" : "Kurulu Değil";
  sysScBadge.classList.toggle("is-installed", scInstalled);
  sysScBadge.classList.toggle("is-missing", !scInstalled);
  sysScInstallBtn.querySelector("span").textContent = scInstalled
    ? "Kısayolu Yeniden Oluştur"
    : "Uygulama Kısayolunu Oluştur";
  sysScUninstallBtn.disabled = !scInstalled;

  sysShutdownBtn.hidden = !status.can_shutdown;

  const localSection = document.querySelector("#local-desktop-only");
  const tabLabel = document.querySelector("#tab-system-label");
  if (localSection) localSection.hidden = !status.desktop_mode;
  if (tabLabel) tabLabel.textContent = status.desktop_mode ? "Masaüstü & Kurulum" : "Masaüstü İndir";
}

async function loadDesktopDownloads() {
  const grid = document.querySelector("#downloads-grid");
  const verEl = document.querySelector("#downloads-version");
  if (!grid) return;
  try {
    const resp = await fetch("/api/downloads");
    if (!resp.ok) return;
    const data = await resp.json();
    if (verEl && data.version) verEl.textContent = `v${data.version}`;
    grid.replaceChildren();
    (data.items || []).forEach((item) => {
      const card = document.createElement("article");
      card.className = "card download-card";

      const head = document.createElement("div");
      head.className = "card-head";
      const titles = document.createElement("div");
      const tag = document.createElement("p");
      tag.className = "step-tag";
      tag.textContent = item.ext.replace(".", "").toUpperCase() + " PAKETİ";
      const h3 = document.createElement("h3");
      h3.textContent = item.platform;
      titles.append(tag, h3);

      const badge = document.createElement("span");
      badge.className = `status-pill ${item.available ? "is-installed" : "is-missing"}`;
      badge.textContent = item.available ? humanSize(item.size_bytes) : "Hazırlanıyor";
      head.append(titles, badge);

      const desc = document.createElement("p");
      desc.className = "system-desc";
      desc.textContent = item.install_hint;

      const meta = document.createElement("p");
      meta.className = "download-meta";
      meta.textContent = item.available
        ? `${item.filename} · SHA-256: ${item.sha256.slice(0, 12)}…`
        : `Beklenen paket: ${item.filename}`;

      const actions = document.createElement("div");
      actions.className = "action-bar";
      if (item.available) {
        const link = document.createElement("a");
        link.className = "btn btn-primary";
        link.href = item.download_url;
        link.download = item.filename;
        link.textContent = `${item.title} İndir (${item.ext})`;
        actions.append(link);
      } else {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-ghost";
        btn.disabled = true;
        btn.textContent = "Yakında Eklenecek";
        actions.append(btn);
      }

      card.append(head, desc, meta, actions);
      grid.append(card);
    });
  } catch {
    // sessizce atla
  }
}

function showSystemFeedback(el, message, isError = false) {
  el.textContent = message;
  el.classList.toggle("is-error", isError);
  el.hidden = !message;
}

async function loadAuditSummary() {
  try {
    const resp = await fetch("/api/audit/summary");
    if (!resp.ok) return;
    const data = await resp.json();
    auditTotalRuns.textContent = String(data.total_runs ?? 0);
    auditTotalFiles.textContent = String(data.total_files ?? 0);
    auditTotalRedacted.textContent = String(data.total_redacted ?? 0);

    auditRecentBody.replaceChildren();
    const recent = data.recent || [];
    if (!recent.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 6;
      td.className = "audit-empty";
      td.textContent = "Henüz kaydedilmiş denetim işlemi yok.";
      tr.append(td);
      auditRecentBody.append(tr);
      return;
    }
    recent.forEach((ev) => {
      const tr = document.createElement("tr");
      const cells = [
        (ev.timestamp || "").replace("T", " ").replace("+00:00", ""),
        CHANNEL_LABELS[ev.channel] || ev.channel || "—",
        ev.preset || "—",
        (ev.extension || "—").toUpperCase(),
        String(ev.redacted ?? 0),
        `${ev.duration_ms ?? 0} ms`,
      ];
      cells.forEach((val) => {
        const td = document.createElement("td");
        td.textContent = val;
        tr.append(td);
      });
      auditRecentBody.append(tr);
    });
  } catch (_) {}
}

async function loadSystemStatus() {
  loadAuditSummary();
  try {
    const resp = await fetch("/api/system/status");
    if (!resp.ok) throw new Error("Sistem durumu okunamadı.");
    renderSystemStatus(await resp.json());
  } catch (err) {
    showError(err.message);
  }
}

async function runSystemAction(endpoint, feedbackEl, buttons) {
  clearError();
  buttons.forEach((b) => { b.disabled = true; });
  showSystemFeedback(feedbackEl, "İşlem uygulanıyor...", false);
  try {
    const resp = await fetch(endpoint, { method: "POST" });
    const payload = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(payload.detail || "İşlem tamamlanamadı.");
    }
    if (payload.status) renderSystemStatus(payload.status);
    showSystemFeedback(feedbackEl, payload.message || "İşlem tamamlandı.", !payload.ok);
  } catch (err) {
    showSystemFeedback(feedbackEl, err.message, true);
    await loadSystemStatus();
  } finally {
    sysCtxInstallBtn.disabled = false;
    sysScInstallBtn.disabled = false;
  }
}

sysCtxInstallBtn.addEventListener("click", () => {
  runSystemAction("/api/system/context-menu/install", sysCtxFeedback, [sysCtxInstallBtn, sysCtxUninstallBtn]);
});

sysCtxUninstallBtn.addEventListener("click", () => {
  runSystemAction("/api/system/context-menu/uninstall", sysCtxFeedback, [sysCtxInstallBtn, sysCtxUninstallBtn]);
});

sysScInstallBtn.addEventListener("click", () => {
  runSystemAction("/api/system/shortcut/install", sysScFeedback, [sysScInstallBtn, sysScUninstallBtn]);
});

sysScUninstallBtn.addEventListener("click", () => {
  runSystemAction("/api/system/shortcut/uninstall", sysScFeedback, [sysScInstallBtn, sysScUninstallBtn]);
});

sysRefreshBtn.addEventListener("click", () => {
  showSystemFeedback(sysCtxFeedback, "");
  showSystemFeedback(sysScFeedback, "");
  loadSystemStatus();
});

sysShutdownBtn.addEventListener("click", async () => {
  clearError();
  sysShutdownBtn.disabled = true;
  try {
    const resp = await fetch("/api/system/shutdown", { method: "POST" });
    const payload = await resp.json().catch(() => ({}));
    showSystemFeedback(
      sysShutdownFeedback,
      payload.message || "Yerel sunucu kapatıldı.",
      !payload.shutting_down
    );
    if (payload.shutting_down) {
      engineHealth.querySelector("span:last-child").textContent = "Sunucu Kapatıldı";
    } else {
      sysShutdownBtn.disabled = false;
    }
  } catch (err) {
    showSystemFeedback(sysShutdownFeedback, "Sunucu zaten kapatıldı. Pencereyi kapatabilirsiniz.", false);
  }
});

// ---- KVKK Veri Silme & Aydınlatma Metni Kontrolleri ----
const kvkkStatusBanner = document.querySelector("#kvkk-status-banner");
const kvkkStatusText = document.querySelector("#kvkk-status-text");
const kvkkModal = document.querySelector("#kvkk-modal");
const kvkkOpenBtn = document.querySelector("#kvkk-open-btn");
const kvkkFooterOpenBtn = document.querySelector("#kvkk-footer-open-btn");
const kvkkCloseBtn = document.querySelector("#kvkk-close-btn");
const kvkkDismissBtn = document.querySelector("#kvkk-dismiss-btn");
const kvkkAcceptBtn = document.querySelector("#kvkk-accept-btn");
const kvkkConsentAck = document.querySelector("#kvkk-consent-ack");
const clearResultBtn = document.querySelector("#clear-result-btn");
const deleteConsentBtn = document.querySelector("#delete-consent-btn");
const manualDeleteServerBtn = document.querySelector("#manual-delete-server-btn");

let kvkkToastTimer = null;

function showKvkkToast(message) {
  if (!kvkkStatusBanner || !kvkkStatusText) return;
  kvkkStatusText.textContent = message;
  kvkkStatusBanner.hidden = false;
  if (kvkkToastTimer) clearTimeout(kvkkToastTimer);
  kvkkToastTimer = setTimeout(() => {
    kvkkStatusBanner.hidden = true;
  }, 5500);
}

async function deleteServerSession(sessionId) {
  if (!sessionId) return;
  try {
    const resp = await fetch(`/api/session/${sessionId}`, { method: "DELETE" });
    const data = await resp.json().catch(() => ({}));
    showKvkkToast(data.message || "Belge ve geçici oturum verileri sunucudan kalıcı olarak silindi.");
  } catch {
    showKvkkToast("Sunucu oturumu temizlendi.");
  }
}

function openKvkkModal() {
  if (kvkkModal && typeof kvkkModal.showModal === "function") {
    kvkkModal.showModal();
  }
}

function closeKvkkModal() {
  if (kvkkModal && kvkkModal.open) {
    kvkkModal.close();
  }
}

if (kvkkConsentAck) {
  kvkkConsentAck.addEventListener("change", () => {
    clearError();
    renderFileQueue();
  });
}

if (kvkkOpenBtn) kvkkOpenBtn.addEventListener("click", openKvkkModal);
if (kvkkFooterOpenBtn) kvkkFooterOpenBtn.addEventListener("click", openKvkkModal);
if (kvkkCloseBtn) kvkkCloseBtn.addEventListener("click", closeKvkkModal);
if (kvkkDismissBtn) kvkkDismissBtn.addEventListener("click", closeKvkkModal);
if (kvkkAcceptBtn) {
  kvkkAcceptBtn.addEventListener("click", () => {
    if (kvkkConsentAck) {
      kvkkConsentAck.checked = true;
      renderFileQueue();
    }
    closeKvkkModal();
    showKvkkToast("KVKK Aydınlatma Metni ve Veri Saklama Politikası onaylandı.");
  });
}
if (kvkkModal) {
  kvkkModal.addEventListener("click", (ev) => {
    if (ev.target === kvkkModal) closeKvkkModal();
  });
}

if (deleteConsentBtn) {
  deleteConsentBtn.addEventListener("click", async () => {
    if (!lastConsentId) return;
    deleteConsentBtn.disabled = true;
    try {
      const resp = await fetch(`/api/consent/${lastConsentId}`, { method: "DELETE" });
      const data = await resp.json().catch(() => ({}));
      lastConsentId = null;
      deleteConsentBtn.hidden = true;
      const note = document.querySelector("#result-privacy-note");
      if (note) {
        note.textContent = "Açık rızanız geri çekildi ve eğitim amaçlı saklanan dosya sunucudan kalıcı olarak silindi.";
      }
      showKvkkToast(data.message || "Açık rıza kapsamındaki eğitim veriniz sunucudan kalıcı olarak silindi.");
    } catch {
      showKvkkToast("Eğitim verisi silinirken bağlantı hatası oluştu.");
    } finally {
      deleteConsentBtn.disabled = false;
    }
  });
}

if (clearResultBtn) {
  clearResultBtn.addEventListener("click", () => {
    if (autoDownloadUrl) {
      URL.revokeObjectURL(autoDownloadUrl);
      autoDownloadUrl = null;
    }
    downloadLink.removeAttribute("href");
    queuedFiles = [];
    autoInput.value = "";
    renderFileQueue();
    resultBox.hidden = true;
    showKvkkToast("İndirme bağlantısı ve tarayıcı bellek önbelleği temizlendi.");
  });
}

loadDesktopDownloads();
if (manualDeleteServerBtn) {
  manualDeleteServerBtn.addEventListener("click", async () => {
    if (manualSession && manualSession.session_id) {
      await deleteServerSession(manualSession.session_id);
    } else {
      showKvkkToast("Sunucuda aktif belge bulunmuyor; veriler zaten silinmiş.");
    }
    if (manualDownloadUrl) {
      URL.revokeObjectURL(manualDownloadUrl);
      manualDownloadUrl = null;
    }
    manualSession = null;
    manualStudioBoxes = [];
    manualUndoStack = [];
    selectedManualId = null;
    manualWorkspace.hidden = true;
    manualEmptyState.hidden = false;
    manualResultBanner.hidden = true;
  });
}
