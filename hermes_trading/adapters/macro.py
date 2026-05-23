"""Macro adapter — VIX, DXY, and 10Y yield via Yahoo Finance (free)."""

import asyncio
from datetime import datetime, timezone
from typing import Any

import yfinance as yf

SCHEMA_VERSION = "1.0"

_MACRO_SYMBOLS = {
    "VIX": "^VIX",
    "DXY": "DX-Y.NYB",
    "TNX": "^TNX",
}


class SchemaError(Exception):
    """Raised when adapter response doesn't match expected schema."""


async def fetch(asset: str | None = None) -> dict[str, Any]:
    """Fetch macro indicators: VIX, DXY, 10Y yield.

    Asset parameter is ignored — macro data is asset-agnostic.
    """
    loop = asyncio.get_running_loop()
    results: dict[str, float | None] = {}

    for name, symbol in _MACRO_SYMBOLS.items():
        try:
            ticker = await loop.run_in_executor(None, lambda s=symbol: yf.Ticker(s))
            info = await loop.run_in_executor(None, ticker.fast_info)
            price = getattr(info, "last_price", None) or getattr(info, "regular_market_previous_close", None)
            results[name.lower()] = float(price) if price else None
        except Exception:
            results[name.lower()] = None

    return {
        "schema_version": SCHEMA_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "vix": results.get("vix"),
        "dxy": results.get("dxy"),
        "tnx_10y": results.get("tnx"),
    }