"""Interactive UCrysPy workspace for a local Streamlit server."""
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4
import re
import json
import freud
import numpy as np
import pandas as pd
import streamlit as st
from sklearn.cluster import KMeans
from ucryspy_web.analysis import bonds, classify, environments, find_cell
from ucryspy_web.bond_diagram import bond_diagram
from ucryspy_web.basis import space_group
from ucryspy_web.data import fcc_example, read_frame
from ucryspy_web.trajectory import Playback, TrajectorySource, analysis_template, register_playback
from ucryspy_web.linked import linked_plot
from ucryspy_web.view import PALETTES, bond_cutoff_limit, default_particle_color, scene


_ASSETS = Path(__file__).parent / 'linked_plot'
WORKSPACE_STYLE = (_ASSETS / 'workspace.css').read_text(encoding='utf-8')
WORKSPACE_SPLITTER = (_ASSETS / 'splitter.js').read_text(encoding='utf-8')


@st.cache_data(show_spinner=False)
def uploaded_frame(content, suffix, index):
    """Decode an uploaded trajectory in an isolated temporary file."""
    with NamedTemporaryFile(suffix=suffix) as handle:
        handle.write(content)
        handle.flush()
        return read_frame(handle.name,index)


def clear_from(stage):
    """Discard results downstream of an edited analysis input."""
    stages = ['rdf','diagram','elbow','env','sym','cells','space']
    invalidated = stages[stages.index(stage):]
    for key in invalidated:
        st.session_state.pop(key,None)
    if 'env' in invalidated:
        st.session_state.pop('bravais_confirmed', None)


def fingerprint(key, value, stage):
    """Invalidate stale state only when the applied inputs actually change."""
    if st.session_state.get(key) != value:
        clear_from(stage)
        st.session_state[key] = value


def trajectory_config(upload, index, count, shapes, appearance, analysis):
    """Keep the reader and playback token stable across ordinary UI reruns."""
    state = st.session_state
    if state.get('trajectory_upload') != upload.file_id:
        state.trajectory_source = TrajectorySource(upload.getvalue(), Path(upload.name).suffix.lower())
        state.trajectory_upload = upload.file_id
        state.pop('trajectory_playback', None)
    signature = json.dumps([shapes, appearance, analysis], sort_keys=True)
    if state.get('trajectory_settings') != signature or 'trajectory_playback' not in state:
        playback = Playback(state.trajectory_source, shapes, None, deepcopy(appearance), deepcopy(analysis))
        state.trajectory_url = register_playback(playback)
        state.trajectory_playback = playback
        state.trajectory_settings = signature
        state.trajectory_bod_template = analysis_template(analysis)
    return dict(url=state.trajectory_url, source=upload.file_id, count=count, initial=index,
                theme=appearance['theme'], palette=PALETTES[appearance['theme']],
                analyses=analysis, bod_template=state.trajectory_bod_template)


def app():
    """Render one analysis session and advance stages on explicit user actions."""
    st.set_page_config(page_title='UCrysPy · Structural exploration and analysis',layout='wide', initial_sidebar_state='collapsed')
    state = st.session_state
    theme = state.get('workspace_theme', 'light')
    edit = state.get('simulation_view')
    previous_picker = 'particle_picker_' + state.get('pick_version', '')
    adopted_frame = False
    synchronized_frame = False
    seek_id = None
    palette = PALETTES[theme]
    variables = ''.join(f'--uc-{name}:{color};' for name, color in palette.items())
    st.html(f'<style>:root {{{variables}color-scheme:{theme};}}{WORKSPACE_STYLE}</style>')
    with st.container(key='workspace_toolbar'):
        brand_col, upload_col, frame_col, species_col, view_col, sites_col, theme_col = st.columns(
            [1, 1.65, 1, 1.5, 2.1, 1, .82], gap='small', vertical_alignment='center')
        for column, mark in ((upload_col, 'Trajectory'), (frame_col, 'Frame'),
                             (species_col, 'Species'), (view_col, 'View')):
            column.html(f'<span class="uc-toolbar-label" aria-hidden="true">{mark}</span>')
        if theme_col.button('Dark mode' if theme == 'light' else 'Light mode', width='stretch', key='switch_theme'):
            state.workspace_theme = 'dark' if theme == 'light' else 'light'
            st.rerun()
        brand_col.html("""
            <div class="uc-toolbar-brand">
                <i class="uc-toolbar-mark" aria-hidden="true"></i>
                <strong>UCrysPy</strong>
            </div>
        """)
        with upload_col:
            upload = st.file_uploader('Simulation trajectory', type=['gsd','pos'],
                                      key='trajectory_upload_widget', label_visibility='collapsed',
                                      help='Upload a GSD or POS trajectory. GSD particle shapes are read directly.')
        if upload:
            suffix = Path(upload.name).suffix.lower()
            content = upload.getvalue()
            first_frame, n = uploaded_frame(content, suffix, 0)
            frame_widget = f'frame_number_{upload.file_id}'
            last_seek = state.get('trajectory_seek')
            if (isinstance(edit, dict) and edit.get('source') == upload.file_id
                    and type(edit.get('index')) is int and 0 <= edit['index'] < n):
                if state.get('select_particles'):
                    adopted_frame = edit.get('action') == 'select_frame' and edit.get('picker') == previous_picker
                elif (edit.get('action') == 'seek_frame' and isinstance(edit.get('request'), str)
                      and (upload.file_id, edit['request']) != last_seek):
                    last_seek = (upload.file_id, edit['request'])
                    state.trajectory_seek = last_seek
                    synchronized_frame = True
                if adopted_frame or synchronized_frame:
                    state[frame_widget] = edit['index'] + 1
            if last_seek and last_seek[0] == upload.file_id:
                seek_id = last_seek[1]
            frame_number = frame_col.number_input('Frame number', min_value=1, max_value=n,
                                                   value=None if adopted_frame or synchronized_frame else 1,
                                                   disabled=n==1, label_visibility='collapsed', key=frame_widget)
            index = frame_number - 1
            frame = first_frame if index == 0 else uploaded_frame(content, suffix, index)[0]
            source = (upload.file_id, index)
            frame_col.html(f'<span class="uc-toolbar-label uc-frame-total" title="{n} total frames">/ {n}</span>')
        else:
            frame = fcc_example()
            n = 1
            index = 0
            source = ('example',0)
            frame_col.number_input('Frame number', min_value=1, value=1, disabled=True,
                                   key='reference_frame_number', label_visibility='collapsed')
    # The trajectory is the only uploaded input. Embedded particle shapes are
    # used unchanged in both the working snapshot and trajectory playback.
    if not upload:
        for name in ('trajectory_upload', 'trajectory_source', 'trajectory_playback',
                     'trajectory_url', 'trajectory_settings', 'trajectory_bod_template'):
            state.pop(name, None)
    if state.get('edit_source') != source:
        state.edit_source = source
        state.remaining = np.arange(len(frame.positions))
        state.pick_version = uuid4().hex
        state.population_revision = uuid4().hex
        if not adopted_frame:
            state.appearance_revision = uuid4().hex
            state.previous_type_colors = {}
        state.particle_colors = {}
    # Keep appearance changes independent of the analysis-population revision.
    state.setdefault('population_revision', state.pick_version)
    state.setdefault('appearance_revision', uuid4().hex)
    state.setdefault('particle_colors', {})
    state.setdefault('previous_type_colors', {})
    picker_key = 'particle_picker_' + state.pick_version
    frame_ref = dict(source=source[0], index=source[1], count=n, seek_id=seek_id)
    if (state.get('select_particles') and isinstance(edit, dict) and edit.get('picker') == picker_key
            and edit.get('source') == source[0] and edit.get('index') == source[1]):
        submitted_ids = edit.get('ids', [])
        selected = np.intersect1d(state.remaining, [value for value in submitted_ids if type(value) is int]
                                  if isinstance(submitted_ids, list) else [])
        action = edit.get('action')
        if len(selected) and action in ('remove', 'keep'):
            state.remaining = (np.setdiff1d(state.remaining, selected)
                               if action == 'remove' else selected)
            state.population_revision = uuid4().hex
            state.pick_version = uuid4().hex
        elif len(selected) and action == 'color' and re.fullmatch(r'#[0-9a-fA-F]{6}', str(edit.get('color', ''))):
            state.particle_colors.update({int(i): edit['color'] for i in selected})
            state.pick_version = uuid4().hex
        picker_key = 'particle_picker_' + state.pick_version
    remaining = state.remaining
    options = ['All types',*frame.names]
    chosen = species_col.selectbox('Species types',options,label_visibility='collapsed')
    identity = source, chosen, state.population_revision
    if state.get('population') != identity:
        state.pop('original_shell', None)
        state.pop('refining_environment', None)
        state.pop('original_diagram', None)
        state.population = identity
        state.ids = (remaining.copy() if chosen == 'All types'
                     else remaining[frame.types[remaining] == frame.names.index(chosen)])
        clear_from('rdf')
    ids = state.ids
    sites_col.html(f'<div class="uc-active-sites"><strong>{len(ids):,}</strong> active sites</div>')
    playback_available = bool(upload) and n > 1
    controls, divider, viewport = st.columns([1, .04, 3.6], gap=None)
    divider.html(
        '<div class="uc-panel-divider" role="separator" aria-orientation="vertical" '
        'aria-label="Resize Analysis controls and viewport" tabindex="0" '
        'aria-valuemin="220" aria-valuemax="1150" aria-valuenow="258" '
        'title="Drag to resize panels"></div>'
        f'<script>{WORKSPACE_SPLITTER}</script>',
        unsafe_allow_javascript=True,
    )
    viewport_panel = viewport.container(key='crystal_viewport', height=640, border=False)
    with viewport_panel.container(key='viewport_header', horizontal=True, vertical_alignment='center'):
        st.html('<h2 class="uc-card-title">Simulation viewport</h2>')
        heading_actions = st.container(key='viewport_header_actions', horizontal=True,
                                       vertical_alignment='center', width='content')
        heading_actions.html('<span class="uc-viewport-hint">Drag to orbit · Scroll to zoom</span>')
        full_playback_ao = False
        with heading_actions.popover('Appearance'):
            shapes = st.checkbox('Show particle shapes',value=True)
            opacity = st.slider('Hull opacity',0.,.85,.18)
            ao_strength = st.slider('Ambient occlusion', 0., 1., 0., .05,
                                    help='Local surface shading from nearby particles. 0 disables the effect; 1 gives full strength.')
            if playback_available and ao_strength > 0:
                full_playback_ao = st.checkbox('Ambient occlusion during playback', value=False,
                                              help='Full ray-traced shading may slow frame transitions.')
    with controls.container(key='analysis_controls', height=640, border=False):
        st.html('<h2 class="uc-card-title">Analysis controls</h2>')
        # Reserve the top slot for unit cell controls. Modification state is
        # needed first to determine the appearance and selection mode.
        unit_slot = st.container()
        modification = st.container()
        live_slot = st.container()
        with modification.expander('Modification', key='particle_modification'):
            st.markdown('**Scale particles**')
            volume_fractions = {}
            type_colors = {}
            suffix = state.appearance_revision
            for index, name in enumerate(frame.names):
                size_col, color_col = st.columns([2, 1], gap='small')
                default_color = default_particle_color(frame.shapes, index)
                volume_fractions[name] = size_col.number_input(
                    f'{name} · volume fraction', min_value=.001, max_value=1., value=1.,
                    step=.05, format='%.3f', key=f'volume_{suffix}_{index}',
                    help='Volume fractions scale particle dimensions by their cube root. Centers and orientations are preserved.')
                color = color_col.color_picker(f'{name} · color', default_color,
                                               key=f'type_color_{suffix}_{index}')
                type_colors[name] = color
                apply_all = color_col.button('Apply to all', key=f'apply_color_{suffix}_{index}',
                                             help=f'Apply this color to every {name} particle.')
                if apply_all or color != state.previous_type_colors.get(name, default_color):
                    # A type-wide color change applies to every particle of this type.
                    state.particle_colors = {i: c for i, c in state.particle_colors.items()
                                             if frame.types[i] != index}
                state.previous_type_colors[name] = color
            st.markdown('**Bonds**')
            show_bonds = st.checkbox('Show bonds')
            limit_distance = bond_cutoff_limit(frame.box)
            cutoff_col, bond_color_col = st.columns([2, 1], gap='small')
            cutoff = cutoff_col.number_input('Bond cutoff distance', min_value=0.,
                                     value=min(.8, limit_distance), format='%.5f',
                                     key=f'bond_cutoff_{suffix}', disabled=not show_bonds)
            bond_color = bond_color_col.color_picker('Bond color', '#64748b', disabled=not show_bonds)
            if show_bonds:
                st.caption('Center-to-center distances use periodic minimum images.')
            picking = st.checkbox('Select particles', key='select_particles')
            if picking:
                st.caption('Click particle surfaces or markers to select them. Use the viewport buttons to recolor or delete the selection.')
            if st.button('Restore', help='Restore full population'):
                state.remaining = np.arange(len(frame.positions))
                state.pick_version = uuid4().hex
                state.population_revision = uuid4().hex
                state.pop('population')
                st.rerun()
            appearance = dict(theme=theme, volume_fractions=volume_fractions, type_colors=type_colors,
                              particle_colors=state.particle_colors,
                              bond_cutoff=cutoff if show_bonds else None, bond_color=bond_color,
                              ambient_occlusion=ao_strength)
        unit_controls = unit_slot.expander('Unit cell detection (UCrysPy)', expanded=False, key='unit_cell_detection')
        if not len(ids):
            unit_controls.info('No active particles. Change the species filter or restore the full population.')
        if len(ids):
            scale = min(frame.box.Lx,frame.box.Ly,frame.box.Lz)
            with unit_controls.expander('Radial distribution & shell',expanded='env' not in state):
                rdf_bins_col, rdf_limit_col = st.columns(2, gap='small')
                bins = rdf_bins_col.number_input('RDF bins',10,5000,120)
                limit = rdf_limit_col.number_input('RDF maximum radius',min_value=.00001,value=.45*scale,format='%.5f')
                fingerprint('rdf_settings',(bins,limit),'rdf')
                if st.button('Calculate RDF'):
                    rdf = freud.density.RDF(bins,limit).compute((frame.box,frame.positions[ids]))
                    state.rdf = pd.Series(rdf.rdf,index=rdf.bin_centers,name='g(r)')
                if 'rdf' in state:
                    st.line_chart(state.rdf,x_label='Distance',y_label='g(r)',color=palette['line'])
                inner_col, outer_col = st.columns(2, gap='small')
                low = inner_col.number_input('Inner shell radius',min_value=0.,value=0.,format='%.5f')
                high = outer_col.number_input('Outer shell radius',min_value=.00001,value=.8,format='%.5f')
                fingerprint('shell',(low,high),'diagram')
            diagram_slot = unit_controls.container()
            with unit_controls.expander('Bond clustering & elbow curve'):
                k0 = st.number_input('Elbow sweep start',2,200,4)
                k1 = st.number_input('Elbow sweep end (inclusive)',2,200,14)
                if state.get('elbow_range') != (k0,k1):
                    state.pop('elbow',None)
                    state.elbow_range = (k0,k1)
                if st.button('Calculate elbow curve: K-Means'):
                    vectors,_ = bonds(frame,ids,low,high)
                    if k0>k1 or k1>len(vectors):
                        raise ValueError('Check the elbow sweep range and number of available bonds.')
                    state.elbow = pd.Series({k:KMeans(k,n_init='auto',random_state=0).fit(vectors).inertia_
                                             for k in range(k0,k1+1)},name='Inertia')
                if 'elbow' in state:
                    st.line_chart(state.elbow,x_label='Clusters',y_label='Inertia',color=palette['line'])
            with unit_controls.expander('Local environments',expanded=True):
                cluster_col, match_col = st.columns(2, gap='small')
                k = cluster_col.number_input('Number of bond clusters',4,200,12)
                match = match_col.number_input('Environment match fraction',.01,1.,1.)
                fingerprint('cluster',(k,match),'env')
                if st.button('Identify environments',type='primary'):
                    clear_from('env')
                    state.env = environments(frame,ids,low,high,k,match)
                if 'env' in state:
                    centers,groups,suggested = state.env
                    group = st.selectbox('Particles with identical environment',range(len(groups)),
                        format_func=lambda g:f'{g} · {len(groups[g])} sites ({len(groups[g])/len(ids):.1%})')
                    st.caption(f'Suggested symmetry tolerances · {suggested[0]:g} distance, {suggested[1]:g}°')
                    bravais_col, non_bravais_col = st.columns(2, gap='small')
                    if bravais_col.button('Bravais lattice', key='confirm_bravais'):
                        state.bravais_confirmed = True
                        state.pop('refining_environment', None)
                    if non_bravais_col.button('Non-Bravais lattice'):
                        if 'original_shell' not in state:
                            state.original_shell = (low, high)
                        state.ids = groups[group].copy()
                        clear_from('rdf')
                        state.refining_environment = True
                        st.rerun()
            if 'env' in state and state.get('bravais_confirmed'):
                with unit_controls.expander('Global symmetry',expanded=True):
                    dist = st.number_input('Symmetry distance tolerance',.00001,value=.01,format='%.5f')
                    angle = st.number_input('Symmetry angle tolerance (°)',.00001,60.,1.,format='%.5f')
                    fallback = st.selectbox('If rotations are inconclusive',['NONE','CUBIC','HEXAGONAL','RHOMBOHEDRAL',
                                                'TETRAGONAL','ORTHORHOMBIC','MONOCLINIC','TRICLINIC'])
                    fingerprint('symmetry_params',(dist,angle,fallback),'sym')
                    if st.button('Accept Bravais subset and detect class'):
                        clear_from('sym')
                        state.sym = classify(centers,dist,angle,fallback)
            if 'sym' in state:
                crystal,faces,triplets = state.sym
                unit_controls.write(f'**{crystal.title()}** · {len(triplets)} candidate triplets')
                if triplets:
                    with unit_controls.expander('Unit-cell reconstruction',expanded=True):
                        reference = st.text_input('Reference particle ID (blank for central sites)')
                        trials = st.number_input('Maximum central references',1,len(ids),min(12,len(ids)))
                        distance = st.number_input('Site distance tolerance',.00001,value=.03,format='%.5f')
                        site_angle = st.number_input('Site angle tolerance (°)',.00001,60.,2.,format='%.5f')
                        growth = st.number_input('Fractional hull volume increase',0.,value=.3)
                        fingerprint('cell_params',(reference,trials,distance,site_angle,growth),'cells')
                        if st.button('Search candidate cells',type='primary'):
                            clear_from('cells')
                            radii = np.linalg.norm(frame.box.wrap(frame.positions[ids]),axis=1)
                            central = np.argsort(radii)
                            refs = [int(reference)] if reference.strip() else ids[central[radii[central]<=frame.box.Lx*.25][:trials]]
                            if not len(refs):
                                raise ValueError('No central site was found. Enter an active reference particle ID.')
                            found = []
                            for i,directions in enumerate(triplets):
                                for ref in refs:
                                    result = find_cell(frame,ids,directions,crystal,ref,distance,site_angle,growth, population=remaining)
                                    if result:
                                        result['triplet'] = i
                                        found.append(result)
                                        break
                            state.cells = found
                    if 'cells' in state and not state.cells:
                        unit_controls.info('No candidate passed for these references and tolerances.')
                else:
                    unit_controls.info('No candidate triplets. Inspect the shell, cluster count and tolerances.')
        live_rdf = live_bod = False
        with live_slot.expander('Live analysis', expanded=playback_available, key='live_settings'):
            if not playback_available:
                st.caption('Upload a multi-frame GSD or POS trajectory to enable live plots.')
            else:
                live_rdf = st.checkbox('Live RDF', disabled=not len(ids), key='trajectory_live_rdf')
                live_rmax = st.number_input(
                    'Live RDF maximum radius (r_max)', min_value=.00001,
                    value=min(.45 * min(frame.box.Lx, frame.box.Ly, frame.box.Lz),
                              bond_cutoff_limit(frame.box)), format='%.5f',
                    key=f'trajectory_rdf_rmax_{upload.file_id}', disabled=not live_rdf)
                live_bod = st.checkbox('Live BOD', disabled=not len(ids), key='trajectory_live_bod')
                live_inner = st.number_input(
                    'Live BOD inner radius', min_value=0., value=0., format='%.5f',
                    key=f'trajectory_bod_low_{upload.file_id}', disabled=not live_bod)
                live_outer = st.number_input(
                    'Live BOD outer radius', min_value=.00001, value=.8, format='%.5f',
                    key=f'trajectory_bod_high_{upload.file_id}', disabled=not live_bod)
                live_sigma = st.number_input(
                    'Live BOD Gaussian filter σ (degrees)', min_value=0., max_value=180.,
                    value=0., step=.5, format='%.2f',
                    key=f'trajectory_bod_sigma_{upload.file_id}', disabled=not live_bod,
                    help='Angular standard deviation of the Gaussian kernel. Zero disables smoothing.')
                if live_bod and live_inner >= live_outer:
                    st.warning('The live BOD outer radius must exceed its inner radius.')
                st.caption('With one live plot, scroll below the full-height viewport to see it.')
    with viewport_panel:
        plot_slot = st.container(key='simulation_slot')
        if picking and len(remaining):
            picker = scene(frame, remaining, shapes=shapes, picking=True, **appearance)
            with plot_slot:
                linked_plot(picker, 'simulation_view', picker_key=picker_key, frame_ref=frame_ref,
                            fit_viewport=True, theme=theme)
        elif not len(ids):
            st.info('No active particles to display.')
        options = ['Active population']
        if 'sym' in state:
            options.append('Bond polyhedron')
        if state.get('cells'):
            options.append('Unit cell')
        if picking:
            view_col.selectbox('Viewport', ['Particle selection'], disabled=True,
                               label_visibility='collapsed', key='view_picking')
            mode = 'Particle selection'
        else:
            mode = view_col.selectbox('Viewport', options, index=len(options)-1,
                                      label_visibility='collapsed', key='view_' + str(len(options)))
        cell = None
        if mode == 'Unit cell':
            labels = [f"Triplet {item['triplet']}" for item in state.cells]
            choice = labels.index(st.selectbox('Accepted cell',labels))
            cell = state.cells[choice]
        directions = None
        if mode == 'Bond polyhedron' and triplets:
            index = st.selectbox('Displayed triplet',range(len(triplets)))
            directions = triplets[index]
        if not picking and (len(ids) or playback_available):
            fig = scene(frame, ids, cell=cell,
                        centers=centers if mode=='Bond polyhedron' else None,
                        faces=faces if mode=='Bond polyhedron' else None,opacity=opacity,shapes=shapes,directions=directions, **appearance)
            playback = None
            if playback_available:
                playback_appearance = dict(appearance)
                if not full_playback_ao:
                    playback_appearance['ambient_occlusion'] = 0.
                live_analysis = {}
                if len(ids) and live_rdf:
                    live_analysis['rdf'] = dict(bins=bins, r_max=live_rmax)
                if len(ids) and live_bod:
                    live_analysis['bod'] = dict(shell=(live_inner, live_outer),
                                                sigma=live_sigma)
                playback = trajectory_config(upload, source[1], n, shapes,
                                             playback_appearance, live_analysis)
            with plot_slot:
                linked_plot(fig, 'simulation_view', trajectory=playback, frame_ref=frame_ref,
                            fit_viewport=True, theme=theme)
        if 'sym' in state and triplets:
            with st.expander('Candidate lattice directions'):
                pick = st.selectbox('Triplet index',range(len(triplets)))
                st.dataframe(pd.DataFrame(triplets[pick],index=['a','b','c'],columns=['x','y','z']))
        if cell:
            st.subheader(f"{crystal.title()} · {cell['centering']}")
            st.write(f"{cell['effective_bravais_sites']} effective Bravais sites · {len(cell['site_ids'])} hull sites · volume {cell['volume']:.6g}")
            st.dataframe(pd.DataFrame(cell['vectors'],index=['a','b','c'],columns=['x','y','z']))
            fingerprint('basis_choice',cell['triplet'],'space')
            if st.button('Determine space group and basis'):
                state.space = space_group(frame,cell,distance,site_angle)
            if 'space' in state:
                st.write(state.space)
            st.download_button('Download cell and site IDs',json.dumps(dict(cell,space_group=state.get('space')),indent=2),
                               'ucryspy-cell.json','application/json')
        if 'env' in state:
            selected = state.env[1][group]
            table = pd.DataFrame(frame.positions[selected],columns=['x','y','z'])
            table.insert(0,'type',np.asarray(frame.names)[frame.types[selected]])
            table.insert(0,'id',selected)
            st.download_button('Download isolated coordinates',table.to_csv(index=False),'environment.csv','text/csv')

    if not len(ids):
        return
    with diagram_slot.expander('Bond-order diagram',
                               expanded=cell is not None or state.get('refining_environment', False)):
        if cell is not None:
            shell = state.get('original_shell', (low, high))
            st.caption(f'Pre-Bravais population · all remaining particle types · shell {shell[0]:g} to {shell[1]:g}')
            cache_key = 'original_diagram'
        else:
            shell = (low, high)
            st.caption('Unit directions of active-site bonds within the selected shell.')
            cache_key = 'diagram'
        sigma = st.number_input('Gaussian filter σ (degrees)', min_value=0., max_value=180.,
                                value=0., step=.5, format='%.2f', key='bond_gaussian_sigma',
                                help='Angular standard deviation of the Gaussian kernel. Zero disables smoothing.')
        requested = st.button('Plot bond directions')
        if cell is not None and state.get('original_diagram_shell') != shell:
            state.pop(cache_key, None)
        changed_filter = (cache_key in state and
                          (state[cache_key][0].layout.meta or {}).get('gaussian_sigma_degrees') != sigma)
        if requested or changed_filter or (cell is not None and cache_key not in state):
            population = remaining if cell is not None else ids
            try:
                vectors, _ = bonds(frame, population, *shell)
                state[cache_key] = bond_diagram(vectors, sigma), len(vectors)
                if cell is not None:
                    state.original_diagram_shell = shell
            except (ValueError, RuntimeError) as error:
                st.warning(str(error))
        if cache_key in state:
            diagram, count = state[cache_key]
            display_diagram = deepcopy(diagram)
            display_diagram.update_layout(paper_bgcolor=palette['panel'], scene_bgcolor=palette['panel'],
                                          font_color=palette['ink'])
            linked_plot(display_diagram, 'shell_directions', theme=theme)
            st.caption(f'{count:,} directed bonds · density relative to this shell’s peak')


if __name__ == '__main__':
    try:
        app()
    except (ValueError,IndexError,RuntimeError,OSError) as error:
        st.error(str(error))
