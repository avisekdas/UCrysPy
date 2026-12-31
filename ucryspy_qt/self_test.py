"""Runtime checks that also run from the standalone application."""
import csv
import faulthandler
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from time import perf_counter, sleep
import traceback

import gsd.hoomd
import numpy as np
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea, QStyle, QStyleOptionComboBox
from vtkmodules.util.numpy_support import vtk_to_numpy

from ucryspy_web.data import fcc_example
from . import window as native_window
from .spatial import distance_condition, filter_particles
from .widgets import Section
from .window import Window


def write_example(path, positions, *, count=1, shapes=False, tilts=(0, 0, 0)):
    with gsd.hoomd.open(str(path), 'w') as output:
        for i in range(count):
            frame = gsd.hoomd.Frame()
            frame.configuration.box = [4, 4, 4, *tilts]
            frame.particles.N = len(positions)
            frame.particles.position = np.asarray(positions) + [0, .04*i, 0]
            if shapes:
                frame.particles.types = ['A', 'B']
                frame.particles.typeid = np.arange(len(positions)) % 2
                frame.particles.type_shapes = [
                    {'type': 'ConvexPolyhedron', 'vertices': [[x, y, z] for x in (-.18, .18)
                                                            for y in (-.20, .20) for z in (-.18, .18)]},
                    {'type': 'Sphere', 'diameter': .1},
                ]
            output.append(frame)


def wait_for(app, condition, timeout=8):
    start = perf_counter()
    while not condition():
        if perf_counter() - start > timeout:
            raise AssertionError('The requested Qt update did not finish.')
        app.processEvents()
        sleep(.008)
    app.processEvents()


def project(view, xyz):
    view.renderer.SetWorldPoint(*xyz, 1.)
    view.renderer.WorldToDisplay()
    return [round(p) for p in view.renderer.GetDisplayPoint()[:2]]


def check(app, folder, report):
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(folder))
    print('Constructing Qt window', flush=True)
    window = Window()
    report['platform'] = app.platformName()
    print('Showing VTK viewport', flush=True)
    window.show()
    app.processEvents()
    try:
        verify(app, window, folder, report)
    finally:
        window.close()
        app.processEvents()


def verify(app, w, folder, report):
    assert w.viewport.initialized and not w.unit.header.isChecked()
    assert w.sigma.value() == w.live_sigma.value() == 0.
    assert len(w.model.ids) == 256
    assert np.fft.rfft(np.ones(8))[0] == 8
    assert not app.windowIcon().isNull() and not w.windowIcon().isNull()
    assert not w.unload_button.isVisible()
    assert w.frame_interval() == w.timer.interval() == 100
    assert [w.interval.itemText(i) for i in range(w.interval.count())] == ['100 ms', '250 ms', '500 ms', '900 ms']
    sections = {section.header.text(): section for section in w.modification.findChildren(Section)}
    w.modification.header.click()
    for name in ('Volume fraction', 'Bonds', 'Select particles'):
        section = sections[name]
        assert section.header.isVisible() and section.body.isHidden()
        assert section.header.arrowType() == Qt.RightArrow
        section.header.click()
        assert section.body.isVisible() and section.header.arrowType() == Qt.DownArrow
        assert sum(sections[title].body.isVisible() for title in ('Volume fraction', 'Bonds', 'Select particles')) == 1
        section.header.click()
        assert section.body.isHidden()
    w.modification.header.click()
    report['startup'] = True
    print('Running FCC workflow', flush=True)

    w.unit.expand(True)
    w.calculate_rdf()
    w.calculate_bod()
    w.calculate_elbow()
    assert len(w.model.rdf[0]) == w.rdf_bins.value()
    assert len(w.model.bod) > 100
    assert len(w.model.elbow[0]) == w.k1.value() - w.k0.value() + 1
    check_chart_hover(app, w.rdf_chart)
    check_chart_hover(app, w.elbow_chart)
    assert not w.live_rdf_chart.hasMouseTracking()
    report['analysis_plot_hover'] = 'RDF and KMeans show the nearest sampled coordinates'
    w.identify_environments()
    assert np.array_equal(w.model.environment[1][0], np.arange(256))
    export = folder / 'sites.csv'
    w.write_coordinates(export)
    with export.open() as rows:
        assert len(list(csv.DictReader(rows))) == 256
    w.refine_environment()
    assert w.model.original_shell == (0., .8) and w.model.environment is None
    w.bod_section.expand(False)
    w.identify_environments()
    w.confirm_bravais()
    w.detect_class()
    assert w.model.symmetry[0] == 'CUBIC'
    w.reference.setText('not an ID')
    w.search_button.click()
    assert not w.model.cells and 'whole-number' in w.result.text()
    assert w.view_mode.currentText() == 'Bond polyhedron'

    w.reference.setText('0')
    w.site_distance.setValue(.035)
    w.site_angle.setValue(2.5)
    w.hull_growth.setValue(.2)
    w.search_button.click()
    app.processEvents()
    assert w.view_mode.currentText() == 'Unit cell' and w.model.cells[0]['centering'] == 'F', w.result.text()
    assert len(w.model.cells[0]['site_ids']) == 14
    assert w.model.cells[0]['reference'] == 0 and w.model.cells[0]['hull_volume_fraction'] == .2
    assert not w.bod_section.header.isChecked() and w.cell_bar.isVisible()
    assert w.viewport.overlays[0][0].GetMapper().GetInput().GetNumberOfPolys() == 12
    assert w.viewport.overlays[-1][0].GetMapper().GetInput().GetNumberOfLines() == 12
    w.bod_section.expand(True)
    app.processEvents()
    assert 'Original frame' in w.bod_note.text()
    w.space_button.click()
    assert w.model.space[0]['number'] == 225
    check_cell_details(app, w, folder)
    export = folder / 'unit-cell.json'
    w.write_cell(export)
    assert json.loads(export.read_text())['space_group']['number'] == 225
    report['fcc_workflow'] = {'space_group': 225, 'cell_sites': 14, 'box_edges': 12}

    bcc = folder / 'bcc.gsd'
    positions = np.asarray([np.asarray(i)+offset-2 for i in np.ndindex(4, 4, 4) for offset in (0, .5)])
    write_example(bcc, positions)
    w.open_file(bcc)
    w.reference.clear()
    w.outer_radius.setValue(.93)
    w.clusters.setValue(8)
    w.calculate_rdf()
    w.calculate_bod()
    w.identify_environments()
    w.confirm_bravais()
    w.detect_class()
    w.search_button.click()
    assert w.model.cells[0]['centering'] == 'I' and w.view_mode.currentText() == 'Unit cell', w.result.text()
    assert len(w.model.cells[0]['site_ids']) == 9
    w.space_button.click()
    assert w.model.space[0]['number'] == 229
    assert 'Im-3m (229)' in w.cell_details.header.text()
    report['cell_details'] = 'Collapsible tables and candidate-specific space group and export'
    report['bcc_workflow'] = {'space_group': 229, 'cell_sites': 9}
    check_upload_and_replication(app, w, folder)
    report['trajectory_tools'] = 'Drop and unload, independent replication, triclinic axes and camera sync'
    report['unloaded_disclosure'] = 'Main and nested sections remain clickable, data controls recover on reload'
    check_rounded_particles(app, w, folder)
    report['rounded_particles'] = 'GSD radii, sharp and rounded types, corner picking, scaling and live rotation'
    print('Checking live trajectory and particle picking', flush=True)

    path = folder / 'trajectory.gsd'
    positions = np.asarray([[-.8, 0, 0], [-.32, 0, 0], [.14, 0, 0], [.6, 0, 0],
                            [1.06, 0, 0], [1.52, 0, 0]])
    write_example(path, positions, count=6, shapes=True)
    w.open_file(path)
    w.frame_number.setValue(3)
    assert w.display_index == 2 and w.timeline.value() == 3
    w.timeline.setValue(5)
    assert w.display_index == 4 and w.frame_number.value() == 5
    assert np.isclose(w.display_frame.positions[0, 1], .16)
    w.return_to_analysis()
    assert w.model.index == 4
    report['frame_controls'] = True
    check_spatial_and_partial_rdf(app, w)
    report['particle_tools'] = 'Viewport picks, periodic distance, three slice axes and distance expressions'
    report['partial_rdf'] = 'AA, BB and AB match independently normalized pair counts'
    check_type_and_modifications(app, w)
    report['composed_modifications'] = 'Instant type isolation, ordered replay, scoped reset and filtered live RDF'

    actor = w.viewport.batches[next(key for key in w.viewport.batches if key[0] == 'A')]
    source = actor.mapper.GetSource(0)
    assert source.GetNumberOfPolys() == 12
    w.type_colors['A'] = '#29ad64'
    w.apply_type_color('A')
    w.modification.expand(True)
    sections['Volume fraction'].header.click()
    fraction = w.fraction_controls['A']
    assert fraction.isVisible()
    fraction.setValue(.5)
    assert np.allclose(vtk_to_numpy(actor.input.GetPointData().GetArray('scale')), np.cbrt(.5))
    sections['Volume fraction'].header.click()
    assert not fraction.isVisible() and fraction.value() == .5
    sections['Bonds'].header.click()
    assert w.show_bonds.isVisible()
    w.show_bonds.click()
    assert len(w.viewport.overlays) == 2
    w.bond_color = '#d45623'
    w.render()
    assert np.allclose(w.viewport.overlays[-1][0].GetProperty().GetColor(), [212/255, 86/255, 35/255])
    sections['Bonds'].header.click()
    assert not w.show_bonds.isVisible() and w.show_bonds.isChecked()
    assert len(w.viewport.overlays) == 2
    w.show_bonds.setChecked(False)
    sections['Select particles'].header.click()
    assert w.select.isVisible()
    w.select.click()
    sections['Select particles'].header.click()
    assert not w.select.isVisible() and w.pick_bar.isVisible()
    camera = w.viewport.renderer.GetActiveCamera()
    camera.SetFocalPoint(.3, 0, 0)
    camera.SetPosition(.3, 0, 12)
    camera.SetViewUp(0, 1, 0)
    w.viewport.renderer.ResetCameraClippingRange()
    w.viewport.draw()
    x, y = project(w.viewport, w.model.frame.positions[2])
    picked = w.viewport.pick(x, y)
    assert picked == 2, f'Particle ID {picked} at VTK pixel {(x, y)} differs from ID 2.'
    ratio = w.viewport.widget.devicePixelRatioF()
    click = QPoint(round(x/ratio), round((w.viewport.render_window.GetSize()[1]-1-y)/ratio))
    QTest.mouseClick(w.viewport.widget, Qt.LeftButton, pos=click)
    app.processEvents()
    assert w.selected == {2}, f'Mouse click selected {w.selected}, expected particle 2.'
    assert np.array_equal(vtk_to_numpy(actor.input.GetPointData().GetArray('rgb'))[1], [255, 176, 0])
    w.selection_color = '#ff0808'
    w.color_selected()
    assert w.model.colors[2] == '#ff0808'
    w.toggle_particle(0)
    w.delete_selected(False)
    assert 0 not in w.model.remaining and len(w.model.remaining) == 5
    w.toggle_particle(2)
    w.delete_selected(True)
    assert w.model.remaining.tolist() == [2]
    w.restore()
    assert len(w.model.remaining) == 6 and not w.model.colors
    w.select.setChecked(False)
    w.ao.setValue(.23)
    assert len(w.viewport.overlays) > 1
    w.ao.setValue(0.)
    report['picking_and_modification'] = True
    report['modification_sections'] = 'Three closed-by-default sections retain their controls and active settings'
    print('Checking synchronization, transport and export', flush=True)

    w.live_rdf.setChecked(True)
    w.live_bod.setChecked(True)
    w.live_high.setValue(.73)
    w.live_low.setValue(.15)
    w.live_sigma.setValue(2.)
    w.live_max.setValue(1.3)
    w.timeline.setValue(2)
    wait_for(app, lambda: w.live_task is None)
    assert len(w.live_rdf_chart.x) > 0 and hasattr(w.live_bod_view, 'sphere_data')
    bod = w.live_bod_view.renderer.GetActiveCamera()
    w.live_bod_view.zoom(1.6)
    scale = bod.GetParallelScale()
    w.viewport.zoom(1.5)
    zoom = camera.GetParallelScale()
    ready = Event()
    started = Event()
    analyze = native_window.frame_analysis

    def delayed(frame, settings):
        started.set()
        if not ready.wait(5):
            raise TimeoutError('Timed out awaiting the chart continuity check.')
        return analyze(frame, settings)

    with patch.object(native_window, 'frame_analysis', delayed):
        w.timeline.setValue(3)
        try:
            wait_for(app, started.is_set)
            assert w.live_bod_view.isVisible() and w.live_rdf_chart.x.size > 0
            assert 'Frame 2' in w.live_bod_title.text() and 'Frame 2' in w.live_rdf_title.text()
        finally:
            ready.set()
        wait_for(app, lambda: w.live_task is None)
    assert 'Frame 3' in w.live_bod_title.text() and 'Frame 3' in w.live_rdf_title.text()
    assert bod.GetParallelScale() == scale
    assert w.viewport.batches[next(key for key in w.viewport.batches if key[0] == 'A')] is actor
    assert actor.mapper.GetSource(0) == source
    after = camera.GetParallelScale()
    assert np.isclose(after, zoom), f'Zoom changed while scrubbing, from {zoom:.12g} to {after:.12g}.'
    w.interval.setCurrentIndex(0)
    start = perf_counter()
    QTest.keyClick(w, Qt.Key_Space)
    wait_for(app, lambda: not w.timer.isActive() and w.live_task is None)
    assert w.display_index == 5 and w.frame_number.value() == w.timeline.value() == 6
    report['live_rdf_and_bod'] = {'frames': w.model.count, 'three_frame_playback_ms': round((perf_counter()-start)*1000)}
    w.return_to_analysis()
    assert w.display_index == 2 and w.chart_area.isHidden()
    check_popup(app, w)
    sizes = w.splitter.sizes()
    w.splitter.setSizes([sizes[0]+70, sizes[1]-70])
    app.processEvents()
    assert w.splitter.sizes()[0] > sizes[0]
    theme = w.theme
    w.toggle_theme()
    assert w.theme != theme
    w.resize(690, 610)
    app.processEvents()
    assert w.splitter.orientation() == Qt.Vertical
    check_popup(app, w)
    report['appearance_popup'] = 'anchored in both layouts'
    photo = folder / 'capture.png'
    w.viewport.save_image(photo)
    assert photo.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n'
    report['layout_theme_and_png'] = True

    path = folder / 'test.pos'
    path.write_text('box 4 4 4\ndef A "sphere 0.4 ff0000"\nA 0 0 0\nA 1 1 1\neof\n', encoding='utf-8')
    w.open_file(path)
    assert w.model.count == 1 and w.model.frame.names == ['A'] and len(w.model.ids) == 2
    report['pos'] = True



def check_rounded_particles(app, w, folder):
    path = folder / 'rounded.gsd'
    core = (np.array(list(np.ndindex(2, 2, 2))) * 2 - 1) * [.25, .17, .12]
    shape = {'type': 'ConvexPolyhedron', 'vertices': core.tolist()}
    with gsd.hoomd.open(str(path), 'w') as trajectory:
        for index in range(3):
            frame = gsd.hoomd.Frame()
            frame.configuration.box = [5, 5, 5, 0, 0, 0]
            frame.particles.N = 3
            frame.particles.types = ['Rounded', 'Swept', 'Sharp']
            frame.particles.typeid = [0, 1, 2]
            frame.particles.position = [[-1.2, 0, 0], [0, 0, 0], [1.2, 0, 0]]
            frame.particles.orientation = np.tile(
                [1., 0, 0, 0] if index == 0 else [np.sqrt(.5), 0, 0, np.sqrt(.5)], (3, 1))
            if index == 0:
                frame.particles.type_shapes = [dict(shape, rounding_radius=.13),
                                               dict(shape, sweep_radius=.07), shape]
            elif index == 2:
                frame.particles.type_shapes = [dict(shape, rounding_radius=.04),
                                               dict(shape, sweep_radius=.07), shape]
            trajectory.append(frame)

    w.open_file(path)
    batches = {key[0]: batch for key, batch in w.viewport.batches.items() if batch.actor.GetVisibility()}
    for name, rounding in [('Rounded', .13), ('Swept', .07), ('Sharp', 0.)]:
        batch = batches[name]
        mesh = batch.mapper.GetSource(0)
        extent = np.array(mesh.GetBounds()).reshape(3, 2)
        np.testing.assert_allclose(extent[:, 1], core.max(axis=0) + rounding)
        np.testing.assert_allclose(extent[:, 0], core.min(axis=0) - rounding)
        if rounding:
            assert mesh.GetNumberOfPolys() > 12
            assert mesh.GetPointData().GetNormals() is not None
            assert batch.actor.GetProperty().GetInterpolationAsString() == 'Phong'
        else:
            assert mesh.GetNumberOfPolys() == 12
            assert batch.actor.GetProperty().GetInterpolationAsString() == 'Flat'

    view = w.viewport
    camera = view.renderer.GetActiveCamera()
    camera.SetFocalPoint(0, 0, 0)
    camera.SetPosition(0, 0, 12)
    camera.SetViewUp(0, 1, 0)
    view.renderer.ResetCameraClippingRange()
    view.draw()
    w.select.setChecked(True)
    # Inside the round x-y corner strip, outside the sharp rectangular silhouette.
    x, y = project(view, (-1.2 + .31, .23, 0))
    assert view.pick(x, y) == 0
    ratio = view.widget.devicePixelRatioF()
    click = QPoint(round(x / ratio), round((view.render_window.GetSize()[1] - 1 - y) / ratio))
    QTest.mouseClick(view.widget, Qt.LeftButton, pos=click)
    app.processEvents()
    assert w.selected == {0}
    w.select.setChecked(False)
    w.fraction_controls['Rounded'].setValue(.125)
    assert np.isclose(batches['Rounded'].scale, .5)
    w.reset_type_appearance('Rounded')

    w.toggle_play()
    assert w.live and w.display_index == 0
    w.step(1, automatic=True)
    assert w.display_index == 1
    rounded = batches['Rounded']
    assert rounded.actor.GetVisibility()
    np.testing.assert_allclose(rounded.orientation[0], [np.sqrt(.5), 0, 0, np.sqrt(.5)])
    w.step(1, automatic=True)
    assert w.display_index == 2 and not rounded.actor.GetVisibility()
    updated = next(batch for key, batch in view.batches.items()
                   if key[0] == 'Rounded' and batch.actor.GetVisibility())
    assert np.isclose(updated.mapper.GetSource(0).GetBounds()[1], .29)
    w.stop()


def check_cell_details(app, w, folder):
    app.processEvents()
    details = w.cell_details
    assert details.header.isChecked() and details.text.isVisible()
    assert 'Fm-3m (225)' in details.header.text()
    document = details.text.document()
    plain = document.toPlainText()
    for label in ('International number', 'Lattice vectors (Cartesian)', 'Lattice angles',
                  'Fractional basis coordinates'):
        assert label in plain
    overview, vectors, angles, basis = document.rootFrame().childFrames()
    assert '225' in overview.cellAt(2, 1).firstCursorPosition().block().text()
    assert vectors.rows() == 4 and vectors.columns() == 5
    assert angles.rows() == 2 and angles.columns() == 3
    assert basis.rows() == len(w.model.space[0]['fractional_sites']) + 1
    details.header.click()
    assert not details.text.isVisible()
    details.header.click()
    assert details.text.isVisible() and document.toPlainText() == plain

    original = w.model.cells[0]
    w.model.cells.append(dict(original, triplet=original['triplet']+1))
    w.sync_result_controls()
    w.cell_choice.setCurrentIndex(1)
    assert '225' not in details.header.text()
    app.processEvents()
    combo = w.cell_choice
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    text_rect = combo.style().subControlRect(QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, combo)
    assert text_rect.width() >= combo.fontMetrics().horizontalAdvance(combo.currentText())
    assert 'Awaiting calculation' in document.toPlainText()
    export = folder / 'other-candidate.json'
    w.write_cell(export)
    assert json.loads(export.read_text())['space_group'] is None
    w.cell_choice.setCurrentIndex(0)
    assert 'Fm-3m (225)' in details.header.text()
    assert document.toPlainText() == plain
    w.model.cells.pop()
    w.sync_result_controls()




def check_spatial_and_partial_rdf(app, w):
    frame = w.model.frame
    camera = w.viewport.renderer.GetActiveCamera()

    def click_particle(index):
        camera.SetFocalPoint(.3, 0, 0)
        camera.SetPosition(.3, 0, 12)
        camera.SetViewUp(0, 1, 0)
        w.viewport.renderer.ResetCameraClippingRange()
        w.viewport.draw()
        app.processEvents()
        x, y = project(w.viewport, frame.positions[index])
        assert w.viewport.pick(x, y) == index
        ratio = w.viewport.widget.devicePixelRatioF()
        click = QPoint(round(x/ratio), round((w.viewport.render_window.GetSize()[1]-1-y)/ratio))
        QTest.mouseClick(w.viewport.widget, Qt.LeftButton, pos=click)
        app.processEvents()

    def visible_ids():
        return sorted(i for batch in w.viewport.batches.values() if batch.actor.GetVisibility()
                      for i in batch.ids)

    w.measure_pick.setChecked(True)
    click_particle(0)
    click_particle(5)
    assert w.measured_pair == [0, 5] and w.selected == set()
    readout = w.measure_note.text().splitlines()
    assert readout[0] == 'Particle IDs 0 and 5'
    assert np.isclose(float(readout[1].split()[-1]), 1.68)
    assert np.isclose(float(readout[2].split()[-1]), 2.32)
    gold = [255, 176, 0]
    for index in (0, 5):
        batch = next(batch for batch in w.viewport.batches.values()
                     if batch.actor.GetVisibility() and index in batch.ids)
        rgba = vtk_to_numpy(batch.input.GetPointData().GetArray('rgb'))
        assert np.array_equal(rgba[batch.ids.tolist().index(index)], gold)

    w.distance_pick.setChecked(True)
    assert not w.measure_pick.isChecked() and not w.select.isChecked()
    click_particle(2)
    assert w.distance_reference == 2
    w.distance_expression.setText('0.25 <= dist < 1')
    w.distance_apply.click()
    assert visible_ids() == [0, 1, 3, 4]
    w.slice_axis.setCurrentText('X')
    w.slice_offset.setValue(0)
    w.slice_width.setValue(1.1)
    w.slice_apply.click()
    assert visible_ids() == [1]
    w.clear_distance_filter()
    assert visible_ids() == [1, 2]
    w.slice_axis.setCurrentText('Y')
    w.slice_offset.setValue(.16)
    w.slice_width.setValue(.05)
    w.slice_apply.click()
    assert visible_ids() == list(range(6))
    w.slice_axis.setCurrentText('Z')
    w.slice_offset.setValue(.5)
    w.slice_apply.click()
    assert visible_ids() == []
    w.slice_clear.click()
    w.distance_pick.setChecked(False)
    assert visible_ids() == list(range(6)) and len(w.model.remaining) == 6

    for expression, expected in (
        ('<= 0.5', [1, 2, 3]), ('< 0.5', [1, 2, 3]), ('>= 0.9', [0, 4, 5]),
        ('> 1', [5]), ('0.25 < dist <= 0.5', [1, 3]),
    ):
        assert filter_particles(frame, w.model.remaining, 2, distance_condition(expression)).tolist() == expected
    try:
        distance_condition('dist or 1')
    except ValueError:
        pass
    else:
        raise AssertionError('Invalid distance expression succeeded.')

    bins, maximum = 27, 1.7
    w.rdf_bins.setValue(bins)
    w.rdf_max.setValue(maximum)
    w.partial_rdf_button.click()
    assert w.partial_pair.count() == 3
    assert [w.partial_pair.itemText(i) for i in range(3)] == ['A – A', 'B – B', 'A – B']
    edges = np.linspace(0, maximum, bins + 1)
    volume_shells = 4*np.pi/3*np.diff(edges**3)
    for index, (a, b) in enumerate(((0, 0), (1, 1), (0, 1))):
        p = frame.positions[frame.types == a]
        q = frame.positions[frame.types == b]
        separation = frame.box.wrap((q[None, :, :] - p[:, None, :]).reshape(-1, 3))
        distances = np.linalg.norm(separation, axis=1)
        if a == b:
            distances = distances.reshape(len(p), len(q))[~np.eye(len(p), dtype=bool)]
        counts = np.histogram(distances, bins=edges)[0]
        expected = counts * frame.box.volume / (volume_shells * len(p) * (len(q) - (a == b)))
        w.partial_pair.setCurrentIndex(index)
        np.testing.assert_allclose(w.partial_chart.y, expected, rtol=1e-5)
    w.seek(3)
    assert w.distance_reference is None and not w.measured_pair and w.model.partial_rdf is None
    w.seek(4)


def check_type_and_modifications(app, w):
    start = w.model.index
    w.type_picker.setCurrentText('A')
    assert w.model.remaining.tolist() == [0, 2, 4]
    assert w.type_delete.isEnabled() and w.type_keep.isEnabled()
    assert w.calculate_rdf() is None and w.model.rdf is not None
    w.slice_width.setValue(2)
    w.slice_apply.click()
    assert w.model.remaining.tolist() == [0, 2] and w.model.rdf is None
    w.type_delete.click()
    assert w.model.remaining.tolist() == [1, 3]
    w.type_reset.click()
    assert w.model.remaining.tolist() == [0, 1, 2, 3]
    w.slice_clear.click()
    assert w.model.remaining.tolist() == list(range(6))

    w.select.setChecked(True)
    w.toggle_particle(0)
    w.delete_selected(False)
    w.select.setChecked(False)
    w.type_picker.setCurrentText('A')
    w.type_keep.click()
    assert w.model.remaining.tolist() == [2, 4]
    w.reset_particle_edits()
    assert w.model.remaining.tolist() == [0, 2, 4]
    w.seek(start - 1)
    assert w.model.remaining.tolist() == [0, 2, 4]
    w.distance_reference = 2
    w.distance_expression.setText('<= 0.5')
    w.distance_apply.click()
    assert w.model.remaining.tolist() == [2]
    w.type_reset.click()
    assert w.model.remaining.tolist() == [1, 2, 3]
    w.clear_distance_filter()
    assert w.model.remaining.tolist() == list(range(6))

    # Applying a slice first tiles the selected population. Replaying without
    # the slice restores all particles in every copy of the box.
    w.slice_width.setValue(2)
    w.slice_apply.click()
    w.repeat_counts[0].setValue(2)
    w.replicate_button.click()
    assert w.model.remaining.tolist() == [0, 1, 2, 3, 6, 7, 8, 9]
    w.slice_clear.click()
    assert len(w.model.remaining) == 12
    w.type_picker.setCurrentText('B')
    w.type_keep.click()
    w.reset_replication()
    assert w.model.remaining.tolist() == [1, 3, 5]

    observed = []
    analyze = native_window.frame_analysis

    def record(frame, options):
        observed.append(len(frame.positions))
        return analyze(frame, options)

    w.live_rdf.setChecked(True)
    with patch.object(native_window, 'frame_analysis', record):
        w.timeline.setValue(2)
        wait_for(app, lambda: w.live_task is None)
        assert observed == [3] and w.display_ids.tolist() == [1, 3, 5]
    w.live_rdf.setChecked(False)
    w.return_to_analysis()

    w.set_fraction('B', .3)
    w.reset_type_appearance('B')
    assert w.fractions['B'] == 1.
    w.show_bonds.setChecked(True)
    w.reset_bonds()
    assert not w.show_bonds.isChecked()
    w.interval.setCurrentIndex(1)
    assert w.frame_interval() == w.timer.interval() == 250
    w.restore()
    assert w.model.remaining.tolist() == list(range(6)) and not w.model.modifications
    assert w.model.repetitions == (1, 1, 1) and w.frame_interval() == 250
    w.interval.setCurrentIndex(0)
    w.seek(start)

def check_upload_and_replication(app, w, folder):
    path = folder / 'tilted.gsd'
    points = [[0, 0, 0], [.4, .1, 0], [1, .2, .2]]
    write_example(path, points, count=3, shapes=True, tilts=(.25, -.1, .2))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    enter = QDragEnterEvent(QPoint(4, 4), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    app.sendEvent(w.upload, enter)
    assert enter.isAccepted()
    drop = QDropEvent(QPointF(4, 4), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    app.sendEvent(w.upload, drop)
    assert drop.isAccepted() and w.model.trajectory.path == path
    assert w.unload_button.isVisible()

    raw = w.model.frame
    lattice = raw.box.to_matrix()
    axes = w.viewport.box_axes
    displayed = np.array([[axes.transform.GetElement(i, j) for j in range(3)] for i in range(3)])
    assert axes.actor.GetVisibility() and np.allclose(displayed, lattice / np.linalg.norm(lattice, axis=0))
    direction = axes.camera.GetDirectionOfProjection()
    camera = w.viewport.renderer.GetActiveCamera()
    camera.Azimuth(35)
    assert not np.allclose(axes.camera.GetDirectionOfProjection(), direction)
    assert np.allclose(axes.camera.GetDirectionOfProjection(), camera.GetDirectionOfProjection())

    w.calculate_rdf()
    assert w.model.rdf is not None
    for control, repeats in zip(w.repeat_counts, (2, 1, 3)):
        control.setValue(repeats)
    w.replicate_button.click()
    tiled = w.model.frame
    assert len(tiled.positions) == 18 and w.model.rdf is None
    assert np.allclose(tiled.box.to_matrix(), lattice * [2, 1, 3])
    assert np.allclose(tiled.positions[3] - tiled.positions[0], lattice[:, 2])
    assert np.array_equal(tiled.types, np.tile(raw.types, 6))
    assert np.array_equal(tiled.orientations, np.tile(raw.orientations, (6, 1)))
    w.calculate_rdf()
    assert w.model.rdf is not None
    w.replicate_button.click()
    assert w.model.frame is tiled

    w.step(1, automatic=True)
    assert w.display_index == 1 and len(w.display_frame.positions) == 18
    w.timeline.setValue(3)
    assert w.model.index == 2 and len(w.model.frame.positions) == 18
    for control in w.repeat_counts:
        control.setValue(1)
    w.replicate_button.click()
    assert np.allclose(w.model.frame.box.to_matrix(), lattice)
    assert len(w.model.frame.positions) == len(raw.positions)
    w.calculate_rdf()
    bonds = next(section for section in w.modification.findChildren(Section)
                 if section.header.text() == 'Bonds')
    for section in (w.unit, w.bod_section, w.modification, bonds):
        section.expand(True)
    w.unload_button.click()
    app.processEvents()
    assert w.model.trajectory is None and w.model.count == 0 and w.model.rdf is None
    assert w.upload.text() == 'Upload' and not w.unload_button.isVisible()
    assert not axes.actor.GetVisibility()
    assert not w.rdf_bins.isEnabled() and not w.sigma.isEnabled()
    assert not w.replicate_button.isEnabled() and not w.show_bonds.isEnabled()
    for section in (w.bod_section, bonds, w.unit, w.modification):
        assert section.header.isVisible() and section.header.isEnabled()
        assert section.header.isChecked() and not section.body.isHidden()
        section.header.click()
        assert not section.header.isChecked() and section.body.isHidden()
        section.header.click()
        assert section.header.isChecked() and not section.body.isHidden()
        section.header.click()
        assert section.body.isHidden()

    w.open_file(path)
    assert w.rdf_bins.isEnabled() and w.sigma.isEnabled()
    assert w.replicate_button.isEnabled() and w.show_bonds.isEnabled()
    assert w.type_picker.isEnabled() and not w.type_delete.isEnabled()
    assert all(section.body.isHidden() for section in (w.unit, w.bod_section, w.modification, bonds))
    w.unload_button.click()
    app.processEvents()

def check_chart_hover(app, chart):
    chart.parentWidget().parentWidget().expand(True)
    scroll = next(area for area in chart.window().findChildren(QScrollArea)
                  if area.widget() and area.widget().isAncestorOf(chart))
    scroll.ensureWidgetVisible(chart)
    app.processEvents()
    assert chart.isVisible() and chart.hasMouseTracking()
    default_view = chart.grab().toImage()
    axis = chart._plot_rect()
    start, span = chart._x_range()
    sample = int(np.argmin(chart.y[1:-1])) + 1
    local = QPointF(axis.left() + axis.width()*(chart.x[sample]-start)/span, axis.center().y())
    move = QMouseEvent(QEvent.MouseMove, local, chart.mapToGlobal(local),
                       Qt.NoButton, Qt.NoButton, Qt.NoModifier)
    app.sendEvent(chart, move)
    assert chart.hover_index == sample
    assert chart.grab().toImage() != default_view
    app.sendEvent(chart, QEvent(QEvent.Leave))
    assert chart.hover_index is None
    assert chart.grab().toImage() == default_view


def check_popup(app, w):
    QTest.mouseClick(w.appearance, Qt.LeftButton)
    app.processEvents()
    menu = w.appearance_menu
    assert menu.isVisible()
    popup = menu.frameGeometry()
    screen = w.appearance.screen().availableGeometry()
    assert screen.adjusted(-2, -2, 2, 2).contains(popup)
    anchor = w.appearance.mapToGlobal(QPoint(w.appearance.width(), w.appearance.height()))
    aligned_below = abs(popup.top() - anchor.y()) <= 4
    aligned_above = abs(popup.bottom() - (anchor.y() - w.appearance.height())) <= 4
    assert aligned_below or aligned_above, (popup, anchor)
    assert abs(popup.right()+1-anchor.x()) <= 4 or abs(popup.left()-screen.left()) <= 4
    assert w.ao.isVisible() and w.shapes.isVisible()
    menu.close()
    app.processEvents()

def run(app, destination):
    destination = Path(destination)
    report = {}
    diagnostic = sys.stderr is not None
    if diagnostic:
        faulthandler.dump_traceback_later(20, repeat=True)
    try:
        with TemporaryDirectory(prefix='ucryspy-check-') as path:
            check(app, Path(path), report)
    except Exception:
        report['error'] = traceback.format_exc()
    finally:
        if diagnostic:
            faulthandler.cancel_dump_traceback_later()
    destination.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return int('error' in report)


def run_runtime(destination):
    """Verify packaged scientific libraries without requiring a display server."""
    from .model import Workspace
    from .viewport import GlyphBatch, sphere_glyph_mesh
    from PySide6.QtCore import qVersion
    from vtkmodules.vtkCommonCore import vtkVersion
    report = {}
    try:
        assert np.fft.rfft(np.ones(8))[0] == 8
        with TemporaryDirectory(prefix='ucryspy-runtime-') as path:
            trajectory = Path(path) / 'fcc.gsd'
            write_example(trajectory, fcc_example().positions, count=2)
            model = Workspace()
            model.open(trajectory)
            try:
                model.seek(1)
                assert len(model.rdf_data(120, 1.8)[0]) == 120
                assert model.bod_data(0., .8, 0.)[1] == 256 * 12
                model.identify(0., .8, 12, 1.)
                model.bravais = True
                assert model.classify(.01, 1., 'NONE')[0] == 'CUBIC'
                assert model.reconstruct('', 12, .03, 2., .3)[0]['centering'] == 'F'
                assert model.determine_space_group(0, .03, 2.)['number'] == 225
            finally:
                model.trajectory.close()
        mesh = sphere_glyph_mesh()
        batch = GlyphBatch(mesh)
        batch.update([[0, 0, 0]], [[1, 0, 0, 0]], .2, [[255, 255, 255]], [3])
        assert batch.input.GetPointData().GetArray('particle_id').GetValue(0) == 3
        report.update(qt=qVersion(), vtk=vtkVersion.GetVTKVersion(), space_group=225, runtime='passed')
    except Exception:
        report['error'] = traceback.format_exc()
    Path(destination).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return int('error' in report)
