"""Masking of personal data before text reaches a log line or a language model."""
import hashlib
import logging
import re

_EMAIL = re.compile(r"\S+@\S+\.\S+")
_URL = re.compile(r"https?://\S+")
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d(?:[\s-]?\d){8}(?!\d)")
_PIN = re.compile(r"(?<!\d)[1-9]\d{2}\s?\d{3}(?!\d)")
_LONG_NUMBER = re.compile(r"\d{3,}")
# A house or flat number and everything up to the end of the sentence.
_ADDRESS = re.compile(
    r"\b(?:flat|house|plot|door|h\.?\s?no|makaan|makan|ghar no|shop|block|villa|quarter)\b\.?\s*(?:no\.?|number|#)?\s*"
    r"[\w/-]*\d[^.!?।\n]*", re.I)


def mask(text: str, known: tuple[str | None, ...] = ()) -> str:
    """Replace personal data with tags. `known` holds values from the shipment record."""
    for value in known:
        if not value:
            continue
        for part in {value, *value.split()}:
            if len(part) > 2:
                text = re.sub(re.escape(part), "<NAME>", text, flags=re.I)
    text = _EMAIL.sub("<EMAIL>", text)
    text = _URL.sub("<URL>", text)
    text = _PHONE.sub("<PHONE>", text)
    text = _ADDRESS.sub("<ADDRESS>", text)
    text = _PIN.sub("<PINCODE>", text)
    return _LONG_NUMBER.sub("<NUMBER>", text)


def mask_phone(phone: str | None) -> str:
    return f"••••••{phone[-4:]}" if phone else ""


def phone_hash(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)[-10:]
    return hashlib.sha256(digits.encode()).hexdigest()


class MaskingFilter(logging.Filter):
    """Safety net: every log record is masked, including ones from libraries."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask(record.getMessage())
        record.args = ()
        return True
