"""Weekly demand profiles with exponential aging."""

from datetime import datetime, timedelta, timezone
from math import exp2

UTC = timezone.utc
SLOT_SECONDS = 15 * 60
SLOTS = 7 * 96


def week_index(local: datetime) -> int:
    return local.weekday() * 96 + local.hour * 4 + local.minute // 15


def new_profile() -> list:
    """Use empty cells for slots with no observations."""
    return [None] * SLOTS


def record(profile, local, observed_at, confidence, duration, half_life):
    index = week_index(local)
    cell = profile[index] or {
        "positive": 0.0, "total": 0.0, "updated": observed_at,
        "events": 0, "observations": 0, "last_demand": None,
        "duration": None, "confidence": None,
    }
    age = max(0, observed_at - cell["updated"])
    weight = exp2(-age / (half_life * 86400))
    cell["total"] = cell["total"] * weight + 1
    cell["positive"] = cell["positive"] * weight + (confidence or 0) / 100
    cell["updated"] = observed_at
    cell["observations"] += 1
    if confidence:
        cell["events"] += 1
        cell["last_demand"] = observed_at
        cell["confidence"] = (
            confidence if cell["confidence"] is None
            else round(0.7 * cell["confidence"] + 0.3 * confidence, 1)
        )
        if duration is not None:
            cell["duration"] = (
                duration if cell["duration"] is None
                else round(0.7 * cell["duration"] + 0.3 * duration, 1)
            )
    profile[index] = cell


def probability(cell, now, half_life):
    if not cell:
        return None
    weight = exp2(-max(0, now - cell["updated"]) / (half_life * 86400))
    effective = cell["total"] * weight
    if effective < 0.45:
        return None
    return round(100 * cell["positive"] * weight / (effective + 0.20))


def pooled_probability(profile, local, now, half_life):
    """Use repeated time-of-day evidence across weekdays or across weekend days."""
    days = range(5) if local.weekday() < 5 else range(5, 7)
    quarter = local.hour * 4 + local.minute // 15
    total = positive = 0.0
    active_days = 0
    for day in days:
        cell = profile[day * 96 + quarter]
        if not cell:
            continue
        weight = exp2(-max(0, now - cell["updated"]) / (half_life * 86400))
        effective = cell["total"] * weight
        if effective < 0.45:
            continue
        total += effective
        positive += cell["positive"] * weight
        active_days += cell["positive"] * weight >= 0.45
    if active_days >= (3 if local.weekday() < 5 else 2):
        return round(100 * positive / (total + 0.20))
    return None


def predict(profile, now, zone, half_life, threshold):
    """Search using real time so missing DST quarters are skipped."""
    if not any(profile):
        return None, None
    current_slot = int(now.timestamp()) // SLOT_SECONDS
    for offset in range(1, SLOTS + 5):
        start = datetime.fromtimestamp((current_slot + offset) * SLOT_SECONDS, UTC)
        local = start.astimezone(zone)
        chance = probability(profile[week_index(local)], now.timestamp(), half_life)
        if chance is None or 0 < chance < threshold:
            chance = pooled_probability(profile, local, now.timestamp(), half_life) or chance
        if chance is not None and chance >= threshold:
            return start, chance
    return None, None
