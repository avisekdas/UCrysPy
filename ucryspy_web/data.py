"""Read three-dimensional periodic simulation frames and preserve particle identities."""
from dataclasses import dataclass
from pathlib import Path
import freud
import gsd.hoomd
import numpy as np


@dataclass
class Frame:
    """One right-handed HOOMD box, Cartesian positions, type IDs and body orientations."""
    box: freud.box.Box
    positions: np.ndarray
    types: np.ndarray
    names: list
    orientations: np.ndarray
    shapes: list

    def __getstate__(self):
        """Serialize the native periodic box as lengths, tilts and dimensionality."""
        return {**vars(self), "box": self.box.to_dict()}

    def __setstate__(self, state):
        """Restore an independent freud box when Streamlit reads a cached frame."""
        vars(self).update(state, box=freud.box.Box.from_box(state["box"]))


def decode_frame(snap, suffix):
    """Decode one GSD or POS snapshot into the shared rendering representation."""
    if suffix == '.gsd':
        box = freud.box.Box.from_box(snap.configuration.box)
        if snap.configuration.dimensions != 3:
            raise ValueError('UCrysPy requires a three-dimensional periodic snapshot.')
        particles = snap.particles
        frame = Frame(box, particles.position, particles.typeid, list(particles.types),
                      particles.orientation, list(particles.type_shapes or []))
    else:
        box = freud.box.Box.from_box(snap.box)
        frame = Frame(box, np.array(snap.position), np.array(snap.typeid), list(snap.types),
                      np.array(getattr(snap, "orientation", np.tile([1.,0,0,0], (len(snap.position),1)))), [])
    if frame.box.is2D or not np.isfinite(frame.positions).all() or not len(frame.positions):
        raise ValueError('The frame must contain finite coordinates in a three-dimensional box.')
    return frame


def apply_shape_spec(frame, specification):
    """Apply the optional JSON shape definition to any frame in a trajectory."""
    if specification is None:
        return
    if not isinstance(specification, dict):
        raise ValueError('Shape JSON must contain a vertices array or type-name mapping.')
    if 'vertices' in specification:
        frame.shapes = [dict(type='ConvexPolyhedron', vertices=specification['vertices']) for _ in frame.names]
    else:
        frame.shapes = [specification.get(name, {}) for name in frame.names]


def read_frame(path, index=0):
    """Read a zero-based GSD or Garnett POS frame, returning the frame and trajectory length."""
    suffix = Path(path).suffix.lower()
    if suffix == '.gsd':
        with gsd.hoomd.open(str(path), 'r') as trajectory:
            return decode_frame(trajectory[index], suffix), len(trajectory)
    from garnett.reader import PosFileReader
    with open(path) as stream:
        trajectory = PosFileReader().read(stream)
        return decode_frame(trajectory[index], suffix), len(trajectory)


def fcc_example():
    """Generate a 256-site conventional FCC supercell with unit lattice constant."""
    basis = np.array([[0,0,0], [0,.5,.5], [.5,0,.5], [.5,.5,0]])
    points = np.array([cell + atom - 2 for cell in np.ndindex(4,4,4) for atom in basis])
    return Frame(freud.box.Box.cube(4), points, np.zeros(len(points), int), ['A'],
                 np.tile([1.,0,0,0], (len(points),1)), [])
