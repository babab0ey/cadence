from PyQt6 import QtCore

from core.errors import wrap_unexpected_error
from core.image_loader import apply_adjustments_pipeline, load_generic_file, load_thumbnail_qimage
from core.logging_config import get_logger
from core.workspace_manager import collect_study_files, sort_files_for_mammo


logger = get_logger("tasks")


class FileLoadSignals(QtCore.QObject):
    succeeded = QtCore.pyqtSignal(int, object)
    failed = QtCore.pyqtSignal(int, object)


class FileLoadTask(QtCore.QRunnable):
    def __init__(
        self,
        token: int,
        file_path: str,
        frame_index: int = 0,
        brightness: int = 0,
        contrast: float = 1.0,
        negative: bool = False,
        window_level_override=None,
    ):
        super().__init__()
        self.token = token
        self.file_path = file_path
        self.frame_index = frame_index
        self.brightness = brightness
        self.contrast = contrast
        self.negative = negative
        self.window_level_override = window_level_override
        self.cancelled = False
        self.signals = FileLoadSignals()
        self.setAutoDelete(True)

    @QtCore.pyqtSlot()
    def run(self):
        if self.cancelled:
            return
        try:
            view_data = load_generic_file(self.file_path, frame_index=self.frame_index)
            if self.window_level_override is not None:
                view_data.wc, view_data.ww = self.window_level_override
            apply_adjustments_pipeline(
                view_data,
                self.brightness,
                self.contrast,
                self.negative,
            )
            self.signals.succeeded.emit(self.token, view_data)
        except BaseException as exc:
            error = wrap_unexpected_error(exc, self.file_path)
            logger.exception("Фоновая загрузка завершилась ошибкой: %s", self.file_path)
            self.signals.failed.emit(self.token, error)


class SidebarPreviewSignals(QtCore.QObject):
    succeeded = QtCore.pyqtSignal(str, object, int)
    failed = QtCore.pyqtSignal(str, str)


class SidebarPreviewTask(QtCore.QRunnable):
    """Lazy sidebar preview decoder with lightweight frame metadata."""

    def __init__(self, file_path: str, max_size: int = 168):
        super().__init__()
        self.file_path = file_path
        self.max_size = max_size
        self.signals = SidebarPreviewSignals()
        self.setAutoDelete(True)

    @QtCore.pyqtSlot()
    def run(self):
        try:
            result = load_thumbnail_qimage(self.file_path, self.max_size, with_frame_count=True)
            if result is None or result[0].isNull():
                raise ValueError("Превью не создано")
            image, frame_count = result
            self.signals.succeeded.emit(self.file_path, image, frame_count)
        except BaseException as exc:
            logger.debug("Не удалось создать превью: %s", self.file_path, exc_info=True)
            self.signals.failed.emit(self.file_path, str(exc))


class SortedStudyFiles(list):
    """Files already ordered by the scan thread, including DICOM views."""


class StudyScanSignals(QtCore.QObject):
    finished = QtCore.pyqtSignal(int, str, object)


class StudyScanTask(QtCore.QRunnable):
    def __init__(self, token, paths):
        super().__init__()
        self.token = token
        self.paths = paths
        self.signals = StudyScanSignals()

    def run(self):
        try:
            folder, files = collect_study_files(self.paths)
            files = SortedStudyFiles(sort_files_for_mammo(files))
        except (OSError, ValueError):
            logger.exception("Не удалось прочитать список снимков")
            folder, files = "", []
        self.signals.finished.emit(self.token, folder, files)
