"""Real model cost accounting (optimization P0-2).

Prices are OpenRouter list prices as of 2026-11-27 (USD per 1M tokens).
They can be overridden/extended without code changes via the
MODEL_PRICES_JSON env var: {"model-id": [input_usd_per_1m,
output_usd_per_1m]}. An unknown model is logged and counted as 0 —
never silently priced as another model.
"""
import json
import logging
import os

logger = logging.getLogger("lawyerai.costs")

_PRICES_DEFAULT = {
    # model id -> (input USD/1M, output USD/1M)
    "deepseek/deepseek-chat-v3.1": (0.25, 0.95),
    "deepseek/deepseek-v4.1-flash": (0.0507, 0.2028),
    "openai/gpt-4o-mini": (0.15, 0.60),
}


def _load_prices() -> dict:
    prices = dict(_PRICES_DEFAULT)
    raw = os.environ.get("MODEL_PRICES_JSON", "")
    if raw:
        try:
            for model, pair in json.loads(raw).items():
                prices[str(model)] = (float(pair[0]), float(pair[1]))
        except Exception:
            logger.warning("MODEL_PRICES_JSON is invalid, using built-in "
                           "prices", exc_info=True)
    return prices


PRICES = _load_prices()


def cost_of(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    if model not in PRICES:
        logger.warning("cost_of: unknown model %r, cost counted as 0 — "
                       "update MODEL_PRICES_JSON", model)
        return 0.0
    in_price, out_price = PRICES[model]
    return round(prompt_tokens / 1_000_000 * in_price
                 + completion_tokens / 1_000_000 * out_price, 6)


def usage_from_response(data: dict) -> dict:
    """Extract real token counts from an OpenRouter response."""
    usage = data.get("usage") or {}
    return {"prompt_tokens": int(usage.get("prompt_tokens", 0)),
            "completion_tokens": int(usage.get("completion_tokens", 0)),
            "total_tokens": int(usage.get("total_tokens", 0))}
