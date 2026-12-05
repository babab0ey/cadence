"""Render full frames, file captions and committed annotations for copying."""

import math
from dataclasses import dataclass

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from core.image_loader import MAX_IMAGE_PIXELS


MAX_GRID_PIXELS = 24_000_000
MAX_GRID_EDGE = 8192
MAX_SINGLE_EDGE = 32767
CELL_GAP = 8


@dataclass(frozen=True)
class ClipboardFrame:
    row: int
    column: int
    name: str
    bounds: QtCore.QRectF
    items: tuple[QtWidgets.QGraphicsItem, ...]


def describe_frame(row, column, name, image_item, annotations):
    """Select the image and committed, visible markups in scene stacking order."""
    scene = image_item.scene()
    if scene is None or image_item.pixmap().isNull():
        raise RuntimeError("Буфер изображения пуст")

    def include(item):
        if item.scene() is not scene or not item.isVisible() or item.effectiveOpacity() <= 0:
            return
        if not isinstance(item, QtWidgets.QGraphicsItemGroup):
            allowed.add(item)
        for child in item.childItems():
            include(child)

    # Metadata overlays are children of the image item. Include only the
    # image itself from that branch, plus the separately tracked user marks.
    allowed = {image_item}
    for annotation in annotations:
        include(annotation)
    ordered = tuple(item for item in scene.items(Qt.SortOrder.AscendingOrder) if item in allowed)
    image_bounds = image_item.sceneBoundingRect()
    bounds = image_bounds
    for item in ordered:
        bounds = bounds.united(item.sceneBoundingRect())
    # Align to the image's own pixel grid, including half-pixel scene origins
    # after rotation of frames with mixed odd/even dimensions.
    aligned = bounds.translated(-image_bounds.topLeft()).toAlignedRect()
    return ClipboardFrame(row, column, name, QtCore.QRectF(aligned).translated(image_bounds.topLeft()), ordered)


def _caption_layout(name, font, width):
    layout = QtGui.QTextLayout(name, font)
    options = QtGui.QTextOption()
    options.setWrapMode(QtGui.QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(options)
    layout.beginLayout()
    height = 0.0
    while (line := layout.createLine()).isValid():
        line.setLineWidth(width)
        line.setPosition(QtCore.QPointF(0, height))
        height += line.height()
    layout.endLayout()
    return layout, math.ceil(height)


def _paint_frame(painter, frame, target):
    scale = min(1.0, target.width() / frame.bounds.width(), target.height() / frame.bounds.height())
    left = target.x() + math.floor((target.width() - frame.bounds.width() * scale) / 2)
    top = target.y() + math.floor((target.height() - frame.bounds.height() * scale) / 2)
    painter.save()
    try:
        painter.setClipRect(target)
        painter.translate(left, top)
        painter.scale(scale, scale)
        painter.translate(-frame.bounds.x(), -frame.bounds.y())
        option = QtWidgets.QStyleOptionGraphicsItem()
        option.state = QtWidgets.QStyle.StateFlag.State_Enabled
        for item in frame.items:
            painter.save()
            try:
                painter.setWorldTransform(item.sceneTransform(), True)
                painter.setOpacity(item.effectiveOpacity())
                if isinstance(item, QtWidgets.QGraphicsPixmapItem):
                    painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, scale < 1.0)
                    painter.drawPixmap(item.offset(), item.pixmap())
                else:
                    option.exposedRect = item.boundingRect()
                    item.paint(painter, option, None)
            finally:
                painter.restore()
    finally:
        painter.restore()


def compose_image_grid(frames, rows, columns):
    """Render a clipboard image at native frame scale where space permits."""
    native_width = max(frame.bounds.width() for frame in frames)
    native_height = max(frame.bounds.height() for frame in frames)
    gap_x, gap_y = CELL_GAP * (columns - 1), CELL_GAP * (rows - 1)
    single = rows == columns == 1
    max_edge = MAX_SINGLE_EDGE if single else MAX_GRID_EDGE
    max_pixels = MAX_IMAGE_PIXELS if single else MAX_GRID_PIXELS
    raw_width = columns * native_width + gap_x
    raw_height = rows * native_height + gap_y
    scale = min(1.0, max_edge / raw_width, max_edge / raw_height,
                math.sqrt(max_pixels / (raw_width * raw_height)))

    while True:
        cell_width = max(128, math.floor(native_width * scale))
        frame_height = max(1, math.floor(native_height * scale))
        font = QtGui.QFont(QtWidgets.QApplication.font())
        font.setPixelSize(max(12, round(cell_width * 0.036)))
        padding = max(6, round(font.pixelSize() / 2))
        captions = [_caption_layout(frame.name, font, cell_width - 2 * padding) for frame in frames]
        caption_height = max(height for _, height in captions) + 2 * padding
        cell_height = caption_height + frame_height
        width = columns * cell_width + gap_x
        height = rows * cell_height + gap_y
        fit = min(max_edge / width, max_edge / height, math.sqrt(max_pixels / (width * height)))
        if fit >= 1:
            break
        scale *= fit * 0.99

    image_format = (QtGui.QImage.Format.Format_ARGB32_Premultiplied if single else
                    QtGui.QImage.Format.Format_RGB32)
    image = QtGui.QImage(width, height, image_format)
    if image.isNull():
        raise MemoryError("Не удалось создать общую картинку")
    image.fill(Qt.GlobalColor.transparent if single else Qt.GlobalColor.black)
    painter = QtGui.QPainter(image)
    try:
        painter.setRenderHints(QtGui.QPainter.RenderHint.Antialiasing |
                               QtGui.QPainter.RenderHint.TextAntialiasing |
                               QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        for frame, (caption, _) in zip(frames, captions):
            x = frame.column * (cell_width + CELL_GAP)
            y = frame.row * (cell_height + CELL_GAP)
            painter.fillRect(x, y, cell_width, caption_height, QtGui.QColor("#252422"))
            painter.setPen(QtGui.QColor("#FAF8F3"))
            caption.draw(painter, QtCore.QPointF(x + padding, y + padding))
            target = QtCore.QRectF(x, y + caption_height, cell_width, frame_height)
            _paint_frame(painter, frame, target)
    finally:
        painter.end()
    return image
