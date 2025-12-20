"""
Đọc file log hiệu quả với background thread
"""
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
    
    def __init__(self):
        self.indexer = LogIndexer()
        self.is_loading = False
        self.load_progress = 0.0  # 0.0 - 1.0
        self.loaded_files: List[str] = []
        self.total_entries = 0
        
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
        
        self._thread = threading.Thread(target=self._load_files_thread, args=(file_paths,))
        self._thread.daemon = True
        self._thread.start()
    
    def _load_files_thread(self, file_paths: List[str]):
        """Thread function để load files"""
        self.is_loading = True
        self.indexer.clear()
        self.loaded_files.clear()
        self.total_entries = 0
        
        try:
            total_files = len(file_paths)
            
            for file_idx, file_path in enumerate(file_paths):
                if self._stop_event.is_set():
                    break
                
                # Update progress - thread-safe
                file_progress = file_idx / total_files if total_files > 0 else 0
                if self._progress_callback:
                    self._safe_callback(self._progress_callback, file_progress, f"Đang đọc: {Path(file_path).name}")
                
                # Parse file
                file_entries = []
                entry_count = 0
                try:
                    for entry in parse_log_file(file_path):
                        if entry:  # Chỉ thêm entry hợp lệ
                            file_entries.append(entry)
                            self.indexer.add_entry(entry)
                            entry_count += 1
                    
                    self.loaded_files.append(file_path)
                    self.total_entries += len(file_entries)
                    logger.debug(f"Parsed {entry_count} entries from {Path(file_path).name}")
                    
                except Exception as e:
                    logger.error(f"Error reading {Path(file_path).name}: {e}", exc_info=True)
                    if self._progress_callback:
                        self._safe_callback(self._progress_callback, file_progress, f"Lỗi đọc {Path(file_path).name}: {e}")
            
            # Build indexes
            if self._progress_callback:
                self._safe_callback(self._progress_callback, 0.95, "Đang xây dựng index...")
            
            logger.debug(f"Building indexes for {len(self.indexer.entries)} entries")
            self.indexer.build_indexes()
            logger.debug(f"Indexes built. Level index has {len(self.indexer.level_index)} levels")
            if self.indexer.level_index:
                for level, indices in list(self.indexer.level_index.items())[:5]:
                    logger.debug(f"Level {level}: {len(indices)} entries")
            
            # Complete
            if self._progress_callback:
                logger.debug(f"Calling progress_callback with progress 1.0")
                self._safe_callback(self._progress_callback, 1.0, f"Hoàn thành: {self.total_entries} entries")
            
            logger.debug(f"Calling complete_callback with {self.total_entries} entries")
            if self._complete_callback:
                logger.debug(f"complete_callback is set, calling it now...")
                self._safe_callback(self._complete_callback, self.total_entries)
                logger.debug("complete_callback called successfully")
            else:
                logger.warning("No complete_callback set!")
                
        except Exception as e:
            logger.error(f"Exception in _load_files_thread: {e}", exc_info=True)
            if self._progress_callback:
                self._safe_callback(self._progress_callback, 0.0, f"Lỗi: {e}")
        finally:
            self.is_loading = False
            logger.debug(f"Thread finished, is_loading={self.is_loading}")
    
    def _safe_callback(self, callback: Callable, *args, **kwargs):
        """
        Gọi callback một cách thread-safe
        Vì callbacks (_on_load_progress, _on_load_complete) đã sử dụng QMetaObject.invokeMethod
        bên trong để đảm bảo thread safety, nên có thể gọi trực tiếp từ background thread.
        """
        try:
            logger.debug(f"Calling callback with args: {args}, kwargs: {kwargs}")
            callback(*args, **kwargs)
            logger.debug("Callback called successfully")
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
        self.total_entries = 0
        self.load_progress = 0.0

