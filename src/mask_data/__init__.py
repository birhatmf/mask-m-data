"""Local-first KVKK/PHI document redaction suite."""

__version__ = "1.0.0"

from .core import Finding, detect, mask_text

__all__ = ["Finding", "__version__", "detect", "mask_text"]
