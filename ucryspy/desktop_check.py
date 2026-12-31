"""Smoke checks executed by the bundled runtime, without an external Python."""
from pathlib import Path
import gzip
import json
import platform
import sys
import tempfile
import traceback


def run(destination):
    result = {'frozen': bool(getattr(sys, 'frozen', False)),
              'executable': sys.executable, 'architecture': platform.machine(), 'checks': []}
    try:
        import numpy as np
        from numpy.fft import fft
        import scipy, sklearn, freud, spglib, garnett, gsd.hoomd, pyvista, plotly, pandas
        assert np.allclose(fft([1, 0]), [1, 1])
        result['checks'].append('scientific imports and NumPy FFT')
        from ucryspy_web.data import fcc_example, read_frame
        from ucryspy_web.analysis import environments, classify, find_cell
        from ucryspy_web.basis import space_group
        frame = fcc_example()
        ids = np.arange(256)
        centers, groups, _ = environments(frame, ids, 0, .8, 12, 1)
        assert np.array_equal(groups[0], ids)
        crystal, faces, choices = classify(centers, .01, 1)
        assert crystal == 'CUBIC' and len(faces) == 14
        cell = find_cell(frame, ids, np.eye(3), 'CUBIC', 0, .03, 2, .3)
        assert cell['centering'] == 'F'
        assert space_group(frame, cell, .03, 2)['number'] == 225
        result['checks'].append('FCC scientific workflow and space group 225')
        with tempfile.TemporaryDirectory(prefix='ucryspy-check-') as directory:
            path = Path(directory) / 'test.gsd'
            sample = gsd.hoomd.Frame()
            sample.configuration.box = [4, 4, 4, 0, 0, 0]
            sample.particles.N = 2
            sample.particles.type_shapes = [dict(type='ConvexPolyhedron',
                vertices=[[0, 0, 0], [.2, 0, 0], [0, .2, 0], [0, 0, .2]])]
            with gsd.hoomd.open(str(path), 'w') as trajectory:
                for distance in (.6, 1.2):
                    sample.particles.position = [[0, 0, 0], [distance, 0, 0]]
                    trajectory.append(sample)
            from ucryspy_web.trajectory import Playback, TrajectorySource
            from ucryspy_web.view import scene
            source = TrajectorySource(path.read_bytes(), '.gsd')
            try:
                player = Playback(source, True, None, {},
                                  dict(rdf=dict(bins=40, r_max=1.8),
                                       bod=dict(shell=(0., 1.), sigma=0.)))
                previous = None
                for index in range(2):
                    packet = json.loads(gzip.decompress(player.frame(index)))
                    mesh = packet['figure']['data'][0]
                    static = scene(source.read(index), np.arange(2)).data[0]
                    assert mesh['type'] == 'mesh3d' and mesh['flatshading']
                    assert mesh['lighting'] == static.lighting.to_plotly_json()
                    assert mesh['color'] == static.color
                    assert mesh['facecolor'] == list(static.facecolor)
                    assert packet['analysis']['bod']['count'] == (2 if index == 0 else 0)
                    rdf = packet['analysis']['rdf']['g']
                    assert rdf != previous
                    previous = rdf
            finally:
                source.close()
        result['checks'].append('GSD round trip and consistent polyhedron shading with live RDF and BOD')
        import ucryspy_web
        app_path = Path(ucryspy_web.__file__).with_name('app.py')
        assert app_path.is_file()
        assert app_path.with_name('logo-b.png').is_file()
        assets = app_path.parent / 'linked_plot'
        for name in ('index.html', 'workspace.css', 'palette.json', 'picking.js', 'splitter.js'):
            assert (assets / name).is_file()
        result['checks'].append('bundled app, logo, palette and interactive component assets')
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(app_path), default_timeout=90).run()
        assert not app.exception, str(app.exception)
        unit_cell = next(panel for panel in app.expander if panel.label == 'Unit cell detection (UCrysPy)')
        assert not unit_cell.proto.expanded
        assert next(select for select in app.selectbox if select.label == 'Viewport').value == 'Active population'
        assert any(panel.label == 'Live analysis' for panel in app.expander)
        next(button for button in app.button if button.label == 'Calculate RDF').click().run()
        assert not app.exception, str(app.exception)
        next(button for button in app.button if button.label == 'Dark mode').click().run()
        assert app.session_state.workspace_theme == 'dark' and not app.exception
        result['checks'].append('bundled GUI render, RDF calculation and dark mode')
        result['module_paths'] = {name: getattr(sys.modules[name], '__file__', None)
                                  for name in ('numpy', 'freud', 'streamlit', 'gsd', 'pyvista')}
        result['ok'] = True
    except BaseException:
        result['ok'] = False
        result['error'] = traceback.format_exc()
    destination.write_text(json.dumps(result, indent=2))
    return 0 if result['ok'] else 1
