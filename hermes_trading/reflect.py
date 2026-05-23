"""Reflection cycle — deterministic fallback and Hermes-driven modes.

Two modes:
  --fallback : deterministic rule-based reflection (Phase 5)
  --hermes   : AI-driven reflection via Hermes subprocess (Phase 7)
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from . import score as scorer

STATE_DIR = Path(__file__).resolve().parent.parent / "state"
HISTORY_DIR = STATE_DIR / "history"
STRATEGY_PATH = STATE_DIR / "strategy.yaml"
GOAL_PATH = STATE_DIR / "goal.yaml"
TRADES_PATH = STATE_DIR / "trades.jsonl"
HYPOTHESES_PATH = STATE_DIR / "hypotheses.jsonl"


def load_yaml(path: Path) -> dict[str, Any]:
    with open(path) as f:
        return yaml.safe_load(f)


def save_yaml(path: Path, data: dict[str, Any]) -> None:
    with open(path, "w") as f:
        yaml.dump(data, f, default_flow_style=False, sort_keys=False)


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


def append_hypothesis(h: dict[str, Any]) -> None:
    with open(HYPOTHESES_PATH, "a") as f:
        f.write(json.dumps(h) + "\n")


def bump_version(strategy: dict[str, Any]) -> str:
    current = int(strategy.get("version", "01"))
    new_version = f"{current + 1:02d}"
    strategy["version"] = new_version
    return new_version


def archive_prior(strategy: dict[str, Any]) -> None:
    """Save the current strategy to history before modifying."""
    History_DIR.mkdir(parents=True, exist_ok=True)
    version = strategy.get("version", "01")
    archive_path = HISTORY_DIR / f"v{version}.yaml"
    save_yaml(archive_path, strategy)


# ── Deterministic fallback ──────────────────────────────────────────────


def fallback_reflect() -> None:
    """Rule-based reflection — changes exactly ONE variable."""
    strategy = load_yaml(STRATEGY_PATH)
    goal = load_yaml(GOAL_PATH)
    trades = load_trades()

    closed = [t for t in trades if t.get("status") == "closed"]
    score_val = scorer.score(trades, goal)

    # Archive current strategy before modifying
    archive_prior(dict(strategy))

    # Compute realised return and drawdown
    if closed:
        realised = sum(t["pnl_pct"] for t in closed)
        peak = 0.0
        max_dd = 0.0
        running = 0.0
        for t in closed:
            running += t["pnl_pct"]
            if running > peak:
                peak = running
            dd = peak - running
            if dd > max_dd:
                max_dd = dd
    else:
        realised = 0.0
        max_dd = 0.0

    target = goal["target_return_30d"]
    max_dd_allowed = goal["max_drawdown"]
    variable_changed: str
    old_value: Any
    new_value: Any
    reason: str

    # Priority: drawdown safety > return target
    if max_dd >= max_dd_allowed and strategy["stop_loss_pct"] > 0.5:
        variable_changed = "stop_loss_pct"
        old_value = strategy["stop_loss_pct"]
        new_value = round(old_value - 0.2, 1)
        strategy["stop_loss_pct"] = new_value
        reason = (
            f"max drawdown {max_dd:.2f}% >= limit {max_dd_allowed:.2f}% → "
            f"tighten stop_loss_pct from {old_value} to {new_value}"
        )
    elif realised < target:
        variable_changed = "entry.threshold"
        old_value = strategy["entry"]["threshold"]
        new_value = old_value - 2
        strategy["entry"]["threshold"] = new_value
        reason = (
            f"realised return {realised:+.2f}% < target {target:+.2f}% → "
            f"loosen entry.threshold from {old_value} to {new_value}"
        )
    elif realised >= target * 1.5:
        variable_changed = "entry.threshold"
        old_value = strategy["entry"]["threshold"]
        new_value = old_value + 2
        strategy["entry"]["threshold"] = new_value
        reason = (
            f"realised return {realised:+.2f}% well above target {target:+.2f}% → "
            f"tighten entry.threshold from {old_value} to {new_value}"
        )
    else:
        # On track — tweak position size
        variable_changed = "position_size_r"
        old_value = strategy["position_size_r"]
        new_value = round(min(old_value + 0.1, 1.0), 1)
        strategy["position_size_r"] = new_value
        reason = (
            f"on track (score={score_val:.3f}, realised={realised:+.2f}%) → "
            f"increase position_size_r from {old_value} to {new_value}"
        )

    new_version = bump_version(strategy)
    save_yaml(STRATEGY_PATH, strategy)

    hypothesis = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": "fallback",
        "version_from": f"v{int(new_version) - 1:02d}",
        "version_to": f"v{new_version}",
        "variable_changed": variable_changed,
        "old_value": old_value,
        "new_value": new_value,
        "reason": reason,
        "closed_trades": len(closed),
        "realised_return_pct": round(realised, 4),
        "max_drawdown_pct": round(max_dd, 4),
        "score": score_val,
    }
    append_hypothesis(hypothesis)

    print(f"Reflection complete: {reason}")
    print(f"  Strategy: v{int(new_version) - 1:02d} → v{new_version}")
    print(f"  Score: {score_val:.3f}")
    print(f"  Variable: {variable_changed} = {old_value} → {new_value}")


# ── Hermes-driven reflection ────────────────────────────────────────────


def hermes_reflect() -> None:
    """AI-driven reflection — delegates to the Hermes CLI."""
    strategy = load_yaml(STRATEGY_PATH)
    goal = load_yaml(GOAL_PATH)
    trades = load_trades()

    closed = [t for t in trades if t.get("status") == "closed"]
    recent = closed[-25:]  # last 25 closed trades

    # Build prompt for Hermes
    prompt_lines = [
        "You are a trading strategy optimizer. Analyze the following and propose",
        "exactly ONE variable change to strategy.yaml. Respond in JSON format:",
        "",
        "{",
        '  "variable": "entry.threshold",',
        '  "old_value": 30,',
        '  "new_value": 28,',
        '  "confidence": 0.75,',
        '  "reason": "..."',
        "}",
        "",
        f"Goal: target_return_30d={goal['target_return_30d']}, "
        f"max_drawdown={goal['max_drawdown']}, min_sharpe={goal['min_sharpe']}",
        "",
        f"Current strategy (v{strategy['version']}):",
        f"  {json.dumps(strategy)}",
        "",
        f"Recent {len(recent)} closed trades:",
    ]

    for t in recent:
        prompt_lines.append(
            f"  {t['asset']} entry={t['entry_price']:.2f} "
            f"exit={t.get('exit_price', 'N/A')} pnl={t.get('pnl_pct', 'N/A')}% "
            f"reason={t.get('exit_reason', 'N/A')}"
        )

    prompt = "\n".join(prompt_lines)

    # Call Hermes as a subprocess
    try:
        result = subprocess.run(
            ["hermes", prompt],
            capture_output=True,
            text=True,
            timeout=120,
        )
        output = result.stdout.strip()
        print(f"Hermes response:\n{output}")

        # Try to parse the JSON response
        try:
            proposal = json.loads(output)
        except json.JSONDecodeError:
            # Try to extract JSON from the output
            import re

            match = re.search(r"\{[^}]+\}", output)
            if match:
                proposal = json.loads(match.group())
            else:
                print("ERROR: Could not parse Hermes response as JSON")
                return

        # Archive current strategy
        archive_prior(dict(strategy))

        # Apply the change
        variable = proposal["variable"]
        old_value = proposal.get("old_value")
        new_value = proposal["new_value"]
        confidence = proposal.get("confidence", 0.5)
        reason = proposal.get("reason", "Hermes proposal")

        if "." in variable:
            # Nested key like "entry.threshold"
            parts = variable.split(".")
            target = strategy
            for part in parts[:-1]:
                target = target[part]
            target[parts[-1]] = new_value
        else:
            strategy[variable] = new_value

        new_version = bump_version(strategy)
        save_yaml(STRATEGY_PATH, strategy)

        hypothesis = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": "hermes",
            "version_from": f"v{int(new_version) - 1:02d}",
            "version_to": f"v{new_version}",
            "variable_changed": variable,
            "old_value": old_value,
            "new_value": new_value,
            "confidence": confidence,
            "reason": reason,
            "closed_trades": len(closed),
        }
        append_hypothesis(hypothesis)

        print(f"Hermes reflection applied: {variable} = {old_value} → {new_value}")
        print(f"  Strategy: v{int(new_version) - 1:02d} → v{new_version}")
        print(f"  Confidence: {confidence}")

    except subprocess.TimeoutExpired:
        print("ERROR: Hermes subprocess timed out after 120s")
    except FileNotFoundError:
        print("ERROR: 'hermes' command not found. Install Hermes first.")
        sys.exit(1)


# ── CLI ─────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="Hermes Trading reflection cycle")
    parser.add_argument(
        "--fallback",
        action="store_true",
        help="Use deterministic fallback reflection (Phase 5)",
    )
    parser.add_argument(
        "--hermes",
        action="store_true",
        help="Use Hermes-driven AI reflection (Phase 7)",
    )
    args = parser.parse_args()

    if args.hermes:
        hermes_reflect()
    else:
        fallback_reflect()


if __name__ == "__main__":
    main()