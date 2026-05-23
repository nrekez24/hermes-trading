"""Entrypoint — parse asset from goal.yaml, start the loop."""

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

import yaml

from .loop import run_loop

STATE_DIR = Path(__file__).resolve().parent.parent / "state"
GOAL_PATH = STATE_DIR / "goal.yaml"


def load_goal() -> dict[str, Any]:
    with open(GOAL_PATH) as f:
        return yaml.safe_load(f)


def main() -> None:
    parser = argparse.ArgumentParser(description="Hermes Trading worker")
    parser.add_argument("--asset", help="Override asset from goal.yaml")
    args = parser.parse_args()

    goal = load_goal()

    if args.asset:
        assets = [a.strip() for a in args.asset.split(",")]
    else:
        assets = [a.strip() for a in goal["asset"].split(",")]

    print(f"Booting hermes-trading worker")
    print(f"  Assets: {assets}")
    print(f"  Mode: paper")
    print(f"  Target: +{goal['target_return_30d'] * 100}% / 30d")
    print(f"  Max DD: {goal['max_drawdown'] * 100}%")
    print(f"  Min Sharpe: {goal['min_sharpe']}")
    print(f"  Reflection every: {goal['reflection_every']} trades")

    asyncio.run(run_loop(assets))


if __name__ == "__main__":
    main()