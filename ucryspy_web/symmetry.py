"""Bond-polyhedron construction and rotational symmetry tests from UCrysPy."""
from collections import defaultdict, namedtuple
import numpy as np
import rowan
from scipy.spatial import ConvexHull, cKDTree
from scipy.sparse.csgraph import connected_components

def convexHull(vertices, tol):
    """Compute the 3D convex hull of a set of vertices and merge coplanar faces.

    Args:
        vertices (list): List of (x, y, z) coordinates
        tol (float): Floating point tolerance for merging coplanar faces


    Returns an array of vertices and a list of faces (vertex
    indices) for the convex hull of the given set of vertice.

    .. note::
        This method uses scipy's quickhull wrapper and therefore requires scipy.

    """
    hull = ConvexHull(vertices)
    dist = cKDTree(hull.equations)
    trianglePairs = dist.query_pairs(tol)
    connectivity = np.zeros((len(hull.simplices), len(hull.simplices)), dtype=np.int32)
    for i, j in trianglePairs:
        connectivity[i, j] = connectivity[j, i] = 1
    _, joinTarget = connected_components(connectivity, directed=False)
    faces = defaultdict(list)
    norms = defaultdict(list)
    for idx, target in enumerate(joinTarget):
        faces[target].append(idx)
        norms[target] = hull.equations[idx][:3]
    faceVerts = [set(hull.simplices[faces[faceIndex]].flat) for faceIndex in sorted(faces)]
    faceNorms = [norms[faceIndex] for faceIndex in sorted(faces)]
    polyFaces = []
    for norm, faceIndices in zip(faceNorms, faceVerts):
        face = np.array(list(faceIndices), dtype=np.uint32)
        N = len(faceIndices)
        r = hull.points[face]
        rcom = np.mean(r, axis=0)
        plane_a = r[0] - rcom
        plane_a /= np.sqrt(np.sum(plane_a ** 2))
        plane_b = np.cross(norm, plane_a)
        dr = r - rcom[np.newaxis, :]
        thetas = np.arctan2(dr.dot(plane_b), dr.dot(plane_a))
        sortidx = np.argsort(thetas)
        face = face[sortidx]
        polyFaces.append(face)
    return (hull.points, polyFaces)
ConvexDecomposition = namedtuple('ConvexDecomposition', ['vertices', 'edges', 'faces'])

def convexDecomposition(vertices, tol):
    """Decompose a convex polyhedron specified by a list of vertices into
    vertices, faces, and edges. Returns a ConvexDecomposition object.
    """
    vertices, faces = convexHull(vertices, tol)
    edges = set()
    for face in faces:
        for i, j in zip(face, np.roll(face, -1)):
            edges.add((min(i, j), max(i, j)))
    return ConvexDecomposition(vertices, edges, faces)

def face_edge_from_vertex_func(vertices, num_edges, num_faces):
    """
    Function to decompose a convex polyhedron into its edges and faces.
    
    Args:
    --------
    vertices : list
        List of vertices of the polyhedron.
    num_edges : int     
        Number of edges in the polyhedron.
    num_faces : int
        Number of faces in the polyhedron.

    Returns:
    --------
    edges : list
        List of edges of the polyhedron.
    faces : list
        List of faces of the polyhedron.
    vertices : list
        List of vertices of the polyhedron.
    """
    n_arr = [i for i in range(12, 3, -1)]
    for z in n_arr:
        tol = 1 / 10 ** z
        convex_decomp = convexDecomposition(vertices, tol)
        edges = convex_decomp[1]
        faces = convex_decomp[2]
        if len(edges) == num_edges and len(faces) == num_faces:
            break
    return (edges, faces, vertices)

SIGNATURES = {
    (0,6,8,9): 'CUBIC', (2,0,2,7): 'HEXAGONAL', (0,2,0,5): 'TETRAGONAL',
    (0,0,2,3): 'RHOMBOHEDRAL', (0,0,0,3): 'ORTHORHOMBIC',
    (0,0,0,1): 'MONOCLINIC', (0,0,0,0): 'TRICLINIC',
}


def polyhedron_directions(vertices, faces, edges, center_faces):
    """Construct vertex, face and edge rays in the original enumeration order."""
    center = vertices.mean(axis=0)
    face_centers = np.array([vertices[face].mean(axis=0) for face in faces])
    if center_faces:
        face_centers -= center
    edge_centers = vertices[np.asarray(list(edges))].mean(axis=1)
    return np.vstack((vertices-center,face_centers,edge_centers-center))


def rotation_class(vertices, faces, edges, tolerance, fallback):
    """Count unique 60°, 90°, 120° and 180° rotations preserving the bond directions."""
    vertices = np.asarray(vertices,dtype=float)
    radii = np.linalg.norm(vertices,axis=1)
    if np.any(radii == 0):
        raise ValueError('A cluster lies at the origin. Check the bond shell and elbow.')
    # UCrysPy independently reconstructs the rotation axes to match edge and face counts.
    rotation_edges, rotation_faces, _ = face_edge_from_vertex_func(vertices,len(edges),len(faces))
    axes = polyhedron_directions(vertices,rotation_faces,rotation_edges,True)
    unit_vertices = vertices / radii[:,None]
    counts = dict.fromkeys((60,90,120,180),0)
    seen = set()
    for axis in axes:
        length = np.linalg.norm(axis)
        if length == 0:
            continue
        for degrees in (180,120,90,60):
            quat = rowan.normalize(rowan.from_axis_angle(axis/length,np.deg2rad(degrees)))
            key = tuple(np.round(quat,4))
            if key in seen:
                continue
            rotated = rowan.rotate(quat,unit_vertices)
            cosine = np.clip(np.round(rotated @ unit_vertices.T,4),-1,1)
            if np.all(np.rad2deg(np.arccos(cosine)).min(axis=1) <= tolerance):
                seen.add(key)
                counts[degrees] += 1
    counts[180] //= 2
    return SIGNATURES.get(tuple(counts.values()),fallback)
