from PyQt6 import QtCore, QtGui, QtWidgets


class MeasurementLabel(QtWidgets.QGraphicsSimpleTextItem):
    """High contrast on both light and dark pixels, including clipboard copies."""
    _is_measurement_text = True

    def __init__(self, value, scale):
        super().__init__(value)
        self.setBrush(QtGui.QColor("#FFFAF1"))
        self.setFont(QtGui.QFont("Segoe UI", max(1, round(11 / max(scale, .001))), QtGui.QFont.Weight.DemiBold))
        self.setZValue(6)

    def paint(self, painter, option, widget=None):
        painter.save()
        painter.fillRect(self.boundingRect(), QtGui.QColor(19, 19, 18, 220))
        super().paint(painter, option, widget)
        painter.restore()


def upright(group, image):
    # Only cancel the linear orientation, preserving the anchor on the image.
    m = group.sceneTransform()
    inverse, ok = QtGui.QTransform(m.m11(), m.m12(), m.m21(), m.m22(), 0, 0).inverted()
    if ok:
        for child in group.childItems():
            if isinstance(child, MeasurementLabel):
                if not hasattr(child, "_label_anchor"):
                    child._label_anchor = child.pos()
                child.setPos(child._label_anchor)
                child.setTransform(inverse)
                if image is not None:
                    # Keep the text inside the frame when a turn places it near an edge.
                    box = image.sceneBoundingRect()
                    rect = child.sceneBoundingRect()
                    dx = max(box.left()-rect.left(), min(0., box.right()-rect.right()))
                    dy = max(box.top()-rect.top(), min(0., box.bottom()-rect.bottom()))
                    if dx or dy:
                        child.setPos(child.pos() + inverse.map(QtCore.QPointF(dx, dy)))
