"""Controls and charts for the native UCrysPy workspace."""
from html import escape
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QTextBrowser, QToolButton, QVBoxLayout, QWidget


class TrajectoryUpload(QPushButton):
    file_dropped = Signal(str)

    def __init__(self):
        super().__init__('Upload')
        self.setAcceptDrops(True)

    @staticmethod
    def dropped_path(event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            path = urls[0].toLocalFile()
            if Path(path).suffix.lower() in ('.gsd', '.pos'):
                return path
        return None

    def dragEnterEvent(self, event):
        if self.dropped_path(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        path = self.dropped_path(event)
        if path:
            event.acceptProposedAction()
            self.file_dropped.emit(path)
        else:
            event.ignore()


class Section(QFrame):
    def __init__(self, title, expanded=False):
        super().__init__()
        self.setObjectName('Section')
        self.header = QToolButton(text=title, checkable=True, checked=expanded)
        self.header.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.header.setSizePolicy(self.header.sizePolicy().Policy.Expanding,
                                  self.header.sizePolicy().Policy.Fixed)
        self.body = QWidget()
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(8, 4, 8, 8)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.body)
        self.header.toggled.connect(self.expand)
        self.expand(expanded)

    def expand(self, open_):
        self.header.setChecked(open_)
        self.header.setArrowType(Qt.DownArrow if open_ else Qt.RightArrow)
        self.body.setVisible(open_)

    def set_controls_enabled(self, enabled):
        """Enable data controls independently of this section's disclosure button."""
        for widget in self.body.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            if isinstance(widget, Section):
                widget.set_controls_enabled(enabled)
            else:
                widget.setEnabled(enabled)


def caption(text=''):
    label = QLabel(text)
    label.setObjectName('Caption')
    label.setWordWrap(True)
    return label


class CellDetails(Section):
    """Collapsible, selectable results for the current unit-cell candidate."""

    def __init__(self):
        super().__init__('Unit cell details')
        self.header.setAccessibleName('Unit cell details')
        self.header.setToolTip('Expand or collapse the unit cell details')
        self.text = QTextBrowser()
        self.text.setAccessibleName('Unit cell parameters and fractional basis coordinates')
        self.text.setFrameShape(QFrame.NoFrame)
        self.text.setMinimumHeight(80)
        self.text.setMaximumHeight(260)
        self.text.document().setDocumentMargin(4)
        self.rows.addWidget(self.text)
        self._result = None

    def show_result(self, cell, symmetry, species, colors):
        if self._result is not None and all(
            current is previous for current, previous in zip((cell, symmetry, species, colors), self._result)
        ):
            return
        self._result = (cell, symmetry, species, colors)
        match = symmetry or {}
        number = match.get('number')
        status = 'Awaiting calculation' if symmetry is None else 'No compatible space group found'
        symbol = match.get('symbol') if number is not None else status
        summary = f"{symbol} ({number})" if number is not None else f"{len(cell['site_ids']):,} sites"
        self.header.setText(f'Unit cell details   ·   {summary}')
        self.text.setStyleSheet(f"QTextBrowser {{ background: {colors['panel']}; }}")

        def fmt(value):
            return f'{value:.8g}' if value != 0 else '0'

        def table(headers, rows):
            border = colors['edge']
            heading = (f"<tr style='background-color:{colors['subtle']}'>"
                       + ''.join(f"<th align='left'>{escape(str(label))}</th>" for label in headers)
                       + '</tr>')
            body = ''.join(
                '<tr>' + ''.join(f'<td>{escape(str(value))}</td>' for value in row) + '</tr>'
                for row in rows
            )
            return (f"<table width='100%' cellspacing='0' cellpadding='4' border='1' "
                    f"style='border-color:{border}; border-collapse:collapse'>{heading}{body}</table>")

        summary_rows = [
            ('Space group', symbol),
            ('International number', number if number is not None else '—'),
            ('Crystal class', cell['crystal_class'].title()),
            ('Bravais centering', cell['centering']),
            ('Cell volume', fmt(cell['volume'])),
            ('Reference particle ID', cell['reference']),
            ('Sites in displayed cell', len(cell['site_ids'])),
            ('Effective Bravais sites', cell['effective_bravais_sites']),
            ('Hull volume increase', f"{cell['hull_volume_fraction']:.4%}"),
        ]
        if number is not None:
            summary_rows.extend([
                ('Symmetry distance tolerance', fmt(match['symprec'])),
                ('Symmetry angle tolerance', f"{fmt(match['angle_tolerance'])}°"),
            ])
        parameters = cell['parameters']
        vectors = [
            (axis, *(fmt(component) for component in vector), fmt(length))
            for axis, vector, length in zip(('a', 'b', 'c'), cell['vectors'], parameters[:3])
        ]
        angles = [tuple(f'{fmt(angle)}°' for angle in parameters[3:])]
        basis = [
            (i, species[type_id], type_id, *(fmt(value) for value in values))
            for i, (type_id, values) in enumerate(zip(
                match.get('type_ids', ()), match.get('fractional_sites', ())
            ), start=1)
        ]

        def heading(label):
            return f"<h3 style='color:{colors['teal']}; margin-top:12px'>{label}</h3>"

        html = (
            f"<body style='color:{colors['ink']}'>"
            + table(('Symmetry and cell', 'Value'), summary_rows)
            + heading('Lattice vectors (Cartesian)')
            + table(('Vector', 'x', 'y', 'z', 'Length'), vectors)
            + heading('Lattice angles')
            + table(('α (b, c)', 'β (a, c)', 'γ (a, b)'), angles)
            + heading('Fractional basis coordinates')
            + (table(('Site', 'Type', 'Type ID', 'u', 'v', 'w'), basis)
               if basis else '<p>Select Determine space group and basis to calculate these coordinates.</p>')
            + '</body>'
        )
        self.text.setHtml(html)
        self.text.verticalScrollBar().setValue(0)


class LineChart(QWidget):
    def __init__(self, xlabel='Distance', ylabel='g(r)', *, hover=False):
        super().__init__()
        self.setMinimumHeight(130)
        self.setMouseTracking(hover)
        self.hover_index = None
        self.xlabel, self.ylabel = xlabel, ylabel
        self.x = self.y = np.array([])
        self.colors = None
        self.message = ''

    def update_data(self, x=(), y=(), message=''):
        self.x, self.y = np.asarray(x), np.asarray(y)
        self.hover_index = None
        self.message = message
        self.update()

    def _plot_rect(self):
        return QRectF(46, 10, max(10, self.width()-59), max(10, self.height()-42))

    def _x_range(self):
        start = float(self.x.min())
        return start, max(float(self.x.max())-start, 1e-12)

    def mouseMoveEvent(self, event):
        if not self.hasMouseTracking():
            return super().mouseMoveEvent(event)
        axis = self._plot_rect()
        index = None
        if self.x.size and axis.contains(event.position()):
            start, span = self._x_range()
            x = start + (event.position().x()-axis.left()) / axis.width() * span
            index = int(np.argmin(np.abs(self.x - x)))
        if self.hover_index != index:
            self.hover_index = index
            self.update()

    def leaveEvent(self, event):
        if self.hover_index is not None:
            self.hover_index = None
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        if self.colors is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        colors = self.colors
        p.fillRect(self.rect(), QColor(colors['panel']))
        p.setPen(QColor(colors['ink']))
        if not len(self.x):
            p.drawText(self.rect(), Qt.AlignCenter, self.message)
            return
        axis = self._plot_rect()
        x0, span_x = self._x_range()
        y0, y1 = min(0., float(self.y.min())), float(self.y.max())
        span_y = max(y1-y0, 1e-12)
        for tick in range(5):
            f = tick/4
            x, y = axis.left()+axis.width()*f, axis.bottom()-axis.height()*f
            p.setPen(QColor(colors['edge']))
            p.drawLine(QPointF(axis.left(), y), QPointF(axis.right(), y))
            p.drawLine(QPointF(x, axis.top()), QPointF(x, axis.bottom()))
            p.setPen(QColor(colors['ink']))
            p.drawText(QRectF(x-22, axis.bottom()+2, 44, 15), Qt.AlignCenter, f'{x0+f*span_x:.3g}')
            p.drawText(QRectF(0, y-7, 41, 15), Qt.AlignRight | Qt.AlignVCenter, f'{y0+f*span_y:.3g}')
        p.drawText(QRectF(axis.left(), axis.bottom()+16, axis.width(), 15), Qt.AlignCenter, self.xlabel)
        p.save()
        p.translate(10, axis.center().y())
        p.rotate(-90)
        p.drawText(QRectF(-axis.height()/2, -7, axis.height(), 15), Qt.AlignCenter, self.ylabel)
        p.restore()
        p.setPen(QPen(QColor(colors['line']), 1.65))
        points = QPolygonF([QPointF(axis.left()+(x-x0)*axis.width()/span_x,
                                   axis.bottom()-(y-y0)*axis.height()/span_y)
                            for x, y in zip(self.x, self.y)])
        p.drawPolyline(points)
        if self.hover_index is not None:
            self._draw_hover(p, axis, points[self.hover_index])

    def _draw_hover(self, painter, axis, point):
        colors = self.colors
        painter.setPen(QPen(QColor(colors['line']), 1, Qt.DashLine))
        painter.drawLine(QPointF(point.x(), axis.top()), QPointF(point.x(), axis.bottom()))
        painter.setPen(QPen(QColor(colors['panel']), 1.5))
        painter.setBrush(QColor(colors['line']))
        painter.drawEllipse(point, 4, 4)

        index = self.hover_index
        labels = (f'{self.xlabel}  {self.x[index]:.8g}', f'{self.ylabel}  {self.y[index]:.8g}')
        font = painter.fontMetrics()
        margin = 6
        width = max(font.horizontalAdvance(label) for label in labels) + 2 * margin
        height = 2 * font.height() + 2 * margin
        x = point.x() + 10
        if x + width > self.width() - 4:
            x = point.x() - width - 10
        x = max(4, x)
        y = min(max(4, point.y() - height - 8), self.height() - height - 4)
        box = QRectF(x, y, width, height)
        painter.setPen(QColor(colors['edge']))
        painter.setBrush(QColor(colors['panel']))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(QColor(colors['ink']))
        for row, label in enumerate(labels):
            painter.drawText(QPointF(x + margin, y + margin + font.ascent() + row * font.height()), label)
