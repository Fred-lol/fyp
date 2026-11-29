"""Read-only physical measurements for the loading viewer (cm and kg).

Saved placed dimensions already include orientation. Never rotate, rescale or
repack them here, and never infer cargo dimensions from payload or box litres.
"""
from itertools import combinations
from math import fsum, isfinite

from optimization.validation import boxes_overlap, inside_lorry


def loading_geometry_metrics(plan):
    """Measure the exact geometry being displayed against the joined lorry profile.

    Fail explicitly on corrupt geometry rather than rendering a default truck or
    hiding an overlap with a misleading utilization percentage. No DB writes.
    """
    def number(value, label, *, positive=False):
        try:
            result = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{label} is missing or invalid.") from None
        if not isfinite(result) or result < 0 or (positive and result == 0):
            raise ValueError(f"{label} must be finite and {'positive' if positive else 'non-negative'}.")
        return result

    lorry = {key: number(plan.get(key), key.replace('_', ' ').capitalize(), positive=True)
             for key in ('internal_length', 'internal_width', 'internal_height', 'max_weight')}
    placements = []
    for index, saved in enumerate(plan.get('placements', []), 1):
        row = {key: number(saved.get(key), f"Box {index} {key.replace('_', ' ')}",
                           positive=key.startswith('placed_'))
               for key in ('x', 'y', 'z', 'placed_length', 'placed_width', 'placed_height', 'loaded_weight')}
        if not inside_lorry(row, lorry):
            raise ValueError(f"Box {index} is outside the saved lorry's internal dimensions.")
        placements.append(row)
    if any(boxes_overlap(a, b) for a, b in combinations(placements, 2)):
        raise ValueError("Saved box placements overlap. Check the plan before loading.")

    loaded = fsum(p['loaded_weight'] for p in placements)
    if loaded > lorry['max_weight'] + 1e-7:
        raise ValueError(f"Saved load is {loaded:,.1f} kg; lorry capacity is {lorry['max_weight']:,.1f} kg.")
    used_volume = fsum(p['placed_length'] * p['placed_width'] * p['placed_height'] for p in placements)
    cargo_volume = lorry['internal_length'] * lorry['internal_width'] * lorry['internal_height']
    return {
        'loaded_weight': loaded,
        'max_weight': lorry['max_weight'],
        'remaining_weight': lorry['max_weight'] - loaded,
        'weight_utilization': 100 * loaded / lorry['max_weight'],
        'used_volume_cm3': used_volume,
        'cargo_volume_cm3': cargo_volume,
        'remaining_volume_cm3': cargo_volume - used_volume,
        'volume_utilization': 100 * used_volume / cargo_volume,
    }
