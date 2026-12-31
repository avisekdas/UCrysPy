"""Native workspace state and the shared UCrysPy analysis routines."""

from dataclasses import dataclass
from functools import lru_cache
from math import prod
from pathlib import Path

import freud
import gsd.hoomd
import numpy as np
from scipy.spatial import QhullError
from sklearn.cluster import KMeans

from ucryspy_web.analysis import bonds, classify, environments, find_cell
from ucryspy_web.basis import space_group
from ucryspy_web.bond_diagram import bond_intensity
from ucryspy_web.data import Frame, decode_frame, fcc_example
from .spatial import filter_particles, slice_particles


class Trajectory:
    """Read an indexed GSD or POS file directly from disk."""

    def __init__(self, path):
        self.path = Path(path)
        self.suffix = self.path.suffix.lower()
        self.stream = None
        try:
            if self.suffix == '.gsd':
                self.reader = gsd.hoomd.open(str(path), 'r')
            elif self.suffix == '.pos':
                from garnett.reader import PosFileReader
                self.stream = self.path.open()
                self.reader = PosFileReader().read(self.stream)
            else:
                raise ValueError('Choose a GSD or POS trajectory.')
            self.count = len(self.reader)
            if not self.count:
                raise ValueError('The trajectory contains no frames.')
        except Exception:
            self.close()
            raise

    @lru_cache(maxsize=4)
    def read(self, index):
        return decode_frame(self.reader[index], self.suffix)

    def close(self):
        self.read.cache_clear()
        if self.stream is not None:
            self.stream.close()
        elif hasattr(self, 'reader'):
            self.reader.close()


def replicate_frame(frame, repetitions):
    """Tile a periodic frame along its three lattice vectors."""
    if repetitions == (1, 1, 1):
        return frame
    if len(repetitions) != 3 or any(n < 1 for n in repetitions):
        raise ValueError('Enter a positive repeat count for each axis.')
    copies = prod(repetitions)
    if copies * len(frame.positions) > 2_000_000:
        raise ValueError('Replication would exceed 2,000,000 particles. Reduce the repeat counts.')
    if not len(frame.positions):
        return frame
    lattice = frame.box.to_matrix()
    repeats = np.asarray(repetitions)
    shifted_tiles = np.indices(repetitions, dtype=float).reshape(3, -1).T - (repeats - 1) / 2
    offsets = (shifted_tiles @ lattice.T).astype(frame.positions.dtype, copy=False)
    positions = frame.box.wrap(frame.positions)[None, :, :] + offsets[:, None, :]
    return Frame(freud.box.Box.from_matrix(lattice * repeats), positions.reshape(-1, 3),
                 np.tile(frame.types, copies), frame.names, np.tile(frame.orientations, (copies, 1)), frame.shapes)


@dataclass(frozen=True)
class Modification:
    group: str
    action: str
    arguments: tuple


def particle_keys(ids, source_count, repetitions):
    """Identify a particle by its source row and its tile, even after a reset."""
    ids = np.asarray(ids, dtype=int)
    if not ids.size:
        return np.empty((0, 4), dtype=int)
    tiles = np.unravel_index(ids // source_count, repetitions)
    return np.column_stack((ids % source_count, *tiles))


def key_indices(keys, source_count, repetitions):
    tiles = keys[:, 1:]
    valid = (keys[:, 0] < source_count) & (tiles < repetitions).all(axis=1)
    tiles = np.ravel_multi_index(tiles[valid].T, repetitions)
    return tiles * source_count + keys[valid, 0]


def apply_modifications(source, modifications):
    """Replay population edits in application order without renumbering particles."""
    frame = source
    count = len(source.positions)
    ids = np.arange(count)
    repetitions = (1, 1, 1)
    for edit in modifications:
        action, args = edit.action, edit.arguments
        if action == 'replicate':
            repetitions = args
            frame = replicate_frame(source, repetitions)
            ids = (np.arange(prod(repetitions))[:, None] * count + ids).ravel()
        elif action == 'slice':
            ids = slice_particles(frame, ids, *args)
        elif action == 'distance':
            reference = key_indices(args[0], count, repetitions)
            ids = filter_particles(frame, ids, reference[0], args[1]) if len(reference) else ids[:0]
        elif action in ('keep_type', 'delete_type'):
            name = args[0]
            matches = frame.types[ids] == (frame.names.index(name) if name in frame.names else -1)
            ids = ids[matches if action == 'keep_type' else ~matches]
        elif action in ('keep_ids', 'delete_ids'):
            selected = key_indices(args[0], count, repetitions)
            matches = np.isin(ids, selected)
            ids = ids[matches if action == 'keep_ids' else ~matches]
    return frame, ids, repetitions


class Workspace:
    def __init__(self):
        self.trajectory = None
        self.source_frame = self.frame = fcc_example()
        self.repetitions = (1, 1, 1)
        self.index = 0
        self.species = None
        self.restore()

    @property
    def count(self):
        return self.trajectory.count if self.trajectory else int(bool(len(self.frame.positions)))

    def restore(self):
        self.modifications = []
        self.frame = self.source_frame
        self.repetitions = (1, 1, 1)
        self.remaining = np.arange(len(self.frame.positions))
        self.colors = {}
        self.reset_analysis()

    def edit(self, group, action=None, *arguments, index=None, append=False, renamed_group=None):
        edits = self.modifications.copy()
        if action is None:
            if (index is None or index == self.index) and not any(edit.group == group for edit in edits):
                return
            edits = [edit for edit in edits if edit.group != group]
        else:
            modified = Modification(renamed_group or group, action, arguments)
            slot = next((i for i, edit in enumerate(edits) if edit.group == group), len(edits))
            if append or slot == len(edits):
                edits.append(modified)
            else:
                edits[slot] = modified
        self._set_frame(self.index if index is None else index, edits)

    def reset_types(self, index):
        self._set_frame(index, [edit for edit in self.modifications if edit.group not in ('type', 'type_preview')])

    def reset_analysis(self):
        self.ids = self.species_population(self.frame, self.remaining)
        self.original_shell = None
        self.clear('rdf')

    def clear(self, stage):
        stages = ('rdf', 'bod', 'elbow', 'environment', 'symmetry', 'cells', 'space')
        for name in stages[stages.index(stage):]:
            setattr(self, name, {} if name == 'space' else None)
        if stage == 'rdf':
            self.partial_rdf = None
        if stage in stages[:4]:
            self.bravais = False

    def open(self, path):
        trajectory = Trajectory(path)
        try:
            frame = trajectory.read(0)
        except Exception:
            trajectory.close()
            raise
        if self.trajectory:
            self.trajectory.close()
        self.trajectory = trajectory
        self.source_frame = self.frame = frame
        self.index, self.species, self.repetitions = 0, None, (1, 1, 1)
        self.restore()

    def unload(self):
        if self.trajectory:
            self.trajectory.close()
        self.trajectory = None
        self.source_frame = self.frame = Frame(freud.box.Box.cube(1), np.empty((0, 3)),
                                                np.empty(0, dtype=int), [], np.empty((0, 4)), [])
        self.index, self.species, self.repetitions = 0, None, (1, 1, 1)
        self.restore()

    def species_population(self, frame, ids):
        if self.species is None:
            return ids
        selected = frame.names.index(self.species) if self.species in frame.names else -1
        return ids[frame.types[ids] == selected]

    def playback_population(self, index):
        if index == self.index:
            return self.frame, self.species_population(self.frame, self.remaining)
        frame, ids, _ = apply_modifications(self.trajectory.read(index), self.modifications)
        return frame, self.species_population(frame, ids)

    def set_repetitions(self, index, repetitions):
        self.edit('replication', 'replicate' if repetitions != (1, 1, 1) else None,
                  *repetitions, index=index)

    def seek(self, index):
        if index != self.index:
            self._set_frame(index, self.modifications)

    def _set_frame(self, index, modifications):
        source = self.source_frame if index == self.index else self.trajectory.read(index)
        frame, remaining, repetitions = apply_modifications(source, modifications)
        if index != self.index:
            self.colors.clear()
        elif repetitions != self.repetitions and self.colors:
            # Keep manual colors on corresponding tiles when the geometry changes.
            keys = particle_keys(list(self.colors), len(source.positions), self.repetitions)
            valid = (keys[:, 1:] < repetitions).all(axis=1)
            new_ids = key_indices(keys, len(source.positions), repetitions)
            self.colors = dict(zip(new_ids, np.asarray(list(self.colors.values()))[valid]))
        self.source_frame, self.frame, self.index = source, frame, index
        self.remaining, self.repetitions, self.modifications = remaining, repetitions, modifications
        if self.species not in frame.names:
            self.species = None
        self.reset_analysis()

    def set_species(self, species):
        if self.species != species:
            self.species = species
            self.reset_analysis()

    def particle_keys(self, ids):
        return particle_keys(ids, len(self.source_frame.positions), self.repetitions)

    def remove(self, selected, keep=False):
        if len(selected):
            keys = self.particle_keys(sorted(selected))
            self.edit('selection', 'keep_ids' if keep else 'delete_ids', keys, append=True)

    def rdf_data(self, bins, maximum, live=False):
        points = self.frame.positions if live else self.frame.positions[self.ids]
        if len(points) < 2:
            raise ValueError('RDF requires at least two particles.')
        rdf = freud.density.RDF(bins, maximum).compute((self.frame.box, points))
        return rdf.bin_centers, rdf.rdf.copy()

    def partial_rdf_data(self, bins, maximum, type_a, type_b):
        """Return the two same-type and one cross-type RDFs for this frame."""
        if type_a == type_b:
            raise ValueError('Choose two different particle types.')
        frame = self.frame
        ids = self.remaining
        a = frame.positions[ids[frame.types[ids] == type_a]]
        b = frame.positions[ids[frame.types[ids] == type_b]]
        if not len(a) or not len(b):
            raise ValueError('Both chosen types must have particles in the working frame.')

        plots = []
        for points, query in ((a, a), (b, b), (b, a)):
            same_type = points is query
            if same_type and len(points) < 2:
                plots.append(None)
                continue
            rdf = freud.density.RDF(bins, maximum).compute(
                (frame.box, points), query_points=query, neighbors={'r_max': maximum, 'exclude_ii': same_type}
            )
            # Normalize a like-type curve by the available neighbors per reference.
            factor = len(points) / (len(points) - 1) if same_type else 1
            plots.append((rdf.bin_centers.copy(), rdf.rdf * factor))
        return plots

    def bod_data(self, low, high, sigma, *, live=False, original=False):
        ids = np.arange(len(self.frame.positions)) if live else self.remaining if original else self.ids
        if len(ids) == 0:
            raise ValueError('Bond-order diagram requires active particles.')
        vectors, _ = bonds(self.frame, ids, low, high)
        return bond_intensity(vectors, sigma), len(vectors)

    def elbow_data(self, low, high, start, end):
        vectors, _ = bonds(self.frame, self.ids, low, high)
        if not 2 <= start <= end <= len(vectors):
            raise ValueError('Check the elbow sweep range and number of available bonds.')
        steps = list(range(start, end + 1))
        return steps, [KMeans(k, n_init='auto', random_state=0).fit(vectors).inertia_ for k in steps]

    def identify(self, low, high, clusters, match):
        self.clear('environment')
        self.environment = environments(self.frame, self.ids, low, high, clusters, match)
        return self.environment

    def refine(self, group, shell):
        if self.original_shell is None:
            self.original_shell = shell
        self.ids = self.environment[1][group].copy()
        self.clear('rdf')

    def classify(self, distance, angle, fallback):
        self.clear('symmetry')
        self.symmetry = classify(self.environment[0], distance, angle, fallback)
        return self.symmetry

    def reconstruct(self, reference, trials, distance, angle, growth):
        if not self.symmetry or not self.symmetry[2]:
            raise ValueError('Detect the crystal class and candidate directions before searching for unit cells.')
        crystal, _, triplets = self.symmetry
        if reference.strip():
            try:
                refs = [int(reference)]
            except ValueError:
                raise ValueError('Enter a whole-number reference particle ID, or leave it blank.') from None
            if refs[0] not in self.ids:
                raise ValueError('The reference ID must identify an active particle.')
        else:
            radii = np.linalg.norm(self.frame.box.wrap(self.frame.positions[self.ids]), axis=1)
            refs = self.ids[np.argsort(radii, kind='stable')[:trials]]
        rebuilt = []
        for index, vectors in enumerate(triplets):
            for ref in refs:
                try:
                    cell = find_cell(self.frame, self.ids, vectors, crystal, ref, distance, angle,
                                     growth, population=self.remaining)
                except QhullError:
                    continue
                if cell:
                    cell['triplet'] = index
                    rebuilt.append(cell)
                    break
        self.clear('cells')
        self.cells = rebuilt
        return rebuilt

    def determine_space_group(self, index, distance, angle):
        result = space_group(self.frame, self.cells[index], distance, angle)
        self.space[index] = result
        return result
