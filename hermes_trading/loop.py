"""24/7 reliability loop — pull data, evaluate strategy, paper trade, log."""

import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from . import score as scorer
from .adapters import price as price_adapter
from .adapters import macro as macro_adapter
from .adapters import news as news_adapter
from .adapters import onchain as onchain_adapter

STATE_DIR = Path(__file__).resolve().parent.parent / "state"
TRADES_PATH = STATE_DIR / "trades.jsonl"
HEARTBEAT_PATH = STATE_DIR / "heartbeat.json"
STRATEGY_PATH = STATE_DIR / "strategy.yaml"
GOAL_PATH = STATE_DIR / "goal.yaml"

MAX_RETRIES = 3
RETRY_BASE_DELAY = 2  # seconds
CIRCUIT_BREAKER_THRESHOLD = 5


def load_yaml(path: Path) -> dict[str, Any]:
    with open(path) as f:
        return yaml.safe_load(f)


def write_heartbeat(data: dict[str, Any]) -> None:
    with open(HEARTBEAT_PATH, "w") as f:
        json.dump(data, f, indent=2)


def append_trade(trade: dict[str, Any]) -> None:
    with open(TRADES_PATH, "a") as f:
        f.write(json.dumps(trade) + "\n")


def load_trades() -> list[dict[str, Any]]:
    if not TRADES_PATH.exists():
        return []
    trades: list[dict[str, Any]] = []
    with open(TRADES_PATH) as f:
        for line in f:
            line = line.strip()
            if line:
                trades.append(json.loads(line))
    return trades


async def fetch_with_retry(adapter_name: str, fetch_fn, *args: Any) -> dict[str, Any]:
    """Call an adapter with exponential backoff retries."""
    last_exc: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            return await fetch_fn(*args)
        except Exception as e:
            last_exc = e
            if attempt < MAX_RETRIES:
                delay = RETRY_BASE_DELAY ** attempt
                await asyncio.sleep(delay)
    raise RuntimeError(
        f"{adapter_name} failed after {MAX_RETRIES} attempts: {last_exc}"
    )


def evaluate_entry(strategy: dict[str, Any], price_data: dict[str, Any]) -> bool:
    """Determine if entry conditions are met."""
    entry = strategy["entry"]
    indicator = entry["indicator"]
    threshold = entry["threshold"]
    direction = entry["direction"]

    if indicator == "rsi":
        rsi = price_data.get("rsi_14")
        if rsi is None:
            return False
        if direction == "long":
            return rsi <= threshold
        else:
            return rsi >= (100 - threshold)

    return False


def evaluate_stop_loss(
    strategy: dict[str, Any], entry_price: float, current_price: float, direction: str
) -> bool:
    """Check if stop loss has been hit."""
    sl_pct = strategy["stop_loss_pct"] / 100.0
    if direction == "long":
        return current_price <= entry_price * (1 - sl_pct)
    else:
        return current_price >= entry_price * (1 + sl_pct)


async def run_loop(assets: list[str]) -> None:
    """Main 24/7 loop — one tick per minute."""
    consecutive_failures = 0
    open_positions: dict[str, dict[str, Any]] = {}  # asset -> trade dict

    print(f"Booting hermes-trading worker — assets: {assets}")

    while True:
        try:
            strategy = load_yaml(STRATEGY_PATH)
            goal = load_yaml(GOAL_PATH)

            for asset in assets:
                # Fetch data
                price_data = await fetch_with_retry("price", price_adapter.fetch, asset)

                # Check open positions for stop loss / take profit
                if asset in open_positions:
                    pos = open_positions[asset]
                    current_price = price_data["price"]
                    entry_price = pos["entry_price"]
                    direction = pos["direction"]

                    hit_sl = evaluate_stop_loss(
                        strategy, entry_price, current_price, direction
                    )

                    if hit_sl:
                        pnl_pct = -strategy["stop_loss_pct"]
                        pos["status"] = "closed"
                        pos["exit_price"] = current_price
                        pos["exit_time"] = datetime.now(timezone.utc).isoformat()
                        pos["pnl_pct"] = pnl_pct
                        pos["exit_reason"] = "stop_loss"
                        append_trade(pos)
                        print(
                            f"  STOP LOSS {asset} @ {current_price:.2f} "
                            f"(entry {entry_price:.2f}, pnl {pnl_pct:+.2f}%)"
                        )
                        del open_positions[asset]
                    # Simple take-profit: 2x stop loss
                    elif direction == "long" and current_price >= entry_price * (
                        1 + strategy["stop_loss_pct"] / 100.0 * 2
                    ):
                        pnl_pct = strategy["stop_loss_pct"] * 2
                        pos["status"] = "closed"
                        pos["exit_price"] = current_price
                        pos["exit_time"] = datetime.now(timezone.utc).isoformat()
                        pos["pnl_pct"] = pnl_pct
                        pos["exit_reason"] = "take_profit"
                        append_trade(pos)
                        print(
                            f"  TAKE PROFIT {asset} @ {current_price:.2f} "
                            f"(entry {entry_price:.2f}, pnl {pnl_pct:+.2f}%)"
                        )
                        del open_positions[asset]

                # Check entry conditions (only if no position open)
                if asset not in open_positions:
                    if evaluate_entry(strategy, price_data):
                        entry_price = price_data["price"]
                        position_size_r = strategy["position_size_r"]
                        trade: dict[str, Any] = {
                            "trade_id": f"{asset}_{int(time.time() * 1000)}",
                            "asset": asset,
                            "status": "open",
                            "entry_price": entry_price,
                            "entry_time": datetime.now(timezone.utc).isoformat(),
                            "direction": strategy["entry"]["direction"],
                            "position_size_r": position_size_r,
                            "strategy_version": strategy["version"],
                            "exit_price": None,
                            "exit_time": None,
                            "pnl_pct": None,
                            "exit_reason": None,
                        }
                        open_positions[asset] = trade
                        append_trade(trade)
                        print(
                            f"  ENTRY {asset} @ {entry_price:.2f} "
                            f"(rsi={price_data.get('rsi_14')}, "
                            f"v{strategy['version']})"
                        )

            # Write heartbeat
            write_heartbeat(
                {
                    "last_beat": datetime.now(timezone.utc).isoformat(),
                    "uptime_seconds": int(time.time() - start_time),
                    "circuit_breaker": consecutive_failures >= CIRCUIT_BREAKER_THRESHOLD,
                    "open_positions": len(open_positions),
                }
            )

            consecutive_failures = 0  # reset on success

        except Exception as e:
            consecutive_failures += 1
            print(f"  LOOP ERROR [{consecutive_failures}]: {e}")
            if consecutive_failures >= CIRCUIT_BREAKER_THRESHOLD:
                print(
                    f"  CIRCUIT BREAKER: {consecutive_failures} consecutive failures. "
                    f"Sleeping 5 minutes."
                )
                await asyncio.sleep(300)
                consecutive_failures = 0

        await asyncio.sleep(60)  # 1-minute tick


start_time = time.time()