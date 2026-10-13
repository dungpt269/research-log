"""
Chạy lọc và nhóm log ở thread nền để giao diện không bị đứng
"""

import threading
from typing import Optional

from PyQt6.QtCore import QObject, pyqtSignal

from core.log_filter import LogFilter
from utils.cancellation import OperationCancelled
from utils.group_entries import group_entries_by_request_id
from utils.logger import get_logger

logger = get_logger(__name__)


class FilterRunner(QObject):
    """
    Chạy bộ lọc ở thread nền.

    Mỗi lần gọi start() sẽ hủy lần chạy trước (nếu còn đang chạy) rồi chạy bộ lọc mới với một bản sao
    tiêu chí tại thời điểm gọi, nên người dùng có thể tiếp tục thay đổi bộ lọc trong lúc đang xử lý.
    Kết quả được gửi về main thread qua signal; lần chạy đã bị thay thế hoặc bị hủy sẽ không gửi kết quả.
    """

    # (mã lần chạy, số entry sau khi lọc, danh sách GroupedLogEntry)
    finished = pyqtSignal(int, int, object)
    # (mã lần chạy, thông báo lỗi)
    failed = pyqtSignal(int, str)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._generation = 0
        self._cancel_event: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def generation(self) -> int:
        """Mã của lần chạy mới nhất. Kết quả mang mã khác mã này là kết quả cũ và cần bỏ qua."""
        return self._generation

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, log_filter: LogFilter) -> int:
        """Bắt đầu một lần lọc mới (hủy lần trước nếu còn chạy). Trả về mã của lần chạy này."""
        self.cancel()
        generation = self._generation
        cancel_event = threading.Event()
        self._cancel_event = cancel_event
        self._thread = threading.Thread(
            target=self._run, args=(generation, log_filter.snapshot(), cancel_event), daemon=True
        )
        self._thread.start()
        return generation

    def cancel(self, wait: bool = False):
        """
        Hủy lần chạy hiện tại (nếu có) và bỏ qua kết quả của nó.
        wait=True: đợi thread nền dừng hẳn, dùng trước khi thay đổi/xóa dữ liệu mà bộ lọc đang đọc.
        """
        self._generation += 1
        if self._cancel_event is not None:
            self._cancel_event.set()
        if wait and self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5.0)

    def _run(self, generation: int, log_filter: LogFilter, cancel_event: threading.Event):
        try:
            filtered = log_filter.apply_filters(cancel_event)
            grouped = group_entries_by_request_id(filtered, log_filter.indexer.entries, cancel_event)
        except OperationCancelled:
            return
        except Exception as e:
            logger.error(f"Lỗi khi lọc log: {e}", exc_info=True)
            if not cancel_event.is_set():
                self.failed.emit(generation, str(e))
            return

        if not cancel_event.is_set():
            self.finished.emit(generation, len(filtered), grouped)
