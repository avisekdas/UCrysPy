"""On-demand trajectory rendering for the browser player.

The loopback service streams one compressed figure at a time. No trajectory is
converted to a giant animation object, and frame requests do not rerun Streamlit.
"""
from contextlib import ExitStack
from functools import lru_cache
import gzip
import json
import freud
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import NamedTemporaryFile
from threading import Lock, Thread
from urllib.parse import urlparse
from uuid import uuid4
from weakref import WeakValueDictionary, finalize

import gsd.hoomd
import numpy as np

from .data import apply_shape_spec, decode_frame
from .bond_diagram import bond_intensity, intensity_figure, sphere_geometry
from .view import scene


class TrajectorySource:
    """Retain an indexed GSD/POS reader for random-access playback."""

    def __init__(self, content, suffix):
        self.suffix = suffix
        self.lock = Lock()
        stack = ExitStack()
        try:
            handle = stack.enter_context(NamedTemporaryFile(suffix=suffix))
            handle.write(content)
            handle.flush()
            if suffix == '.gsd':
                self.reader = stack.enter_context(gsd.hoomd.open(handle.name, 'r'))
            else:
                from garnett.reader import PosFileReader
                stream = stack.enter_context(open(handle.name))
                self.reader = PosFileReader().read(stream)
            self.count = len(self.reader)
        except Exception:
            stack.close()
            raise
        self.close = finalize(self, stack.close)

    def read(self, index):
        if not 0 <= index < self.count:
            raise IndexError('Frame index outside trajectory.')
        # Both readers own seekable files; serialize reads from concurrent clients.
        with self.lock:
            return decode_frame(self.reader[index], self.suffix)


def frame_analysis(frame, settings):
    """Compute enabled analyses on exactly the same original particle snapshot."""
    result = {}
    points = frame.positions
    system = (frame.box, points)
    if 'rdf' in settings:
        params = settings['rdf']
        try:
            if len(points) < 2:
                raise ValueError('RDF requires at least two particles.')
            rdf = freud.density.RDF(params['bins'], params['r_max']).compute(system)
            if not np.isfinite(rdf.rdf).all():
                raise ValueError('RDF is undefined for this frame.')
            result['rdf'] = dict(r=rdf.bin_centers.tolist(), g=rdf.rdf.tolist())
        except (RuntimeError, ValueError) as error:
            result['rdf'] = dict(error=str(error))
    if 'bod' in settings:
        params = settings['bod']
        try:
            low, high = params['shell']
            if not 0 <= low < high:
                raise ValueError('The outer shell radius must exceed its inner radius.')
            neighbors = freud.locality.AABBQuery(frame.box, points).query(
                points, dict(r_min=low, r_max=high, exclude_ii=True)).toNeighborList()
            vectors = np.asarray(neighbors.vectors)
            intensity = bond_intensity(vectors, params['sigma'])
            result['bod'] = dict(intensity=intensity.tolist(), count=len(vectors))
        except (RuntimeError, ValueError) as error:
            result['bod'] = dict(error=str(error), count=0)
    return result


def analysis_template(settings):
    if 'bod' not in settings:
        return None
    vertices = sphere_geometry()[0]
    return intensity_figure(np.zeros(len(vertices)), settings['bod']['sigma']).to_json()


class Playback:
    """One session's immutable display settings for a trajectory."""

    def __init__(self, source, shapes, specification, appearance, analysis=None):
        self.source = source
        self.shapes = shapes
        self.specification = specification
        self.appearance = appearance
        self.analysis = analysis or {}
        self.token = uuid4().hex

    def frame(self, index):
        frame = self.source.read(index)
        apply_shape_spec(frame, self.specification)
        # The player shows all particles present in that original snapshot.
        figure = scene(frame, np.arange(len(frame.positions)),
                       shapes=self.shapes, **self.appearance)
        payload = figure.to_json()
        if self.analysis:
            analysis = json.dumps(frame_analysis(frame, self.analysis), allow_nan=False, separators=(',', ':'))
            payload = f'{{"figure":{payload},"analysis":{analysis}}}'
        return gzip.compress(payload.encode('utf-8'), compresslevel=1)


class FrameHandler(BaseHTTPRequestHandler):
    """Expose only the random-token routes registered by local app sessions."""

    def do_GET(self):
        origin = self.headers.get('Origin')
        if origin and urlparse(origin).hostname not in ('localhost', '127.0.0.1', '::1'):
            self.send_error(403)
            return
        parts = urlparse(self.path).path.strip('/').split('/')
        if len(parts) != 2 or not parts[1].isdigit():
            self.send_error(404)
            return
        with self.server.registry_lock:
            playback = self.server.registry.get(parts[0])
        if playback is None:
            self.send_error(404)
            return
        try:
            payload = playback.frame(int(parts[1]))
        except IndexError:
            self.send_error(404)
            return
        except (ValueError, RuntimeError, OSError) as error:
            self.send_error(422, str(error))
            return
        self.send_response(200)
        if origin:
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Vary', 'Origin')
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Encoding', 'gzip')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass  # Scrubbing or returning to analysis can cancel in-flight requests.

    def log_message(self, *_):
        pass


@lru_cache(maxsize=1)
def frame_server():
    """Start a local frame server once for the lifetime of the desktop process."""
    server = ThreadingHTTPServer(('127.0.0.1', 0), FrameHandler)
    server.registry = WeakValueDictionary()
    server.registry_lock = Lock()
    Thread(target=server.serve_forever, daemon=True, name='ucryspy-frame-server').start()
    return server


def register_playback(playback):
    server = frame_server()
    with server.registry_lock:
        server.registry[playback.token] = playback
    return f'http://127.0.0.1:{server.server_port}/{playback.token}'
