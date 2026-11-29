"""Robust estimates for pump runs and undisturbed cooldowns."""

from statistics import median

COOLDOWN_MINUTES = (5, 15, 30, 60)


def slope(before, after, seconds):
    if before is None or after is None or seconds <= 0:
        return None
    return round((after - before) * 60 / seconds, 2)


def estimate_runtime(runs, initial_return, supply, *, target=None):
    if initial_return is None or supply is None:
        return None
    verified, inferred = [], []
    for run in runs:
        if target is not None and (run.get("target") is None or abs(run["target"] - target) > 1):
            continue
        if run["usable"] and abs(run["supply"] - supply) <= 6:
            return_delta = abs(run["return_start"] - initial_return)
            if return_delta <= 8:
                distance = return_delta + abs(run["supply"] - supply)
                category = inferred if run.get("inferred") else verified
                category.append((distance, run["to_target"]))
    if verified:
        return round(median(value for _, value in sorted(verified)[:7]))
    closest = [value for _, value in sorted(inferred)[:7]]
    if len(closest) >= 3:
        middle = median(closest)
        if max(closest) - min(closest) <= max(30, middle * 0.5):
            return round(middle)
    return None


def cooldown_values(cooldowns):
    return {
        minute: round(median(values), 2)
        for minute in COOLDOWN_MINUTES
        if (values := [row[str(minute)] for row in cooldowns
                       if str(minute) in row])
    }


def cooling_projection(values, initial, elapsed_minutes, floor):
    """Interpolate observed losses up to the last measured time."""
    if not values or initial is None:
        return None, None
    expected = None
    crossing = None
    previous_minute, previous_loss = 0, 0
    for minute, loss in sorted(values.items()):
        loss = max(previous_loss, loss)
        if expected is None and previous_minute <= elapsed_minutes <= minute:
            fraction = (elapsed_minutes - previous_minute) / (minute - previous_minute)
            expected = initial - previous_loss - fraction * (loss - previous_loss)
        if crossing is None and initial - loss <= floor < initial - previous_loss:
            fraction = (initial - previous_loss - floor) / (loss - previous_loss)
            crossing = max(0, previous_minute + fraction * (minute - previous_minute)
                           - elapsed_minutes)
        previous_minute, previous_loss = minute, loss
    if initial <= floor:
        crossing = 0
    return (round(expected, 1) if expected is not None else None,
            round(crossing) if crossing is not None else None)
