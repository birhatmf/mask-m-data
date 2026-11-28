"""Kurumsal KVKK / Sigortacılık politika profilleri ve kural yapılandırması.

Desteklenen hazır profiller:
- `medical` (varsayılan): Klinik/hastane raporu profili — hasta kimliği, iletişim, doktor/kurum,
  adres ve kayıt numaraları kaldırılır; tanı, ilaç, tahlil ve işlem tarihleri korunur.
- `medical_provizyon`: Allianz sağlık provizyon/medikal inceleme profili — hasta kimliği ve
  iletişimi kaldırılır; anlaşmalı kurum ve hekim denetimi için `ORGANIZATION` ve `PROVIDER` korunur.
- `insurance_auto`: Oto hasar / ekspertiz profili — sürücü/sigortalı kimliği, TCKN, plaka,
  şasi (VIN), ruhsat, telefon, adres ve IBAN kaldırılır; hasar/parça kalemleri korunur.
- `strict_kvkk`: Tam dış paylaşım profili — tüm tarihler dahil tüm kişisel/kurumsal veriler kaldırılır.
- `pseudonymize`: Analitik / aktüerya / LLM hazırlık profili — tutarlı HMAC takma ad (`[PERSON_a1b2c3]`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .core import MaskPolicy


@dataclass(frozen=True, slots=True)
class PolicyPreset:
    id: str
    name: str
    description: str
    policy: MaskPolicy


PRESETS: dict[str, PolicyPreset] = {
    "medical": PolicyPreset(
        id="medical",
        name="Klinik / Hastane Raporu",
        description="Hasta kimliği, iletişim, doktor/kurum ve kayıt numaralarını kaldırır; tanı, ilaç ve laboratuvar sonuçlarını korur.",
        policy=MaskPolicy(
            preset="medical",
            mask_all_dates=False,
            mode="redact",
            use_ner=True,
        ),
    ),
    "medical_provizyon": PolicyPreset(
        id="medical_provizyon",
        name="Sağlık Provizyon (Kurum/Hekim Korumalı)",
        description="Hasta kimliği, TCKN, adres, telefon ve IBAN kaldırılır; anlaşmalı hastane ve hekim bilgisi korunur.",
        policy=MaskPolicy(
            preset="medical_provizyon",
            mask_all_dates=False,
            mode="redact",
            use_ner=True,
            exclude_kinds=frozenset({"PROVIDER", "ORGANIZATION"}),
        ),
    ),
    "insurance_auto": PolicyPreset(
        id="insurance_auto",
        name="Oto Hasar / Ekspertiz",
        description="Sigortalı/sürücü kimliği, TCKN, plaka, şasi (VIN), poliçe/hasar no, telefon, adres ve IBAN kaldırılır.",
        policy=MaskPolicy(
            preset="insurance_auto",
            mask_all_dates=False,
            mode="redact",
            use_ner=True,
        ),
    ),
    "strict_kvkk": PolicyPreset(
        id="strict_kvkk",
        name="Tam KVKK Dış Paylaşım (Sıkı)",
        description="İşlem tarihleri dahil tüm kimlik, iletişim, kurum, hekim, plaka, finansal ve kayıt verilerini kaldırır.",
        policy=MaskPolicy(
            preset="strict_kvkk",
            mask_all_dates=True,
            mode="redact",
            use_ner=True,
        ),
    ),
    "pseudonymize": PolicyPreset(
        id="pseudonymize",
        name="Analitik / LLM (Takma Adlandırma)",
        description="Kişi ve kimlikleri belgeler arası tutarlı HMAC takma adlarla ([PERSON_9f2a1c]) değiştirir.",
        policy=MaskPolicy(
            preset="pseudonymize",
            mask_all_dates=False,
            mode="pseudonymize",
            use_ner=True,
        ),
    ),
}


def get_policy(
    preset: str = "medical",
    *,
    allowlist: tuple[str, ...] = (),
    denylist: tuple[str, ...] = (),
    exclude_kinds: frozenset[str] | None = None,
    stamp_labels: bool = False,
    pdf_password: str = "",
    min_confidence: float | None = None,
    use_ner: bool | None = None,
    mask_all_dates: bool | None = None,
) -> MaskPolicy:
    """Hazır profilden özelleştirilmiş `MaskPolicy` üretir."""
    base = PRESETS.get(preset, PRESETS["medical"]).policy
    return MaskPolicy(
        preset=base.preset,
        mask_all_dates=base.mask_all_dates if mask_all_dates is None else mask_all_dates,
        min_confidence=base.min_confidence if min_confidence is None else min_confidence,
        ocr_fuzzy=base.ocr_fuzzy,
        use_ner=base.use_ner if use_ner is None else use_ner,
        mode=base.mode,
        pseudonym_salt=base.pseudonym_salt,
        exclude_kinds=base.exclude_kinds if exclude_kinds is None else exclude_kinds,
        allowlist=tuple(s.strip() for s in allowlist if s and s.strip()),
        denylist=tuple(s.strip() for s in denylist if s and s.strip()),
        stamp_labels=stamp_labels,
        pdf_password=pdf_password,
    )


def list_presets() -> list[dict[str, Any]]:
    return [
        {
            "id": item.id,
            "name": item.name,
            "description": item.description,
            "mode": item.policy.mode,
            "mask_all_dates": bool(item.policy.mask_all_dates),
            "exclude_kinds": sorted(item.policy.exclude_kinds),
        }
        for item in PRESETS.values()
    ]
