"""Central logging with redaction (H-06).

Never log: message content, questionnaire answers, document text, tokens,
Authorization headers. Only ids, model names, token counts, durations.
"""
import logging
import re

_PATTERNS = [
    re.compile(r"sk-or-[A-Za-z0-9\-]+"),
    re.compile(r"Bearer\s+\S+"),
    re.compile(r"\b\d{12}\b"),   # INN individual
    re.compile(r"\b\d{10}\b"),   # INN legal entity
    re.compile(r"\b\d{2}\s?\d{2}\s?\d{6}\b"),  # passport
    re.compile(r"\b\d{3}-\d{3}-\d{3}\s\d{2}\b"),  # SNILS
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?:\+7|8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}\b"),
]


class RedactFilter(logging.Filter):
    def filter(self, record):
        try:
            msg = record.getMessage()
        except Exception:
            return True
        for rx in _PATTERNS:
            msg = rx.sub("[REDACTED]", msg)
        record.msg = msg
        record.args = ()
        return True


def setup_logging(level=logging.INFO):
    handler = logging.StreamHandler()
    handler.addFilter(RedactFilter())
    logging.basicConfig(level=level, handlers=[handler],
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for name in ("lawyerai", "uvicorn", "uvicorn.access"):
        logging.getLogger(name).addFilter(RedactFilter())
