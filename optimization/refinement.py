"""Bounded neighborhood repacking and monotonic local refinement."""
from hashlib import sha256
from math import exp
from random import Random
from time import perf_counter
from optimization.constraints import (
    orientations, loading_sequence_key, fully_supported, stack_loads_valid,
)
from optimization.validation import validate_plan, inside_lorry, boxes_overlap
from optimization.cavities import internal_gaps, layer_gap_measurements


def _sequence(placements):
    result = sorted((dict(p) for p in placements), key=loading_sequence_key)
    for index, p in enumerate(result, 1):
        p["sequence_number"] = index
    return result


def _placement_identity(item):
    return int(item["order_id"]), int(item["box_profile_id"]), int(item["box_instance"])


def _support_children(placements):
    """Map each raised box to the single full-footprint support it requires."""
    parent = {}
    for item in placements:
        if float(item["z"]) <= 1e-7:
            continue
        base = next((candidate for candidate in placements
                     if fully_supported(item, [candidate])), None)
        if base is not None:
            parent[_placement_identity(item)] = _placement_identity(base)
    children = {}
    for child, base in parent.items():
        children.setdefault(base, set()).add(child)
    return children


def _close_ruin_over_supports(selected, placements):
    """Remove dependent upper boxes whenever a selected foundation is ruined."""
    children = _support_children(placements)
    result = set(selected)
    frontier = list(result)
    while frontier:
        for child in children.get(frontier.pop(), ()):
            if child not in result:
                result.add(child)
                frontier.append(child)
    return result


def _subtract_empty_space(space, placement, eps=1e-7):
    """Split an empty cuboid into overlapping maximal free cuboids.

    Full-span side spaces avoid losing feasible boxes that cross seams in a
    disjoint partition, a key source of missed gap-filling placements.
    """
    sx, sy, sz, sl, sw, sh = space
    px, py, pz = (float(placement[key]) for key in ("x", "y", "z"))
    pl, pw, ph = (float(placement[key]) for key in (
        "placed_length", "placed_width", "placed_height",
    ))
    x0, y0, z0 = max(sx, px), max(sy, py), max(sz, pz)
    x1, y1, z1 = min(sx + sl, px + pl), min(sy + sw, py + pw), min(sz + sh, pz + ph)
    if x1 <= x0 + eps or y1 <= y0 + eps or z1 <= z0 + eps:
        return [space]

    # Each side keeps its full span on the other axes. The free spaces may
    # overlap one another but never include the placed box.
    regions = [
        (sx, sy, sz, x0 - sx, sw, sh),
        (x1, sy, sz, sx + sl - x1, sw, sh),
        (sx, sy, sz, sl, y0 - sy, sh),
        (sx, y1, sz, sl, sy + sw - y1, sh),
        (sx, sy, sz, sl, sw, z0 - sz),
        (sx, sy, z1, sl, sw, sz + sh - z1),
    ]
    return [region for region in regions if min(region[3:]) > eps]


def _prune_maximal_spaces(spaces, eps=1e-7):
    """Deduplicate free cuboids and remove spaces contained by larger ones."""
    unique = list(dict.fromkeys(
        tuple(float(value) for value in space)
        for space in spaces if min(space[3:]) > eps
    ))
    kept = []
    for index, a in enumerate(unique):
        ax, ay, az, al, aw, ah = a
        if any(
            index != other_index
            and b[0] <= ax + eps and b[1] <= ay + eps and b[2] <= az + eps
            and b[0] + b[3] >= ax + al - eps
            and b[1] + b[4] >= ay + aw - eps
            and b[2] + b[5] >= az + ah - eps
            for other_index, b in enumerate(unique)
        ):
            continue
        kept.append(a)
    return kept


def _empty_space_corner_positions(space, dimensions, eps=1e-7):
    """Return every legal axis-aligned corner for a box inside a free cuboid.

    Considering only the minimum corner makes the repair behave like a single
    direction shelf packer. The opposite corners expose placements that can
    close cavities from the other side while remaining wholly inside a
    maximal empty space.
    """
    sx, sy, sz, sl, sw, sh = map(float, space)
    length, width, height = map(float, dimensions)
    if (length > sl + eps or width > sw + eps or height > sh + eps):
        return ()
    xs = (sx, sx + sl - length)
    ys = (sy, sy + sw - width)
    zs = (sz, sz + sh - height)
    return tuple(dict.fromkeys(
        (round(x, 7), round(y, 7), round(z, 7))
        for x in xs for y in ys for z in zs
    ))


def _empty_spaces_after(placements, lorry):
    """Return maximal free cuboids around fixed placements.

    These spaces may overlap; preserving overlapping maximal cuboids is what
    allows repair candidates to span artificial partition seams.
    """
    spaces = [(0.0, 0.0, 0.0, float(lorry["internal_length"]),
               float(lorry["internal_width"]), float(lorry["internal_height"]))]
    for placement in placements:
        spaces = _prune_maximal_spaces(
            piece for space in spaces
            for piece in _subtract_empty_space(space, placement)
        )
    return spaces


def _maximal_space_repair(frozen, removed_boxes, lorry, order_strategy,
                          position_strategy, deadline):
    """Greedily repack a ruined neighborhood into maximal 3D free spaces.

    This is a repair operator inside ALNS; the existing validated optimizer
    remains the global planner and fallback. Every candidate is checked for
    boundaries, overlap, full support and cumulative stack strength.
    """
    from optimization.optimizer import _contact_area, _make_placement

    placed = [dict(item) for item in frozen]
    spaces = _empty_spaces_after(placed, lorry)
    pending = list(removed_boxes)
    if order_strategy == "heavy_first":
        pending.sort(key=lambda b: (float(b["loaded_weight"]),
                                    float(b["length"]) * float(b["width"])), reverse=True)
    elif order_strategy == "small_gap_fill":
        pending.sort(key=lambda b: (float(b["length"]) * float(b["width"]),
                                    float(b["loaded_weight"])))
    elif order_strategy == "height_first":
        pending.sort(key=lambda b: (float(b["height"]),
                                    float(b["length"]) * float(b["width"])), reverse=True)
    else:
        pending.sort(key=lambda b: (float(b["length"]) * float(b["width"]),
                                    float(b["height"]), float(b["loaded_weight"])), reverse=True)

    for box in pending:
        if perf_counter() >= deadline:
            return None
        choices = []
        box_volume = float(box["length"]) * float(box["width"]) * float(box["height"])
        for space in spaces:
            for length, width, height in orientations(box["length"], box["width"], box["height"]):
                for position in _empty_space_corner_positions(
                    space, (length, width, height),
                ):
                    candidate = _make_placement(box, position, (length, width, height))
                    if (not fully_supported(candidate, placed)
                            or not stack_loads_valid([*placed, candidate])):
                        continue
                    contact = _contact_area(candidate, placed)
                    residual = max(0.0, space[3] * space[4] * space[5] - box_volume)
                    # `deep_contact` keeps the layer compact against the deep wall;
                    # `best_fit` first chooses the smallest compatible cavity.
                    if position_strategy == "best_fit":
                        quality = (residual, -contact, position[0], position[1], position[2])
                    elif position_strategy == "layer_contact":
                        quality = (-contact, residual, position[0], position[1], position[2])
                    else:
                        quality = (position[0], position[1], -contact, residual, position[2])
                    choices.append((quality, candidate, space))
        if not choices:
            return None
        _, candidate, _ = min(choices, key=lambda item: item[0])
        placed.append(candidate)
        spaces = _prune_maximal_spaces(
            piece for space in spaces
            for piece in _subtract_empty_space(space, candidate)
        )

    return placed


def _ruin_neighborhood(placements, lorry, operator, rng):
    """Destroy a compact spatial/layer neighborhood for ALNS repair."""
    identities = [_placement_identity(item) for item in placements]
    if len(identities) < 2:
        return set(identities)
    # Destroy a material but still repairable section. Tiny 10-20% ruins
    # repeatedly left the foundation that created a cavity untouched, making
    # the search converge back to the same greedy coordinates. Wider ruins
    # let the repair compare meaningful row/layer reorganizations while
    # retaining at least one validated anchor.
    count = min(len(identities) - 1,
                max(2, round(len(identities) * rng.uniform(0.22, 0.38))))
    selected = set()

    if operator == "global_repack":
        # Preserve the strongest geometric anchor, then ruin a reproducible
        # broad subset instead of almost every box. Destroying n-1 boxes made
        # complete, low-gap repair infeasible inside the bounded ALNS budget.
        anchor = max(placements, key=lambda p: (
            float(p["placed_length"]) * float(p["placed_width"]),
            float(p["loaded_weight"]),
            _placement_identity(p),
        ))
        anchor_id = _placement_identity(anchor)
        candidates = [identity for identity in identities if identity != anchor_id]
        selected.update(rng.sample(candidates, min(count, len(candidates))))

    elif operator == "upper_layer":
        levels = sorted({round(float(p["z"]), 7) for p in placements if float(p["z"]) > 1e-7})
        if levels:
            level = rng.choice(levels)
            selected.update(_placement_identity(p) for p in placements
                            if abs(float(p["z"]) - level) <= 1e-7)

    elif operator == "deep_section":
        # Saved coordinates put the deepest end at the high-x edge.
        ordered = sorted(placements, key=lambda p: (
            float(lorry["internal_length"]) - float(p["x"]) - float(p["placed_length"]),
            float(p["y"]), float(p["z"]), _placement_identity(p),
        ))
        start = rng.randrange(max(1, len(ordered) - count + 1))
        selected.update(_placement_identity(p) for p in ordered[start:start + count])

    elif operator == "gap_cluster":
        gap_regions = internal_gaps(placements, include_regions=True)["gap_regions"]
        if gap_regions:
            gap = max(gap_regions, key=lambda region: (
                float(region["length"]) * float(region["width"]) * float(region["height"]),
                -float(region["z"]), -float(region["x"]), -float(region["y"]),
            ))
            sx = float(gap["x"]) + float(gap["length"]) / 2
            sy = float(gap["y"]) + float(gap["width"]) / 2
            sz = float(gap["z"]) + float(gap["height"]) / 2
        else:
            # If all remaining clearance is open to the outer boundary, use
            # the most isolated box as a local repacking seed instead.
            def nearest_distance(item):
                cx = float(item["x"]) + float(item["placed_length"]) / 2
                cy = float(item["y"]) + float(item["placed_width"]) / 2
                cz = float(item["z"]) + float(item["placed_height"]) / 2
                distances = []
                for other in placements:
                    if other is item:
                        continue
                    ox = float(other["x"]) + float(other["placed_length"]) / 2
                    oy = float(other["y"]) + float(other["placed_width"]) / 2
                    oz = float(other["z"]) + float(other["placed_height"]) / 2
                    distances.append(((cx - ox) ** 2 + (cy - oy) ** 2 + (cz - oz) ** 2) ** 0.5)
                return min(distances, default=0.0)
            seed = max(placements, key=lambda p: (nearest_distance(p), _placement_identity(p)))
            sx = float(seed["x"]) + float(seed["placed_length"]) / 2
            sy = float(seed["y"]) + float(seed["placed_width"]) / 2
            sz = float(seed["z"]) + float(seed["placed_height"]) / 2
        nearest = sorted(placements, key=lambda p: (
            (float(p["x"]) + float(p["placed_length"]) / 2 - sx) ** 2
            + (float(p["y"]) + float(p["placed_width"]) / 2 - sy) ** 2
            + (float(p["z"]) + float(p["placed_height"]) / 2 - sz) ** 2,
            _placement_identity(p),
        ))
        selected.update(_placement_identity(p) for p in nearest[:count])

    else:  # mixed-size destroy: include a random seed and its nearest neighbors.
        seed = rng.choice(placements)
        sx = float(seed["x"]) + float(seed["placed_length"]) / 2
        sy = float(seed["y"]) + float(seed["placed_width"]) / 2
        sz = float(seed["z"]) + float(seed["placed_height"]) / 2
        nearest = sorted(placements, key=lambda p: (
            (float(p["x"]) + float(p["placed_length"]) / 2 - sx) ** 2
            + (float(p["y"]) + float(p["placed_width"]) / 2 - sy) ** 2
            + (float(p["z"]) + float(p["placed_height"]) / 2 - sz) ** 2,
            _placement_identity(p),
        ))
        selected.update(_placement_identity(p) for p in nearest[:count])

    selected = _close_ruin_over_supports(selected, placements)
    if len(selected) >= len(placements):
        selected = set(rng.sample(identities, count))
        selected = _close_ruin_over_supports(selected, placements)
        if len(selected) >= len(placements):
            selected = set(rng.sample(identities, max(1, len(placements) - 1)))
    return selected


def adaptive_large_neighborhood_search(placements, lorry, boxes, score, deadline,
                                      *, max_iterations=9, max_candidate_seconds=0.35):
    """Repack full spatial neighborhoods under a shared deadline.

    Destroy operators remove an upper layer, a deepest-end section, a box
    cluster around measured geometric isolation, or a mixed-size neighborhood.
    The existing validated extreme-point engine repairs each ruin with its
    0/90-degree orientations and every currently supported top surface.
    The best complete valid layout is retained independently of annealing.
    """
    from optimization.optimizer import (
        _beam_extreme_points, _finalise_deep_loading_sequence,
    )

    current = _sequence(placements)
    expected_weight = sum(float(box["loaded_weight"]) for box in boxes)
    if not validate_plan(current, lorry, expected_weight, expected_boxes=boxes)[0]:
        raise ValueError("ALNS requires a complete independently valid arrangement")
    best = [dict(item) for item in current]
    best_score = score(best, lorry)
    best_internal_gap = internal_gaps(best)["internal_gap_volume_cm3"]
    current_score = best_score
    operators = ("upper_layer", "deep_section", "gap_cluster", "mixed_cluster",
                 "global_repack")
    weights = {operator: 1.0 for operator in operators}
    rewards = {operator: 0.0 for operator in operators}
    attempted = set()
    stats = {
        "alns_iterations": 0,
        "alns_repair_nodes": 0,
        "alns_valid_candidates": 0,
        "alns_best_updates": 0,
    }

    material = repr(sorted(
        (_placement_identity(box), round(float(box["length"]), 4),
         round(float(box["width"]), 4), round(float(box["height"]), 4),
         round(float(box["loaded_weight"]), 4))
        for box in boxes
    )).encode("utf-8")
    rng = Random(int.from_bytes(sha256(material).digest()[:8], "big"))
    order_strategies = ("footprint_first", "heavy_first", "wide_first", "longest_first", "largest_first")
    position_strategies = ("contact_first", "section_first", "depth_first", "balanced", "width_first")
    repair_strategies = (
        ("footprint_first", "best_fit"),
        ("heavy_first", "deep_contact"),
        ("height_first", "layer_contact"),
        ("small_gap_fill", "best_fit"),
    )
    box_by_identity = {_placement_identity(box): box for box in boxes}
    truck_length = float(lorry["internal_length"])
    def energy(value):
        # The exact lexicographic score always selects the global best. Energy
        # is used only to let the working ALNS trajectory escape a local basin.
        # Use the dimensionless compactness component, not the negative raw
        # contact area at score index 5; mixing those units made annealing
        # accept/reject decisions dominated by truck size.
        return float(value[2])

    for iteration in range(max_iterations):
        if perf_counter() >= deadline:
            break
        # Always begin with a complete multi-order, mixed-orientation floor
        # repack. Earlier runs skipped global repacking on larger plans, which
        # left the optimizer trapped in its original greedy coordinates.
        if iteration == 0:
            operator = "global_repack"
        elif iteration == 1:
            operator = "gap_cluster"
        elif iteration == 2:
            operator = "mixed_cluster"
        elif iteration == 3:
            operator = "deep_section"
        else:
            operator = rng.choices(operators, weights=[weights[name] for name in operators], k=1)[0]
        removed = _ruin_neighborhood(current, lorry, operator, rng)
        if not removed or len(removed) >= len(current):
            continue
        frozen = []
        for item in current:
            if _placement_identity(item) in removed:
                continue
            internal = dict(item)
            internal["x"] = truck_length - float(item["x"]) - float(item["placed_length"])
            frozen.append(internal)

        strategy_index = (iteration + rng.randrange(len(order_strategies)))
        order_strategy = order_strategies[strategy_index % len(order_strategies)]
        position_strategy = position_strategies[(iteration + rng.randrange(len(position_strategies)))
                                                % len(position_strategies)]
        attempt_deadline = min(deadline, perf_counter() + max_candidate_seconds)
        alternatives = []
        nodes = 0
        # Repack the destroyed neighborhood into a non-overlapping 3D
        # free-space partition first. This quickly tests different box orders
        # and orientations on both the floor and supported upper surfaces.
        removed_boxes = [box_by_identity[identity] for identity in removed]
        for repair_order, repair_position in repair_strategies:
            if perf_counter() >= attempt_deadline:
                break
            repaired = _maximal_space_repair(
                frozen, removed_boxes, lorry, repair_order,
                repair_position, attempt_deadline,
            )
            if repaired is not None:
                alternatives.append(repaired)
        if iteration == 0:
            # A local ruin cannot always remove the foundation responsible for
            # a fragmented layout. Compare a bounded set of complete 3D
            # repacks as well, preserving the current validated plan unless a
            # full, independently validated candidate scores better.
            for full_order in order_strategies:
                if perf_counter() >= attempt_deadline:
                    break
                repacked = _maximal_space_repair(
                    [], boxes, lorry, full_order, "layer_contact", attempt_deadline,
                )
                if repacked is not None:
                    alternatives.append(repacked)
        if perf_counter() < attempt_deadline:
            repaired, repair_nodes = _beam_extreme_points(
                lorry, boxes, order_strategy, position_strategy, attempt_deadline,
                initial=frozen, beam_width=2, order_window=3,
            )
            alternatives.extend(repaired)
            nodes += repair_nodes
        stats["alns_iterations"] += 1
        stats["alns_repair_nodes"] += nodes
        best_trial = None
        best_trial_score = None
        for layout in alternatives:
            candidate = [dict(item) for item in layout]
            _finalise_deep_loading_sequence(candidate, lorry)
            geometry = tuple(sorted(
                (_placement_identity(p), round(float(p["x"]), 4), round(float(p["y"]), 4),
                 round(float(p["z"]), 4), round(float(p["placed_length"]), 4),
                 round(float(p["placed_width"]), 4), round(float(p["placed_height"]), 4))
                for p in candidate
            ))
            if geometry in attempted:
                continue
            attempted.add(geometry)
            valid, _ = validate_plan(candidate, lorry, expected_weight, expected_boxes=boxes)
            if not valid:
                continue
            candidate_gap = internal_gaps(candidate)["internal_gap_volume_cm3"]
            # Repacking must never buy a smaller footprint by creating more
            # enclosed cargo cavities than the best validated arrangement.
            if candidate_gap > best_internal_gap + 1e-7:
                continue
            stats["alns_valid_candidates"] += 1
            candidate_score = score(candidate, lorry)
            if best_trial_score is None or candidate_score < best_trial_score:
                best_trial, best_trial_score = candidate, candidate_score

        if best_trial is None:
            rewards[operator] = rewards[operator] * 0.8
            weights[operator] = max(0.2, 0.8 * weights[operator] + 0.2 * rewards[operator])
            continue

        if best_trial_score < best_score:
            best = [dict(item) for item in best_trial]
            best_score = best_trial_score
            best_internal_gap = internal_gaps(best)["internal_gap_volume_cm3"]
            stats["alns_best_updates"] += 1
            rewards[operator] = 5.0
        elif best_trial_score < current_score:
            rewards[operator] = 3.0
        else:
            rewards[operator] = 0.5

        delta = energy(best_trial_score) - energy(current_score)
        temperature = max(0.001, 0.025 * (1.0 - iteration / max(max_iterations, 1)))
        if delta <= 0 or rng.random() < exp(-min(delta / temperature, 60.0)):
            current = [dict(item) for item in best_trial]
            current_score = best_trial_score
        weights[operator] = max(0.2, 0.75 * weights[operator] + 0.25 * rewards[operator])

    return best, stats


def refine_plan(placements, lorry, boxes, score, deadline, protected_metrics):
    """Try face-aligned relocation/rotation; never mutate or degrade input.

    All trials use original box dimensions. Revalidating the entire layout
    prevents moving a support out from under another box. The independent
    validator also checks the new loading sequence and cumulative stack load.
    """
    total = sum(float(b["loaded_weight"]) for b in boxes)
    current = _sequence(placements)
    if not validate_plan(current, lorry, total, expected_boxes=boxes)[0]:
        raise ValueError("Refinement requires a complete validated arrangement")
    identity = lambda p: (int(p["order_id"]), int(p["box_profile_id"]), int(p["box_instance"]))
    required = {identity(b): b for b in boxes}
    current_score = score(current, lorry)
    limits = protected_metrics(current, lorry)
    stats = {"refinement_trials": 0, "refinement_moves": 0}
    for sweep in range(3):
        improved = False
        # Repack pairs jointly: a single-box descent can get stuck when
        # both footprints must rotate together to form a shorter group.
        ids = [identity(p) for p in current if p["z"] <= 1e-7]
        for ai, aid in enumerate(ids):
            for bid in ids[ai+1:]:
                if perf_counter() >= deadline:
                    return current, stats
                a = next(p for p in current if identity(p)==aid)
                b = next(p for p in current if identity(p)==bid)
                others = [p for p in current if identity(p) not in (aid,bid)]
                end = max(a["x"]+a["placed_length"],b["x"]+b["placed_length"])
                y = min(a["y"],b["y"])
                best, best_score = current, current_score
                for first,second in ((a,b),(b,a)):
                    ra,rb=required[identity(first)],required[identity(second)]
                    for la,wa,ha in orientations(ra["length"],ra["width"],ra["height"]):
                        for lb,wb,hb in orientations(rb["length"],rb["width"],rb["height"]):
                            for side_by_side in (True,False):
                                if perf_counter() >= deadline:
                                    return current,stats
                                pa=dict(first,x=end-la,y=y,z=0.,placed_length=la,placed_width=wa,placed_height=ha,orientation=f"{la:g} x {wa:g} x {ha:g}")
                                pb=dict(second,x=end-lb if side_by_side else end-la-lb,y=y+wa if side_by_side else y,z=0.,placed_length=lb,placed_width=wb,placed_height=hb,orientation=f"{lb:g} x {wb:g} x {hb:g}")
                                if any(not inside_lorry(p,lorry) or any(boxes_overlap(p,o) for o in others) for p in (pa,pb)):
                                    continue
                                trial=_sequence([*others,pa,pb])
                                trial_score=score(trial,lorry)
                                if trial_score>=best_score or any(v>limit+1e-7 for v,limit in zip(protected_metrics(trial,lorry),limits)):
                                    continue
                                stats["refinement_trials"]+=1
                                if validate_plan(trial,lorry,total,expected_boxes=boxes)[0]:
                                    best,best_score=trial,trial_score
                if best_score<current_score:
                    current,current_score=best,best_score
                    limits=protected_metrics(current,lorry)
                    stats["refinement_moves"]+=1
                    improved=True
        # Smaller/upper boxes first can free floor gaps without disturbing bases.
        order = sorted(current, key=lambda p: (-p["z"],p["placed_length"]*p["placed_width"],identity(p)))
        for original in order:
            if perf_counter() >= deadline:
                return current, stats
            item = next(p for p in current if identity(p)==identity(original))
            others = [p for p in current if identity(p)!=identity(item)]
            box = required[identity(item)]
            best, best_score = current, current_score
            for length,width,height in orientations(box["length"],box["width"],box["height"]):
                xs = {0.,float(lorry["internal_length"])-length,item["x"]}
                ys = {0.,float(lorry["internal_width"])-width,item["y"]}
                zs = {0.,item["z"]}
                for other in others:
                    for face in (other["x"],other["x"]+other["placed_length"]):
                        xs.update((face,face-length))
                    for face in (other["y"],other["y"]+other["placed_width"]):
                        ys.update((face,face-width))
                    zs.add(other["z"]+other["placed_height"])
                for z in sorted(zs):
                    for x in sorted(xs,reverse=True):
                        for y in sorted(ys):
                            if perf_counter() >= deadline:
                                return current, stats
                            candidate=dict(item,x=x,y=y,z=z,placed_length=length,placed_width=width,placed_height=height,orientation=f"{length:g} x {width:g} x {height:g}")
                            if not inside_lorry(candidate,lorry) or any(boxes_overlap(candidate,p) for p in others) or not fully_supported(candidate,others):
                                continue
                            trial=_sequence([*others,candidate])
                            trial_score=score(trial,lorry)
                            if any(value > limit + 1e-7 for value, limit in zip(protected_metrics(trial, lorry), limits)):
                                continue
                            if trial_score >= best_score:
                                continue
                            stats["refinement_trials"] += 1
                            if validate_plan(trial,lorry,total,expected_boxes=boxes)[0]:
                                best,best_score=trial,trial_score
            if best_score < current_score:
                current,current_score=best,best_score
                limits=protected_metrics(current, lorry)
                stats["refinement_moves"] += 1
                improved=True
        if not improved:
            break
    return current,stats
