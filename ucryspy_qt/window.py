"""Native UCrysPy window with the established analysis and trajectory layout."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import csv
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from PySide6.QtCore import QPoint, QSettings, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QBoxLayout, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QMenu, QSizePolicy, QScrollArea, QSlider, QSpinBox,
                               QSplitter, QToolButton, QPushButton, QVBoxLayout, QWidget, QWidgetAction)

from ucryspy_web.trajectory import frame_analysis
from ucryspy_web.view import PALETTES, bond_cutoff_limit, default_particle_color, scene
from .model import Workspace
from .spatial import distance_condition, particle_distances
from .viewport import Viewport
from .widgets import CellDetails, LineChart, Section, TrajectoryUpload, caption


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('UCrysPy · Structural exploration and analysis')
        self.resize(1250, 780)
        self.setMinimumSize(550, 460)
        self.settings = QSettings('UCrysPy', 'Native')
        self.model = Workspace()
        self.theme = self.settings.value('theme', 'light')
        self.selected = set()
        self.measured_pair = []
        self.distance_reference = None
        self.type_colors = {}
        self.fractions = {}
        self.bond_color = '#64748b'
        self.selection_color = '#cf4d6f'
        self.display_index = 0
        self.display_frame = self.model.frame
        self.display_ids = self.model.ids
        self.live = False
        self.signature = None
        self.last_frame_time = None
        self.live_task = None
        self.live_key = None
        self.live_advance = None
        self.bod_original = None
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.step(1, automatic=True))
        self.poll = QTimer(self)
        self.poll.setInterval(15)
        self.poll.timeout.connect(self.collect_live)
        self.root = QWidget()
        self.setCentralWidget(self.root)
        self.outer = QVBoxLayout(self.root)
        self.outer.setSpacing(8)
        self.outer.setContentsMargins(10, 10, 10, 4)
        self.build_toolbar()
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(8)
        self.outer.addWidget(self.splitter, 1)
        self.build_sidebar()
        self.build_viewport()
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        stored = self.settings.value('analysis_width', 272, type=int)
        self.splitter.setSizes([stored, max(400, self.width()-stored)])
        self.splitter.splitterMoved.connect(lambda *_: self.settings.setValue('analysis_width', self.splitter.sizes()[0]))
        self.hint = caption()
        self.outer.addWidget(self.hint)
        self.set_theme(self.theme)
        self.rebuild_species()
        self.refresh_frame(reset=True)

    @staticmethod
    def set_value(widget, value):
        with QSignalBlocker(widget):
            widget.setValue(value)

    def number(self, rows, label, low, high, value, changed=None, decimals=None, step=None):
        widget = QDoubleSpinBox() if decimals is not None else QSpinBox()
        if decimals is not None:
            widget.setDecimals(decimals)
        widget.setRange(low, high)
        widget.setValue(value)
        if step is not None:
            widget.setSingleStep(step)
        widget.setKeyboardTracking(False)
        widget.setAccessibleName(label)
        if changed:
            widget.valueChanged.connect(changed)
        rows.addRow(label, widget)
        return widget

    def button(self, label, action, layout=None):
        button = QPushButton(label)
        button.clicked.connect(lambda *_: self.run(action))
        if layout is not None:
            layout.addWidget(button)
        return button

    def check(self, label, action, rows, checked=False):
        check = QCheckBox(label)
        check.setChecked(checked)
        check.toggled.connect(lambda *_: self.run(action))
        rows.addWidget(check)
        return check

    def run(self, action):
        try:
            action()
        except (ValueError, RuntimeError, OSError, IndexError, ArithmeticError) as error:
            self.stop()
            self.hint.setText(str(error))

    def form(self, layout):
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        layout.addLayout(form)
        return form

    def choice(self, layout, values, name):
        box = QComboBox()
        box.setAccessibleName(name)
        box.addItems(values)
        layout.addWidget(box)
        return box

    def build_toolbar(self):
        card = QFrame()
        card.setObjectName('Card')
        bar = QGridLayout(card)
        bar.setContentsMargins(10, 5, 10, 5)
        bar.setHorizontalSpacing(5)
        logo = QPixmap(str(Path(__file__).with_name('U_logo.png')))
        brand = QLabel('UCrysPy')
        if not logo.isNull():
            logo_item = QLabel()
            logo_item.setPixmap(logo.scaled(42, 42, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            icon = QIcon(logo)
            QApplication.instance().setWindowIcon(icon)
            self.setWindowIcon(icon)
            brand_widget = QWidget()
            badge = QHBoxLayout(brand_widget)
            badge.setContentsMargins(0, 0, 9, 0)
            badge.setSpacing(4)
            badge.addWidget(logo_item)
            badge.addWidget(brand)
        else:
            brand_widget = brand
        brand.setObjectName('Brand')
        bar.addWidget(brand_widget, 0, 0)
        bar.addWidget(caption('Trajectory'), 0, 1)
        upload_row = QWidget()
        controls = QHBoxLayout(upload_row)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(4)
        self.upload = TrajectoryUpload()
        self.upload.clicked.connect(lambda: self.run(self.open_dialog))
        self.upload.file_dropped.connect(lambda path: self.run(lambda: self.open_file(path)))
        self.upload.setToolTip('Click to upload or drop a GSD or POS trajectory here')
        controls.addWidget(self.upload, 1)
        self.unload_button = self.button('×', self.unload_file, controls)
        self.unload_button.setAccessibleName('Unload trajectory')
        self.unload_button.setToolTip('Unload trajectory and clear its analysis')
        self.unload_button.setFixedWidth(30)
        self.unload_button.hide()
        bar.addWidget(upload_row, 0, 2)
        bar.addWidget(caption('Frame'), 0, 3)
        self.frame_number = QSpinBox()
        self.frame_number.setAccessibleName('Frame number')
        self.frame_number.setRange(1, 1)
        self.frame_number.setKeyboardTracking(False)
        self.frame_number.valueChanged.connect(lambda x: self.run(lambda: self.seek(x-1, live=self.live)))
        bar.addWidget(self.frame_number, 0, 4)
        self.total = caption('/ 1')
        bar.addWidget(self.total, 0, 5)
        bar.addWidget(caption('Species'), 0, 6)
        self.species = QComboBox()
        self.species.setAccessibleName('Species types')
        self.species.currentIndexChanged.connect(lambda *_: self.run(self.change_species))
        bar.addWidget(self.species, 0, 7)
        bar.addWidget(caption('View'), 0, 8)
        self.view_mode = QComboBox()
        self.view_mode.setAccessibleName('View')
        self.view_mode.currentIndexChanged.connect(lambda *_: self.run(self.change_analysis_view))
        bar.addWidget(self.view_mode, 0, 9)
        self.sites = caption('256 active sites')
        bar.addWidget(self.sites, 0, 10)
        self.theme_button = self.button('Dark mode', self.toggle_theme)
        bar.addWidget(self.theme_button, 0, 11)
        bar.setColumnStretch(2, 2)
        bar.setColumnStretch(7, 1)
        bar.setColumnStretch(9, 2)
        self.toolbar = bar
        self.toolbar_items = [bar.itemAtPosition(0, i).widget() for i in range(12)]
        self.toolbar_compact = False
        self.outer.addWidget(card)

    def build_sidebar(self):
        card = QFrame()
        card.setObjectName('Card')
        card.setMinimumWidth(218)
        column = QVBoxLayout(card)
        title = QLabel('Analysis controls')
        title.setObjectName('Heading')
        column.addWidget(title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        column.addWidget(scroll)
        content = QWidget()
        sections = QVBoxLayout(content)
        sections.setContentsMargins(0, 0, 4, 0)
        sections.setSpacing(4)
        scroll.setWidget(content)
        self.splitter.addWidget(card)

        self.unit = Section('Unit cell detection (UCrysPy)')
        sections.addWidget(self.unit)
        self.build_cell_controls(self.unit.rows)
        self.modification = Section('Modification')
        sections.addWidget(self.modification)
        mod = self.modification.rows
        self.species_panel = self.subsection(mod, 'Volume fraction').rows

        bonds = self.subsection(mod, 'Bonds').rows
        self.show_bonds = self.check('Show bonds', self.render, bonds)
        form = self.form(bonds)
        self.bond_cutoff = self.number(form, 'Bond cutoff distance', 0, 1e7, .8,
                                       lambda *_: self.run(self.render), 5)
        self.bond_button = self.button('Bond color', self.choose_bond_color, bonds)
        self.button('Reset bonds', self.reset_bonds, bonds)

        particles = self.subsection(mod, 'Select particles').rows
        self.select = self.check('Enable particle picking', self.change_selection_mode, particles)
        self.button('Reset particle edits', self.reset_particle_edits, particles)

        types = self.subsection(mod, 'Select particles by type')
        self.type_picker = self.choice(types.rows, ['Choose particle type'], 'Particle type to select')
        self.type_picker.currentIndexChanged.connect(lambda *_: self.run(self.preview_particle_type))
        self.type_delete = self.button('Delete selected', lambda: self.commit_particle_type(False), types.rows)
        self.type_keep = self.button('Delete other than selected', lambda: self.commit_particle_type(True), types.rows)
        self.type_reset = self.button('Reset type selection', self.reset_particle_types, types.rows)
        replication = self.subsection(mod, 'Replicate simulation box')
        row = QHBoxLayout()
        replication.rows.addLayout(row)
        self.repeat_counts = []
        for axis in 'XYZ':
            row.addWidget(QLabel(axis))
            count = QSpinBox()
            count.setRange(1, 2_147_483_647)
            count.setAccessibleName(f'{axis} repeat count')
            count.setKeyboardTracking(False)
            count.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            count.setMinimumWidth(40)
            self.repeat_counts.append(count)
            row.addWidget(count, 1)
        self.replicate_button = self.button('Apply replication', self.apply_replication, replication.rows)
        self.button('Reset replication', self.reset_replication, replication.rows)
        self.build_spatial_controls(mod)
        self.button('Reset all modifications', self.restore, mod)
        live = Section('Live analysis')
        sections.addWidget(live)
        self.live_rdf = self.check('Live RDF', self.update_live, live.rows)
        form = self.form(live.rows)
        self.live_max = self.number(form, 'Live RDF maximum radius', .00001, 1e7, 1.8, self.update_live, 5)
        self.live_bod = self.check('Live BOD', self.update_live, live.rows)
        form = self.form(live.rows)
        self.live_low = self.number(form, 'Live BOD inner radius', .0, 1e7, 0., self.update_live, 5)
        self.live_high = self.number(form, 'Live BOD outer radius', .00001, 1e7, .8, self.update_live, 5)
        self.live_sigma = self.number(form, 'Live BOD Gaussian filter σ (°)', 0., 180., 0., self.update_live, 2, .5)
        sections.addStretch()

    def subsection(self, layout, title, expanded=False):
        section = Section(title, expanded)
        layout.addWidget(section)
        return section

    def build_spatial_controls(self, layout):
        rows = self.subsection(layout, 'Measure particle distance').rows
        self.measure_pick = self.check('Pick two particles', lambda: self.change_picker(self.measure_pick), rows)
        self.measure_note = caption('Pick two particles in the viewport.')
        rows.addWidget(self.measure_note)
        self.button('Reset measurement', self.clear_measurement, rows)

        rows = self.subsection(layout, 'Slice simulation box').rows
        form = self.form(rows)
        self.slice_axis = QComboBox()
        self.slice_axis.addItems(['X', 'Y', 'Z'])
        self.slice_axis.setAccessibleName('Slice normal axis')
        form.addRow('Normal axis', self.slice_axis)
        self.slice_offset = self.number(form, 'Offset from box center', -1e7, 1e7, 0., decimals=6)
        self.slice_width = self.number(form, 'Slice width', .000001, 1e7, 1., decimals=6)
        self.slice_apply = self.button('Apply slice', self.apply_slice, rows)
        self.slice_clear = self.button('Reset slice', self.clear_slice, rows)

        rows = self.subsection(layout, 'Filter by particle distance').rows
        self.distance_pick = self.check('Pick reference particle', lambda: self.change_picker(self.distance_pick), rows)
        self.reference_note = caption('Pick a reference particle in the viewport.')
        rows.addWidget(self.reference_note)
        self.distance_expression = QLineEdit()
        self.distance_expression.setAccessibleName('Distance condition')
        self.distance_expression.setPlaceholderText('e.g. 0.5 <= dist < 2')
        self.distance_expression.returnPressed.connect(lambda: self.run(self.apply_distance_filter))
        rows.addWidget(self.distance_expression)
        self.distance_apply = self.button('Apply distance filter', self.apply_distance_filter, rows)
        self.button('Reset distance filter', self.clear_distance_filter, rows)

    @property
    def picking_particles(self):
        return any(control.isChecked() for control in (self.select, self.measure_pick, self.distance_pick))

    def build_cell_controls(self, layout):
        rows = self.subsection(layout, 'Radial distribution & shell', True).rows
        form = self.form(rows)
        self.rdf_bins = self.number(form, 'RDF bins', 10, 5000, 120, self.invalidate_rdf)
        self.rdf_max = self.number(form, 'RDF maximum radius', .00001, 1e7, 1.8, self.invalidate_rdf, 5)
        self.button('Calculate RDF', self.calculate_rdf, rows)
        self.rdf_chart = LineChart(hover=True)
        rows.addWidget(self.rdf_chart)
        self.rdf_chart.hide()
        self.inner = self.number(form, 'Inner shell radius', 0., 1e7, 0., self.invalidate_shell, 5)
        self.outer_radius = self.number(form, 'Outer shell radius', .00001, 1e7, .8, self.invalidate_shell, 5)

        self.partial_rdf_section = self.subsection(layout, 'Partial RDF')
        rows = self.partial_rdf_section.rows
        form = self.form(rows)
        self.partial_types = (QComboBox(), QComboBox())
        for label, combo in zip(('First type (A)', 'Second type (B)'), self.partial_types):
            combo.setAccessibleName(label)
            combo.currentIndexChanged.connect(self.invalidate_partial_rdf)
            form.addRow(label, combo)
        self.partial_rdf_button = self.button('Calculate partial RDF', self.calculate_partial_rdf, rows)
        self.partial_pair = self.choice(rows, [], 'RDF pair')
        self.partial_pair.currentIndexChanged.connect(self.show_partial_rdf)
        self.partial_chart = LineChart(hover=True)
        rows.addWidget(self.partial_chart)
        self.partial_rdf_section.hide()

        self.bod_section = self.subsection(layout, 'Bond-order diagram')
        for section in (self.unit, self.bod_section):
            section.header.toggled.connect(lambda *_: QTimer.singleShot(0, self.refresh_bod_for_view))
        rows = self.bod_section.rows
        form = self.form(rows)
        self.sigma = self.number(form, 'Gaussian filter σ (degrees)', 0., 180., 0., self.redraw_bod, 2, .5)
        self.button('Plot bond directions', self.calculate_bod, rows)
        self.bod_note = caption()
        rows.addWidget(self.bod_note)
        self.bod_view = Viewport()
        self.bod_view.setMinimumHeight(175)
        rows.addWidget(self.bod_view)
        self.bod_view.hide()

        rows = self.subsection(layout, 'Bond clustering & elbow curve').rows
        form = self.form(rows)
        self.k0 = self.number(form, 'Elbow sweep start', 2, 200, 4, self.invalidate_elbow)
        self.k1 = self.number(form, 'Elbow sweep end (inclusive)', 2, 200, 14, self.invalidate_elbow)
        self.button('Calculate elbow curve: K-Means', self.calculate_elbow, rows)
        self.elbow_chart = LineChart('Clusters', 'Inertia', hover=True)
        rows.addWidget(self.elbow_chart)
        self.elbow_chart.hide()

        rows = self.subsection(layout, 'Local environments', True).rows
        form = self.form(rows)
        self.clusters = self.number(form, 'Number of bond clusters', 4, 200, 12, self.invalidate_environment)
        self.match = self.number(form, 'Environment match fraction', .01, 1., 1.,
                                 self.invalidate_environment, 2, .05)
        self.button('Identify environments', self.identify_environments, rows)
        self.environment_group = self.choice(rows, [], 'Particles with identical environment')
        self.environment_note = caption()
        rows.addWidget(self.environment_note)
        self.bravais = self.button('Bravais lattice', self.confirm_bravais, rows)
        self.non_bravais = self.button('Non-Bravais lattice', self.refine_environment, rows)
        self.export_csv = self.button('Download isolated coordinates', self.save_coordinates, rows)
        self.environment_widgets = (self.environment_group, self.environment_note, self.bravais,
                                    self.non_bravais, self.export_csv)

        self.global_sym = self.subsection(layout, 'Global symmetry', True)
        form = self.form(self.global_sym.rows)
        self.distance = self.number(form, 'Symmetry distance tolerance', .00001, 1e7, .01, self.invalidate_symmetry, 5)
        self.angle = self.number(form, 'Symmetry angle tolerance (°)', .00001, 60., 1., self.invalidate_symmetry, 5)
        self.fallback = self.choice(self.global_sym.rows, ['NONE','CUBIC','HEXAGONAL','RHOMBOHEDRAL',
                                     'TETRAGONAL','ORTHORHOMBIC','MONOCLINIC','TRICLINIC'], 'If rotations are inconclusive')
        self.fallback.currentIndexChanged.connect(self.invalidate_symmetry)
        self.button('Accept Bravais subset and detect class', self.detect_class, self.global_sym.rows)
        self.symmetry_note = caption()
        self.global_sym.rows.addWidget(self.symmetry_note)

        self.reconstruction = self.subsection(layout, 'Unit-cell reconstruction', True)
        rows = self.reconstruction.rows
        form = self.form(rows)
        self.reference = QLineEdit()
        self.reference.setPlaceholderText('Blank for sites nearest the center')
        self.reference.textChanged.connect(self.invalidate_cells)
        form.addRow('Reference particle ID', self.reference)
        self.trials = self.number(form, 'Maximum central references', 1, 256, 12, self.invalidate_cells)
        self.site_distance = self.number(form, 'Site distance tolerance', .00001, 1e7, .03, self.invalidate_cells, 5)
        self.site_angle = self.number(form, 'Site angle tolerance (°)', .00001, 60., 2., self.invalidate_cells, 5)
        self.hull_growth = self.number(form, 'Fractional hull volume increase', 0., 100., .3, self.invalidate_cells, 3, .05)
        self.search_button = self.button('Search candidate cells', self.search_cells, rows)
        self.result = caption()
        rows.addWidget(self.result)

    def build_viewport(self):
        card = QFrame()
        card.setObjectName('Card')
        card.setMinimumWidth(310)
        self.splitter.addWidget(card)
        self.view_column = QVBoxLayout(card)
        self.view_column.setContentsMargins(7, 5, 7, 5)
        header = QHBoxLayout()
        title = QLabel('Simulation viewport')
        title.setObjectName('Heading')
        header.addWidget(title)
        header.addStretch()
        header.addWidget(caption('Drag to orbit · Scroll to zoom'))
        self.appearance = QToolButton(text='Appearance ▾')
        self.appearance.setAccessibleName('Appearance')
        self.appearance.clicked.connect(self.show_appearance)
        menu = self.appearance_menu = QMenu(self.appearance)
        action = QWidgetAction(menu)
        options = QWidget()
        options_layout = QVBoxLayout(options)
        self.shapes = self.check('Show particle shapes', self.render, options_layout, True)
        form = self.form(options_layout)
        self.opacity = self.number(form, 'Hull opacity', 0., .85, .18, self.render, 2, .05)
        self.ao = self.number(form, 'Ambient occlusion', 0., 1., 0., self.render, 2, .05)
        self.live_ao = self.check('Ambient occlusion during playback', self.render, options_layout)
        action.setDefaultWidget(options)
        menu.addAction(action)
        header.addWidget(self.appearance)
        self.button('Save image', self.save_image, header)
        self.view_column.addLayout(header)

        self.pick_bar = QWidget()
        pick = QHBoxLayout(self.pick_bar)
        pick.setContentsMargins(0, 0, 0, 0)
        self.pick_note = caption('0 selected')
        pick.addWidget(self.pick_note)
        self.button('Color', self.pick_color_dialog, pick)
        self.apply_selected = self.button('Color selected', self.color_selected, pick)
        self.remove_selected = self.button('Delete selected', lambda: self.delete_selected(False), pick)
        self.keep_selected = self.button('Delete all except selected', lambda: self.delete_selected(True), pick)
        self.view_column.addWidget(self.pick_bar)
        self.pick_bar.hide()

        self.view_scroll = QScrollArea()
        self.view_scroll.setWidgetResizable(True)
        view_content = QWidget()
        view_stack = QVBoxLayout(view_content)
        view_stack.setContentsMargins(0, 0, 0, 0)
        view_stack.setSpacing(3)
        self.view_scroll.setWidget(view_content)
        self.view_scroll.viewport().installEventFilter(self)
        self.view_column.addWidget(self.view_scroll, 1)
        self.viewport = Viewport(show_axes=True)
        self.viewport.setMinimumHeight(250)
        self.viewport.picked.connect(self.pick_particle)
        self.viewport.rotated.connect(self.follow_bod)
        view_stack.addWidget(self.viewport, 1)

        self.transport = QWidget()
        playback = QHBoxLayout()
        playback.setContentsMargins(0, 0, 0, 0)
        self.play_button = self.button('Play (Space)', self.toggle_play, playback)
        self.previous = self.button('◀', lambda: self.step(-1), playback)
        self.next = self.button('▶', lambda: self.step(1), playback)
        self.timeline = QSlider(Qt.Horizontal)
        self.timeline.setAccessibleName('Trajectory frame')
        self.timeline.setRange(1, 1)
        self.timeline.setTracking(False)
        self.timeline.valueChanged.connect(lambda x: self.run(lambda: self.seek(x-1, live=True)))
        playback.addWidget(self.timeline, 1)
        self.more_transport = QWidget()
        more = QHBoxLayout(self.more_transport)
        more.setContentsMargins(0, 0, 0, 0)
        self.interval = self.choice(more, ['100 ms','250 ms','500 ms','900 ms'], 'Frame interval')
        self.timer.setInterval(self.frame_interval())
        self.interval.currentIndexChanged.connect(lambda *_: self.timer.setInterval(self.frame_interval()))
        self.button('Zoom +', lambda: self.viewport.zoom(1.25), more)
        self.button('Zoom −', lambda: self.viewport.zoom(.8), more)
        self.button('Reset', self.viewport.reset_camera, more)
        self.return_button = self.button('Return to analysis', self.return_to_analysis, more)
        self.transport_row = playback
        self.transport_stack = QVBoxLayout()
        self.transport_stack.setSpacing(2)
        self.transport.setLayout(self.transport_stack)
        self.transport_stack.addLayout(playback)
        playback.addWidget(self.more_transport)
        view_stack.addWidget(self.transport)
        self.frame_status = caption()
        view_stack.addWidget(self.frame_status)
        self.chart_area = QWidget()
        charts = self.charts = QBoxLayout(QBoxLayout.LeftToRight, self.chart_area)
        charts.setContentsMargins(0, 0, 0, 0)
        self.live_rdf_panel = QWidget()
        rdf_layout = QVBoxLayout(self.live_rdf_panel)
        self.live_rdf_title = caption('Radial distribution')
        rdf_layout.addWidget(self.live_rdf_title)
        self.live_rdf_chart = LineChart()
        rdf_layout.addWidget(self.live_rdf_chart)
        charts.addWidget(self.live_rdf_panel)
        self.live_bod_panel = QWidget()
        bod_layout = QVBoxLayout(self.live_bod_panel)
        self.live_bod_title = caption('Bond-order diagram')
        bod_layout.addWidget(self.live_bod_title)
        self.live_bod_view = Viewport()
        self.live_bod_view.setMinimumHeight(125)
        bod_policy = self.live_bod_view.sizePolicy()
        bod_policy.setRetainSizeWhenHidden(True)
        self.live_bod_view.setSizePolicy(bod_policy)
        self.live_bod_view.hide()
        bod_layout.addWidget(self.live_bod_view)
        charts.addWidget(self.live_bod_panel)
        view_stack.addWidget(self.chart_area)
        self.chart_area.hide()

        self.cell_bar = QWidget()
        cell_layout = QVBoxLayout(self.cell_bar)
        cell_layout.setContentsMargins(0, 0, 0, 0)
        self.cell_actions = QBoxLayout(QBoxLayout.LeftToRight)
        cell_layout.addLayout(self.cell_actions)
        self.cell_choice = self.choice(self.cell_actions, [], 'Candidate triplet')
        self.cell_choice.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.cell_choice.currentIndexChanged.connect(lambda *_: self.run(lambda: self.render(reset=True)))
        self.direction_caption = caption('Candidate lattice directions')
        self.cell_actions.addWidget(self.direction_caption, 1)
        self.cell_actions.addStretch()
        self.space_button = self.button('Determine space group and basis', self.determine_space, self.cell_actions)
        self.save_cell_button = self.button('Download cell and site IDs', self.save_cell, self.cell_actions)
        self.cell_details = CellDetails()
        cell_layout.addWidget(self.cell_details)
        self.view_column.addWidget(self.cell_bar)
        self.cell_bar.hide()

    def show_appearance(self):
        menu = self.appearance_menu
        menu.ensurePolished()
        size = menu.sizeHint()
        button = self.appearance
        screen = button.screen().availableGeometry()
        below = button.mapToGlobal(QPoint(button.width(), button.height()))
        above = button.mapToGlobal(QPoint(0, 0)).y() - size.height()
        x = min(max(below.x()-size.width(), screen.left()), max(screen.left(), screen.right()+1-size.width()))
        y = below.y() if below.y()+size.height() <= screen.bottom()+1 else max(screen.top(), above)
        menu.popup(QPoint(x, y))

    def keyPressEvent(self, event):
        key = event.key()
        if event.modifiers() == Qt.NoModifier and self.model.count > 1 and not self.picking_particles:
            action = {Qt.Key_Space: self.toggle_play, Qt.Key_Left: lambda: self.step(-1),
                      Qt.Key_Right: lambda: self.step(1), Qt.Key_Escape: self.return_to_analysis}.get(key)
            if action is not None:
                self.run(action)
                event.accept()
                return
        super().keyPressEvent(event)

    def rebuild_species(self):
        frame = self.model.frame
        if self.signature == tuple(frame.names):
            return
        self.signature = tuple(frame.names)
        with QSignalBlocker(self.species):
            self.species.clear()
            self.species.addItems(['All types', *frame.names])
            self.species.setCurrentText(self.model.species or 'All types')
        self.fraction_controls = {}
        while self.species_panel.count():
            item = self.species_panel.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for index, name in enumerate(frame.names):
            section = QWidget()
            segment = QVBoxLayout(section)
            segment.setContentsMargins(0, 1, 0, 4)
            form = self.form(segment)
            self.fractions.setdefault(name, 1.)
            self.type_colors.setdefault(name, default_particle_color(frame.shapes, index))
            self.fraction_controls[name] = self.number(
                form, f'{name} · volume fraction', .001, 1., self.fractions[name],
                lambda value, key=name: self.set_fraction(key, value), 3, .05
            )
            self.button(f'{name} · color', lambda key=name: self.choose_type_color(key), segment)
            self.button('Apply to all', lambda key=name: self.apply_type_color(key), segment)
            self.button(f'Reset {name} appearance', lambda key=name: self.reset_type_appearance(key), segment)
            self.species_panel.addWidget(section)

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open simulation trajectory', '', 'Trajectory (*.gsd *.pos)')
        if path:
            self.open_file(path)

    def open_file(self, path):
        self.model.open(path)
        self.reset_file_controls()

    def unload_file(self):
        self.model.unload()
        self.reset_file_controls()

    def reset_file_controls(self):
        self.stop()
        self.discard_live()
        self.live_rdf_chart.update_data()
        self.live_bod_view.hide()
        self.live = False
        self.selected.clear()
        self.signature = None
        self.type_colors.clear()
        self.fractions.clear()
        for control in (self.select, self.measure_pick, self.distance_pick):
            with QSignalBlocker(control):
                control.setChecked(False)
        self.clear_spatial_picks()
        self.distance_expression.clear()
        self.reset_slice_controls()
        self.reset_bonds(redraw=False)
        self.selection_color = '#cf4d6f'
        self.update_pick_bar()
        self.hint.clear()
        self.cell_details.expand(False)
        for count in self.repeat_counts:
            self.set_value(count, 1)
        trajectory = self.model.trajectory
        self.unload_button.setVisible(trajectory is not None)
        self.upload.setText(trajectory.path.name if trajectory else 'Upload')
        self.upload.setToolTip(str(trajectory.path) if trajectory else
                               'Click to upload or drop a GSD or POS trajectory here')
        self.display_index, self.display_frame = self.model.index, self.model.frame
        has_frame = bool(self.model.count)
        self.unit.set_controls_enabled(has_frame)
        self.modification.set_controls_enabled(has_frame)
        if has_frame:
            box = self.model.frame.box
            radius = min(box.Lx, box.Ly, box.Lz) * .45
            self.set_value(self.rdf_max, radius)
            self.set_value(self.live_max, min(radius, bond_cutoff_limit(box)))
        self.refresh_frame(reset=True)

    def apply_replication(self):
        repetitions = tuple(count.value() for count in self.repeat_counts)
        if repetitions == self.model.repetitions or not self.model.count:
            return
        self.model.set_repetitions(self.display_index, repetitions)
        self.clear_spatial_picks()
        self.finish_modification(reset_camera=True)

    def reset_replication(self):
        for count in self.repeat_counts:
            self.set_value(count, 1)
        self.apply_replication()

    def finish_modification(self, *, reset_camera=False):
        self.stop()
        self.discard_live()
        self.live_rdf_chart.update_data()
        self.live_bod_view.hide()
        self.live = False
        self.selected.clear()
        self.display_index, self.display_frame = self.model.index, self.model.frame
        self.update_pick_bar()
        self.update_spatial_notes()
        self.hint.clear()
        self.refresh_frame(reset=reset_camera)

    def edit_population(self, group, action=None, *arguments, renamed_group=None):
        self.model.edit(group, action, *arguments, index=self.display_index, renamed_group=renamed_group)
        self.finish_modification()

    def preview_particle_type(self):
        if self.type_picker.currentIndex() > 0:
            self.edit_population('type_preview', 'keep_type', self.type_picker.currentText())
        else:
            self.edit_population('type_preview')

    def commit_particle_type(self, keep):
        if self.type_picker.currentIndex() > 0:
            self.edit_population('type_preview', 'keep_type' if keep else 'delete_type',
                                 self.type_picker.currentText(), renamed_group='type')

    def reset_particle_types(self):
        self.model.reset_types(self.display_index)
        self.finish_modification()

    def sync_population_controls(self):
        model = self.model
        preview = next((edit.arguments[0] for edit in model.modifications if edit.group == 'type_preview'), None)
        with QSignalBlocker(self.type_picker):
            labels = ['Choose particle type', *model.frame.names]
            if [self.type_picker.itemText(i) for i in range(self.type_picker.count())] != labels:
                self.type_picker.clear()
                self.type_picker.addItems(labels)
            self.type_picker.setCurrentIndex(max(0, self.type_picker.findText(preview)) if preview else 0)
        self.type_delete.setEnabled(preview is not None)
        self.type_keep.setEnabled(preview is not None)

        available = [model.frame.names[i] for i in np.unique(model.frame.types[model.remaining])]
        for index, combo in enumerate(self.partial_types):
            if [combo.itemText(i) for i in range(combo.count())] != available:
                with QSignalBlocker(combo):
                    last = combo.currentText()
                    combo.clear()
                    combo.addItems(available)
                    selected = available.index(last) if last in available else index
                    combo.setCurrentIndex(selected if selected < len(available) else -1)
        self.partial_rdf_section.setVisible(len(available) >= 2)

    def mark_frame(self):
        number = self.display_index + 1 if self.model.count else 0
        with QSignalBlocker(self.frame_number), QSignalBlocker(self.timeline):
            first = int(self.model.count > 0)
            self.frame_number.setRange(first, self.model.count)
            self.timeline.setRange(first, self.model.count)
            self.frame_number.setValue(number)
            self.timeline.setValue(number)
        self.frame_number.setEnabled(self.model.count > 1)
        self.total.setText(f'/ {self.model.count}')
        self.previous.setEnabled(number > 1)
        self.next.setEnabled(number < self.model.count)
        self.return_button.setEnabled(self.live)
        self.transport.setVisible(self.model.count > 1 and not self.picking_particles)
        self.frame_status.setVisible(self.transport.isVisible())
        if self.model.count > 1:
            self.frame_status.setText(f'Frame {number} / {self.model.count}')

    def refresh_frame(self, reset=False):
        self.rebuild_species()
        self.sync_population_controls()
        if self.display_index == self.model.index:
            self.display_frame, self.display_ids = self.model.frame, self.model.ids
        self.mark_frame()
        self.refresh_analysis()
        self.render(reset=reset)
        self.update_live()

    def seek(self, index, *, live=False):
        self.stop()
        if index != self.model.index:
            self.clear_spatial_picks()
        self.model.seek(index)
        self.display_index, self.display_frame = index, self.model.frame
        self.selected.clear()
        self.live = live and not self.picking_particles
        self.refresh_frame()

    def frame_interval(self):
        return int(self.interval.currentText().split()[0])

    def toggle_play(self):
        if self.model.count < 2 or self.picking_particles:
            return
        if self.timer.isActive():
            self.stop()
            return
        self.clear_spatial_picks()
        self.live = True
        self.last_frame_time = None
        self.timer.start(self.frame_interval())
        self.play_button.setText('Pause (Space)')
        self.step(1, automatic=True, restart=True)
        self.update_live()

    def stop(self):
        self.timer.stop()
        self.play_button.setText('Play (Space)')
        if self.live_advance is not None:
            self.discard_live()

    def step(self, delta, automatic=False, restart=False):
        if self.model.count < 2 or self.picking_particles:
            return
        if automatic and self.live_task is not None:
            return
        index = self.display_index + delta
        if restart and (not self.previous.isEnabled() or index >= self.model.count):
            index = 0
        if not 0 <= index < self.model.count:
            self.stop()
            return
        if not automatic:
            self.seek(index, live=True)
            return
        try:
            frame, ids = self.model.playback_population(index)
            options = self.live_options()
            if options:
                self.schedule_live(index, frame, ids, options, advance=True)
            else:
                self.present_live_frame(index, frame, ids)
        except (ValueError, RuntimeError, OSError) as error:
            self.stop()
            self.hint.setText(str(error))

    def present_live_frame(self, index, frame, ids):
        self.display_index, self.display_frame, self.display_ids = index, frame, ids
        self.mark_frame()
        self.render()
        now = perf_counter()
        if self.last_frame_time is not None:
            self.frame_status.setText(self.frame_status.text() +
                                      f' · {(now-self.last_frame_time)*1000:.0f} ms/frame')
        self.last_frame_time = now
        if index == self.model.count - 1:
            self.stop()

    def return_to_analysis(self):
        if self.live:
            self.stop()
            self.live = False
            self.display_index, self.display_frame = self.model.index, self.model.frame
            self.refresh_frame()

    def live_options(self):
        options = {}
        if self.live_rdf.isChecked():
            options['rdf'] = dict(bins=self.rdf_bins.value(), r_max=self.live_max.value())
        if self.live_bod.isChecked():
            options['bod'] = dict(shell=(self.live_low.value(), self.live_high.value()), sigma=self.live_sigma.value())
        return options

    def update_live(self, *_):
        self.live_rdf.setEnabled(self.model.count > 1)
        self.live_bod.setEnabled(self.model.count > 1)
        self.live_max.setEnabled(self.live_rdf.isChecked())
        for control in (self.live_low, self.live_high, self.live_sigma):
            control.setEnabled(self.live_bod.isChecked())
        options = self.live_options() if self.live else {}
        self.chart_area.setVisible(bool(options))
        self.live_rdf_panel.setVisible('rdf' in options)
        self.live_bod_panel.setVisible('bod' in options)
        # One chart sits below the regular full-height view, under scroll.
        min_height = max(250, self.view_scroll.viewport().height()-105) if len(options) == 1 else 250
        self.viewport.setMinimumHeight(min_height)
        if not options:
            self.discard_live()
            return
        index = self.live_advance[0] if self.live_advance else self.display_index
        if self.live_key == (index, options):
            return
        if not self.live_rdf_chart.x.size:
            self.live_rdf_title.setText('Radial distribution')
        if self.live_bod_view.isHidden():
            self.live_bod_title.setText('Bond-order diagram · Calculating…')
        self.schedule_live(self.display_index, self.display_frame, self.display_ids, options)

    def discard_live(self):
        if self.live_task is not None:
            self.live_task.cancel()
        self.live_task = self.live_key = self.live_advance = None
        self.poll.stop()

    def schedule_live(self, index, frame, ids, options, *, advance=False):
        self.discard_live()
        self.live_key = (index, options)
        self.live_advance = (index, frame, ids) if advance else None
        working_frame = frame if len(ids) == len(frame.positions) else replace(frame, positions=frame.positions[ids])
        self.live_task = self.pool.submit(frame_analysis, working_frame, options)
        self.poll.start()

    def collect_live(self):
        if self.live_task is None or not self.live_task.done():
            return
        self.poll.stop()
        task, self.live_task = self.live_task, None
        advance, self.live_advance = self.live_advance, None
        try:
            result = task.result()
        except Exception as error:
            self.live_key = None
            self.stop()
            self.hint.setText(str(error))
            return
        if advance is not None:
            self.present_live_frame(*advance)
        self.present_live_plots(result)

    def present_live_plots(self, result):
        label = f'Frame {self.display_index+1}'
        if 'rdf' in result:
            rdf = result['rdf']
            self.live_rdf_title.setText(f'Radial distribution · {label}')
            self.live_rdf_chart.update_data(rdf.get('r', ()), rdf.get('g', ()), rdf.get('error', ''))
        if 'bod' in result:
            bod = result['bod']
            if 'error' in bod:
                self.live_bod_title.setText(f"{label} · {bod['error']}")
                self.live_bod_view.hide()
            else:
                self.live_bod_title.setText(f"Bond-order diagram · {label} · {bod['count']:,} bonds")
                self.live_bod_view.sphere(bod['intensity'], initialize=not hasattr(self.live_bod_view, 'sphere_data'))
                self.live_bod_view.show()
                self.live_bod_view.follow(self.viewport)

    def change_analysis_view(self):
        self.render(reset=True)
        self.refresh_bod_for_view()

    def render(self, *_, reset=False):
        self.sync_result_controls()
        mode = self.view_mode.currentText()
        model = self.model
        if not self.viewport.initialized:
            reset = True
        simulation = self.display_frame if self.live else model.frame
        visible_count = None
        self.viewport.set_box_axes(simulation.box if len(simulation.positions) else None)
        if not len(simulation.positions):
            self.viewport.clear()
            self.viewport.draw()
        elif self.live or mode in ('Active population', 'Particle selection', ''):
            frame = self.display_frame if self.live else model.frame
            ids = self.display_ids if self.live else model.ids
            if len(ids) != len(frame.positions):
                visible_count = len(ids)
            highlighted = self.selected
            if self.measure_pick.isChecked():
                highlighted = self.measured_pair
            elif self.distance_pick.isChecked() and self.distance_reference is not None:
                highlighted = {self.distance_reference}
            elif not self.live and not self.picking_particles and self.type_picker.currentIndex() > 0:
                highlighted = set(ids)
            self.viewport.particles(frame, ids, palette=self.palette, shapes=self.shapes.isChecked(),
                                    fractions=self.fractions, colors=self.type_colors, overrides=model.colors,
                                    selected=highlighted, cutoff=self.bond_cutoff.value() if self.show_bonds.isChecked() else None,
                                    repetitions=model.repetitions, bond_color=self.bond_color,
                                    ambient_occlusion=self.ao.value()
                                    if not self.live or self.live_ao.isChecked() else 0)
        elif mode == 'Bond polyhedron' and model.symmetry:
            _, faces, vectors = model.symmetry
            i = self.cell_choice.currentIndex()
            self.viewport.analysis_scene(scene(model.frame, model.ids, centers=model.environment[0],
                                               faces=faces, directions=vectors[i] if 0 <= i < len(vectors) else None,
                                               theme=self.theme))
        elif mode == 'Unit cell' and model.cells:
            index = max(0, self.cell_choice.currentIndex())
            cell = model.cells[index]
            self.viewport.analysis_scene(scene(model.frame, model.ids, cell=cell, opacity=self.opacity.value(),
                                               shapes=self.shapes.isChecked(), volume_fractions=self.fractions,
                                               type_colors=self.type_colors, particle_colors=model.colors,
                                               bond_cutoff=self.bond_cutoff.value() if self.show_bonds.isChecked() else None,
                                               bond_color=self.bond_color, theme=self.theme))
        if reset:
            self.viewport.reset_camera()
        self.viewport.pickable = self.picking_particles and not self.live
        self.sites.setText(f'{len(model.ids):,} active sites' if visible_count is None else
                           f'{visible_count:,} visible sites')
        self.follow_bod()

    def follow_bod(self):
        for view in (self.bod_view, self.live_bod_view):
            if view.isVisible() and hasattr(view, 'sphere_data'):
                view.follow(self.viewport)

    def set_fraction(self, name, value):
        self.fractions[name] = value
        self.run(self.render)

    def choose_type_color(self, name):
        color = QColorDialog.getColor(QColor(self.type_colors[name]), self, f'{name} color')
        if color.isValid():
            self.type_colors[name] = color.name()
            self.apply_type_color(name)

    def apply_type_color(self, name):
        index = self.model.frame.names.index(name)
        self.model.colors = {i: c for i, c in self.model.colors.items() if self.model.frame.types[i] != index}
        self.render()

    def reset_type_appearance(self, name):
        index = self.model.frame.names.index(name)
        self.type_colors[name] = default_particle_color(self.model.frame.shapes, index)
        self.fractions[name] = 1.
        self.set_value(self.fraction_controls[name], 1.)
        self.apply_type_color(name)

    def reset_bonds(self, *, redraw=True):
        with QSignalBlocker(self.show_bonds):
            self.show_bonds.setChecked(False)
        self.bond_color = '#64748b'
        self.set_value(self.bond_cutoff, min(.8, bond_cutoff_limit(self.model.frame.box)))
        if redraw:
            self.render()

    def choose_bond_color(self):
        color = QColorDialog.getColor(QColor(self.bond_color), self, 'Bond color')
        if color.isValid():
            self.bond_color = color.name()
            self.render()

    def change_species(self):
        value = self.species.currentText()
        self.model.set_species(value if value in self.model.frame.names else None)
        self.selected.clear()
        self.refresh_frame()

    def change_selection_mode(self):
        self.change_picker(self.select)

    def change_picker(self, current):
        if current.isChecked():
            for control in (self.select, self.measure_pick, self.distance_pick):
                if control is not current:
                    with QSignalBlocker(control):
                        control.setChecked(False)
            self.seek(self.display_index)
        self.selected.clear()
        self.update_pick_bar()
        self.refresh_frame()

    def pick_particle(self, particle_id):
        if self.measure_pick.isChecked():
            if particle_id in self.measured_pair:
                self.measured_pair.remove(particle_id)
            elif len(self.measured_pair) == 2:
                self.measured_pair[:] = [particle_id]
            else:
                self.measured_pair.append(particle_id)
            self.update_spatial_notes()
            self.render()
        elif self.distance_pick.isChecked():
            self.distance_reference = particle_id
            self.update_spatial_notes()
            self.render()
        elif self.select.isChecked():
            self.toggle_particle(particle_id)

    def update_spatial_notes(self):
        pair = self.measured_pair
        if len(pair) == 2:
            first, second = pair
            frame = self.model.frame
            distance = particle_distances(frame, first, [second])[0]
            direct = particle_distances(frame, first, [second], periodic=False)[0]
            self.measure_note.setText(f'Particle IDs {first} and {second}\n'
                                      f'Periodic distance  {distance:.8g}\nDirect distance  {direct:.8g}')
        else:
            self.measure_note.setText(f'Particle ID {pair[0]} · pick a second particle' if pair else
                                      'Pick two particles in the viewport.')
        reference = self.distance_reference
        if reference is not None:
            note = f'Reference particle ID {reference}'
        elif any(edit.group == 'distance' for edit in self.model.modifications):
            note = 'Distance filter active from the previously picked reference.'
        else:
            note = 'Pick a reference particle in the viewport.'
        self.reference_note.setText(note)

    def clear_spatial_picks(self):
        self.measured_pair.clear()
        self.distance_reference = None
        self.update_spatial_notes()

    def clear_measurement(self):
        self.measured_pair.clear()
        self.update_spatial_notes()
        self.render()

    def apply_slice(self):
        self.edit_population('slice', 'slice', self.slice_axis.currentIndex(),
                             self.slice_offset.value(), self.slice_width.value())

    def reset_slice_controls(self):
        self.slice_axis.setCurrentIndex(0)
        self.set_value(self.slice_offset, 0.)
        self.set_value(self.slice_width, 1.)

    def clear_slice(self):
        self.reset_slice_controls()
        self.edit_population('slice')

    def apply_distance_filter(self):
        if self.distance_reference is None:
            raise ValueError('Pick a reference particle before applying a distance condition.')
        condition = distance_condition(self.distance_expression.text())
        self.edit_population('distance', 'distance', self.model.particle_keys([self.distance_reference]), condition)

    def clear_distance_filter(self):
        self.distance_reference = None
        self.distance_expression.clear()
        self.edit_population('distance')

    def toggle_particle(self, particle_id):
        if particle_id in self.selected:
            self.selected.remove(particle_id)
        else:
            self.selected.add(particle_id)
        self.update_pick_bar()
        self.render()

    def update_pick_bar(self):
        self.pick_bar.setVisible(self.select.isChecked())
        self.pick_note.setText(f'Frame {self.model.index+1} / {self.model.count} · {len(self.selected)} selected')
        for button in (self.apply_selected, self.remove_selected, self.keep_selected):
            button.setEnabled(bool(self.selected))

    def pick_color_dialog(self):
        color = QColorDialog.getColor(QColor(self.selection_color), self, 'Selected particle color')
        if color.isValid():
            self.selection_color = color.name()

    def color_selected(self):
        self.model.colors.update({i: self.selection_color for i in self.selected})
        self.selected.clear()
        self.update_pick_bar()
        self.render()

    def delete_selected(self, keep):
        self.model.remove(self.selected, keep)
        self.clear_spatial_picks()
        self.finish_modification()

    def reset_particle_edits(self):
        self.model.colors.clear()
        self.selection_color = '#cf4d6f'
        self.edit_population('selection')

    def restore(self):
        self.model.seek(self.display_index)
        self.model.species = None
        self.model.restore()
        self.display_index, self.display_frame = self.model.index, self.model.frame
        self.reset_file_controls()

    def shell(self):
        return self.inner.value(), self.outer_radius.value()

    def invalidate(self, stage):
        self.model.clear(stage)
        self.refresh_analysis()
        self.run(self.render)

    def invalidate_rdf(self, *_):
        self.invalidate('rdf')
        self.update_live()

    def invalidate_shell(self, *_):
        self.invalidate('bod')

    def invalidate_elbow(self, *_):
        self.model.elbow = None
        self.elbow_chart.hide()

    def invalidate_environment(self, *_):
        self.invalidate('environment')

    def invalidate_symmetry(self, *_):
        self.invalidate('symmetry')

    def invalidate_cells(self, *_):
        if self.model.cells is not None or self.result.text():
            self.invalidate('cells')

    def refresh_analysis(self, preferred=None):
        m = self.model
        self.rdf_chart.setVisible(m.rdf is not None)
        self.partial_pair.setVisible(m.partial_rdf is not None)
        self.partial_chart.setVisible(m.partial_rdf is not None)
        self.bod_view.setVisible(m.bod is not None)
        self.elbow_chart.setVisible(m.elbow is not None)
        for widget in self.environment_widgets:
            widget.setVisible(m.environment is not None)
        self.global_sym.setVisible(m.bravais)
        self.reconstruction.setVisible(bool(m.symmetry and m.symmetry[2]))
        if m.symmetry is None:
            self.symmetry_note.clear()
        if m.cells is None:
            self.result.clear()
        options = ['Active population']
        if m.symmetry:
            options.append('Bond polyhedron')
        if m.cells:
            options.append('Unit cell')
        if self.picking_particles:
            options = ['Particle selection']
        mode = preferred or self.view_mode.currentText()
        mode = mode if mode in options else options[0]
        if [self.view_mode.itemText(i) for i in range(self.view_mode.count())] != options:
            with QSignalBlocker(self.view_mode):
                self.view_mode.clear()
                self.view_mode.addItems(options)
                self.view_mode.setCurrentText(mode)
        elif preferred in options:
            with QSignalBlocker(self.view_mode):
                self.view_mode.setCurrentText(preferred)
        self.view_mode.setEnabled(not self.picking_particles)
        current_trials = self.trials.value()
        with QSignalBlocker(self.trials):
            self.trials.setMaximum(max(1, len(m.ids)))
            self.trials.setValue(min(current_trials, self.trials.maximum()))
        self.sync_result_controls()
        QTimer.singleShot(0, self.refresh_bod_for_view)

    def sync_result_controls(self):
        mode = self.view_mode.currentText()
        crystal = mode == 'Unit cell' and bool(self.model.cells)
        poly = mode == 'Bond polyhedron' and bool(self.model.symmetry)
        self.cell_bar.setVisible(not self.live and (crystal or poly))
        self.space_button.setVisible(crystal)
        self.save_cell_button.setVisible(crystal)
        self.cell_details.setVisible(crystal)
        self.direction_caption.setVisible(poly)
        self.cell_choice.setAccessibleName('Candidate unit cell' if crystal else 'Candidate lattice directions')
        labels = ([f"Triplet {cell['triplet']}" for cell in self.model.cells] if crystal else
                  [f'Triplet {i}' for i, _ in enumerate(self.model.symmetry[2])] if poly else [])
        if [self.cell_choice.itemText(i) for i in range(self.cell_choice.count())] != labels:
            with QSignalBlocker(self.cell_choice):
                self.cell_choice.clear()
                self.cell_choice.addItems(labels)
            width = max((self.cell_choice.fontMetrics().horizontalAdvance(label) for label in labels), default=0)
            self.cell_choice.setMinimumWidth(width + 34 if labels else 0)
        if crystal and not self.live:
            index = self.cell_choice.currentIndex()
            self.cell_details.show_result(self.model.cells[index], self.model.space.get(index),
                                          self.model.frame.names, self.palette)

    def calculate_rdf(self):
        self.model.rdf = self.model.rdf_data(self.rdf_bins.value(), self.rdf_max.value())
        self.rdf_chart.update_data(*self.model.rdf)
        self.rdf_chart.show()

    def invalidate_partial_rdf(self):
        self.model.partial_rdf = None
        self.partial_pair.hide()
        self.partial_chart.hide()

    def calculate_partial_rdf(self):
        first, second = self.partial_types
        a, b = first.currentText(), second.currentText()
        names = self.model.frame.names
        if a not in names or b not in names:
            raise ValueError('Choose two available particle types.')
        self.model.partial_rdf = self.model.partial_rdf_data(
            self.rdf_bins.value(), self.rdf_max.value(), names.index(a), names.index(b)
        )
        with QSignalBlocker(self.partial_pair):
            self.partial_pair.clear()
            self.partial_pair.addItems([f'{a} – {a}', f'{b} – {b}', f'{a} – {b}'])
        self.partial_pair.show()
        self.partial_chart.show()
        self.show_partial_rdf()

    def show_partial_rdf(self):
        if self.model.partial_rdf is None or self.partial_pair.currentIndex() < 0:
            return
        data = self.model.partial_rdf[self.partial_pair.currentIndex()]
        if data is None:
            self.partial_chart.update_data(message='At least two particles are needed for this pair.')
        else:
            self.partial_chart.update_data(*data)

    def calculate_bod(self):
        original = self.view_mode.currentText() == 'Unit cell'
        low, high = (self.model.original_shell or self.shell()) if original else self.shell()
        data, count = self.model.bod_data(low, high, self.sigma.value(), original=original)
        self.model.bod = data
        self.bod_original = original
        self.bod_note.setText(f'{count:,} directed bonds · ' + ('Original frame' if original else 'Active population'))
        self.bod_view.show()
        self.bod_view.sphere(data, initialize=not hasattr(self.bod_view, 'sphere_data'))
        self.bod_view.follow(self.viewport)

    def refresh_bod_for_view(self):
        if not self.unit.header.isChecked() or not self.bod_section.header.isChecked():
            return
        original = self.view_mode.currentText() == 'Unit cell'
        needs_update = (original if self.model.bod is None else self.bod_original != original)
        if needs_update:
            try:
                self.calculate_bod()
            except (ValueError, RuntimeError) as error:
                self.model.bod = None
                self.bod_view.hide()
                self.bod_note.setText(str(error))

    def redraw_bod(self, *_):
        if self.model.bod is not None or self.view_mode.currentText() == 'Unit cell':
            self.run(self.calculate_bod)

    def calculate_elbow(self):
        self.model.elbow = self.model.elbow_data(*self.shell(), self.k0.value(), self.k1.value())
        self.elbow_chart.update_data(*self.model.elbow)
        self.elbow_chart.show()

    def identify_environments(self):
        _, groups, tolerances = self.model.identify(*self.shell(), self.clusters.value(), self.match.value())
        self.environment_group.clear()
        self.environment_group.addItems([f'{i} · {len(g):,} sites ({len(g)/len(self.model.ids):.1%})'
                                         for i, g in enumerate(groups)])
        self.environment_note.setText(f'Suggested tolerances · {tolerances[0]:g} distance · {tolerances[1]:g}°')
        self.refresh_analysis()

    def confirm_bravais(self):
        self.model.bravais = True
        self.refresh_analysis()

    def refine_environment(self):
        self.model.refine(self.environment_group.currentIndex(), self.shell())
        self.bod_section.expand(True)
        self.refresh_frame()

    def detect_class(self):
        crystal, _, triplets = self.model.classify(self.distance.value(), self.angle.value(), self.fallback.currentText())
        self.symmetry_note.setText(f'{crystal.title()} · {len(triplets)} candidate triplets')
        self.refresh_analysis('Bond polyhedron')
        self.render(reset=True)

    def search_cells(self):
        self.return_to_analysis()
        self.hint.clear()
        try:
            cells = self.model.reconstruct(self.reference.text(), self.trials.value(), self.site_distance.value(),
                                           self.site_angle.value(), self.hull_growth.value())
        except (ValueError, RuntimeError, ArithmeticError) as error:
            self.model.clear('cells')
            self.show_cell_search_result([], str(error))
            return
        self.show_cell_search_result(cells, 'No unit cell passed. Review the tolerances or try a different reference.')

    def show_cell_search_result(self, cells, message):
        self.refresh_analysis('Unit cell' if cells else 'Bond polyhedron')
        self.render(reset=True)
        if cells:
            self.result.setText(f'{len(cells)} candidate ' + ('cell' if len(cells) == 1 else 'cells'))
            self.view_scroll.verticalScrollBar().setValue(0)
        else:
            self.result.setText(message)
            self.hint.setText(message)

    def determine_space(self):
        self.model.determine_space_group(self.cell_choice.currentIndex(),
                                         self.site_distance.value(), self.site_angle.value())
        self.sync_result_controls()
        self.cell_details.expand(True)

    def save_image(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Save viewport image', 'ucryspy.png', 'PNG image (*.png)')
        if path:
            self.viewport.save_image(path)

    def save_coordinates(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Export isolated coordinates', 'environment.csv', 'CSV (*.csv)')
        if path:
            self.write_coordinates(path)

    def write_coordinates(self, path):
        ids = self.model.environment[1][self.environment_group.currentIndex()]
        frame = self.model.frame
        with open(path, 'w', newline='', encoding='utf-8') as stream:
            writer = csv.writer(stream)
            writer.writerow(('id', 'type', 'x', 'y', 'z'))
            writer.writerows((i, frame.names[frame.types[i]], *frame.positions[i]) for i in ids)

    def save_cell(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Export cell', 'ucryspy-cell.json', 'JSON (*.json)')
        if path:
            self.write_cell(path)

    def write_cell(self, path):
        index = self.cell_choice.currentIndex()
        with open(path, 'w', encoding='utf-8') as stream:
            json.dump(dict(self.model.cells[index], space_group=self.model.space.get(index)), stream, indent=2)

    def toggle_theme(self):
        self.set_theme('dark' if self.theme == 'light' else 'light')
        self.render()

    def set_theme(self, theme):
        self.theme = theme if theme in PALETTES else 'light'
        self.settings.setValue('theme', self.theme)
        c = self.palette = PALETTES[self.theme]
        self.theme_button.setText('Dark mode' if self.theme == 'light' else 'Light mode')
        for view in (self.viewport, self.bod_view, self.live_bod_view):
            view.set_theme(c)
            view.draw()
        for chart in (self.rdf_chart, self.partial_chart, self.elbow_chart, self.live_rdf_chart):
            chart.colors = c
            chart.update()
        self.setStyleSheet(f'''
            QMainWindow, QWidget {{ color: {c['ink']}; font-size: 13px; }}
            QMainWindow, QScrollArea {{ background: {c['bg']}; }}
            QScrollArea {{ border: 0; }}
            QScrollArea > QWidget > QWidget, QMenu {{ background: {c['panel']}; }}
            QFrame#Card {{ background: {c['panel']}; border: 1px solid {c['edge']}; border-radius: 8px; }}
            QFrame#Section {{ border-bottom: 1px solid {c['edge']}; }}
            QLabel#Heading {{ font-size: 15px; font-weight: 650; padding: 3px; }}
            QLabel#Brand {{ font-size: 17px; font-weight: 700; color: {c['teal']}; }}
            QLabel#Caption {{ color: {c['muted']}; font-size: 12px; }}
            QPushButton, QToolButton, QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
                border: 1px solid {c['edge']}; border-radius: 5px; padding: 5px; background: {c['subtle']};
            }}
            QPushButton:hover, QToolButton:hover {{ background: {c['teal-soft']}; }}
            QPushButton:disabled {{ color: {c['muted']}; }}
            QToolButton:checked {{ color: {c['teal']}; }}
            QSplitter::handle {{ background: {c['bg']}; }}
            QSplitter::handle:hover {{ background: {c['teal']}; }}
            QSlider::groove:horizontal {{ height: 4px; background: {c['edge']}; }}
            QSlider::handle:horizontal {{ width: 13px; margin: -4px 0; border-radius: 6px; background: {c['teal']}; }}
            QComboBox QAbstractItemView {{ background: {c['panel']}; selection-background-color: {c['teal-soft']}; color: {c['ink']}; }}
        ''')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'splitter'):
            orientation = Qt.Vertical if self.width() < 755 else Qt.Horizontal
            if self.splitter.orientation() != orientation:
                self.splitter.setOrientation(orientation)
                if orientation == Qt.Horizontal:
                    width = self.settings.value('analysis_width', 272, type=int)
                    self.splitter.setSizes([width, max(310, self.width()-width)])
                else:
                    self.splitter.setSizes([250, 550])
            if hasattr(self, 'toolbar_items'):
                compact = self.width() < 1010
                if compact != self.toolbar_compact:
                    self.toolbar_compact = compact
                    for i, widget in enumerate(self.toolbar_items):
                        self.toolbar.removeWidget(widget)
                        row, col = divmod(i, 6) if compact else (0, i)
                        self.toolbar.addWidget(widget, row, col)
            if hasattr(self, 'view_scroll'):
                self.update_live()
            if hasattr(self, 'cell_details'):
                self.cell_details.text.setMaximumHeight(min(260, max(100, self.height() // 3)))

    def eventFilter(self, watched, event):
        from PySide6.QtCore import QEvent
        if hasattr(self, 'charts') and watched is self.view_scroll.viewport() and event.type() == QEvent.Resize:
            narrow = event.size().width() < 660
            self.charts.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
            if hasattr(self, 'cell_actions'):
                direction = QBoxLayout.TopToBottom if event.size().width() < 510 else QBoxLayout.LeftToRight
                self.cell_actions.setDirection(direction)
            owner = self.transport_row if not narrow else self.transport_stack
            if owner.indexOf(self.more_transport) == -1:
                QTimer.singleShot(0, lambda: owner.addWidget(self.more_transport))
        return super().eventFilter(watched, event)

    def closeEvent(self, event):
        self.stop()
        self.poll.stop()
        self.pool.shutdown(wait=True, cancel_futures=True)
        if self.model.trajectory:
            self.model.trajectory.close()
        for view in (self.viewport, self.bod_view, self.live_bod_view):
            view.close_renderer()
        super().closeEvent(event)
