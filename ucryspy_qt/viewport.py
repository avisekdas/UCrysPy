"""Native VTK rendering, GPU glyphs, and exact pixel selection."""

from functools import lru_cache
import sys
import numpy as np
import rowan
from matplotlib.colors import to_rgb
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QWidget, QVBoxLayout
from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy
from vtkmodules.vtkCommonCore import reference, vtkPoints
from vtkmodules.vtkCommonMath import vtkMatrix4x4
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData, vtkStaticCellLocator
from vtkmodules.vtkFiltersSources import vtkSphereSource
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera
from vtkmodules.vtkRenderingAnnotation import vtkAxesActor
from vtkmodules.vtkRenderingCore import vtkActor, vtkCellPicker, vtkGlyph3DMapper, vtkPolyDataMapper, vtkRenderer, vtkRenderWindow, vtkWindowToImageFilter
from vtkmodules.vtkIOImage import vtkPNGWriter
from vtkmodules.vtkRenderingUI import vtkGenericRenderWindowInteractor
import vtkmodules.vtkRenderingOpenGL2
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor

from ucryspy_web.bond_diagram import sphere_geometry
from ucryspy_web.view import (bond_segments, default_particle_color,
                              polyhedron_geometry, polyhedron_mesh, scene)


def points(values):
    vertices = vtkPoints()
    vertices.SetData(numpy_to_vtk(np.ascontiguousarray(values, dtype=np.float32), deep=True))
    return vertices


def cells(indices, width):
    indices = np.ascontiguousarray(indices, dtype=np.int64).ravel()
    result = vtkCellArray()
    result.SetData(numpy_to_vtkIdTypeArray(np.arange(0, len(indices)+1, width, dtype=np.int64), deep=True),
                   numpy_to_vtkIdTypeArray(indices, deep=True))
    return result


def rgb_array(colors):
    return np.asarray([to_rgb(color) for color in colors]) * 255


@lru_cache(maxsize=1)
def sphere_glyph_mesh():
    sphere = vtkSphereSource()
    sphere.SetRadius(1)
    sphere.SetThetaResolution(12)
    sphere.SetPhiResolution(8)
    sphere.Update()
    return sphere.GetOutput()


class GlyphBatch:
    """Keep the source mesh while updating per-particle attributes."""

    def __init__(self, source, *, rounded=False):
        self.input = vtkPolyData()
        self.mapper = vtkGlyph3DMapper()
        self.mapper.SetInputData(self.input)
        self.mapper.SetSourceData(source)
        self.mapper.SetOrientationArray('orientation')
        self.mapper.SetOrientationModeToQuaternion()
        self.mapper.SetScaleArray('scale')
        self.mapper.SetScaleModeToScaleByMagnitude()
        self.mapper.SetScalarModeToUsePointFieldData()
        self.mapper.SelectColorArray('rgb')
        self.mapper.SetColorModeToDirectScalars()
        self.locator = vtkStaticCellLocator()
        self.locator.SetDataSet(source)
        self.locator.BuildLocator()
        vertices = vtk_to_numpy(source.GetPoints().GetData())
        self.radius = np.linalg.norm(vertices, axis=1).max()
        self.actor = vtkActor()
        self.actor.SetMapper(self.mapper)
        prop = self.actor.GetProperty()
        if rounded:
            prop.SetInterpolationToPhong()
        else:
            prop.SetInterpolationToFlat()
        prop.SetAmbient(.64)
        prop.SetDiffuse(.48)

    def update(self, xyz, orientation, scale, colors, ids):
        self.centers, self.orientation, self.scale, self.ids = xyz, orientation, scale, ids
        self.input.SetPoints(points(xyz))
        fields = self.input.GetPointData()
        fields.Initialize()
        for name, values in (('orientation', np.asarray(orientation, dtype=np.float32)),
                             ('scale', np.full(len(ids), scale, dtype=np.float32)),
                             ('rgb', np.asarray(colors, dtype=np.uint8))):
            array = numpy_to_vtk(np.ascontiguousarray(values), deep=True)
            array.SetName(name)
            fields.AddArray(array)
        particle_id = numpy_to_vtkIdTypeArray(np.asarray(ids, dtype=np.int64), deep=True)
        particle_id.SetName('particle_id')
        fields.AddArray(particle_id)
        self.input.Modified()



class VTKWidget(QVTKRenderWindowInteractor):
    """Let Qt schedule repainting and report clicks after the native mouse event."""
    clicked = Signal(int, int)

    def __init__(self, parent):
        super().__init__(parent)
        self.ready = False
        self.rendering = False
        self.pointer = None

    def paintEvent(self, event):
        if self.ready:
            self.render_frame()

    def render_frame(self):
        if self.rendering:
            return
        self.rendering = True
        try:
            self.GetRenderWindow().Render()
        finally:
            self.rendering = False

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Left, Qt.Key_Right, Qt.Key_Escape):
            event.ignore()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pointer = event.position()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton and self.pointer is not None:
            position = event.position()
            if (position-self.pointer).manhattanLength() <= 3:
                ratio = self._getPixelRatio()
                self.clicked.emit(round(position.x()*ratio), round((self.height()-position.y()-1)*ratio))
            self.pointer = None



class CocoaVTKWidget(QWidget):
    """Render into a VTK framebuffer and present it in the Qt Cocoa widget."""
    clicked = Signal(int, int)
    button_names = {Qt.LeftButton: 'LeftButton', Qt.MiddleButton: 'MiddleButton', Qt.RightButton: 'RightButton'}

    def __init__(self, parent):
        super().__init__(parent)
        self.ready = False
        self.pointer = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.window = vtkRenderWindow()
        self.window.SetOffScreenRendering(True)
        self.window.SetSwapBuffers(False)
        self.input = vtkGenericRenderWindowInteractor()
        self.input.SetRenderWindow(self.window)
        self.capture = vtkWindowToImageFilter()
        self.capture.SetInput(self.window)
        self.capture.ReadFrontBufferOff()
        self.capture.ShouldRerenderOff()

    def GetRenderWindow(self):
        return self.window

    def render_frame(self):
        self.window.Render()

    def Finalize(self):
        self.window.Finalize()

    def resizeEvent(self, event):
        ratio = self.devicePixelRatioF()
        width, height = round(self.width()*ratio), round(self.height()*ratio)
        self.window.SetDPI(round(72*ratio))
        self.window.SetSize(max(width, 1), max(height, 1))
        self.input.SetSize(width, height)
        renderer = self.window.GetRenderers().GetFirstRenderer()
        camera = renderer.GetActiveCamera() if renderer else None
        scale = camera.GetParallelScale() if camera else None
        self.input.ConfigureEvent()
        if camera is not None:
            camera.SetParallelScale(scale)
        super().resizeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        if not self.ready:
            painter.fillRect(self.rect(), self.palette().window())
            return
        self.render_frame()
        self.capture.Modified()
        self.capture.Update()
        output = self.capture.GetOutput()
        width, height, _ = output.GetDimensions()
        if width > 0 and height > 0:
            pixels = vtk_to_numpy(output.GetPointData().GetScalars())
            source = QImage(pixels, width, height, width*3, QImage.Format_RGB888)
            painter.drawImage(self.rect(), source.mirrored(False, True))

    def coordinate(self, event):
        ratio = self.devicePixelRatioF()
        return (round(event.position().x()*ratio),
                self.window.GetSize()[1]-1-round(event.position().y()*ratio))

    def pointer_event(self, event, name):
        x, y = self.coordinate(event)
        modifiers = event.modifiers()
        self.input.SetEventInformation(x, y, bool(modifiers & Qt.ControlModifier),
                                       bool(modifiers & Qt.ShiftModifier))
        self.input.InvokeEvent(name)
        self.update()
        event.accept()

    def mousePressEvent(self, event):
        button = self.button_names.get(event.button())
        if button:
            if event.button() == Qt.LeftButton:
                self.pointer = event.position()
            self.pointer_event(event, button+'PressEvent')

    def mouseMoveEvent(self, event):
        if event.buttons():
            self.pointer_event(event, 'MouseMoveEvent')

    def mouseReleaseEvent(self, event):
        button = self.button_names.get(event.button())
        if button:
            self.pointer_event(event, button+'ReleaseEvent')
        if event.button() == Qt.LeftButton and self.pointer is not None:
            if (event.position()-self.pointer).manhattanLength() <= 3:
                self.clicked.emit(*self.coordinate(event))
            self.pointer = None

    def wheelEvent(self, event):
        amount = event.angleDelta().y() or event.pixelDelta().y()
        if amount:
            self.pointer_event(event, 'MouseWheelForwardEvent' if amount > 0 else 'MouseWheelBackwardEvent')


class BoxAxes:
    """A camera-synchronized box-basis marker rendered over the main view."""

    def __init__(self, render_window, main_camera):
        self.renderer = vtkRenderer()
        self.renderer.SetLayer(1)
        self.renderer.SetInteractive(False)
        render_window.SetNumberOfLayers(2)
        render_window.AddRenderer(self.renderer)
        self.actor = vtkAxesActor()
        self.actor.SetShaftTypeToCylinder()
        self.actor.SetCylinderRadius(.025)
        self.actor.SetConeRadius(.12)
        self.actor.SetNormalizedTipLength(.24, .24, .24)
        self.actor.SetNormalizedShaftLength(.76, .76, .76)
        self.transform = vtkMatrix4x4()
        self.actor.SetUserMatrix(self.transform)
        axes = (
            ('x', self.actor.SetXAxisLabelText, self.actor.GetXAxisCaptionActor2D(),
             self.actor.GetXAxisShaftProperty(), self.actor.GetXAxisTipProperty(), '#d84c52'),
            ('y', self.actor.SetYAxisLabelText, self.actor.GetYAxisCaptionActor2D(),
             self.actor.GetYAxisShaftProperty(), self.actor.GetYAxisTipProperty(), '#31955b'),
            ('z', self.actor.SetZAxisLabelText, self.actor.GetZAxisCaptionActor2D(),
             self.actor.GetZAxisShaftProperty(), self.actor.GetZAxisTipProperty(), '#4089dd'),
        )
        for name, label, caption, shaft, tip, color in axes:
            label(name)
            rgb = to_rgb(color)
            shaft.SetColor(*rgb)
            tip.SetColor(*rgb)
            caption.GetTextActor().SetTextScaleModeToNone()
            style = caption.GetCaptionTextProperty()
            style.SetFontSize(13)
            style.SetColor(*rgb)
            style.BoldOn()
            style.ItalicOff()
            style.ShadowOff()
        self.actor.VisibilityOff()
        self.renderer.AddActor(self.actor)
        self.camera = self.renderer.GetActiveCamera()
        self.camera.ParallelProjectionOn()
        self.camera.SetParallelScale(1.24)
        self.sync_camera(main_camera)
        main_camera.AddObserver('ModifiedEvent', self.sync_camera)

    def resize(self, width, height):
        width, height = max(width, 1), max(height, 1)
        side = min(114, width, height)
        self.renderer.SetViewport(0, 0, side / width, side / height)

    def sync_camera(self, source, *_):
        direction = np.asarray(source.GetDirectionOfProjection())
        self.camera.SetPosition(*(-4 * direction))
        self.camera.SetViewUp(*source.GetViewUp())
        self.camera.SetClippingRange(.1, 12)

    def set_box(self, box):
        self.actor.SetVisibility(box is not None)
        if box is not None:
            lattice = box.to_matrix()
            basis = lattice / np.linalg.norm(lattice, axis=0)
            for row in range(3):
                for column in range(3):
                    self.transform.SetElement(row, column, basis[row, column])



class Viewport(QWidget):
    picked = Signal(int)
    rotated = Signal()

    def __init__(self, parent=None, *, show_axes=False):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        widget_class = CocoaVTKWidget if sys.platform == 'darwin' else VTKWidget
        self.widget = widget_class(self)
        layout.addWidget(self.widget)
        self.renderer = vtkRenderer()
        self.render_window = self.widget.GetRenderWindow()
        self.render_window.SetMultiSamples(0)
        self.renderer.SetUseFXAA(True)
        self.render_window.AddRenderer(self.renderer)
        self.interactor = self.render_window.GetInteractor()
        self.interactor.SetInteractorStyle(vtkInteractorStyleTrackballCamera())
        self.interactor.EnableRenderOff()
        self.interactor.AddObserver('InteractionEvent', self.camera_moved)
        self.interactor.AddObserver('EndInteractionEvent', self.camera_moved)
        self.widget.clicked.connect(self.select_pixel, Qt.QueuedConnection)
        self.renderer.GetActiveCamera().ParallelProjectionOn()
        self.box_axes = BoxAxes(self.render_window, self.renderer.GetActiveCamera()) if show_axes else None
        self.batches = {}
        self.overlays = []
        self.pickable = False
        self.initialized = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.box_axes:
            self.box_axes.resize(event.size().width(), event.size().height())

    def set_box_axes(self, box):
        if self.box_axes:
            self.box_axes.set_box(box)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.initialized:
            QTimer.singleShot(0, self.initialize)

    def initialize(self):
        if not self.initialized and self.isVisible():
            self.interactor.Initialize()
            self.initialized = True
            self.widget.ready = True
            self.draw()

    def draw(self):
        if self.initialized and self.isVisible():
            self.widget.update()

    def save_image(self, path):
        self.widget.render_frame()
        capture = vtkWindowToImageFilter()
        capture.ShouldRerenderOff()
        capture.SetInput(self.render_window)
        capture.ReadFrontBufferOff()
        writer = vtkPNGWriter()
        writer.SetFileName(str(path))
        writer.SetInputConnection(capture.GetOutputPort())
        writer.Write()
        if writer.GetErrorCode():
            raise OSError(f'Unable to write {path}.')

    def close_renderer(self):
        if self.initialized:
            self.widget.ready = False
            self.widget.Finalize()
            self.initialized = False

    def set_theme(self, palette):
        self.renderer.SetBackground(*to_rgb(palette['canvas']))

    def reset_camera(self):
        camera = self.renderer.GetActiveCamera()
        camera.SetPosition(1, -1, 1)
        camera.SetFocalPoint(0, 0, 0)
        camera.SetViewUp(0, 0, 1)
        self.renderer.ResetCamera()
        self.renderer.ResetCameraClippingRange()
        self.draw()

    def zoom(self, factor):
        self.renderer.GetActiveCamera().Zoom(factor)
        self.draw()

    def clear_overlays(self):
        for actor, _ in self.overlays:
            self.renderer.RemoveActor(actor)
        self.overlays.clear()

    def clear(self):
        self.clear_overlays()
        for batch in self.batches.values():
            self.renderer.RemoveActor(batch.actor)
        self.batches.clear()

    def _actor(self, data, color, opacity=1, cell_colors=None, ids=None, width=1):
        mapper = vtkPolyDataMapper()
        mapper.SetInputData(data)
        if cell_colors is not None:
            data.GetCellData().SetScalars(numpy_to_vtk(np.asarray(cell_colors, dtype=np.uint8), deep=True))
            mapper.SetScalarModeToUseCellData()
            mapper.SetColorModeToDirectScalars()
        actor = vtkActor()
        actor.SetMapper(mapper)
        prop = actor.GetProperty()
        prop.SetColor(*to_rgb(color))
        prop.SetOpacity(opacity)
        prop.SetLineWidth(width)
        prop.SetInterpolationToFlat()
        if cell_colors is not None:
            prop.LightingOff()
        actor.SetPickable(ids is not None)
        self.renderer.AddActor(actor)
        self.overlays.append((actor, ids))

    def lines(self, segments, color, width=1):
        if not len(segments):
            return
        data = vtkPolyData()
        data.SetPoints(points(np.reshape(segments, (-1, 3))))
        data.SetLines(cells(np.arange(len(segments)*2), 2))
        self._actor(data, color, width=width)

    def particles(self, frame, ids, *, palette, shapes, fractions, colors, overrides, selected,
                  cutoff, bond_color, ambient_occlusion=0, repetitions=(1, 1, 1)):
        self.clear_overlays()
        active = set()
        if ambient_occlusion > 0:
            figure = scene(frame, ids, shapes=shapes, picking=True, volume_fractions=fractions,
                           type_colors=colors, particle_colors=overrides,
                           ambient_occlusion=ambient_occlusion)
            self._plotly_particles(figure, selected)
        else:
            source_size = min(length / count for length, count in zip(
                (frame.box.Lx, frame.box.Ly, frame.box.Lz), repetitions
            ))
            for type_id in np.unique(frame.types[ids]):
                subset = ids[frame.types[ids] == type_id]
                name = frame.names[type_id]
                shape = frame.shapes[type_id] if shapes and type_id < len(frame.shapes) else {}
                vertices, rounding = polyhedron_geometry(shape)
                key = (name, vertices, rounding)
                active.add(key)
                if key not in self.batches:
                    source = polyhedron_mesh(vertices, rounding) if vertices else sphere_glyph_mesh()
                    self.batches[key] = GlyphBatch(source, rounded=rounding > 0)
                    self.renderer.AddActor(self.batches[key].actor)
                base = colors.get(name, default_particle_color(frame.shapes, type_id))
                gold = '#ffb000'
                scale = np.cbrt(fractions.get(name, 1.))
                if not vertices:
                    diameter = shape.get('diameter') if shape.get('type') == 'Sphere' else None
                    scale *= (.5 * diameter if diameter and diameter > 0 else
                              .010 * source_size)
                if selected or overrides:
                    rgb = rgb_array([gold if i in selected else overrides.get(i, base) for i in subset])
                else:
                    rgb = np.tile(rgb_array([base]), (len(subset), 1))
                self.batches[key].update(frame.positions[subset], frame.orientations[subset], scale, rgb, subset)
        for key, batch in self.batches.items():
            batch.actor.SetVisibility(key in active)
        # Bound the renderer cache if a trajectory changes shape definitions.
        for key in list(self.batches):
            if len(self.batches) <= max(24, len(active)):
                break
            if key not in active:
                self.renderer.RemoveActor(self.batches.pop(key).actor)
        corners = frame.box.make_absolute(np.array(list(np.ndindex(2, 2, 2)), dtype=float))
        self.lines([[corners[n], corners[n ^ bit]] for n in range(8)
                    for bit in (1, 2, 4) if not n & bit], palette['wire'], 1.5)
        if cutoff:
            self.lines(bond_segments(frame.positions[ids], cutoff, frame.box), bond_color, 1.2)
        camera = self.renderer.GetActiveCamera()
        scale = camera.GetParallelScale()
        self.renderer.ResetCameraClippingRange()
        camera.SetParallelScale(scale)
        self.draw()

    def _plotly_particles(self, figure, selected):
        """Use the shared ray-traced per-facet colors when AO is enabled."""
        for trace in figure.data:
            if trace.type == 'mesh3d':
                data = vtkPolyData()
                data.SetPoints(points(np.column_stack((trace.x, trace.y, trace.z))))
                data.SetPolys(cells(np.column_stack((trace.i, trace.j, trace.k)), 3))
                ids = trace.meta.get('faceParticleIds') if isinstance(trace.meta, dict) else None
                rgb = trace.facecolor
                if ids is not None:
                    rgb = [('#ffb000' if i in selected else c) for i, c in zip(ids, rgb)]
                opacity = 1 if trace.opacity is None else trace.opacity
                self._actor(data, trace.color or '#dedfe2', opacity,
                            rgb_array(rgb) if rgb is not None else None, ids)
            elif trace.mode == 'markers':
                ids = np.asarray(trace.customdata) if trace.customdata is not None else np.arange(len(trace.x))
                data = vtkPolyData()
                data.SetPoints(points(np.column_stack((trace.x, trace.y, trace.z))))
                data.SetVerts(cells(np.arange(len(ids)), 1))
                values = trace.marker.color
                if isinstance(values, str) or values is None:
                    values = [values or '#246d96'] * len(ids)
                colors = ['#ffb000' if i in selected else c for i, c in zip(ids, values)]
                self._actor(data, '#246d96', cell_colors=rgb_array(colors), ids=ids)
                self.overlays[-1][0].GetProperty().SetPointSize(trace.marker.size or 4)

    def analysis_scene(self, figure):
        self.clear()
        self._plotly_particles(figure, set())
        for trace in figure.data:
            if trace.type == 'scatter3d' and 'lines' in trace.mode:
                coords = np.column_stack((trace.x, trace.y, trace.z))
                mask = np.isfinite(coords).all(axis=1)
                segment = mask[1:] & mask[:-1]
                if np.any(segment):
                    self.lines(np.stack((coords[:-1][segment], coords[1:][segment]), axis=1),
                               trace.line.color or '#64748b', 1.5)
        self.renderer.ResetCameraClippingRange()
        self.draw()

    def sphere(self, intensity, *, initialize=False):
        if initialize or not hasattr(self, 'sphere_data'):
            self.clear()
            vertices, faces, _, _, _ = sphere_geometry()
            self.sphere_data = vtkPolyData()
            self.sphere_data.SetPoints(points(vertices))
            self.sphere_data.SetPolys(cells(faces, 3))
            self._actor(self.sphere_data, '#dddddd')
            prop = self.overlays[-1][0].GetProperty()
            prop.LightingOff()
            mapper = self.overlays[-1][0].GetMapper()
            mapper.SetScalarModeToUsePointData()
            mapper.SetColorModeToDirectScalars()
        from matplotlib import colormaps
        color = (colormaps['afmhot'](np.asarray(intensity))[:, :3] * 255).astype(np.uint8)
        self.sphere_data.GetPointData().SetScalars(numpy_to_vtk(color, deep=True))
        self.sphere_data.Modified()
        if initialize:
            self.reset_camera()
        else:
            self.draw()

    def follow(self, source):
        other = source.renderer.GetActiveCamera()
        direction = np.asarray(other.GetDirectionOfProjection())
        camera = self.renderer.GetActiveCamera()
        center = np.asarray(camera.GetFocalPoint())
        camera.SetPosition(*(center - direction * camera.GetDistance()))
        camera.SetViewUp(*other.GetViewUp())
        self.renderer.ResetCameraClippingRange()
        self.draw()

    def camera_moved(self, *_):
        self.draw()
        self.rotated.emit()

    def select_pixel(self, x, y):
        if self.pickable:
            picked = self.pick(x, y)
            if picked is not None:
                self.picked.emit(picked)

    def pick(self, x, y):
        """Intersect the visible camera ray with the exact VTK mesh of each candidate."""
        lookup = {actor: ids for actor, ids in self.overlays if ids is not None}
        if lookup:
            picker = vtkCellPicker()
            picker.SetTolerance(.001)
            if picker.Pick(x, y, 0, self.renderer) and picker.GetActor() in lookup:
                ids = lookup[picker.GetActor()]
                face = picker.GetCellId()
                return int(ids[face]) if 0 <= face < len(ids) else None
            return None

        def world(depth):
            self.renderer.SetDisplayPoint(x, y, depth)
            self.renderer.DisplayToWorld()
            wx, wy, wz, w = self.renderer.GetWorldPoint()
            return np.array([wx, wy, wz]) / w

        near, far = world(0), world(1)
        ray = far - near
        ray_length = np.linalg.norm(ray)
        direction = ray / ray_length
        best = 1.
        selected = None
        for batch in self.batches.values():
            if not batch.actor.GetVisibility():
                continue
            relative = batch.centers - near
            along = relative @ direction
            radius = batch.radius * batch.scale
            perpendicular = relative - along[:, None] * direction
            candidates = np.flatnonzero(
                (along >= -radius) & (along-radius <= best*ray_length) &
                (np.einsum('ij,ij->i', perpendicular, perpendicular) <= radius**2)
            )
            for index in candidates[np.argsort(along[candidates])]:
                center = batch.centers[index]
                inverse = rowan.conjugate(batch.orientation[index])
                local_near, local_far = rowan.rotate(inverse, np.array([near-center, far-center])) / batch.scale
                hit = reference(0.)
                if batch.locator.IntersectWithLine(local_near, local_far, 1e-7, hit,
                                                   [0., 0., 0.], [0., 0., 0.],
                                                   reference(0), reference(0)) and float(hit) < best:
                    selected = int(batch.ids[index])
                    best = float(hit)
        return selected
