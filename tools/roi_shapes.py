from PyQt6 import QtWidgets, QtGui, QtCore
from PyQt6.QtCore import Qt
from tools.tool_manager import GraphicsItemCommand
from tools.measure_label import MeasurementLabel
from core.measurements import region_stats, format_region


class RoiRectTool:
    shape = "rect"

    def __init__(self, view):
        self.view = view
        self.roi_start = None
        self.item = None

    def on_press(self, pos, scene, scale):
        self.clear_temp(scene)
        self.roi_start = pos

    def on_move(self, pos, scene, scale):
        if self.roi_start is None:
            return
        rect = QtCore.QRectF(self.roi_start, pos).normalized()
        if self.item is None:
            pen = QtGui.QPen(QtGui.QColor("#73DBDC"), max(1., 1.8 / scale), Qt.PenStyle.DashLine)
            create = scene.addEllipse if self.shape == "ellipse" else scene.addRect
            self.item = create(rect, pen)
            self.item.setBrush(QtGui.QColor(66, 202, 200, 30))
            self.item.setZValue(5)
        self.item.setRect(rect)

    def on_release(self, pos, scene, scale):
        self.on_move(pos, scene, scale)
        if self.item is not None:
            self._finalize_roi(self.item, self.shape, scene, scale)
        self.roi_start = self.item = None

    def clear_temp(self, scene):
        if self.item is not None and self.item.scene() == scene:
            scene.removeItem(self.item)
        self.item = self.roi_start = None

    def _finalize_roi(self, item, shape_type, scene, scale):
        data = self.view.measurement_data
        if data is None or data.original_array is None:
            scene.removeItem(item)
            return
        # The pen expands sceneBoundingRect by a zoom-dependent amount.
        # Measure the actual contour in native image coordinates instead.
        native = self.view._annotation_transform.inverted()[0]
        polygon = None
        if shape_type == "polygon":
            points = native.map(item.polygon())
            polygon = [(p.x(), p.y()) for p in points]
            source = points.boundingRect()
        else:
            source = native.mapRect(item.rect())
        if min(source.width(), source.height()) < 1:
            scene.removeItem(item)
            return
        try:
            stats = region_stats(data, source.getCoords(), shape_type, polygon)
        except ValueError:
            scene.removeItem(item)
            return
        if not stats.count:
            scene.removeItem(item)
            return
        box_image = self.view.pixmap_item_ref.sceneBoundingRect()
        source = source.intersected(QtCore.QRectF(0, 0, data.original_array.shape[1], data.original_array.shape[0]))
        if shape_type in ("ellipse", "rect") and not box_image.contains(item.rect()):
            # Show only the measured part. Clamping the ellipse's bounding box
            # would change its centre and include different pixels.
            path, crop = QtGui.QPainterPath(), QtGui.QPainterPath()
            crop.addRect(box_image)
            if shape_type == "ellipse":
                path.addEllipse(item.rect())
            else:
                path.addRect(item.rect())
            clipped = scene.addPath(path.intersected(crop), item.pen(), item.brush())
            clipped.setZValue(item.zValue())
            scene.removeItem(item)
            item = clipped
        label = MeasurementLabel(format_region(data, stats), scale)
        scene.addItem(label)
        pen = item.pen()
        pen.setStyle(Qt.PenStyle.SolidLine)
        item.setPen(pen)
        rect = item.sceneBoundingRect()
        box = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        gap = 5 / scale
        w, h = label.boundingRect().width(), label.boundingRect().height()
        x = rect.right() + gap
        if x + w > box.right():
            x = rect.left() - gap - w
        if x < box.left():
            x = min(rect.left(), box.right()-w-gap)
        label.setPos(max(box.left(), x), max(box.top(), min(rect.top(), box.bottom()-h-gap)))
        group = scene.createItemGroup([item, label])
        group.roi_bounds = source
        group.region = stats
        self.view.undo_stack.push(GraphicsItemCommand(scene, group, self.view.measurement_items))


class RoiEllipseTool(RoiRectTool):
    shape = "ellipse"


class PolygonTool:
    def __init__(self, view):
        self.view = view
        self.polygon_points = []
        self.polygon_item = None

    def on_press(self, pos, scene, scale):
        self.polygon_points.append(pos)
        if not self.polygon_item:
            self.polygon_item = QtWidgets.QGraphicsPolygonItem()
            pen_width = max(1.0, 2.0 / scale) if scale > 1e-6 else 2.0
            pen = QtGui.QPen(Qt.PenStyle.SolidLine)
            pen.setWidthF(pen_width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setColor(Qt.GlobalColor.blue)
            pen.setStyle(Qt.PenStyle.DashLine)
            self.polygon_item.setPen(pen)
            self.polygon_item.setBrush(QtGui.QBrush(QtGui.QColor(0, 0, 255, 50)))
            self.polygon_item.setZValue(5)
            scene.addItem(self.polygon_item)
        poly = QtGui.QPolygonF(self.polygon_points)
        self.polygon_item.setPolygon(poly)

    def on_move(self, pos, scene, scale):
        if not self.polygon_points or not self.polygon_item:
            return
        temp_points = self.polygon_points + [pos]
        self.polygon_item.setPolygon(QtGui.QPolygonF(temp_points))

    def on_release(self, pos, scene, scale):
        pass

    def finish_polygon(self, scene, scale):
        if self.polygon_item and len(self.polygon_points) > 2:
            rect_tool = RoiRectTool(self.view)
            rect_tool._finalize_roi(self.polygon_item, "polygon", scene, scale)
        elif self.polygon_item and self.polygon_item.scene() == scene:
            scene.removeItem(self.polygon_item)
        self.polygon_points = []
        self.polygon_item = None

    def clear_temp(self, scene):
        if self.polygon_item and self.polygon_item.scene() == scene:
            scene.removeItem(self.polygon_item)
        self.polygon_points = []
        self.polygon_item = None
