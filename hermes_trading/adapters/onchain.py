"""On-chain adapter — free stub (no API key required).

Set GLASSNODE_API_KEY in .env to enable real on-chain metrics.
"""

import os
from datetime import datetime, timezone
from typing import Any

SCHEMA_VERSION = "1.0"


class SchemaError(Exception):
    """Raised when adapter response doesn't match expected schema."""


async def fetch(asset: str) -> dict[str, Any]:
    """Fetch on-chain metrics for the given asset.

    Without a Glassnode key, returns a stub with placeholder values.
    """
    api_key = os.getenv("GLASSNODE_API_KEY", "")

    if api_key:
        # Real Glassnode fetch would go here
        pass

    return {
        "schema_version": SCHEMA_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "asset": asset,
        "source": "stub",
        "exchange_inflow_mean_7d": None,
        "exchange_outflow_mean_7d": None,
        "active_addresses_24h": None,
        "hash_rate_mean_7d": None,
    }