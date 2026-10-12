"""
Đọc file log hiệu quả với background thread
"""
import os
import threading
from typing import List, Callable, Optional
from pathlib import Path

from core.log_parser import parse_log_file
from core.log_indexer import LogIndexer
from models.log_entry import LogEntry
from utils.logger import get_logger

logger = get_logger(__name__)


class LogReader:
    """Đọc và index log files trong background thread"""

    # Phần của thanh tiến độ dành cho việc đọc file; phần còn lại dành cho dựng index
    PARSE_PROGRESS_SHARE = 0.95

    def __init__(self):
        self.indexer = LogIndexer()
        self.is_loading = False
        self.load_progress = 0.0  # 0.0 - 1.0
        self.loaded_files: List[str] = []
        self.total_entries = 0
        self.errors: List[str] = []  # Lỗi phát sinh ở lần load gần nhất (mỗi phần tử là một thông báo)

        # Sử dụng threading.Thread thay vì QThread để tương thích tốt hơn
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._progress_callback: Optional[Callable[[float, str], None]] = None
        self._complete_callback: Optional[Callable[[int], None]] = None
        self._qt_app = None  # Để sử dụng QMetaObject.invokeMethod
    
    def load_files(self, file_paths: List[str], 
                   progress_callback: Optional[Callable[[float, str], None]] = None,
                   complete_callback: Optional[Callable[[int], None]] = None,
                   qt_app=None):
        """
        Load files trong background thread
        
        Args:
            file_paths: Danh sách đường dẫn file log
            progress_callback: Callback để update progress (progress: float, message: str) -> None
            complete_callback: Callback khi hoàn thành (total_entries: int) -> None
            qt_app: QApplication instance để đảm bảo thread safety
        """
        if self.is_loading:
            return
        
        self._progress_callback = progress_callback
        self._complete_callback = complete_callback
        self._qt_app = qt_app
        self._stop_event.clear()
        # Bật cờ ngay tại đây (không đợi trong thread) để hai lần gọi liên tiếp không cùng lọt qua check ở trên
        self.is_loading = True

        self._thread = threading.Thread(target=self._load_files_thread, args=(file_paths,))
        self._thread.daemon = True
        self._thread.start()
    
    def _load_files_thread(self, file_paths: List[str]):
        """Thread function để load files. complete_callback luôn được gọi (kể cả khi có lỗi) ở cuối hàm."""
        self.indexer.clear()
        self.loaded_files.clear()
        self.errors.clear()
        self.total_entries = 0

        try:
            total_files = len(file_paths)
            # Tiến độ tính theo số byte đã đọc trên tổng dung lượng, nên một file lớn cũng có thanh tiến độ chạy mượt
            file_sizes = [self._file_size(path) for path in file_paths]
            total_bytes = sum(file_sizes)
            bytes_done = 0  # Tổng dung lượng các file đã đọc xong
            last_percent = [-1]  # Chỉ báo UI khi phần trăm thay đổi để không gửi quá nhiều sự kiện

            def report_parse_progress(bytes_read: int, file_idx: int, file_name: str):
                if total_bytes > 0:
                    fraction = (bytes_done + bytes_read) / total_bytes
                else:
                    fraction = file_idx / total_files
                percent = int(fraction * 100)
                if percent != last_percent[0] and self._progress_callback:
                    last_percent[0] = percent
                    self._safe_callback(self._progress_callback, self.PARSE_PROGRESS_SHARE * fraction,
                                        f"Đang đọc: {file_name}")

            for file_idx, file_path in enumerate(file_paths):
                if self._stop_event.is_set():
                    break

                file_name = Path(file_path).name
                report_parse_progress(0, file_idx, file_name)

                # Parse file
                entry_count = 0
                try:
                    for entry in parse_log_file(
                            file_path,
                            progress_callback=lambda read, _total, i=file_idx, n=file_name: report_parse_progress(read, i, n),
                            should_stop=self._stop_event.is_set):
                        if entry:  # Chỉ thêm entry hợp lệ
                            self.indexer.add_entry(entry)
                            entry_count += 1

                    self.loaded_files.append(file_path)
                    logger.debug("Parsed %d entries from %s", entry_count, file_name)

                except Exception as e:
                    # Một file lỗi không làm hỏng các file còn lại; lỗi được gom lại để báo cho người dùng
                    logger.error(f"Error reading {file_name}: {e}", exc_info=True)
                    self.errors.append(f"{file_name}: {e}")

                bytes_done += file_sizes[file_idx]

            # Bị yêu cầu dừng giữa chừng thì không cần dựng index cho dữ liệu dở dang
            if not self._stop_event.is_set():
                if self._progress_callback:
                    self._safe_callback(self._progress_callback, self.PARSE_PROGRESS_SHARE, "Đang xây dựng index...")

                logger.debug("Building indexes for %d entries", len(self.indexer.entries))
                self.indexer.build_indexes()

                self.total_entries = len(self.indexer.entries)
                if self._progress_callback:
                    self._safe_callback(self._progress_callback, 1.0, f"Hoàn thành: {self.total_entries} entries")

        except Exception as e:
            logger.error(f"Exception in _load_files_thread: {e}", exc_info=True)
            self.errors.append(str(e))
        finally:
            # Luôn chốt số liệu và gọi complete_callback để UI ẩn progress bar và hiển thị lỗi (nếu có)
            self.total_entries = len(self.indexer.entries)
            self.is_loading = False
            logger.debug(f"Thread finished, is_loading={self.is_loading}, errors={len(self.errors)}")
            if self._complete_callback:
                self._safe_callback(self._complete_callback, self.total_entries)
            else:
                logger.warning("No complete_callback set!")
    
    @staticmethod
    def _file_size(path: str) -> int:
        try:
            return os.path.getsize(path)
        except OSError:
            return 0  # Lỗi mở file sẽ được báo khi đọc file

    def _safe_callback(self, callback: Callable, *args, **kwargs):
        """
        Gọi callback một cách thread-safe
        Vì callbacks (_on_load_progress, _on_load_complete) đã sử dụng QMetaObject.invokeMethod
        bên trong để đảm bảo thread safety, nên có thể gọi trực tiếp từ background thread.
        """
        try:
            callback(*args, **kwargs)
        except Exception as e:
            logger.error(f"Error in callback: {e}", exc_info=True)
    
    def stop_loading(self):
        """Dừng quá trình loading"""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
    
    def clear(self):
        """Xóa tất cả data"""
        self.stop_loading()
        self.indexer.clear()
        self.loaded_files.clear()
        self.errors.clear()
        self.total_entries = 0
        self.load_progress = 0.0

