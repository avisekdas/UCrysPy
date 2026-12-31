"""Directional corner search and Bravais centering checks from UCrysPy."""
from .basis import basis_indices
import numpy as np
from scipy.spatial import Delaunay

def complete_corners(state, ids, positions):
    """Follow c→c+a, c→c+b, b→b+a, then c+b→c+b+a, in desktop corner order."""
    for start, axis in ((3,0),(3,1),(2,0),(5,0)):
        origin = np.asarray(positions[start])
        direction = state.modified_matrix[axis]
        expected = state.abc[axis]
        offsets = state.box_arr.wrap(state.positions - origin)
        lengths = np.linalg.norm(offsets,axis=1)
        valid = np.flatnonzero(lengths > 0)
        cosine = np.round((offsets[valid]/lengths[valid,None]) @ direction,2)
        angles = np.rad2deg(np.arccos(np.clip(cosine,-1,1)))
        matches = valid[angles <= state.angle_cutoff]
        if len(matches):
            nearest = int(matches[np.argmin(lengths[matches])])
            if nearest not in ids and abs(lengths[nearest] - expected) <= state.dist_cutoff:
                ids.append(nearest)
                positions.append(state.positions[nearest])
                continue
        ids.append(-1)
        positions.append(state.box_arr.wrap(origin + expected * direction))
    return ids, positions


def check_bravais_func(state, center, corners, expanded, corner_ids):
    """Return the centering symbol if the enlarged hull passes the UCrysPy test."""
    relative = state.box_arr.wrap(state.positions - center)
    inside = np.flatnonzero(Delaunay(expanded).find_simplex(relative) >= 0)
    extra = [i for i in inside if i not in corner_ids]
    points = np.vstack((corners,relative[extra]))
    indices = basis_indices(points,state.V_unit,np.asarray(state.abc),
                            state.dist_cutoff,state.angle_cutoff)
    effective = points[indices]
    state.effective_sites = len(effective)
    faces = [[0,1,3,4],[2,6,7,5],[0,2,6,1],[3,5,7,4],[1,4,7,6],[0,3,5,2]]
    face_centers = corners[faces].mean(axis=1)
    if len(effective) == 1:
        return 'P'
    if len(effective) == 4 and state.ty in ('CUBIC','ORTHORHOMBIC'):
        distances = np.linalg.norm(effective[1:,None] - face_centers,axis=2)
        return 'F' if np.sum(distances <= state.dist_cutoff) == 3 else None
    if len(effective) == 2:
        allowed = []
        if state.ty in ('MONOCLINIC','ORTHORHOMBIC'):
            allowed.extend(('base-centered',point) for point in face_centers)
        if state.ty in ('TETRAGONAL','CUBIC','ORTHORHOMBIC'):
            allowed.append(('I',corners.mean(axis=0)))
        matches = [label for label,point in allowed
                   if np.linalg.norm(effective[1] - point) <= state.dist_cutoff]
        return matches[0] if len(matches) == 1 else None
    return None
