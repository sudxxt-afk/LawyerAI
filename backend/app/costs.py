"""Real model cost accounting (optimization P0-2).

Prices are OpenRouter list prices as of 2026-11-27 (USD per 1M tokens) —
re-check before launch; the table is data, not a promise.
"""
PRICES = {
    # model id -> (input USD/1M, output USD/1M)
    "deepseek/deepseek-chat-v3.1": (0.25, 0.95),
    "deepseek/deepseek-v4.1-flash": (0.0507, 0.2028),
    "openai/gpt-4o-mini": (0.15, 0.60),
}


def cost_of(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_price, out_price = PRICES.get(model, (0.25, 0.95))
    return round(prompt_tokens / 1_000_000 * in_price
                 + completion_tokens / 1_000_000 * out_price, 6)


def usage_from_response(data: dict) -> dict:
    """Extract real token counts from an OpenRouter response."""
    usage = data.get("usage") or {}
    return {"prompt_tokens": int(usage.get("prompt_tokens", 0)),
            "completion_tokens": int(usage.get("completion_tokens", 0)),
            "total_tokens": int(usage.get("total_tokens", 0))}
