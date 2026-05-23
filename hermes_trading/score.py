"""Score trades against goal.yaml. Returns a float in [-1, +1]."""

import math
from pathlib import Path
from typing import Any

import yaml


def load_goal() -> dict[str, Any]:
    goal_path = Path(__file__).resolve().parent.parent / "state" / "goal.yaml"
    with open(goal_path) as f:
        return yaml.safe_load(f)


def score(trades: list[dict], goal: dict[str, Any] | None = None) -> float:
    """Composite score: realised return vs target, drawdown vs max, Sharpe vs min.

    Returns float in [-1, +1] where:
      +1 = crushing it
       0 = meeting baseline
      -1 = blowing up
    """
    if goal is None:
        goal = load_goal()

    if not trades:
        return 0.0

    closed = [t for t in trades if t.get("status") == "closed"]
    if not closed:
        return 0.0

    returns = [t["pnl_pct"] for t in closed]

    # 1. Realised return vs target
    realised = sum(returns)
    target = goal["target_return_30d"]
    return_score = min(realised / target, 1.0) if target > 0 else 0.0

    # 2. Drawdown vs max
    peak = 0.0
    max_dd = 0.0
    running = 0.0
    for r in returns:
        running += r
        if running > peak:
            peak = running
        dd = peak - running
        if dd > max_dd:
            max_dd = dd
    max_dd_pct = max_dd  # returns are already in percent
    max_allowed = goal["max_drawdown"]
    if max_allowed > 0:
        dd_score = 1.0 - min(max_dd_pct / max_allowed, 1.0)
    else:
        dd_score = 1.0 if max_dd_pct == 0 else 0.0

    # 3. Sharpe vs min
    n = len(returns)
    if n >= 2:
        mean_ret = sum(returns) / n
        variance = sum((r - mean_ret) ** 2 for r in returns) / (n - 1)
        std = math.sqrt(variance) if variance > 0 else 1e-9
        sharpe = mean_ret / std if std > 0 else 0.0
    else:
        sharpe = 0.0

    min_sharpe = goal["min_sharpe"]
    if min_sharpe > 0:
        sharpe_score = min(sharpe / min_sharpe, 1.0)
    else:
        sharpe_score = 0.0

    # Composite — equal weight
    raw = (return_score + dd_score + sharpe_score) / 3.0

    # Clamp to [-1, +1]
    clamped = max(-1.0, min(1.0, raw))

    # Steeply negative below failure_below
    failure_below = goal.get("failure_below", -0.04)
    if raw < failure_below:
        clamped = max(clamped, -0.8)  # steep penalty floor
        clamped = min(clamped, -0.3)  # cap the penalty too

    return round(clamped, 4)