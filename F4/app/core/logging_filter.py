import logging
import re
from typing import Any

class PIIMaskingFilter(logging.Filter):
    EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
    TAJ_PATTERN = re.compile(r"\b\d{3}[- ]?\d{3}[- ]?\d{3}\b")
    SENSITIVE_KV_PATTERN = re.compile(
        r"(clinical_notes|diagnosis_code|password)['\"]?\s*[:=]\s*['\"]?[^'\",}\s]+",
        re.IGNORECASE,
    )
    
    def _mask_text(self, text: str) -> str:
        text = self.SENSITIVE_KV_PATTERN.sub(r"\1=[REDACTED]", text)
        text = self.EMAIL_PATTERN.sub("[REDACTED_EMAIL]", text)
        text = self.TAJ_PATTERN.sub("[REDACTED_TAJ]", text)
        return text
    
    def _mask_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._mask_text(value)
        if isinstance(value, dict):
            return {k: self._mask_value(v) for k, v in value.items()}
        if isinstance(value, tuple):
            return tuple(self._mask_value(v) for v in value)
        if isinstance(value, list):
            return [self._mask_value(v) for v in value]
        return value
    
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._mask_text(record.msg)
        elif record.msg is not None:
            record.msg = self._mask_value(record.msg)

        if record.args:
            record.args = self._mask_value(record.args)

        return True
    
def configure_secure_logging() -> None:
    pii_filter = PIIMaskingFilter()
    logger_names = ("", "uvicorn", "uvicorn.access", "uvicorn.error")

    for name in logger_names:
        logger = logging.getLogger(name)
        if not any(isinstance(f, PIIMaskingFilter) for f in logger.filters):
            logger.addFilter(pii_filter)
        for handler in logger.handlers:
            if not any(isinstance(f, PIIMaskingFilter) for f in handler.filters):
                handler.addFilter(pii_filter)