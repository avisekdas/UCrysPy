"""Viewport selections in the displayed frame's coordinate system."""

from operator import ge, gt, le, lt
import re

import numpy as np


_NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?'
_OPERATOR = r'<=|>=|<|>'
_COMPARE = {'<': lt, '<=': le, '>': gt, '>=': ge}


def distance_condition(expression):
    """Parse a single comparison or ascending range without evaluating code."""
    expression = expression.strip().lower().replace('≤', '<=').replace('≥', '>=')
    single = re.fullmatch(rf'(?:dist\s*)?({_OPERATOR})\s*({_NUMBER})', expression)
    if single:
        op, value = single.groups()
        return ((_COMPARE[op], distance_bound(value)),)
    span = re.fullmatch(rf'({_NUMBER})\s*(<=|<)\s*dist\s*(<=|<)\s*({_NUMBER})', expression)
    if span:
        lower, lower_op, upper_op, upper = span.groups()
        a, b = distance_bound(lower), distance_bound(upper)
        if a > b:
            raise ValueError('The lower distance bound must not exceed the upper bound.')
        return ((ge if lower_op == '<=' else gt, a), (_COMPARE[upper_op], b))
    raise ValueError('Enter a condition such as dist <= 1.5 or 0.5 <= dist < 2.')


def distance_bound(value):
    bound = float(value)
    if not np.isfinite(bound) or bound < 0:
        raise ValueError('Distance bounds must be finite and nonnegative.')
    return bound


def particle_distances(frame, reference, ids, periodic=True):
    displacement = frame.positions[ids] - frame.positions[reference]
    if periodic and len(displacement):
        displacement = frame.box.wrap(displacement)
    return np.linalg.norm(displacement, axis=-1)


def slice_particles(frame, ids, axis, offset, width):
    """Keep centers inside the slab about the signed box-centered offset."""
    coordinate = frame.positions[ids, axis]
    return ids[np.abs(coordinate - offset) <= width / 2]


def filter_particles(frame, ids, reference, conditions):
    distances = particle_distances(frame, reference, ids)
    mask = np.ones(len(ids), dtype=bool)
    for compare, bound in conditions:
        mask &= compare(distances, bound)
    return ids[mask]
