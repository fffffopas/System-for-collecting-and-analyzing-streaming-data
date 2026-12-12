from __future__ import annotations

import math
import random
from datetime import UTC, datetime, timedelta
from generator.models import Hero

from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class HeroPatch:
    pick_weight: float = 1.0
    winrate_delta: float = 0.0
    duration_delta: float = 0.0 

@dataclass(frozen=True, slots=True)
class Patch:
    version: str
    starts_at: datetime
    hero_changes: dict[str, HeroPatch]

def activity_factor(at: datetime) -> float:
    hour = at.hour + at.minute / 60 + at.second / 3600
    evening_peak = math.exp(-((hour - 21) / 4) ** 2)

    weekday_factor = 1.2 if at.weekday() >= 5 else 1.0
    return (0.5 + 0.8 * evening_peak) * weekday_factor

def make_patch(
    year: int,
    month: int,
    heroes: list[Hero],
    seed: int,
    *,
    major: bool = False,
) -> Patch:
    rng = random.Random(seed + year * 100 + month)

    pick_change = 0.20 if major else 0.05
    winrate_change = 0.020 if major else 0.005

    changes = {
        hero.hero_name: HeroPatch(
            pick_weight_multiplier=rng.uniform(
                1.0 - pick_change, 1.0 + pick_change
            ),
            winrate_delta=rng.uniform(
                -winrate_change, winrate_change
            ),
        )
        for hero in heroes
    }

    return Patch(
        version=f"{'major' if major else 'minor'}-{year}-{month:02d}",
        starts_at=datetime(year, month, 1, tzinfo=UTC),
        hero_changes=changes,
    )