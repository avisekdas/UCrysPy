"""Regression checks for scientific results, identity mapping, and browser controls."""
import numpy as np
import pytest
import gsd.hoomd
from streamlit.testing.v1 import AppTest
from ucryspy_web.data import fcc_example, read_frame
from ucryspy_web.analysis import environments, classify, find_cell, bonds
from ucryspy_web.basis import space_group
from ucryspy_web.view import scene


def test_fcc_rotations_and_environment():
    """The first FCC shell supplies twelve directions and one full population."""
    frame = fcc_example()
    ids = np.arange(256)
    centers,groups,_ = environments(frame,ids,0,.8,12,1)
    assert np.array_equal(groups[0],ids)
    crystal,faces,choices = classify(centers,.01,1)
    assert crystal == 'CUBIC' and len(faces)==14 and len(choices)==1


@pytest.mark.parametrize('reference',[0,168,252])
def test_fcc_boundary_membership(reference):
    """All six face sites survive translation across periodic boundaries."""
    frame = fcc_example()
    result = find_cell(frame,np.arange(256),np.eye(3),'CUBIC',reference,.03,2,.3)
    assert result['centering']=='F' and len(set(result['site_ids']))==14
    assert result['volume']==pytest.approx(1)
    assert space_group(frame,result,.03,2)['number']==225


def test_other_type_inside_hull():
    """The final hull includes other species with their original trajectory IDs."""
    frame = fcc_example()
    frame.names = ['A','B']
    frame.types[1::4] = 1
    frame.types[2::4] = 1
    frame.types[3::4] = 1
    ids = np.flatnonzero(frame.types==0)
    result = find_cell(frame,ids,np.eye(3),'CUBIC',0,.03,2,.3)
    assert result['centering']=='P'
    assert result['types'].count('B')==6
    assert space_group(frame,result,.03,2)['number']==221


def test_gsd_shape_scene(tmp_path):
    """A typed and oriented GSD polyhedron reaches the WebGL mesh layer."""
    path = tmp_path/'particles.gsd'
    snapshot = gsd.hoomd.Frame()
    snapshot.configuration.box = [4,4,4,.1,0,0]
    snapshot.particles.N = 2
    snapshot.particles.position = [[0,0,0],[1,1,1]]
    snapshot.particles.type_shapes = [dict(type='ConvexPolyhedron',vertices=[[0,0,0],[1,0,0],[0,1,0],[0,0,1]])]
    with gsd.hoomd.open(str(path),'w') as trajectory:
        trajectory.append(snapshot)
    frame,size = read_frame(path)
    assert size==1 and frame.box.xy==pytest.approx(.1)
    figure = scene(frame,np.arange(2))
    assert figure.data[0].type=='mesh3d' and len(figure.data[0].i)==8


def test_invalid_shell():
    """Reject reversed shell limits before the periodic neighbor query."""
    with pytest.raises(ValueError,match='outer shell'):
        bonds(fcc_example(),np.arange(256),1,.8)


def test_browser_actions():
    """Execute the same stage buttons used by the initial browser session."""
    from pathlib import Path
    app = AppTest.from_file(str(Path(__file__).parents[1]/'ucryspy_web/app.py'),default_timeout=90).run()
    unit_cell = next(panel for panel in app.expander if panel.label == 'Unit cell detection (UCrysPy)')
    assert not unit_cell.proto.expanded
    for label in ['Calculate RDF','Identify environments','Bravais lattice','Accept Bravais subset and detect class',
                  'Search candidate cells','Determine space group and basis']:
        assert not app.exception and not app.error
        next(button for button in app.button if button.label==label).click().run()
    assert not app.exception and not app.error
    assert app.session_state['space']['number']==225
    next(b for b in app.button if b.label=='Restore').click().run()
    assert 'cells' not in app.session_state


def test_pos_without_orientations(tmp_path):
    """A coordinate-only POS frame uses identity quaternions for particle display."""
    path = tmp_path/'positions.pos'
    path.write_text('box 4 4 4\ndef A "sphere 0.4 ff0000"\nA 0 0 0\nA 1 1 1\neof\n')
    frame,n = read_frame(path)
    assert n==1 and frame.names==['A']
    np.testing.assert_equal(frame.orientations,[[1,0,0,0],[1,0,0,0]])


def test_bcc_centering():
    """An ideal body-centered cubic cell contains eight corners and a body site."""
    frame = fcc_example()
    atoms = np.asarray([np.asarray(i)+shift-2 for i in np.ndindex(4,4,4) for shift in [0,.5]])
    frame.positions = atoms
    frame.types = np.zeros(len(atoms),int)
    result = find_cell(frame,np.arange(len(atoms)),np.eye(3),'CUBIC',0,.02,1,.3)
    assert result['centering']=='I' and len(result['site_ids'])==9
    assert space_group(frame,result,.02,1)['number']==229


def test_switch_cached_gsd_uploads(tmp_path):
    """Switch files and frames, then recover an independent cached triclinic frame."""
    from ucryspy_web.app import uploaded_frame

    payloads = []
    for length in (5., 8.):
        path = tmp_path / f'{length}.gsd'
        with gsd.hoomd.open(str(path), 'w') as trajectory:
            for index in range(2):
                snapshot = gsd.hoomd.Frame()
                snapshot.configuration.box = [length, 6, 7, .1, -.2, .3]
                snapshot.particles.N = 1
                snapshot.particles.position = [[index, 0, 0]]
                trajectory.append(snapshot)
        payloads.append(path.read_bytes())
    first, size = uploaded_frame(payloads[0], '.gsd', 0)
    assert size == 2
    first.shapes.append({'vertices': []})
    second, _ = uploaded_frame(payloads[1], '.gsd', 0)
    assert second.box.Lx == 8.
    later, _ = uploaded_frame(payloads[0], '.gsd', 1)
    assert later.positions[0, 0] == 1.
    restored, _ = uploaded_frame(payloads[0], '.gsd', 0)
    assert restored.shapes != first.shapes
    assert restored.positions[0, 0] == 0.
    np.testing.assert_allclose(restored.box.to_matrix(), first.box.to_matrix())
    np.testing.assert_allclose(restored.box.wrap([7, 8, 9]), first.box.wrap([7, 8, 9]))


def test_environment_selection_waits_for_acceptance():
    """Selecting a ranked group keeps all active points visible until acceptance."""
    from pathlib import Path
    from unittest.mock import patch
    ids = np.arange(256)
    groups = [ids[::2],ids[1::2]]
    app = AppTest.from_file(str(Path(__file__).parents[1]/'ucryspy_web/app.py'),default_timeout=60)
    with patch('ucryspy_web.analysis.environments',return_value=(np.eye(3),groups,(.01,1))), \
         patch('ucryspy_web.view.scene',wraps=scene) as render:
        app.run()
        next(b for b in app.button if b.label=='Identify environments').click().run()
        np.testing.assert_array_equal(render.call_args.args[1],ids)
        next(w for w in app.selectbox if w.label=='Particles with identical environment').set_value(1).run()
        np.testing.assert_array_equal(render.call_args.args[1],ids)
        np.testing.assert_array_equal(app.session_state['ids'],ids)
        next(b for b in app.button if b.label=='Non-Bravais lattice').click().run()
        assert not app.exception
        np.testing.assert_array_equal(render.call_args.args[1],groups[1])
        np.testing.assert_array_equal(app.session_state['ids'],groups[1])


def test_final_view_uses_original_population_and_shell():
    from pathlib import Path
    from unittest.mock import patch

    frame = fcc_example()
    all_ids = np.arange(len(frame.positions))
    subset = all_ids[::4]
    cell = find_cell(frame, subset, np.eye(3), 'CUBIC', 0, .03, 2, .3)
    cell['triplet'] = 0
    figure = scene(frame, subset, cell=cell)
    assert [t.name for t in figure.data if t.type == 'mesh3d'] == ['Unit cell']
    assert sum(t.mode == 'lines' for t in figure.data if t.type == 'scatter3d') == 1

    app = AppTest.from_file(str(Path(__file__).parents[1]/'ucryspy_web/app.py')).run()
    app.session_state['ids'] = subset
    app.session_state['original_shell'] = (0, .8)
    app.session_state['sym'] = ('CUBIC', [], [np.eye(3)])
    app.run()
    next(w for w in app.number_input if w.label == 'Outer shell radius').set_value(1.1).run()
    app.session_state['sym'] = ('CUBIC', [], [np.eye(3)])
    app.run()
    app.session_state['cells'] = [cell]
    with patch('ucryspy_web.analysis.bonds', wraps=bonds) as query:
        app.run(timeout=60)
        assert not app.exception and not app.error
        query.assert_called_once()
        np.testing.assert_array_equal(query.call_args.args[1], all_ids)
        assert query.call_args.args[2:] == (0, .8)
    diagram, count = app.session_state['original_diagram']
    assert count == 12 * len(all_ids)
    assert len(diagram.data) == 1 and diagram.data[0].showscale is False
    assert all(diagram.layout.scene[name].visible is False for name in ('xaxis','yaxis','zaxis'))
    with patch('ucryspy_web.analysis.bonds', wraps=bonds) as query:
        next(w for w in app.number_input if w.label == 'Gaussian filter σ (degrees)').set_value(12.).run()
        assert not app.exception and not app.error
        query.assert_called_once()
        np.testing.assert_array_equal(query.call_args.args[1], all_ids)
        assert query.call_args.args[2:] == (0, .8)
    refreshed, new_count = app.session_state['original_diagram']
    assert new_count == count
    assert refreshed.layout.meta['gaussian_sigma_degrees'] == 12.
    assert not np.allclose(diagram.data[0].intensity, refreshed.data[0].intensity)



@pytest.mark.parametrize('action,selection', [
    ('Delete selected particles', [0, 7]),
    ('Delete all except selected', [0, 7]),
    ('Delete selected particles', list(range(256))),
])
def test_particle_modification(action, selection):
    from pathlib import Path
    from unittest.mock import patch
    from ucryspy_web import linked

    app = AppTest.from_file(str(Path(__file__).parents[1]/'ucryspy_web/app.py'), default_timeout=60)
    with patch.object(linked, 'linked_plot'):
        app.run()
        next(w for w in app.checkbox if w.label == 'Select particles').check().run()
        key = 'particle_picker_' + app.session_state['pick_version']
        app.session_state['simulation_view'] = dict(picker=key, source='example', index=0, ids=selection,
                                      action='remove' if action == 'Delete selected particles' else 'keep')
        app.run()
        assert not app.exception and not app.error
        expected = selection if action.startswith('Delete all except') else np.setdiff1d(np.arange(256), selection)
        np.testing.assert_array_equal(app.session_state['ids'], expected)
        next(w for w in app.button if w.label == 'Restore').click().run()
        np.testing.assert_array_equal(app.session_state['ids'], np.arange(256))


def test_deleted_site_excluded_from_reconstructed_cell():
    frame = fcc_example()
    ids = np.arange(0, 256, 4)
    cell = find_cell(frame, ids, np.eye(3), 'CUBIC', 0, .03, 2, .3)
    deleted = next(i for i in cell['site_ids'] if i not in ids)
    retained = np.delete(np.arange(256), deleted)
    edited = find_cell(frame, ids, np.eye(3), 'CUBIC', 0, .03, 2, .3, population=retained)
    assert set(edited['site_ids']) == set(cell['site_ids']) - {deleted}


def test_picker_preserves_polyhedra_and_original_ids():
    """Mesh vertices preserve trajectory IDs, including a noncontiguous species subset."""
    frame = fcc_example()
    frame.names = ['A', 'B']
    frame.types[1::2] = 1
    frame.shapes = [dict(type='ConvexPolyhedron',
                         vertices=[[0,0,0],[.1,0,0],[0,.1,0],[0,0,.1]]), {}]
    ids = np.array([2, 5, 8])
    normal = scene(frame, ids, shapes=True)
    picker = scene(frame, ids, shapes=True, picking=True)
    mesh = picker.data[0]
    assert mesh.type == 'mesh3d'
    assert list(mesh.customdata) == [2]*4 + [8]*4
    for coord in ('x', 'y', 'z', 'i', 'j', 'k'):
        np.testing.assert_array_equal(getattr(mesh, coord), getattr(normal.data[0], coord))
    assert list(next(t for t in picker.data if t.type == 'scatter3d' and t.mode == 'markers').customdata) == [5]


def test_volume_and_color_by_type_and_particle():
    from scipy.spatial import ConvexHull
    frame = fcc_example()
    frame.names = ['A', 'B']
    frame.types[1::2] = 1
    shape = dict(type='ConvexPolyhedron',
                 vertices=[[0,0,0],[.2,0,0],[0,.2,0],[0,0,.2]])
    frame.shapes = [shape, shape]
    ids = np.array([0, 2, 5, 7])
    before = frame.positions.copy()
    reference = scene(frame, ids)
    scaled = scene(frame, ids, volume_fractions={'A': .5, 'B': .125},
                   type_colors={'A': '#123456', 'B': '#765432'},
                   particle_colors={2: '#ff0000'}, picking=True)
    for label, fraction in [('A', .5), ('B', .125)]:
        normal = next(t for t in reference.data if t.name == label)
        edited = next(t for t in scaled.data if t.name == label)
        original = np.column_stack([normal.x, normal.y, normal.z])[:4]
        smaller = np.column_stack([edited.x, edited.y, edited.z])[:4]
        assert ConvexHull(smaller).volume / ConvexHull(original).volume == pytest.approx(fraction)
        assert edited.color == ('#123456' if label == 'A' else '#765432')
    from matplotlib.colors import to_rgb
    colors = np.array([to_rgb(c) for c in scaled.data[0].facecolor])
    assert np.all(colors[:4, 2] > colors[:4, 1]) and np.all(colors[:4, 1] > colors[:4, 0])
    assert np.all(colors[4:, 0] > .7) and not np.any(colors[4:, 1:])
    assert scaled.data[0].meta['faceParticleIds'] == [0]*4 + [2]*4
    assert list(scaled.data[0].customdata) == [0]*4 + [2]*4
    np.testing.assert_array_equal(frame.positions, before)
    markers = scene(frame, ids, shapes=False, volume_fractions={'A': .125},
                    particle_colors={2: '#ff0000'})
    assert markers.data[0].marker.size == pytest.approx(2)
    assert markers.data[0].marker.color[1] == '#ff0000'


def test_bond_segments_and_colors():
    import freud
    from ucryspy_web.view import bond_segments
    points = np.array([[-1.9,0,0], [1.9,0,0], [0,0,0]])
    box = freud.box.Box.cube(4)
    segments = bond_segments(points, .25, box)
    assert len(segments) == 2
    assert np.linalg.norm(segments[:,1] - segments[:,0], axis=1).sum() == pytest.approx(.2, abs=1e-5)
    assert np.abs(segments[:,:,0]).max() == pytest.approx(2)
    direct = bond_segments([[0,0,0],[.25,0,0],[.5,0,0]], .26)
    assert len(direct) == 2
    long_bonds = bond_segments([[0,0,0],[1.8,1,0],[0,1,0]], 2.2, box)
    assert len(long_bonds) == 3
    frame = fcc_example()
    figure = scene(frame, np.array([0, 1]), bond_cutoff=.8, bond_color='#224466')
    trace = next(t for t in figure.data if t.name == 'Particle bonds')
    assert trace.line.color == '#224466'
    assert len(trace.x) == 3


def test_tilted_periodic_bonds():
    import freud
    from ucryspy_web.view import bond_segments
    box = freud.box.Box(4,5,6,xy=.5,xz=.2,yz=.1)
    points = box.make_absolute(np.array([[.01,.4,.5],[.99,.4,.5]]))
    segments = bond_segments(points, .2, box)
    assert len(segments) == 2
    assert np.linalg.norm(segments[:,1] - segments[:,0], axis=1).sum() == pytest.approx(.08, abs=1e-5)
    fractions = box.make_fractional(segments.reshape(-1,3))
    assert fractions.min() >= -1e-6 and fractions.max() <= 1 + 1e-6


def test_appearance_controls_keep_analysis_and_recolor_type():
    from pathlib import Path
    from unittest.mock import patch
    from ucryspy_web import linked
    frame = fcc_example()
    frame.names = ['A','B']
    frame.types[1::2] = 1
    with patch('ucryspy_web.data.fcc_example', return_value=frame), patch.object(linked, 'linked_plot'):
        app = AppTest.from_file(str(Path(__file__).parents[1]/'ucryspy_web/app.py'), default_timeout=60).run()
        assert not app.error and not app.exception
        next(w for w in app.button if w.label == 'Calculate RDF').click().run()
        population = app.session_state['population_revision']
        next(w for w in app.number_input if w.label == 'B · volume fraction').set_value(.5).run()
        next(w for w in app.checkbox if w.label == 'Show bonds').check().run()
        next(w for w in app.number_input if w.label == 'Bond cutoff distance').set_value(.75).run()
        next(w for w in app.color_picker if w.label == 'Bond color').set_value('#336699').run()
        next(w for w in app.checkbox if w.label == 'Select particles').check().run()
        key = 'particle_picker_' + app.session_state['pick_version']
        app.session_state['simulation_view'] = dict(picker=key, source='example', index=0, action='color', ids=[0,1], color='#aabbcc')
        app.run()
        assert not app.error and not app.exception
        assert app.session_state['particle_colors'] == {0:'#aabbcc',1:'#aabbcc'}
        assert app.session_state['population_revision'] == population
        assert 'rdf' in app.session_state
        np.testing.assert_array_equal(app.session_state['remaining'], np.arange(256))
        next(w for w in app.color_picker if w.label == 'A · color').set_value('#ee0011').run()
        assert app.session_state['particle_colors'] == {1:'#aabbcc'}
        assert app.session_state['previous_type_colors']['A'] == '#ee0011'
        assert 'rdf' in app.session_state


def test_gaussian_width_changes_angular_density():
    from ucryspy_web.bond_diagram import bond_diagram
    vectors = np.array([[1., 0., 0.]])
    values = []
    for sigma in (0., 2., 5., 15., 180.):
        figure = bond_diagram(vectors, sigma)
        intensity = np.asarray(figure.data[0].intensity)
        assert np.isfinite(intensity).all()
        assert intensity.max() == pytest.approx(1)
        values.append(np.count_nonzero(intensity))
    assert values[0] == 1
    assert all(a < b for a,b in zip(values, values[1:]))
    np.testing.assert_allclose(bond_diagram(vectors).data[0].intensity,
                               bond_diagram(vectors, 0.).data[0].intensity)
    with pytest.raises(ValueError):
        bond_diagram(vectors, -1.)


def test_gaussian_control_refreshes_active_bond_diagram():
    from pathlib import Path
    app = AppTest.from_file(str(Path(__file__).parents[1]/'ucryspy_web/app.py')).run()
    next(w for w in app.button if w.label == 'Plot bond directions').click().run()
    diagram, count = app.session_state['diagram']
    assert diagram.layout.meta['gaussian_sigma_degrees'] == 0.
    next(w for w in app.number_input if w.label == 'Gaussian filter σ (degrees)').set_value(10.).run()
    assert not app.exception and not app.error
    updated, updated_count = app.session_state['diagram']
    assert updated_count == count
    assert updated.layout.meta['gaussian_sigma_degrees'] == 10.
    assert not np.allclose(updated.data[0].intensity, diagram.data[0].intensity)


def test_rounded_gsd_polyhedra_use_the_swept_surface(tmp_path):
    path = tmp_path / 'rounded.gsd'
    core = np.array(list(np.ndindex(2, 2, 2))) * [.6, .4, .3] - [.3, .2, .15]
    shape = dict(type='ConvexPolyhedron', vertices=core.tolist())
    frame = gsd.hoomd.Frame()
    frame.configuration.box = [6, 6, 6, 0, 0, 0]
    frame.particles.N = 3
    frame.particles.types = ['Rounded', 'Sweep', 'Sharp']
    frame.particles.typeid = [0, 1, 2]
    frame.particles.position = [[-1, 0, 0], [0, 0, 0], [1, 0, 0]]
    frame.particles.orientation = np.tile([np.sqrt(.5), 0, 0, np.sqrt(.5)], (3, 1))
    frame.particles.type_shapes = [dict(shape, rounding_radius=.125),
                                   dict(shape, sweep_radius=.0625), dict(shape, rounding_radius=0)]
    with gsd.hoomd.open(str(path), 'w') as trajectory:
        trajectory.append(frame)

    loaded, _ = read_frame(path)
    ids = np.arange(3)
    regular = scene(loaded, ids, picking=True)
    occluded = scene(loaded, ids, picking=True, ambient_occlusion=.2)
    cell = dict(positions=loaded.positions, types=loaded.names, site_ids=ids,
                corners=np.array(list(np.ndindex(2, 2, 2))) * 4 - 2)
    reconstructed = scene(loaded, ids, cell=cell, picking=True)
    for index, radius in enumerate((.125, .0625, 0.)):
        trace = regular.data[index]
        mesh = np.column_stack((trace.x, trace.y, trace.z)) - loaded.positions[index]
        # The 90-degree body rotation swaps x and y for the core and its sweep.
        extent = np.array([.2, .3, .15])
        np.testing.assert_allclose(mesh.max(axis=0), extent + radius, atol=1e-6)
        np.testing.assert_allclose(mesh.min(axis=0), -extent - radius, atol=1e-6)
        distances = np.linalg.norm(mesh - np.clip(mesh, -extent, extent), axis=1)
        np.testing.assert_allclose(distances, radius, atol=1e-6)
        assert len(mesh) > 8 if radius else len(mesh) == 8
        assert set(trace.meta['faceParticleIds']) == {index}
        cell_trace = next(item for item in reconstructed.data if item.name == trace.name)
        for other in occluded.data[index], cell_trace:
            for component in ('x', 'y', 'z', 'i', 'j', 'k'):
                np.testing.assert_array_equal(getattr(other, component), getattr(trace, component))


def test_ambient_occlusion_shades_nearby_mesh_surfaces():
    import freud
    import pyvista as pv
    from matplotlib.colors import to_rgb
    frame = fcc_example()
    frame.box = freud.box.Box.cube(30)
    frame.positions = np.array([[0.,0.,0.], [1.1,0.,0.]])
    frame.types = np.zeros(2, dtype=int)
    frame.orientations = np.tile([1.,0.,0.,0.], (2,1))
    frame.shapes = [dict(type='ConvexPolyhedron',
                         vertices=pv.Box(bounds=(-.5,.5,-.5,.5,-.5,.5)).points.tolist())]
    base_color = '#aaccee'
    kwargs = dict(picking=True, type_colors={'A':base_color}, particle_colors={1:'#ee9977'})
    off = scene(frame, np.arange(2), ambient_occlusion=0., **kwargs).data[0]
    half = scene(frame, np.arange(2), ambient_occlusion=.5, **kwargs).data[0]
    full = scene(frame, np.arange(2), ambient_occlusion=1., **kwargs).data[0]
    original = np.asarray([to_rgb(c) for c in off.facecolor])
    shaded_half = np.asarray([to_rgb(c) for c in half.facecolor])
    shaded_full = np.asarray([to_rgb(c) for c in full.facecolor])
    assert np.any(shaded_full < original)
    assert np.all(shaded_full <= shaded_half) and np.all(shaded_half <= original)
    first = np.asarray(full.meta['faceParticleIds']) == 0
    faces = np.column_stack((full.i, full.j, full.k))
    x = np.asarray(full.x)[faces].mean(axis=1)
    shading = (original - shaded_full).mean(axis=1)
    assert shading[first & (x > .49)].mean() > shading[first & (x < -.49)].mean()
    assert list(full.customdata) == list(off.customdata)
    np.testing.assert_array_equal(full.x, off.x)
    np.testing.assert_array_equal(full.i, off.i)
    # A distant second particle casts no local shadow, including on convex edges.
    frame.positions[1,0] = 15.
    distant = scene(frame, np.arange(2), ambient_occlusion=1., **kwargs).data[0]
    np.testing.assert_array_equal(distant.facecolor, off.facecolor)


def test_ambient_occlusion_markers_and_viewport_control():
    from pathlib import Path
    from unittest.mock import patch
    from ucryspy_web import linked
    frame = fcc_example()
    ids = np.arange(len(frame.positions))
    figure = scene(frame, ids, ambient_occlusion=1.)
    assert len(figure.data[0].marker.color) == len(ids)
    assert len(set(figure.data[0].marker.color)) > 1
    with patch.object(linked, 'linked_plot') as render:
        app = AppTest.from_file(str(Path(__file__).parents[1]/'ucryspy_web/app.py')).run()
        next(w for w in app.slider if w.label == 'Ambient occlusion').set_value(.7).run()
        assert not app.exception and not app.error
        active = render.call_args.args[0].data[0]
        assert len(active.marker.color) == len(ids)
        next(w for w in app.checkbox if w.label == 'Select particles').check().run()
        picker = render.call_args.args[0].data[0]
        assert picker.marker.color == active.marker.color
        assert list(picker.customdata) == list(ids)


def test_trajectory_streaming_reads_complete_gsd_frames(tmp_path):
    import gzip
    import json
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    from ucryspy_web.trajectory import Playback, TrajectorySource, register_playback
    path = tmp_path / 'playback.gsd'
    with gsd.hoomd.open(str(path), 'w') as trajectory:
        for index in range(3):
            frame = gsd.hoomd.Frame()
            frame.configuration.box = [8 + index, 8, 8, .1, 0, 0]
            frame.particles.N = 2 + index
            frame.particles.position = np.column_stack((np.arange(2 + index), np.full(2 + index, index), np.zeros(2 + index)))
            frame.particles.orientation = np.tile([1., 0., 0., 0.], (2 + index, 1))
            trajectory.append(frame)
    source = TrajectorySource(path.read_bytes(), '.gsd')
    try:
        assert source.count == 3
        np.testing.assert_allclose(source.read(2).positions[:,1], 2.)
        assert source.read(2).box.Lx == 10.
        np.testing.assert_allclose(source.read(0).positions[:,1], 0.)
        playback = Playback(source, False, None, dict(type_colors={'A':'#aa1122'}))
        url = register_playback(playback)
        origin = 'http://127.0.0.1:8501'
        for index in (0,2,1):
            request = Request(f'{url}/{index}', headers={'Origin':origin})
            with urlopen(request, timeout=10) as response:
                assert response.headers['Access-Control-Allow-Origin'] == origin
                assert response.headers['Content-Encoding'] == 'gzip'
                figure = json.loads(gzip.decompress(response.read()))
                assert figure['data'][0]['marker']['color'] == '#aa1122'
                assert len(figure['data'][0]['customdata']) == 2 + index
        with pytest.raises(HTTPError) as error:
            urlopen(url+'/3',timeout=10)
        assert error.value.code == 404
        with pytest.raises(HTTPError) as error:
            urlopen(Request(url+'/0',headers={'Origin':'https://example.org'}),timeout=10)
        assert error.value.code == 403
    finally:
        source.close()


def test_trajectory_source_indexes_pos_once():
    from ucryspy_web.trajectory import TrajectorySource
    content = (
        'box 4 4 4\ndef A "sphere 0.2"\nA 0 0 0\nA 0 0 1\neof\n'
        'box 5 5 5\ndef A "sphere 0.2"\nA 1 0 0\nA 0 0 1\neof\n'
    ).encode()
    source = TrajectorySource(content, '.pos')
    try:
        assert source.count == 2
        assert source.read(1).box.Lx == pytest.approx(5.)
        assert source.read(1).positions[0,0] == pytest.approx(1.)
        assert source.read(0).positions[0,0] == pytest.approx(0.)
    finally:
        source.close()


def test_live_frame_analyses_match_static_results():
    import freud
    from ucryspy_web.bond_diagram import bond_diagram, gaussian_operator
    from ucryspy_web.trajectory import frame_analysis
    frame = fcc_example()
    ids = np.arange(len(frame.positions))
    settings = dict(rdf=dict(bins=120,r_max=1.7), bod=dict(shell=(0.,.8),sigma=5.))
    result = frame_analysis(frame, settings)
    rdf = freud.density.RDF(120,1.7).compute((frame.box,frame.positions[ids]))
    np.testing.assert_allclose(result['rdf']['r'], rdf.bin_centers)
    np.testing.assert_allclose(result['rdf']['g'], rdf.rdf)
    vectors, _ = bonds(frame, ids, 0.,.8)
    np.testing.assert_allclose(result['bod']['intensity'], bond_diagram(vectors,5.).data[0].intensity)
    assert result['bod']['count'] == len(vectors)
    assert gaussian_operator(5.) is gaussian_operator(5.)
    # Empty shells and invalid RDF radii are handled without stopping the trajectory.
    empty = frame_analysis(frame, dict(rdf=dict(bins=120,r_max=5.),bod=dict(shell=(0.,.1),sigma=5.)))
    assert 'error' in empty['rdf']
    assert empty['bod']['count'] == 0
    assert not np.any(empty['bod']['intensity'])


def test_trajectory_packet_binds_plots_to_particle_frame(tmp_path):
    import gzip, json
    from ucryspy_web.trajectory import Playback, TrajectorySource
    path = tmp_path / 'live.gsd'
    with gsd.hoomd.open(str(path), 'w') as trajectory:
        for distance in (.6,1.2):
            frame = gsd.hoomd.Frame()
            frame.configuration.box = [4,4,4,0,0,0]
            frame.particles.N = 2
            frame.particles.position = [[0,0,0],[distance,0,0]]
            frame.particles.type_shapes = [dict(type='ConvexPolyhedron',
                vertices=[[0,0,0],[.2,0,0],[0,.2,0],[0,0,.2]])]
            trajectory.append(frame)
    source = TrajectorySource(path.read_bytes(), '.gsd')
    try:
        player = Playback(source, True, None, {}, dict(rdf=dict(bins=80,r_max=1.8),
                                                         bod=dict(shell=(0.,1.),sigma=5.)))
        first = json.loads(gzip.decompress(player.frame(0)))
        second = json.loads(gzip.decompress(player.frame(1)))
        assert first['analysis']['bod']['count'] == 2
        assert second['analysis']['bod']['count'] == 0
        assert first['analysis']['rdf']['g'] != second['analysis']['rdf']['g']
        for index, packet in enumerate((first, second)):
            static = scene(source.read(index), np.arange(2))
            shape = packet['figure']['data'][0]
            assert shape['type'] == 'mesh3d' and shape['flatshading']
            assert shape['color'] == static.data[0].color
            assert shape['lighting'] == static.data[0].lighting.to_plotly_json()
            assert shape['facecolor'] == list(static.data[0].facecolor)
            assert packet['figure']['layout']['scene']['camera']['projection']['type'] == 'orthographic'
            assert [trace['name'] for trace in packet['figure']['data']] == ['A', 'Simulation box']
    finally:
        source.close()


def test_live_radius_controls_are_independent_of_static_analysis(tmp_path):
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import patch
    from ucryspy_web import linked

    path = tmp_path / 'independent-radii.gsd'
    reference = fcc_example()
    with gsd.hoomd.open(str(path), 'w') as trajectory:
        for offset in (0.,.01):
            snapshot = gsd.hoomd.Frame()
            snapshot.configuration.box = [4,4,4,0,0,0]
            snapshot.particles.N = len(reference.positions)
            snapshot.particles.position = reference.positions + offset
            trajectory.append(snapshot)
    upload = SimpleNamespace(file_id='test-live-radii', name=path.name,
                             getvalue=lambda: path.read_bytes())

    def upload_widget(label, **kwargs):
        return upload if label == 'Simulation trajectory' else None

    app_file = Path(__file__).parents[1] / 'ucryspy_web/app.py'
    with patch('streamlit.file_uploader', side_effect=upload_widget) as uploader, \
         patch.object(linked, 'linked_plot'):
        app = AppTest.from_file(str(app_file), default_timeout=60).run()
        assert not app.exception and not app.error
        uploader.assert_called_once()
        assert uploader.call_args.args == ('Simulation trajectory',)
        assert uploader.call_args.kwargs['type'] == ['gsd','pos']
        next(w for w in app.checkbox if w.label == 'Live RDF').check().run()
        next(w for w in app.checkbox if w.label == 'Live BOD').check().run()
        assert app.session_state['trajectory_playback'].analysis['bod']['sigma'] == 0.
        for label, value in [('Live RDF maximum radius (r_max)',1.5),
                             ('Live BOD inner radius',.25), ('Live BOD outer radius',.9),
                             ('Live BOD Gaussian filter σ (degrees)',12.)]:
            next(w for w in app.number_input if w.label == label).set_value(value).run()
        assert not app.exception and not app.error
        live = app.session_state['trajectory_playback'].analysis
        assert live['rdf']['r_max'] == 1.5
        assert live['bod']['shell'] == (.25,.9)
        assert live['bod']['sigma'] == 12.

        # Editing the static RDF radius and BOD shell leaves the playback parameters intact.
        for label,value in [('RDF maximum radius',1.2),('Inner shell radius',.1),
                            ('Outer shell radius',.7),('Gaussian filter σ (degrees)',17.)]:
            next(w for w in app.number_input if w.label == label).set_value(value).run()
        live = app.session_state['trajectory_playback'].analysis
        assert live['rdf']['r_max'] == 1.5
        assert live['bod']['shell'] == (.25,.9)
        assert live['bod']['sigma'] == 12.
        assert app.session_state['shell'] == (.1,.7)
        assert app.session_state['rdf_settings'][1] == 1.2
        assert app.session_state['bond_gaussian_sigma'] == 17.

        # A live-only radius change must not invalidate a static RDF result.
        next(w for w in app.button if w.label == 'Calculate RDF').click().run()
        next(w for w in app.number_input if w.label == 'Live RDF maximum radius (r_max)').set_value(1.6).run()
        assert 'rdf' in app.session_state
        assert app.session_state['trajectory_playback'].analysis['rdf']['r_max'] == 1.6
        assert not app.exception and not app.error


def test_package_identity():
    """The public command launches the desktop app and exposes the optional browser workspace."""
    import tomllib
    from pathlib import Path
    import ucryspy
    metadata = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert metadata["project"]["name"] == "UCrysPy"
    assert metadata["project"]["version"] == ucryspy.__version__
    assert metadata["project"]["scripts"] == {"ucryspy": "ucryspy:main",
                                              "ucryspy-browser": "ucryspy:browser_main"}
    assert callable(ucryspy.main)


def test_top_toolbar_single_frame_uses_only_trajectory_input(tmp_path):
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import patch
    from ucryspy_web import linked

    path = tmp_path / 'single.gsd'
    reference = fcc_example()
    with gsd.hoomd.open(str(path), 'w') as trajectory:
        snapshot = gsd.hoomd.Frame()
        snapshot.configuration.box = [4,4,4,0,0,0]
        snapshot.particles.N = len(reference.positions)
        snapshot.particles.position = reference.positions
        trajectory.append(snapshot)
    upload = SimpleNamespace(file_id='test-single-frame', name=path.name,
                             getvalue=lambda: path.read_bytes())
    with patch('streamlit.file_uploader', return_value=upload) as uploader, \
         patch.object(linked, 'linked_plot') as plot:
        app = AppTest.from_file(str(Path(__file__).parents[1] / 'ucryspy_web/app.py')).run()
        assert not app.exception and not app.error
        uploader.assert_called_once()
        assert uploader.call_args.args == ('Simulation trajectory',)
        assert uploader.call_args.kwargs['type'] == ['gsd','pos']
        assert not any(w.label.startswith('Live ') for w in app.checkbox)
        assert next(w for w in app.number_input if w.label == 'Frame number').value == 1
        assert plot.call_args.kwargs['fit_viewport'] is True
        assert plot.call_args.kwargs['trajectory'] is None


def test_coplanar_polyhedron_facets_and_dark_theme():
    frame = fcc_example()
    frame.shapes = [dict(type='ConvexPolyhedron', vertices=np.array(list(np.ndindex(2, 2, 2))) * .2)]
    light = scene(frame, np.array([0]))
    dark = scene(frame, np.array([0]), theme='dark')
    mesh = dark.data[0]
    xyz = np.column_stack((mesh.x, mesh.y, mesh.z))
    triangles = xyz[np.column_stack((mesh.i, mesh.j, mesh.k))]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    _, groups = np.unique(np.round(normals, 8), axis=0, return_inverse=True)
    assert len(set(mesh.facecolor)) > 1
    for group in range(6):
        faces = np.array(mesh.facecolor)[groups == group]
        assert len(faces) == 2 and faces[0] == faces[1]
    assert light.data[0].facecolor == dark.data[0].facecolor
    assert light.layout.scene.bgcolor != dark.layout.scene.bgcolor
    assert all(not getattr(dark.layout.scene, axis).visible for axis in ('xaxis', 'yaxis', 'zaxis'))
    assert dark.data[-1].name == 'Simulation box'


def test_picker_adopts_displayed_trajectory_frame_and_rejects_stale_edits(tmp_path):
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import patch
    import gsd.hoomd
    from ucryspy_web import linked

    path = tmp_path / 'selection-frames.gsd'
    with gsd.hoomd.open(str(path), 'w') as trajectory:
        for x in (0., 1., 2.):
            snapshot = gsd.hoomd.Frame()
            snapshot.configuration.box = [7, 7, 7, 0, 0, 0]
            snapshot.particles.N = 2
            snapshot.particles.position = [[x, 0, 0], [0, 1, 0]]
            trajectory.append(snapshot)
    upload = SimpleNamespace(file_id='picking-upload', name=path.name, getvalue=path.read_bytes)
    app_file = Path(__file__).parents[1] / 'ucryspy_web/app.py'
    with patch('streamlit.file_uploader', return_value=upload), patch.object(linked, 'linked_plot') as plot:
        app = AppTest.from_file(str(app_file), default_timeout=60).run()
        app.session_state['simulation_view'] = dict(
            action='seek_frame', request='slider-1', source=upload.file_id, index=1)
        app.run()
        frame_number = next(w for w in app.number_input if w.label == 'Frame number')
        assert frame_number.value == 2
        assert plot.call_args.kwargs['frame_ref']['seek_id'] == 'slider-1'
        assert plot.call_args.kwargs['trajectory']['initial'] == 1
        assert plot.call_args.args[0].data[0].x[0] == pytest.approx(1.)

        # Streamlit retains the last component message. It should never
        # override a later edit typed in the toolbar.
        frame_number.set_value(1).run()
        assert plot.call_args.kwargs['trajectory']['initial'] == 0
        next(w for w in app.checkbox if w.label == 'Select particles').check().run()
        key = 'particle_picker_' + app.session_state['pick_version']
        app.session_state['simulation_view'] = dict(picker=key, source=upload.file_id, index=2, action='select_frame')
        app.run()
        assert not app.error and not app.exception
        assert next(w for w in app.number_input if w.label == 'Frame number').value == 3
        assert plot.call_args.kwargs['frame_ref']['index'] == 2
        assert plot.call_args.args[0].data[0].x[0] == pytest.approx(2.)
        new_key = plot.call_args.kwargs['picker_key']

        app.session_state['simulation_view'] = dict(picker=new_key, source=upload.file_id, index=0, action='remove', ids=[0])
        app.run()
        np.testing.assert_array_equal(app.session_state['remaining'], [0, 1])

        app.session_state['simulation_view'] = dict(picker=new_key, source=upload.file_id, index=2, action='remove', ids=[0])
        app.run()
        np.testing.assert_array_equal(app.session_state['remaining'], [1])
