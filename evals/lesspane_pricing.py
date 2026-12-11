"""The pricing oracle for LessPane: an independent copy of the formula in lesspane/src/lib/pricing.ts and the numbers
in lesspane/src/lib/config.ts (`pricing`). Price evals compare the assistant's answer with this.

A copy on purpose: an eval that imported the app's own code would agree with any bug in it. When LessPane's prices
change, update PRICING here; test_lesspane.py checks the oracle against the live landing page first and stops if they
disagree.
"""

import math

PRICING = {
    "per_window": 7,
    "story_factor": {1: 1.0, 2: 1.25, 3: 1.5},
    "service_factor": {"exterior": 1.0, "interior_exterior": 1.7},
    "add_ons": {"screens": 3, "tracks": 4, "hard_water": 10},  # per window
    "minimum": 120,
    "round_to": 5,
}

# The landing page's packages (lesspane/src/lib/layout.ts), outside only.
PACKAGES = {
    "Cottage": {"windows": 12, "stories": 1},
    "Family home": {"windows": 24, "stories": 2},
    "Large home": {"windows": 60, "stories": 3},
}


def _js_round(x: float) -> int:
    """JavaScript's Math.round (halves go up), not Python's round (halves go to even)."""
    return math.floor(x + 0.5)


def price(windows: int, stories: int, service: str = "exterior", addons: tuple[str, ...] = (), p=PRICING) -> int:
    """max(minimum, round(windows × rate × story × service + Σ per-window add-ons), to the nearest round_to)."""
    base = windows * p["per_window"] * p["story_factor"][stories] * p["service_factor"][service]
    extras = sum(windows * p["add_ons"][a] for a in set(addons))
    return max(p["minimum"], _js_round((base + extras) / p["round_to"]) * p["round_to"])
