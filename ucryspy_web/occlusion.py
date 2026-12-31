"""Local, view-independent ambient occlusion for the particle viewport."""

import numpy as np
import pyvista as pv
from matplotlib.colors import to_rgb
from scipy.spatial import cKDTree
from vtkmodules.vtkCommonCore import mutable
from vtkmodules.vtkCommonDataModel import vtkGenericCell, vtkStaticCellLocator


def marker_radius(points):
    """Estimate a display proxy radius from the nearest displayed particle spacing."""
    distances = cKDTree(points).query(points, k=2)[0][:, 1]
    valid = distances[np.isfinite(distances) & (distances > 0)]
    return .3 * float(np.median(valid)) if len(valid) else 0.


def face_probes(vertices, faces):
    """Use triangle interiors with their outward surface normals as ray origins."""
    triangles = vertices[faces]
    a, b, c = triangles.transpose(1, 0, 2)
    cross = np.cross(b - a, c - a)
    areas = np.linalg.norm(cross, axis=1)
    normals = np.divide(cross, areas[:, None], out=np.zeros_like(cross), where=areas[:, None] > 0)
    return triangles.mean(axis=1), normals


def marker_geometry(points, radius):
    """Low-resolution spherical occluders and surface probes for point markers."""
    sphere = pv.Icosphere(radius=radius, nsub=1)
    vertices = (points[:, None, :] + sphere.points[None, :, :]).reshape(-1, 3)
    faces = (sphere.regular_faces[None, :, :] +
             np.arange(len(points))[:, None, None] * sphere.n_points).reshape(-1, 3)
    directions = np.concatenate((np.eye(3), -np.eye(3)))
    probes = (points[:, None, :] + radius * directions[None, :, :]).reshape(-1, 3)
    normals = np.tile(directions, (len(points), 1))
    return vertices, faces, probes, normals


def occluded_fraction(locator, samples, normals, radius, ray_count=12):
    """Estimate cosine-weighted hemispherical visibility using short mesh rays."""
    # A golden-angle disk sequence makes the estimate independent of the camera.
    index = np.arange(ray_count)
    radial = np.sqrt((index + .5) / ray_count)
    phi = index * (np.pi * (3 - np.sqrt(5)))
    xy = np.column_stack((radial * np.cos(phi), radial * np.sin(phi)))
    z = np.sqrt(1 - radial**2)
    result = np.zeros(len(samples))
    if radius <= 0:
        return result
    valid = np.linalg.norm(normals, axis=1) > .5
    n = normals[valid]
    # Select a coordinate axis least parallel to each normal.
    tangent = np.cross(n, np.eye(3)[np.argmin(np.abs(n), axis=1)])
    tangent /= np.linalg.norm(tangent, axis=1)[:, None]
    bitangent = np.cross(n, tangent)
    starts = samples[valid] + n * (radius * 1e-5)
    length = 4 * radius
    total = np.zeros(len(starts))
    t, sub_id, cell_id = mutable(0.), mutable(0), mutable(0)
    intersection, pcoords = [0., 0., 0.], [0., 0., 0.]
    generic_cell = vtkGenericCell()
    for (u, v), w in zip(xy, z):
        directions = u * tangent + v * bitangent + w * n
        ends = starts + length * directions
        for i, (start, end) in enumerate(zip(starts, ends)):
            if locator.IntersectWithLine(start, end, radius * 1e-7, t, intersection,
                                         pcoords, sub_id, cell_id, generic_cell):
                # Nearby blockers contribute more than distant ones.
                total[i] += max(0., 1. - float(t))
    result[valid] = total / ray_count
    return result


def shade_colors(colors, occlusion, strength):
    """Darken RGB values without changing the stored particle color specifications."""
    unique, inverse = np.unique(colors, return_inverse=True)
    palette = np.asarray([to_rgb(color) for color in unique])
    rgb = palette[inverse] * (1 - .85 * strength * occlusion[:, None])
    channels = np.rint(255 * np.clip(rgb, 0., 1.)).astype(int)
    return ['#%02x%02x%02x' % tuple(row) for row in channels]


def apply_occlusion(figure, batches, strength):
    """Shade visible particle traces using their actual meshes and marker proxies.

    Each batch holds (trace index, vertices, faces, probes, normals, radius,
    marker, facet IDs). Facet IDs group triangles of the same planar polygon.
    Bond lines, simulation boxes, and analytical polyhedra never cast shadows.
    """
    if not batches or strength <= 0:
        return
    vertices, faces = [], []
    offset = 0
    for _, points, triangles, *_ in batches:
        vertices.append(points)
        faces.append(triangles + offset)
        offset += len(points)
    mesh = pv.PolyData.from_regular_faces(np.concatenate(vertices), np.concatenate(faces))
    locator = vtkStaticCellLocator()
    locator.SetDataSet(mesh)
    locator.BuildLocator()
    for trace_index, _, _, samples, normals, radius, marker, facet_ids in batches:
        occlusion = occluded_fraction(locator, samples, normals, radius)
        trace = figure.data[trace_index]
        if marker:
            occlusion = occlusion.reshape(-1, 6).mean(axis=1)
            colors = trace.marker.color
        else:
            averages = np.bincount(facet_ids, weights=occlusion) / np.bincount(facet_ids)
            occlusion = averages[facet_ids]
            colors = trace.facecolor
        if isinstance(colors, str):
            colors = [colors] * len(occlusion)
        shaded = shade_colors(colors, occlusion, strength)
        if marker:
            trace.marker.color = shaded
        else:
            trace.facecolor = shaded
