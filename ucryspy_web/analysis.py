"""Staged UCrysPy analysis, with explicit user choices and original particle indices."""
from types import SimpleNamespace
import freud
import numpy as np
from scipy.spatial import Delaunay
from .corners import complete_corners, check_bravais_func
from .environments import cluster_environments
from .metrics import lattice_param_func, final_check_func, candidate_triplets
from .symmetry import convexDecomposition, polyhedron_directions, rotation_class


def bonds(frame, ids, lower, upper):
    """Return minimum-image bond displacements grouped by the active reference sites."""
    if not 0 <= lower < upper:
        raise ValueError('The outer shell radius must exceed its inner radius.')
    points = frame.positions[ids]
    neighbors = freud.locality.AABBQuery(frame.box, points).query(
        points, dict(r_min=lower, r_max=upper, exclude_ii=True)).toNeighborList()
    vectors = np.asarray(neighbors.vectors)
    if not len(vectors) or np.any(np.linalg.norm(vectors, axis=1) == 0):
        raise ValueError('Empty shell or coincident particles. Check radii and coordinates.')
    groups = np.split(vectors, np.cumsum(neighbors.neighbor_counts)[:-1])
    return vectors, groups


def environments(frame, ids, lower, upper, clusters, match):
    """Fit the chosen elbow and return ranked arrays of original particle indices."""
    vectors, groups = bonds(frame, ids, lower, upper)
    if not 4 <= clusters <= len(np.unique(vectors,axis=0)):
        raise ValueError('Choose at least four clusters and no more than the number of distinct bonds.')
    state = SimpleNamespace(position_arr=vectors, separation_arr=groups, elbow=clusters, match=match)
    populations = cluster_environments(state)
    return state.cluster_centers, [ids[group] for group in populations], (state.rtol, state.atol)


def classify(centers, distance, angle, fallback='NONE'):
    """Identify the rotational crystal class and enumerate metric-distinct triplets."""
    state = SimpleNamespace(rtol=distance, tolerance=angle, dist_cutoff=distance,
                            angle_cutoff=angle, fallback_class=fallback)
    poly = convexDecomposition(centers, distance)
    state.ty = rotation_class(centers,poly.faces,poly.edges,angle,fallback)
    directions = polyhedron_directions(centers,poly.faces,poly.edges,False)
    choices = []
    if state.ty not in ('NONE','TRICLINIC'):
        unit = np.array(directions)
        unit /= np.linalg.norm(unit,axis=1)[:,None]
        angles = np.round(unit[1:] @ unit[0], 3)
        order = list(dict.fromkeys(angles))
        arranged = [directions[0]]
        for value in order:
            arranged.extend(np.asarray(directions)[1:][angles == value])
        choices = candidate_triplets(state, arranged)
    return state.ty, poly.faces, choices


def find_cell(frame, ids, directions, crystal, reference, distance, angle, expansion, *, population=None):
    """Trace eight corners, validate Bravais centering, then query the hull against all types.

    The reference is an original trajectory index. Rows of the returned vector matrix
    are a, b and c in Cartesian coordinates. Site positions are relative to the cell center.
    """
    points = frame.positions[ids]
    refs = np.flatnonzero(ids == reference)
    if not len(refs):
        raise ValueError('The reference ID must belong to the active Bravais subset.')
    ref = int(refs[0])
    unit = directions / np.linalg.norm(directions,axis=1)[:,None]
    delta = frame.box.wrap(points - points[ref])
    lengths = np.linalg.norm(delta,axis=1)
    valid = lengths > 0
    vectors = np.zeros_like(delta)
    vectors[valid] = delta[valid] / lengths[valid,None]
    corners = [ref]
    for direction in unit:
        deviation = np.rad2deg(np.arccos(np.clip(np.round(vectors @ direction,2),-1,1)))
        matches = np.flatnonzero(valid & (deviation <= angle))
        if not len(matches):
            return None
        corners.append(int(matches[np.argmin(lengths[matches])]))
    if len(set(corners)) < 4:
        return None
    lattice = delta[corners[1:]]
    metric = lattice_param_func(lattice)
    state = SimpleNamespace(box_arr=frame.box, positions=points, modified_matrix=unit,
                            abc=metric[:3], dist_cutoff=distance, angle_cutoff=angle,
                            ty=crystal, lv=metric, L=metric, V_unit=unit, bravais_count=0)
    if final_check_func(state) != crystal:
        return None
    corners, raw = complete_corners(state,corners,points[corners].tolist())
    # Unwrap along the expected corner translations, including unit cells crossing a box face.
    translated = np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1],[1,0,1],[0,1,1],[1,1,0],[1,1,1]]) @ lattice
    targets = points[ref] + translated
    unwrapped = targets + frame.box.wrap(np.asarray(raw) - targets)
    center = unwrapped.mean(axis=0)
    local = unwrapped - center
    expanded = local * np.cbrt(1 + expansion)
    volume = abs(np.linalg.det(lattice))
    passed = check_bravais_func(state,center,local,expanded,corners)
    if passed is None:
        return None
    corner_ids = [int(ids[i]) if i >= 0 else -1 for i in corners]
    relative = frame.box.wrap(frame.positions - center)
    if population is None:
        population = np.arange(len(relative))
    inside = population[Delaunay(expanded).find_simplex(relative[population]) >= 0]
    extra = [int(i) for i in inside if i not in corner_ids]
    site_ids = corner_ids + extra
    return dict(crystal_class=crystal, centering=passed, effective_bravais_sites=state.effective_sites,
                reference=int(reference), vectors=lattice.tolist(), parameters=list(map(float,metric)),
                volume=float(volume), hull_volume_fraction=expansion, center=center.tolist(),
                corners=local.tolist(), site_ids=site_ids,
                positions=np.vstack([local, relative[extra]]).tolist(),
                types=[frame.names[frame.types[i]] if i>=0 else 'Virtual corner' for i in site_ids])
