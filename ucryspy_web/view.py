"""Build indexed PyVista surfaces for the browser's WebGL renderer."""
from functools import lru_cache
import json
from pathlib import Path

import freud
import numpy as np
import plotly.graph_objects as go
import pyvista as pv
import rowan
from scipy.spatial import ConvexHull, cKDTree
from matplotlib.colors import to_rgb
from .occlusion import apply_occlusion, marker_geometry, marker_radius, face_probes

PALETTES = json.loads((Path(__file__).parent / 'linked_plot' / 'palette.json').read_text(encoding='utf-8'))
PALETTE = ('#246d96','#d17742','#79995a','#8e6fa4','#c09e42','#339689')
POLYHEDRON_PALETTE = ('#dedfe2', '#e4ae92', '#a9c3a0', '#c6afd9', '#d5be84', '#9cc6cf')
# Ambient-only material leaves the shaded face colors intact in WebGL.
POLYHEDRON_LIGHTING = dict(ambient=1., diffuse=0., specular=0., fresnel=0.)
LIGHT_DIRECTIONS = np.array([[.42, -.55, .72], [-.80, -.20, .54]])
LIGHT_DIRECTIONS /= np.linalg.norm(LIGHT_DIRECTIONS, axis=1)[:, None]


def default_particle_color(shapes, type_index):
    if type_index < len(shapes) and shapes[type_index].get('type') == 'ConvexPolyhedron':
        return POLYHEDRON_PALETTE[type_index % len(POLYHEDRON_PALETTE)]
    return PALETTE[type_index % len(PALETTE)]


def surface(figure, mesh, color, title, opacity=1., edges=False):
    """Draw a construction surface and optional edges without triangulation diagonals."""
    triangles = mesh.triangulate()
    i,j,k = triangles.regular_faces.T
    x,y,z = triangles.points.T
    figure.add_mesh3d(x=x,y=y,z=z,i=i,j=j,k=k,color=color,name=title,opacity=opacity,
                      flatshading=True,showlegend=True,hoverinfo='name',
                      lighting=dict(ambient=.55, diffuse=.83, specular=.22, roughness=.65))
    if edges:
        wire = mesh.extract_feature_edges(feature_angle=1, manifold_edges=False)
        if wire.n_lines:
            segments = wire.lines.reshape(-1,3)[:,1:]
            ends = wire.points[segments]
            coords = np.concatenate((ends,np.full((len(ends),1,3),np.nan)),axis=1).reshape(-1,3)
            figure.add_scatter3d(x=coords[:,0],y=coords[:,1],z=coords[:,2],mode='lines',
                                 line=dict(width=3,color='#385364'),showlegend=False,hoverinfo='skip')


def particle_surface(figure, base, orientations, centers, ids, scale, color, overrides, label, picking):
    """Shade planar facets uniformly with world-space directional light and soft fill."""
    base_faces = base.regular_faces
    _, normals = face_probes(base.points, base_faces)
    # Group equal outward normals on the convex hull. A polygon may have
    # several triangles, but they must receive identical shading at every zoom.
    _, first, groups = np.unique(np.round(normals, 9), axis=0, return_index=True, return_inverse=True)
    rotated = rowan.rotate(orientations[:, None, :], normals[first][None, :, :])
    direct = np.maximum(rotated @ LIGHT_DIRECTIONS.T, 0.)
    illumination = .74 + direct @ np.array([.24, .10])

    if overrides:
        keys = [overrides.get(int(site), color) for site in ids]
        palette = {key: to_rgb(key) for key in set(keys)}
        rgb = np.asarray([palette[key] for key in keys])
    else:
        rgb = np.broadcast_to(to_rgb(color), (len(ids), 3))
    shades = np.rint(255 * np.clip(rgb[:, None, :] * illumination[..., None], 0., 1.)).astype(np.uint8)
    # Expand from polygon colors to triangles after calculating the shade.
    palette, inverse = np.unique(shades.reshape(-1, 3), axis=0, return_inverse=True)
    hex_colors = ['#%02x%02x%02x' % tuple(rgb) for rgb in palette]
    colors = np.asarray(hex_colors)[inverse.reshape(illumination.shape)[:, groups]].ravel()

    oriented = rowan.rotate(orientations[:, None, :], base.points[None, :, :] * scale)
    vertices = (oriented + centers[:, None, :]).reshape(-1, 3)
    triangles = (base_faces[None, :, :] + np.arange(len(ids))[:, None, None]*base.n_points).reshape(-1, 3)
    x, y, z = vertices.T
    i, j, k = triangles.T
    vertex_ids = np.repeat(ids, base.n_points).tolist() if picking else None
    face_ids = np.repeat(ids, len(base_faces)).tolist() if picking else None
    figure.add_mesh3d(x=x, y=y, z=z, i=i, j=j, k=k, color=color, name=label,
                      facecolor=colors.tolist(), flatshading=True, lighting=POLYHEDRON_LIGHTING,
                      showlegend=True, customdata=vertex_ids,
                      meta=dict(faceParticleIds=face_ids) if picking else None,
                      hovertemplate='%{fullData.name} · ID %{customdata}<extra></extra>' if picking else None,
                      hoverinfo='name' if not picking else None)
    return vertices, triangles, groups, len(first)


def outward_faces(points, boundary):
    faces = boundary.simplices.copy()
    a, b, c = points[faces].transpose(1, 0, 2)
    inward = np.sum(np.cross(b - a, c - a) * boundary.equations[:, :3], axis=1) < 0
    faces[inward] = faces[inward, ::-1]
    return faces


def hull(points):
    """Return the triangulated convex surface of a Cartesian point cloud."""
    points = np.asarray(points, dtype=float)
    return pv.PolyData.from_regular_faces(points, outward_faces(points, ConvexHull(points)))


def polyhedron_geometry(shape):
    """Read the core and sphere radius from a GSD shape definition."""
    if shape.get('type') != 'ConvexPolyhedron':
        return (), 0.
    vertices = tuple(map(tuple, shape['vertices']))
    radius = shape.get('rounding_radius', shape.get('sweep_radius', 0.))
    radius = float(radius) if isinstance(radius, (int, float)) else 0.
    return vertices, radius if np.isfinite(radius) and radius > 0 else 0.


@lru_cache(maxsize=1)
def rounding_directions():
    """Sample the unit sphere and include the six exact Cartesian extrema."""
    directions = np.asarray(pv.Icosphere(nsub=2).points, dtype=float)
    directions /= np.linalg.norm(directions, axis=1, keepdims=True)
    return np.vstack((directions, np.eye(3), -np.eye(3)))


@lru_cache(maxsize=96)
def polyhedron_mesh(vertices, radius):
    """Mesh the convex core swept by a sphere of the given radius."""
    core = np.asarray(vertices)
    if not radius:
        return hull(core)

    directions = rounding_directions()
    # The convex hull of all vertex sums is the Minkowski sum of the
    # core and the inscribed sphere mesh. Retain the sphere normal of
    # each candidate so VTK can shade the rounded surface smoothly.
    if len(core) >= 4 and np.linalg.matrix_rank(core - core[0]) == 3:
        inner = ConvexHull(core)
        face_normals = np.repeat(inner.equations[:, :3], 3, axis=0)
        flat_faces = core[inner.simplices.ravel()] + radius * face_normals
        core = core[inner.vertices]
    else:
        face_normals = flat_faces = np.empty((0, 3))
    corners = (core[:, None, :] + radius * directions).reshape(-1, 3)
    candidates = np.vstack((corners, flat_faces))
    normals = np.vstack((np.tile(directions, (len(core), 1)), face_normals))

    # Each original planar face includes its normal's exact offset.
    # Compact the output to hull vertices before glyphing it.
    boundary = ConvexHull(candidates)
    used = boundary.vertices
    indices = np.empty(len(candidates), dtype=int)
    indices[used] = np.arange(len(used))
    faces = indices[outward_faces(candidates, boundary)]
    mesh = pv.PolyData.from_regular_faces(candidates[used], faces)
    mesh.point_data['Normals'] = normals[used].astype(np.float32)
    mesh.GetPointData().SetActiveNormals('Normals')
    return mesh


def bond_cutoff_limit(box):
    """Largest supported minimum-image search radius for a periodic triclinic box."""
    plane_distances = 1 / np.linalg.norm(np.linalg.inv(box.to_matrix()), axis=1)
    return float(.49999 * plane_distances.min())


def bond_segments(points, cutoff, box=None):
    """Return unique center-to-center bonds, split at periodic box faces."""
    points = np.asarray(points, dtype=float)
    if len(points) < 2 or cutoff <= 0:
        return np.empty((0, 2, 3))
    if box is None:
        pairs = cKDTree(points).query_pairs(cutoff, output_type='ndarray')
        return points[pairs]
    # The fast periodic neighbor query has a half-box cutoff limit.
    # For longer radii, compare all pairs in bounded-memory blocks.
    radius = float(np.nextafter(np.float32(cutoff), np.float32(np.inf)))
    if radius <= bond_cutoff_limit(box):
        wrapped = box.wrap(points)
        neighbors = freud.locality.AABBQuery(box, wrapped).query(
            wrapped, {'r_max': radius, 'exclude_ii': True}).toNeighborList()
        unique = neighbors.query_point_indices < neighbors.point_indices
        a = points[neighbors.query_point_indices[unique]]
        b = points[neighbors.point_indices[unique]]
        delta = np.asarray(neighbors.vectors[unique], dtype=float)
    else:
        first, second = [], []
        block_size = max(1, 1000000 // len(points))
        for start in range(0, len(points), block_size):
            distances = box.compute_all_distances(points[start:start + block_size], points)
            i, j = np.nonzero(distances <= cutoff)
            i += start
            unique = i < j
            first.extend(i[unique])
            second.extend(j[unique])
        a, b = points[np.asarray(first, dtype=int)], points[np.asarray(second, dtype=int)]
        delta = np.asarray(box.wrap(b - a), dtype=float) if len(a) else np.empty((0, 3))
    direct = np.all(np.isclose(a + delta, b, atol=1e-5, rtol=1e-7), axis=1)
    segments = list(np.stack((a[direct], b[direct]), axis=1))
    inverse_box = np.linalg.inv(box.to_matrix())
    for start, target, vector in zip(a[~direct], b[~direct], delta[~direct]):
        fractional = np.asarray(box.make_fractional(start), dtype=float)
        target_fractional = np.asarray(box.make_fractional(target), dtype=float)
        if np.any(fractional < -1e-6) or np.any(fractional > 1 + 1e-6) or np.any(target_fractional < -1e-6) or np.any(target_fractional > 1 + 1e-6):
            # Unwrapped trajectories display translated sites; attach short pieces
            # to both actual displayed endpoints.
            segments.extend(((start, start + vector / 2), (target - vector / 2, target)))
            continue
        step = inverse_box @ vector
        end = fractional + step
        cuts = [0., 1.]
        for axis in range(3):
            if abs(step[axis]) < 1e-12:
                continue
            lo, hi = sorted((fractional[axis], end[axis]))
            for plane in range(int(np.floor(lo)) + 1, int(np.ceil(hi))):
                t = (plane - fractional[axis]) / step[axis]
                if 1e-7 < t < 1 - 1e-7:
                    cuts.append(t)
        cuts = sorted(set(round(t, 10) for t in cuts))
        for left, right in zip(cuts, cuts[1:]):
            part = fractional + np.array([left, right])[:, None] * step
            part -= np.floor(part.mean(axis=0))
            segments.append(box.make_absolute(part))
    return np.asarray(segments).reshape(-1, 2, 3)


def add_bonds(figure, points, cutoff, color, box):
    segments = bond_segments(points, cutoff, box)
    if len(segments):
        coords = np.concatenate((segments, np.full((len(segments), 1, 3), np.nan)), axis=1)
        x, y, z = coords.reshape(-1, 3).T
        figure.add_scatter3d(x=x, y=y, z=z, mode='lines', name='Particle bonds',
                             line=dict(color=color, width=3), hoverinfo='skip')


def scene(frame, ids, *, cell=None, centers=None, faces=None, opacity=.18, shapes=True, directions=None, picking=False,
          volume_fractions=None, type_colors=None, particle_colors=None,
          bond_cutoff=None, bond_color='#64748b', ambient_occlusion=0., theme='light'):
    """Render a frame subset, cluster polyhedron or selected reconstructed unit cell."""
    figure = go.Figure()
    palette = PALETTES[theme]
    volume_fractions = volume_fractions or {}
    type_colors = type_colors or {}
    particle_colors = particle_colors or {}

    if centers is not None:
        poly = pv.PolyData(centers,np.concatenate([[len(f),*f] for f in faces]))
        surface(figure,poly,'#67a8b8','Bond polyhedron',.65,True)
        points, labels = centers, np.array(['Cluster center'] * len(centers))
        ids = np.arange(len(centers))
        shapes = False
    elif cell:
        points = np.asarray(cell['positions'])
        labels = np.asarray(cell['types'])
        ids = np.asarray(cell['site_ids'])
        surface(figure,hull(cell['corners']),'#5b9fae','Unit cell',opacity,True)
    else:
        points = frame.positions[ids]
        labels = np.asarray(frame.names)[frame.types[ids]]
    ao_enabled = ambient_occlusion > 0 and centers is None and len(points) > 1
    ao_batches = []
    proxy_radius = marker_radius(points) if ao_enabled else 0.
    for number,label in enumerate(dict.fromkeys(labels)):
        mask = labels == label
        subset = points[mask]
        type_index = frame.names.index(label) if label in frame.names else number
        default = default_particle_color(frame.shapes if centers is None else (), type_index)
        color = type_colors.get(label, default) if centers is None else default
        scale = np.cbrt(volume_fractions.get(label, 1.)) if centers is None else 1.
        colors = particle_colors if centers is None else {}
        has_override = any(int(i) in colors for i in ids[mask])
        shape = {}
        if shapes and label in frame.names and frame.names.index(label) < len(frame.shapes):
            shape = frame.shapes[frame.names.index(label)]
        core, rounding = polyhedron_geometry(shape)
        if core:
            base = polyhedron_mesh(core, rounding)
            trace_index = len(figure.data)
            vertices, triangles, groups, n_facets = particle_surface(
                figure, base, frame.orientations[ids[mask]], subset, ids[mask], scale,
                color, colors if has_override else None, label, picking)
            if ao_enabled:
                probes, normals = face_probes(vertices, triangles)
                radius = float(np.linalg.norm(base.points * scale, axis=1).max())
                facet_ids = (groups[None, :] + np.arange(len(subset))[:, None] * n_facets).ravel()
                ao_batches.append((trace_index, vertices, triangles,
                                   probes, normals, radius, False, facet_ids))
        else:
            figure.add_scatter3d(x=subset[:,0],y=subset[:,1],z=subset[:,2],mode='markers',
                                 name=label,customdata=ids[mask].tolist(),marker=dict(size=(6 if cell else 4) * scale,
                                 color=[colors.get(int(i), color) for i in ids[mask]] if has_override else color),
                                 hovertemplate='%{fullData.name} · ID %{customdata}<br>(%{x:.4g}, %{y:.4g}, %{z:.4g})<extra></extra>')
            if ao_enabled and proxy_radius > 0:
                radius = proxy_radius * scale
                geometry = marker_geometry(subset, radius)
                ao_batches.append((len(figure.data) - 1, *geometry, radius, True, None))
    if ao_enabled:
        apply_occlusion(figure, ao_batches, ambient_occlusion)
    if bond_cutoff is not None and centers is None:
        add_bonds(figure, points, bond_cutoff, bond_color, None if cell else frame.box)
    if cell is None and centers is None:
        # Fractional corners retain all three tilt factors of a triclinic box.
        corners = frame.box.make_absolute(np.array(list(np.ndindex(2, 2, 2)), dtype=float))
        segments = [[corners[n], corners[n ^ bit], [np.nan] * 3]
                    for n in range(8) for bit in (1, 2, 4) if not n & bit]
        x, y, z = np.asarray(segments).reshape(-1, 3).T
        figure.add_scatter3d(x=x, y=y, z=z, mode='lines', name='Simulation box',
                             line=dict(color=palette['wire'], width=4),
                             hoverinfo='skip', showlegend=False)
    if directions is not None and cell is None:
        start = np.zeros(3)
        vectors = directions
        for label,vector,color in zip('abc',vectors,('#b74c46','#458054','#426dad')):
            ends = np.asarray([start,start+vector])
            figure.add_scatter3d(x=ends[:,0],y=ends[:,1],z=ends[:,2],mode='lines+text',
                                 line=dict(color=color,width=5),text=['',label],name=label,
                                 textposition='top center',showlegend=False,hoverinfo='name')
    figure.update_layout(height=570,margin=dict(l=0,r=0,t=5,b=0),
                         paper_bgcolor=palette['canvas'],font=dict(color=palette['ink']),legend=dict(orientation='h'),
                         scene=dict(aspectmode='data',bgcolor=palette['canvas'],
                                    xaxis_visible=False,yaxis_visible=False,zaxis_visible=False,
                                    camera=dict(projection=dict(type='orthographic'))))
    return figure
