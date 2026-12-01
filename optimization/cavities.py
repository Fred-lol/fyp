"""Exact coordinate-compressed orthogonal gap measurements (cm, cm3).

Internal means an empty cell bounded by cargo on both sides of at least
one horizontal axis, or below cargo. Outer spare capacity is excluded.
This does not certify load restraint or global packing optimality.
"""
import numpy as np


def internal_gaps(placements, include_regions=False):
    if not placements:
        return {"internal_gap_volume_cm3": 0.0, "gap_regions": []}
    axes = (("x", "placed_length"), ("y", "placed_width"), ("z", "placed_height"))
    edges = [np.unique([v for p in placements for v in (float(p[a]), float(p[a])+float(p[d]))]) for a,d in axes]
    # Sweep vertical slabs rather than allocate a potentially huge 3D grid.
    xs, ys, zs = edges
    zs = np.unique(np.r_[0.0, zs])
    area = np.diff(xs)[:,None] * np.diff(ys)[None,:]
    total, regions = 0.0, []
    for z0,z1 in zip(zs,zs[1:]):
        occupied = np.zeros(area.shape, dtype=bool)
        overhead = np.zeros(area.shape, dtype=bool)
        for p in placements:
            ix = slice(np.searchsorted(xs,p['x']),np.searchsorted(xs,p['x']+p['placed_length']))
            iy = slice(np.searchsorted(ys,p['y']),np.searchsorted(ys,p['y']+p['placed_width']))
            if p['z'] <= z0+1e-7 and p['z']+p['placed_height'] >= z1-1e-7:
                occupied[ix,iy] = True
            if p['z'] >= z1-1e-7:
                overhead[ix,iy] = True
        gaps = overhead & ~occupied
        for axis in (0,1):
            before = np.maximum.accumulate(occupied,axis=axis)
            after = np.flip(np.maximum.accumulate(np.flip(occupied,axis=axis),axis=axis),axis=axis)
            gaps |= before & after & ~occupied
        total += float(area[gaps].sum())*(z1-z0)
        if include_regions:
            for i,j in np.argwhere(gaps):
                regions.append(dict(x=float(xs[i]),y=float(ys[j]),z=float(z0),
                                    length=float(xs[i+1]-xs[i]),width=float(ys[j+1]-ys[j]),height=float(z1-z0)))
    return {"internal_gap_volume_cm3": round(float(total),6), "gap_regions": regions}


def lateral_contact(placements):
    """Box-to-box side-face area; exclude floor/ceiling to avoid rewarding stacks."""
    contact = 0.0
    for i,a in enumerate(placements):
        for b in placements[i+1:]:
            ox=max(0,min(a['x']+a['placed_length'],b['x']+b['placed_length'])-max(a['x'],b['x']))
            oy=max(0,min(a['y']+a['placed_width'],b['y']+b['placed_width'])-max(a['y'],b['y']))
            oz=max(0,min(a['z']+a['placed_height'],b['z']+b['placed_height'])-max(a['z'],b['z']))
            if abs(a['x']+a['placed_length']-b['x'])<1e-7 or abs(b['x']+b['placed_length']-a['x'])<1e-7:
                contact += oy*oz
            if abs(a['y']+a['placed_width']-b['y'])<1e-7 or abs(b['y']+b['placed_width']-a['y'])<1e-7:
                contact += ox*oz
    return round(contact,6)


def layer_clearance_area(placements):
    """Measure open floor-plan clearance inside each occupied box layer.

    For every distinct bottom height, calculate the footprint of the layer's
    bounding rectangle minus the occupied box footprints. This measures gaps
    between boxes without counting unused lorry capacity outside the cargo
    group's own bounds. The result is in cm² and is a compactness signal, not
    a load-restraint certification.
    """
    layers = {}
    for p in placements:
        z = round(float(p["z"]), 7)
        layers.setdefault(z, []).append(p)

    clearance = 0.0
    for layer in layers.values():
        min_x = min(float(p["x"]) for p in layer)
        max_x = max(float(p["x"]) + float(p["placed_length"]) for p in layer)
        min_y = min(float(p["y"]) for p in layer)
        max_y = max(float(p["y"]) + float(p["placed_width"]) for p in layer)
        envelope_area = (max_x - min_x) * (max_y - min_y)
        occupied_area = sum(float(p["placed_length"]) * float(p["placed_width"]) for p in layer)
        clearance += max(0.0, envelope_area - occupied_area)
    return round(clearance, 6)


def isolated_box_count(placements, eps=1e-7):
    """Count boxes without a face-to-face neighbour (including vertical)."""
    isolated = 0
    for index, a in enumerate(placements):
        ax, ay, az = (float(a[key]) for key in ("x", "y", "z"))
        al, aw, ah = (float(a[key]) for key in ("placed_length", "placed_width", "placed_height"))
        has_neighbour = False
        for j, b in enumerate(placements):
            if index == j:
                continue
            bx, by, bz = (float(b[key]) for key in ("x", "y", "z"))
            bl, bw, bh = (float(b[key]) for key in ("placed_length", "placed_width", "placed_height"))
            overlap_x = min(ax + al, bx + bl) - max(ax, bx)
            overlap_y = min(ay + aw, by + bw) - max(ay, by)
            overlap_z = min(az + ah, bz + bh) - max(az, bz)
            if ((abs(ax + al - bx) <= eps or abs(bx + bl - ax) <= eps)
                    and overlap_y > eps and overlap_z > eps):
                has_neighbour = True
            elif ((abs(ay + aw - by) <= eps or abs(by + bw - ay) <= eps)
                    and overlap_x > eps and overlap_z > eps):
                has_neighbour = True
            elif ((abs(az + ah - bz) <= eps or abs(bz + bh - az) <= eps)
                    and overlap_x > eps and overlap_y > eps):
                has_neighbour = True
            if has_neighbour:
                break
        if not has_neighbour:
            isolated += 1
    return isolated
