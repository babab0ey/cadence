import math
from PyQt6 import QtWidgets, QtGui, QtCore
from PyQt6.QtCore import Qt
from tools.tool_manager import GraphicsItemCommand
from tools.measure_label import MeasurementLabel
from core.measurements import unit_label


class RulerTool:
    def __init__(self, view):
        self.view = view
        self.measure_start = None
        self.measure_line = None
        self.measure_text = None

    def on_press(self, pos, scene, scale):
        if self.measure_line and self.measure_line.scene() == scene:
            scene.removeItem(self.measure_line)
        if self.measure_text and self.measure_text.scene() == scene:
            scene.removeItem(self.measure_text)
        self.measure_line = None
        self.measure_text = None
        self.measure_start = pos

    def on_move(self, pos, scene, scale):
        if self.measure_start is None or not scene:
            return
        pen_width = max(1.0, 2.0 / scale) if scale > 1e-6 else 2.0
        pen = QtGui.QPen(Qt.PenStyle.SolidLine)
        pen.setWidthF(pen_width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setColor(Qt.GlobalColor.red)
        if not self.measure_line:
            self.measure_line = scene.addLine(QtCore.QLineF(self.measure_start, pos), pen)
            self.measure_line.setZValue(5)
        else:
            self.measure_line.setLine(QtCore.QLineF(self.measure_start, pos))
            self.measure_line.setPen(pen)
        if self.measure_text and self.measure_text.scene() == scene:
            scene.removeItem(self.measure_text)
        self.measure_text = None

    def on_release(self, pos, scene, scale):
        if self.measure_start is None or not self.measure_line or not scene:
            self.cleanup(scene)
            return
        line = QtCore.QLineF(self.measure_start, pos)
        self.measure_line.setLine(line)
        min_len_pixels = 2.0
        if line.length() >= min_len_pixels:
            vector = self.view.physical_delta(line.p1(), line.p2())
            dist = math.hypot(vector.x(), vector.y())
            unit = unit_label(self.view.pixel_spacing, getattr(self.view.measurement_data, "spacing_source", ""))
            mid_point = line.center()
            if self.measure_text and self.measure_text.scene() == scene:
                scene.removeItem(self.measure_text)
            self.measure_text = MeasurementLabel(f" {dist:.5g} {unit} ", scale)
            scene.addItem(self.measure_text)
            offset = QtCore.QPointF(2.0 / scale if scale > 1e-6 else 2.0,
                                    -2.0 / scale if scale > 1e-6 else -2.0)
            self.measure_text.setPos(mid_point + offset)
            pen_width = max(1.0, 2.0 / scale) if scale > 1e-6 else 2.0
            final_pen = self.measure_line.pen()
            final_pen.setColor(Qt.GlobalColor.red)
            final_pen.setWidthF(pen_width)
            self.measure_line.setPen(final_pen)
            group = scene.createItemGroup([self.measure_line, self.measure_text])
            self.view.undo_stack.push(GraphicsItemCommand(scene, group, self.view.measurement_items))
            self.measure_start = None
            self.measure_line = None
            self.measure_text = None
        else:
            self.cleanup(scene)

    def cleanup(self, scene):
        if self.measure_line and self.measure_line.scene() == scene:
            scene.removeItem(self.measure_line)
        if self.measure_text and self.measure_text.scene() == scene:
            scene.removeItem(self.measure_text)
        self.measure_line = None
        self.measure_text = None
        self.measure_start = None

    def clear_temp(self, scene):
        """Use the cleanup contract shared by the other drawing tools."""
        self.cleanup(scene)
