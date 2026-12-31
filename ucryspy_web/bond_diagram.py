"""Render the angular distribution of shell neighbors on a unit sphere."""
from functools import lru_cache

import numpy as np
import plotly.graph_objects as go
import pyvista as pv
from matplotlib import colormaps
from matplotlib.colors import to_hex
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix, vstack


@lru_cache(maxsize=1)
def sphere_geometry():
    """The same spherical mesh, nearest-direction index and quadrature for every frame."""
    sphere = pv.Icosphere(radius=1, nsub=4)
    vertices = np.asarray(sphere.points, dtype=float)
    vertices /= np.linalg.norm(vertices, axis=1)[:, None]
    faces = sphere.regular_faces
    tree = cKDTree(vertices)
    a, b, c = vertices[faces].transpose(1, 0, 2)
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    weights = np.bincount(faces.ravel(), weights=np.repeat(areas / 3, 3))
    palette = [[v, to_hex(colormaps['afmhot'](v))] for v in np.linspace(0, 1, 65)]
    return vertices, faces, tree, weights, palette


@lru_cache(maxsize=2)
def gaussian_operator(sigma_degrees):
    """Cache the solid-angle-normalized angular filter for a fixed Gaussian width."""
    vertices, _, _, weights, _ = sphere_geometry()
    sigma = np.deg2rad(sigma_degrees)
    sparse = sigma_degrees <= 20
    blocks = []
    kernel = None if sparse else np.empty((len(vertices), len(vertices)), dtype=float)
    # Use the same angular cutoff and quadrature as static BOD. Narrow
    # filters are stored sparsely; broad filters use a dense cached matrix.
    for start in range(0, len(vertices), 256):
        stop = min(start + 256, len(vertices))
        angles = np.arccos(np.clip(vertices[start:stop] @ vertices.T, -1., 1.))
        angles[np.arange(stop - start), np.arange(start, stop)] = 0.
        block = np.exp(-.5 * (angles / sigma) ** 2)
        block[angles > 3 * sigma] = 0.
        if sparse:
            blocks.append(csr_matrix(block))
        else:
            kernel[start:stop] = block
    if sparse:
        kernel = vstack(blocks, format='csr')
    return kernel, kernel @ weights


def bond_intensity(vectors, sigma_degrees=0.):
    """Return peak-normalized spherical bond density at the fixed mesh vertices."""
    sigma_degrees = float(sigma_degrees)
    if not np.isfinite(sigma_degrees) or sigma_degrees < 0:
        raise ValueError('Gaussian width must be a finite, nonnegative angle in degrees.')
    vertices, _, tree, weights, _ = sphere_geometry()
    vectors = np.asarray(vectors, dtype=float).reshape(-1, 3)
    if not len(vectors):
        return np.zeros(len(vertices))
    lengths = np.linalg.norm(vectors, axis=1)
    if np.any(lengths == 0) or not np.isfinite(lengths).all():
        raise ValueError('Bond vectors must be finite and nonzero.')
    indices = tree.query(vectors / lengths[:, None])[1]
    counts = np.bincount(indices, minlength=len(vertices))
    if sigma_degrees == 0:
        density = counts / weights
    else:
        kernel, denominator = gaussian_operator(sigma_degrees)
        density = (kernel @ counts) / denominator
    peak = density.max()
    return density / peak if peak > 0 else density


def intensity_figure(intensity, sigma_degrees=0.):
    """Build a reusable BOD figure; the trajectory player updates only its intensities."""
    vertices, faces, _, _, palette = sphere_geometry()
    x, y, z = vertices.T
    i, j, k = faces.T
    figure = go.Figure(go.Mesh3d(
        x=x, y=y, z=z, i=i, j=j, k=k, intensity=intensity,
        colorscale=palette, cmin=0, cmax=1, showscale=False,
        lighting=dict(ambient=1, diffuse=0, specular=0, fresnel=0),
        hoverinfo='skip'))
    figure.update_layout(meta={'gaussian_sigma_degrees': sigma_degrees}, height=330, margin=dict(l=0, r=0, t=0, b=0),
                         scene=dict(aspectmode='cube', xaxis_visible=False, yaxis_visible=False,
                                    zaxis_visible=False, camera=dict(projection=dict(type='orthographic'))))
    return figure


def bond_diagram(vectors, sigma_degrees=0.):
    """Bin bond directions and smooth with the chosen angular Gaussian width."""
    return intensity_figure(bond_intensity(vectors, sigma_degrees), sigma_degrees)
