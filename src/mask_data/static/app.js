const form = document.querySelector("#mask-form");
const input = document.querySelector("#file-input");
const dropzone = document.querySelector("#dropzone");
const selected = document.querySelector("#selected-file");
const fileName = document.querySelector("#file-name");
const fileSize = document.querySelector("#file-size");
const clearButton = document.querySelector("#clear-file");
const submitButton = document.querySelector("#submit-button");
const processing = document.querySelector("#processing");
const result = document.querySelector("#result");
const errorSummary = document.querySelector("#error-summary");
const errorText = document.querySelector("#error-text");
const downloadLink = document.querySelector("#download-link");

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
}

input.addEventListener("change", () => {
  if (input.files[0]) choose(input.files[0]);
});

clearButton.addEventListener("click", () => {
  chosenFile = null;
  input.value = "";
  selected.hidden = true;
  submitButton.disabled = true;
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
