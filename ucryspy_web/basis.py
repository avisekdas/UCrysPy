"""Recover effective basis sites and run the UCrysPy spglib tolerance sweep."""
import numpy as np
import spglib

RANGES = dict(CUBIC=(195,230), HEXAGONAL=(168,194), RHOMBOHEDRAL=(143,167),
              TETRAGONAL=(75,142), ORTHORHOMBIC=(16,74), MONOCLINIC=(3,15), TRICLINIC=(1,2))


def effective_basis(frame, result, distance, angle):
    """Identify translationally equivalent boundary particles in the selected cell."""
    points = np.asarray(result['positions'])
    lattice = np.asarray(result['vectors'])
    lengths = np.linalg.norm(lattice,axis=1)
    unit = lattice / lengths[:,None]
    indices = basis_indices(points,unit,lengths,distance,angle)
    fractional = np.linalg.solve(lattice.T,(points[indices] - points[0]).T).T
    types = frame.types[np.asarray(result['site_ids'])[indices]]
    return lattice, fractional, types


def basis_indices(points, directions, lengths, distance, angle):
    """Choose one representative of each UCrysPy translational equivalence class."""
    relative = points - points[0]
    # Preserve the ordering metric used in equiv_points.py and sg_spglib.py.
    order = np.argsort(np.linalg.norm(relative[8:] - points[0],axis=1),kind='stable') + 8
    keep = [0]
    for candidate in order:
        offsets = points[keep] - points[candidate]
        radii = np.linalg.norm(offsets,axis=1)
        if np.any(radii == 0):
            continue
        cosines = np.round((offsets/radii[:,None]) @ directions.T,3)
        angles = np.rad2deg(np.arccos(np.clip(cosines,-1,1)))
        aligned = np.any((angles <= angle) | (angles >= 180-angle),axis=1)
        close = np.any((lengths-distance < radii[:,None]) &
                       (radii[:,None] <= lengths+distance),axis=1)
        if not np.any(aligned & close):
            keep.append(candidate)
    return keep


def space_group(frame, result, distance, angle):
    """Report the first class-compatible spglib assignment in the original sweep."""
    lattice, sites, types = effective_basis(frame,result,distance,angle)
    low, high = RANGES[result['crystal_class']]
    for step in range(1,70):
        for degrees in range(1,50):
            tolerance = step/100
            symmetry = spglib.get_symmetry((lattice,sites,types),symprec=tolerance,angle_tolerance=degrees)
            if symmetry is None:
                continue
            dataset = spglib.get_spacegroup_type_from_symmetry(symmetry['rotations'],symmetry['translations'],lattice=lattice)
            if dataset is not None and low <= dataset.number <= high:
                return dict(number=int(dataset.number), symbol=dataset.international_short,
                            symprec=tolerance, angle_tolerance=degrees,
                            fractional_sites=sites.tolist(),type_ids=types.tolist())
    return dict(number=None, fractional_sites=sites.tolist(),type_ids=types.tolist())
