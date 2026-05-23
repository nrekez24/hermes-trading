"""Price adapter — fetches OHLCV + current price via Yahoo Finance (free).

Set EXCHANGE_API_KEY + EXCHANGE_API_SECRET in .env to switch to ccxt live exchange.
"""

import asyncio
import os
from datetime import datetime, timezone
from typing import Any

import yfinance as yf

SCHEMA_VERSION = "1.0"

# Map short tickers to Yahoo Finance symbols
_TICKER_MAP = {
    "NQ": "NQ=F",
    "MNQ": "MNQ=F",
    "ES": "ES=F",
    "MES": "MES=F",
    "NQ=F": "NQ=F",
    "MNQ=F": "MNQ=F",
    "ES=F": "ES=F",
    "MES=F": "MES=F",
}


class SchemaError(Exception):
    """Raised when adapter response doesn't match expected schema."""


def _resolve_symbol(asset: str) -> str:
    """Resolve a short ticker to a Yahoo Finance symbol."""
    return _TICKER_MAP.get(asset.upper(), asset)


async def fetch(asset: str) -> dict[str, Any]:
    """Fetch latest price + 20-period OHLCV for the given asset.

    Returns a dict with schema_version, timestamp, and pricing data.
    """
    symbol = _resolve_symbol(asset)

    loop = asyncio.get_running_loop()
    ticker = await loop.run_in_executor(None, lambda: yf.Ticker(symbol))

    # Fetch 1-minute data for the last day (intraday), fall back to 1d bars
    try:
        hist = await loop.run_in_executor(
            None, lambda: ticker.history(period="1d", interval="1m")
        )
    except Exception:
        hist = await loop.run_in_executor(
            None, lambda: ticker.history(period="5d", interval="1d")
        )

    if hist.empty:
        raise SchemaError(f"No price data returned for {symbol}")

    current_price = float(hist["Close"].iloc[-1])
    closes = hist["Close"].tolist()

    # RSI-14
    rsi = _compute_rsi(closes, period=14)

    result: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "asset": asset,
        "symbol": symbol,
        "price": current_price,
        "close_series": closes[-20:],
        "rsi_14": rsi,
    }
    return result


def _compute_rsi(closes: list[float], period: int = 14) -> float | None:
    """Compute RSI from a list of closing prices."""
    if len(closes) < period + 1:
        return None

    gains = 0.0
    losses = 0.0

    for i in range(-period, 0):
        delta = closes[i] - closes[i - 1]
        if delta > 0:
            gains += delta
        else:
            losses += abs(delta)

    avg_gain = gains / period
    avg_loss = losses / period

    if avg_loss == 0:
        return 100.0

    rs = avg_gain / avg_loss
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return round(rsi, 2)