"""Unit-cell metrics and candidate-vector enumeration from UCrysPy."""
import numpy as np

def lattice_param_func(array):
    """
    Function to calculate the lattice parameters of a 3D box.
    Args:
    --------
    array : list
        List of vectors representing the box dimensions.    

    Returns:
    --------
    list :  A list containing the lattice parameters [Lx, Ly, Lz, alpha, beta, gamma].
    """
    Lx, Ly, Lz = (np.linalg.norm(array[0]), np.linalg.norm(array[1]), np.linalg.norm(array[2]))
    if Lx != 0 and Ly != 0 and (Lz != 0):
        alpha = np.rad2deg(np.arccos(round(np.dot(array[2] / np.linalg.norm(array[2]), array[1] / np.linalg.norm(array[1])), 4)))
        beta = np.rad2deg(np.arccos(round(np.dot(array[0] / np.linalg.norm(array[0]), array[2] / np.linalg.norm(array[2])), 4)))
        gamma = np.rad2deg(np.arccos(round(np.dot(array[0] / np.linalg.norm(array[0]), array[1] / np.linalg.norm(array[1])), 4)))
        return [Lx, Ly, Lz, alpha, beta, gamma]
    else:
        return []

def final_check_func(self):
    """Check the six measured lattice parameters against the selected class."""
    p = 'NONE'
    a, b, c, alpha, beta, gamma = (self.lv[0], self.lv[1], self.lv[2], self.lv[3], self.lv[4], self.lv[5])
    if self.ty == 'CUBIC':
        if abs(a - b) <= self.dist_cutoff and abs(a - c) <= self.dist_cutoff and (abs(b - c) <= self.dist_cutoff) and (abs(alpha - beta) <= self.angle_cutoff) and (abs(alpha - gamma) <= self.angle_cutoff) and (abs(gamma - beta) <= self.angle_cutoff) and (90 - self.angle_cutoff < alpha <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < beta <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < gamma <= 90 + self.angle_cutoff):
            p = 'CUBIC'
        else:
            p = 'NONE'
    elif self.ty == 'TETRAGONAL':
        if abs(a - b) <= self.dist_cutoff and abs(a - c) > self.dist_cutoff and (abs(b - c) > self.dist_cutoff) and (abs(alpha - beta) <= self.angle_cutoff) and (abs(alpha - gamma) <= self.angle_cutoff) and (abs(gamma - beta) <= self.angle_cutoff) and (90 - self.angle_cutoff < alpha <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < beta <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < gamma <= 90 + self.angle_cutoff):
            p = 'TETRAGONAL'
        elif abs(c - b) <= self.dist_cutoff and abs(a - c) > self.dist_cutoff and (abs(b - a) > self.dist_cutoff) and (abs(alpha - beta) <= self.angle_cutoff) and (abs(alpha - gamma) <= self.angle_cutoff) and (abs(gamma - beta) <= self.angle_cutoff) and (90 - self.angle_cutoff < alpha <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < beta <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < gamma <= 90 + self.angle_cutoff):
            p = 'TETRAGONAL'
        elif abs(a - c) <= self.dist_cutoff and abs(a - b) > self.dist_cutoff and (abs(b - c) > self.dist_cutoff) and (abs(alpha - beta) <= self.angle_cutoff) and (abs(alpha - gamma) <= self.angle_cutoff) and (abs(gamma - beta) <= self.angle_cutoff) and (90 - self.angle_cutoff < alpha <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < beta <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < gamma <= 90 + self.angle_cutoff):
            p = 'TETRAGONAL'
        else:
            p = 'NONE'
    elif self.ty == 'RHOMBOHEDRAL':
        if abs(a - b) <= self.dist_cutoff and abs(a - c) <= self.dist_cutoff and (abs(b - c) <= self.dist_cutoff) and (abs(alpha - beta) <= self.angle_cutoff) and (abs(alpha - gamma) <= self.angle_cutoff) and (abs(gamma - beta) <= self.angle_cutoff):
            count = 0
            if alpha < 90 - self.angle_cutoff or alpha >= 90 + self.angle_cutoff:
                count = count + 1
            elif beta < 90 - self.angle_cutoff or beta >= 90 + self.angle_cutoff:
                count = count + 1
            elif gamma < 90 - self.angle_cutoff or gamma >= 90 + self.angle_cutoff:
                count = count + 1
            if count == 1:
                p = 'RHOMBOHEDRAL'
            else:
                p = 'NONE'
    elif self.ty == 'HEXAGONAL':
        if abs(a - b) <= self.dist_cutoff and abs(a - c) > self.dist_cutoff and (abs(b - c) > self.dist_cutoff) and (90 - self.angle_cutoff < alpha <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < beta <= 90 + self.angle_cutoff) and (120 - self.angle_cutoff < gamma <= 120 + self.angle_cutoff):
            p = 'HEXAGONAL'
        elif abs(a - c) <= self.dist_cutoff and abs(a - b) > self.dist_cutoff and (abs(b - c) > self.dist_cutoff) and (90 - self.angle_cutoff < alpha <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < gamma <= 90 + self.angle_cutoff) and (120 - self.angle_cutoff < beta <= 120 + self.angle_cutoff):
            p = 'HEXAGONAL'
        elif abs(c - b) <= self.dist_cutoff and abs(a - c) > self.dist_cutoff and (abs(b - a) > self.dist_cutoff) and (90 - self.angle_cutoff < gamma <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < beta <= 90 + self.angle_cutoff) and (120 - self.angle_cutoff < alpha <= 120 + self.angle_cutoff):
            p = 'HEXAGONAL'
        else:
            p = 'NONE'
    elif self.ty == 'ORTHORHOMBIC':
        if abs(a - b) > self.dist_cutoff and abs(a - c) > self.dist_cutoff and (abs(b - c) > self.dist_cutoff) and (90 - self.angle_cutoff < alpha <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < beta <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < gamma <= 90 + self.angle_cutoff):
            p = 'ORTHORHOMBIC'
        else:
            p = 'NONE'
    elif self.ty == 'MONOCLINIC':
        if abs(a - b) > self.dist_cutoff and abs(a - c) > self.dist_cutoff and (abs(b - c) > self.dist_cutoff) and (90 - self.angle_cutoff < alpha <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < beta <= 90 + self.angle_cutoff) and (90 + self.angle_cutoff < gamma):
            p = 'MONOCLINIC'
        elif abs(a - b) > self.dist_cutoff and abs(a - c) > self.dist_cutoff and (abs(b - c) > self.dist_cutoff) and (90 - self.angle_cutoff < alpha <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < gamma <= 90 + self.angle_cutoff) and (90 + self.angle_cutoff < beta):
            p = 'MONOCLINIC'
        elif abs(a - b) > self.dist_cutoff and abs(a - c) > self.dist_cutoff and (abs(b - c) > self.dist_cutoff) and (90 - self.angle_cutoff < gamma <= 90 + self.angle_cutoff) and (90 - self.angle_cutoff < beta <= 90 + self.angle_cutoff) and (90 + self.angle_cutoff < alpha):
            p = 'MONOCLINIC'
        else:
            p = 'NONE'
    elif self.ty == 'TRICLINIC':
        if abs(a - b) > self.dist_cutoff and abs(a - c) > self.dist_cutoff and (abs(b - c) > self.dist_cutoff) and (abs(alpha - beta) > self.angle_cutoff) and (abs(alpha - gamma) > self.angle_cutoff) and (abs(gamma - beta) > self.angle_cutoff):
            p = 'TRICLINIC'
        else:
            p = 'NONE'
    return p


def candidate_triplets(state, directions):
    """Enumerate triplets and apply the desktop metric, volume and duplicate tests."""
    from itertools import combinations
    accepted = []
    signatures = []
    seen = set()
    for triplet in combinations(np.asarray(directions), 3):
        parameters = lattice_param_func(triplet)
        if not parameters:
            continue
        values = np.round(parameters, 3)
        lengths, angles = values[:3], values[3:]
        if min(lengths) <= state.dist_cutoff or min(angles) <= state.angle_cutoff:
            continue
        if max(angles) >= 180 - state.angle_cutoff or tuple(values) in seen:
            continue
        cosines = np.cos(np.deg2rad(angles))
        square = 1 - cosines @ cosines + 2 * np.prod(cosines)
        if square <= 0 or round(np.prod(lengths) * np.sqrt(square), 7) == 0:
            continue
        state.lv = values
        if final_check_func(state) != state.ty:
            continue
        seen.add(tuple(values))
        signature = np.sort(values)
        if any(np.allclose(signature, old, atol=state.dist_cutoff) for old in signatures):
            continue
        signatures.append(signature)
        accepted.append(np.array(triplet))
    return accepted
