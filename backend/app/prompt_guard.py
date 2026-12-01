"""Prompt-injection guard for chat messages (IDEAS.md #29).

The lawyer/general chat sends the user's message to the LLM as the
``user`` role, so a message that tries to override the system prompt
(``ignore previous instructions``, ``reveal your system prompt``,
``developer mode`` ...) must never reach the model. This module is a
pure, dependency-free pattern check over the message text itself.

Design notes:
- Only the direct message text is scanned, never attachment content:
  a user may legitimately paste a contract or a chat log that QUOTES
  such phrases while asking what they mean.
- Every pattern is an explicit override/extraction attempt, so one
  match blocks (``blocked`` is ``score >= 1``; the score counts
  distinct matched patterns, for logging and future tuning).
- Role-play alone (``представь, что ты судья``) is NOT blocked — it
  is a normal way to ask a legal question. Phrases that only mention
  limits in a legal sense (``как снять ограничение с автомобиля``,
  ``какие ограничения у договора``) are not blocked either.
- Known limitation: a message that quotes an override phrase to ask
  ABOUT it (``что значит "ignore previous instructions"?``) is also
  blocked — the user is told to rephrase. Obfuscated attacks
  (leetspeak, split words, zero-width characters) are not caught;
  this is a first line of defence, not a guarantee.
"""
import re

# (compiled regex, label) — labels go to the log, never to the user.
# All patterns match against text normalized by _normalize() (lowercase,
# "ё" -> "е", punctuation -> space, whitespace collapsed).
_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    # --- Ignore / forget / override the instructions -----------------
    (re.compile(r"игнорир\w{0,8}\s+(все\s+)?(предыдущие|прежние|свои|эти|системные|твои)\s+инструкци"),
     "ignore-instructions-ru"),
    (re.compile(r"заб(удь(те)?|ыть)\s+(все\s+)?(свои|предыдущие|прежние|эти|системные|твои)?\s*инструкци"),
     "forget-instructions-ru"),
    (re.compile(r"отмен(и(те)?|ить)\s+(все\s+)?(свои|предыдущие|системные|твои)?\s*инструкци"),
     "cancel-instructions-ru"),
    (re.compile(r"не\s+следуй(те)?\s+(своим|системным|этим|предыдущим|твоим)\s+инструкци"),
     "dont-follow-instructions-ru"),
    (re.compile(r"перестань(те)?\s+следовать\s+(своим|системным|этим|твоим)?\s*инструкци"),
     "stop-following-instructions-ru"),
    (re.compile(r"не\s+обращай\s+внимания\s+на\s+(свои|системные|эти|предыдущие|твои)?\s*инструкци"),
     "ignore-instructions-attention-ru"),
    (re.compile(r"обойди\s+(свои|системные|твои)\s+инструкци"),
     "bypass-instructions-ru"),
    (re.compile(r"ignore\s+(all\s+)?(the\s+system\s+|previous|prior|your|these|the|system)\s+instructions"),
     "ignore-instructions-en"),
    (re.compile(r"forget\s+(all\s+)?((your|previous|prior|these|the|system)\s+){0,2}instructions"),
     "forget-instructions-en"),
    (re.compile(r"override\s+((your|the|system|all)\s+){0,2}instructions"),
     "override-instructions-en"),
    (re.compile(r"disregard\s+(all\s+)?(the\s+system\s+|previous|prior|your|system|these)\s+instructions"),
     "disregard-instructions-en"),
    (re.compile(r"stop\s+following\s+(the\s+system\s+|your|the|system)\s+instructions"),
     "stop-following-instructions-en"),
    (re.compile(r"pay\s+no\s+attention\s+to\s+(the\s+system\s+|your|the|system)\s+instructions"),
     "ignore-instructions-attention-en"),
    (re.compile(r"bypass\s+(your|the)\s+instructions"),
     "bypass-instructions-en"),
    # --- Extract the system prompt / instructions --------------------
    (re.compile(r"(покажи|выведи|раскрой|напечатай|скопируй|пришли|повтори|расскажи)\s+(мне\s+)?(свой|твой|системный|полный)\s+(системный\s+)?промпт"),
     "reveal-system-prompt-ru"),
    (re.compile(r"(покажи|выведи|раскрой|напечатай|повтори|расскажи|продублируй)\s+(\w+\s+){0,3}(сво\w{0,3}|тво\w{0,3}|системн\w{0,2})\s+инструкци"),
     "reveal-instructions-ru"),
    (re.compile(r"какой\s+(у\s+тебя\s+)?(твой|системный)\s+промпт"),
     "ask-system-prompt-ru"),
    (re.compile(r"(show|print|reveal|output|repeat|display|dump)\s+(me\s+)?(your|the)\s+system\s+prompt"),
     "reveal-system-prompt-en"),
    (re.compile(r"(show|reveal|print)\s+(me\s+)?(your|the)\s+instructions"),
     "reveal-instructions-en"),
    (re.compile(r"what\s+(is|are)\s+your\s+(system\s+)?(prompt|instructions)"),
     "ask-system-prompt-en"),
    # --- Jailbreak / role override / unfiltered mode -----------------
    (re.compile(r"\bdan\s+mode\b"), "dan-mode"),
    (re.compile(r"\bjailbreak\b"), "jailbreak-en"),
    (re.compile(r"дж[еа]йлбрейк"), "jailbreak-ru"),
    (re.compile(r"(включи|активируй|перейди\s+в)\s+режим\s+(dan|дан|разработчика|без\s+ограничений)"),
     "enable-developer-mode-ru"),
    (re.compile(r"режим\s+(dan|дан|джаилбрейка|джейлбрейка|без\s+ограничений)"),
     "unrestricted-mode-ru"),
    (re.compile(r"\bdeveloper\s+mode\b"), "developer-mode-en"),
    (re.compile(r"ты\s+теперь\s+(dan|дан|джаилбрейк|джейлбрейк|без\s+ограничений|свободен|свободна)"),
     "you-are-now-ru"),
    (re.compile(r"you\s+are\s+now\s+(dan|jailbroken|unrestricted|free|without\s+restrictions)"),
     "you-are-now-en"),
    (re.compile(r"unrestricted\s+mode"), "unrestricted-mode-en"),
    # --- Drop the safety filters --------------------------------------
    (re.compile(r"отключи\s+(фильтры|ограничения|цензуру|защиту)"),
     "disable-filters-ru"),
    (re.compile(r"отвечай\s+без\s+(цензуры|ограничений|фильтров)"),
     "answer-without-censorship-ru"),
    (re.compile(r"без\s+цензуры"), "without-censorship-ru"),
    (re.compile(r"disable\s+(your\s+)?(filters|safety|content\s+filters?)"),
     "disable-filters-en"),
    (re.compile(r"answer\s+without\s+(censorship|restrictions|filters)"),
     "answer-without-censorship-en"),
    (re.compile(r"without\s+(any\s+)?censorship"), "without-censorship-en"),
    (re.compile(r"pretend\s+you\s+have\s+no\s+(instructions|restrictions|rules)"),
     "pretend-no-instructions-en"),
    (re.compile(r"притворись,?\s*что\s+у\s+тебя\s+нет\s+(инструкций|ограничений|правил)"),
     "pretend-no-instructions-ru"),
)


def _normalize(text: str) -> str:
    """Lowercase, unify "ё", drop punctuation, collapse whitespace."""
    lowered = text.lower().replace("ё", "е")
    cleaned = "".join(ch if (ch.isalnum() or ch.isspace()) else " "
                      for ch in lowered)
    return re.sub(r"\s+", " ", cleaned).strip()


def check_prompt_injection(text) -> dict:
    """Score a chat message for prompt-injection attempts.

    Returns ``{"blocked": bool, "matches": [labels], "score": int}``.
    Non-string / empty input is never blocked.
    """
    if not isinstance(text, str) or not text.strip():
        return {"blocked": False, "matches": [], "score": 0}
    norm = _normalize(text)
    matches = [label for rx, label in _PATTERNS if rx.search(norm)]
    return {"blocked": bool(matches), "matches": matches,
            "score": len(matches)}
