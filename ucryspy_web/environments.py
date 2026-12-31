"""Group local bond-direction signatures using the UCrysPy matching criterion."""
import numpy as np
from sklearn.cluster import KMeans


def cluster_environments(state):
    """Fit shell vectors, estimate tolerances and rank particle groups by population."""
    model = KMeans(n_clusters=state.elbow,init='k-means++',n_init='auto',random_state=0)
    labels = model.fit_predict(state.position_arr)
    state.cluster_centers = model.cluster_centers_
    radial, angular = [], []
    for index, center in enumerate(state.cluster_centers):
        vectors = state.position_arr[labels == index]
        radius = np.linalg.norm(center)
        if radius == 0 or not len(vectors):
            raise ValueError('An empty or zero-centered bond cluster requires a different elbow or shell.')
        axis = center / radius
        radial.append(np.mean(np.abs((vectors-center) @ axis)))
        unit = vectors / np.linalg.norm(vectors,axis=1)[:,None]
        projection = np.round(np.abs(unit @ axis),4)
        angular.append(np.rad2deg(np.arccos(np.clip(projection,0,1))).mean())
    state.rtol = round(np.mean(radial),2)
    state.atol = round(np.mean(angular),2)
    signatures, memberships = [], []
    offset = 0
    for site, neighbors in enumerate(state.separation_arr):
        count = len(neighbors)
        signature = set(labels[offset:offset+count])
        offset += count
        if count:
            matches = [i for i,other in enumerate(signatures)
                       if len(signature & other) / count >= state.match]
        else:
            matches = [i for i,other in enumerate(signatures) if not other]
        if not matches:
            signatures.append(signature)
            memberships.append([site])
        else:
            for i in matches:
                memberships[i].append(site)
    return sorted(memberships,key=len,reverse=True)
