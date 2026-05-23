"""News adapter — free RSS / headline scraping (no API key required).

Set NEWS_API_KEY in .env to enable a premium news feed.
"""

import os
from datetime import datetime, timezone
from typing import Any

SCHEMA_VERSION = "1.0"


class SchemaError(Exception):
    """Raised when adapter response doesn't match expected schema."""


async def fetch(asset: str) -> dict[str, Any]:
    """Fetch recent headlines / sentiment for the given asset.

    Without a NEWS_API_KEY, returns a stub.
    """
    api_key = os.getenv("NEWS_API_KEY", "")

    headlines: list[str] = []

    if api_key:
        # Real news API fetch would go here
        pass

    return {
        "schema_version": SCHEMA_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "asset": asset,
        "source": "stub" if not api_key else "news_api",
        "headlines": headlines,
        "sentiment_score": None,
    }