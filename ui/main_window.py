"""
Cửa sổ chính của ứng dụng
"""
from PyQt6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                             QToolBar, QStatusBar, QFileDialog, QMessageBox,
                             QSplitter, QProgressBar, QLabel)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer, QMetaObject, Q_ARG, pyqtSlot
from PyQt6.QtGui import QAction, QIcon
from typing import List
from ui.filter_panel import FilterPanel
from ui.log_viewer import LogViewer
from core.log_reader import LogReader
from core.log_filter import LogFilter
from utils.logger import get_logger

logger = get_logger(__name__)


class MainWindow(QMainWindow):
    """Cửa sổ chính của ứng dụng"""
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Log Research App")
        self.setGeometry(100, 100, 1400, 900)
        
        # Core components
        self.log_reader = LogReader()
        self.log_filter = None  # Sẽ được khởi tạo sau khi load files
        
        # UI components
        self.filter_panel = None
        self.log_viewer = None
        
        self._setup_ui()
        self._connect_signals()
    
    def _setup_ui(self):
        """Thiết lập giao diện"""
        # Central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        # Main layout
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        
        # Splitter để chia màn hình
        splitter = QSplitter(Qt.Orientation.Horizontal)
        main_layout.addWidget(splitter)
        
        # Filter panel (bên trái)
        self.filter_panel = FilterPanel()
        splitter.addWidget(self.filter_panel)
        
        # Log viewer (bên phải)
        self.log_viewer = LogViewer()
        splitter.addWidget(self.log_viewer)
        
        # Set splitter proportions (30% filter, 70% viewer)
        splitter.setSizes([300, 1100])
        
        # Toolbar
        self._setup_toolbar()
        
        # Status bar
        self._setup_status_bar()
    
    def _setup_toolbar(self):
        """Thiết lập thanh công cụ"""
        toolbar = QToolBar("Main Toolbar")
        self.addToolBar(toolbar)
        
        # Open files action
        open_action = QAction("Mở Tệp", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self._open_files)
        toolbar.addAction(open_action)
        
        toolbar.addSeparator()
        
        # Export action
        export_action = QAction("Xuất Kết Quả", self)
        export_action.setShortcut("Ctrl+E")
        export_action.triggered.connect(self._export_results)
        toolbar.addAction(export_action)
        
        toolbar.addSeparator()
        
        # Clear action
        clear_action = QAction("Xóa Dữ Liệu", self)
        clear_action.triggered.connect(self._clear_data)
        toolbar.addAction(clear_action)
    
    def _setup_status_bar(self):
        """Thiết lập thanh trạng thái"""
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        
        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.status_bar.addPermanentWidget(self.progress_bar)
        
        # Status label
        self.status_label = QLabel("Sẵn sàng")
        self.status_bar.addWidget(self.status_label)
    
    def _connect_signals(self):
        """Kết nối signals"""
        # Filter panel signals
        if self.filter_panel:
            self.filter_panel.filter_changed.connect(self._on_filter_changed)
        
        # Log reader callbacks
        self.log_reader._progress_callback = self._on_load_progress
        self.log_reader._complete_callback = self._on_load_complete
    
    def _open_files(self):
        """Mở dialog để chọn files"""
        file_paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn File Log",
            "",
            "Log Files (*.log);;All Files (*.*)"
        )
        
        if file_paths:
            self._load_files(file_paths)
    
    def _load_files(self, file_paths: List[str]):
        """Load files"""
        self.status_label.setText("Đang tải files...")
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        
        # Load files trong background
        # Truyền QApplication để đảm bảo thread safety
        from PyQt6.QtWidgets import QApplication
        qt_app = QApplication.instance()
        
        self.log_reader.load_files(
            file_paths,
            progress_callback=self._on_load_progress,
            complete_callback=self._on_load_complete,
            qt_app=qt_app
        )
    
    def _on_load_progress(self, progress: float, message: str):
        """Callback khi có progress - đảm bảo thread safety"""
        # Sử dụng QMetaObject để đảm bảo thao tác UI được thực hiện trong main thread
        QMetaObject.invokeMethod(
            self.progress_bar, "setValue",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG(int, int(progress * 100))
        )
        QMetaObject.invokeMethod(
            self.status_label, "setText",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG(str, message)
        )
    
    def _on_load_complete(self, total_entries: int):
        """Callback khi load xong - đảm bảo thread safety"""
        logger.info(f"_on_load_complete: Called with {total_entries} entries")
        # Sử dụng QMetaObject để đảm bảo thao tác UI được thực hiện trong main thread
        QMetaObject.invokeMethod(
            self.progress_bar, "setVisible",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG(bool, False)
        )
        status_text = f"Đã tải: {total_entries} entries từ {len(self.log_reader.loaded_files)} file(s)"
        QMetaObject.invokeMethod(
            self.status_label, "setText",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG(str, status_text)
        )
        
        # Khởi tạo filter và cập nhật UI trong main thread
        logger.debug("Scheduling _initialize_after_load")
        # Sử dụng QMetaObject.invokeMethod với slot
        QMetaObject.invokeMethod(
            self, "_initialize_after_load",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG(int, total_entries)
        )
        logger.debug("Scheduled _initialize_after_load via QMetaObject")

        # Báo lỗi (nếu có file không đọc được) sau khi UI đã hiển thị dữ liệu của các file còn lại
        if self.log_reader.errors:
            QMetaObject.invokeMethod(
                self, "_show_load_errors",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, "\n".join(self.log_reader.errors))
            )

    @pyqtSlot(str)
    def _show_load_errors(self, message: str):
        """Hiển thị lỗi phát sinh khi tải file (chạy trong main thread)"""
        QMessageBox.warning(self, "Lỗi khi tải file", f"Có lỗi khi tải log:\n\n{message}")

    @pyqtSlot(int)
    def _initialize_after_load(self, total_entries: int):
        """Khởi tạo filter và hiển thị entries sau khi load xong"""
        # Khởi tạo filter
        self.log_filter = LogFilter(self.log_reader.indexer)
        
        # Debug: Kiểm tra số entries trong indexer trước khi apply filters
        total_in_indexer = len(self.log_reader.indexer.entries) if self.log_reader.indexer else 0
        logger.debug(f"Total entries in indexer: {total_in_indexer}")
        logger.debug(f"Indexer _built: {self.log_reader.indexer._built if self.log_reader.indexer else 'N/A'}")
        
        # Kết nối filter với filter panel
        if self.filter_panel:
            self.filter_panel.set_filter(self.log_filter)
            # Đảm bảo filter panel apply filters từ UI hiện tại
            # Điều này sẽ set các filter criteria từ checkboxes và inputs
            self.filter_panel._apply_filters()
            logger.debug(f"After filter_panel._apply_filters, filter levels: {self.log_filter.levels}")
        
        # Hiển thị tất cả entries
        self._apply_filters()
    
    def _on_filter_changed(self):
        """Khi filter thay đổi"""
        self._apply_filters()
    
    def _apply_filters(self):
        """Áp dụng filters và cập nhật viewer"""
        if not self.log_filter:
            return
        
        # Debug: Kiểm tra số entries trong indexer
        total_entries = len(self.log_reader.indexer.entries) if self.log_reader.indexer else 0
        
        filtered_entries = self.log_filter.apply_filters()
        
        # Debug output
        logger.debug(f"Total entries in indexer: {total_entries}")
        logger.debug(f"Filtered entries: {len(filtered_entries)}")
        logger.debug(f"Filter levels: {self.log_filter.levels}")
        if total_entries > 0 and len(filtered_entries) == 0:
            logger.warning("Has entries but filter returned empty!")
            logger.debug(f"Filter class_pattern: '{self.log_filter.class_pattern}'")
            logger.debug(f"Filter path_pattern: '{self.log_filter.path_pattern}'")
            logger.debug(f"Filter keyword_search: '{self.log_filter.keyword_search}'")
            logger.debug(f"Filter time_range: {self.log_filter.start_time} to {self.log_filter.end_time}")
        
        if self.log_viewer:
            # Truyền cả filtered entries và all entries để có thể tìm related entries
            all_entries = self.log_reader.indexer.entries if self.log_reader.indexer else []
            self.log_viewer.set_entries(filtered_entries, all_entries)
            logger.debug(f"Called log_viewer.set_entries with {len(filtered_entries)} filtered entries, {len(all_entries)} total entries")
        
        # Update status - hiển thị số grouped entries
        from utils.group_entries import group_entries_by_request_id
        grouped_entries = group_entries_by_request_id(filtered_entries)
        filtered = len(filtered_entries)
        grouped_count = len(grouped_entries)
        status_text = f"Tổng: {total_entries} entries | Đã lọc: {filtered} entries | Nhóm: {grouped_count} requests"
        if hasattr(self, 'status_label'):
            self.status_label.setText(status_text)
    
    def _export_results(self):
        """Xuất kết quả"""
        if not self.log_filter:
            QMessageBox.warning(self, "Cảnh báo", "Chưa có dữ liệu để xuất")
            return
        
        # Tạo tên file mặc định với format yyyy-MM-dd-HH-mm-ss.md
        from datetime import datetime
        default_filename = datetime.now().strftime("%Y-%m-%d-%H-%M-%S.md")
        
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Xuất Kết Quả",
            default_filename,
            "Markdown (*.md);;CSV (*.csv);;All Files (*.*)"
        )
        
        if file_path:
            # Sử dụng grouped_entries hiện tại từ table model để giữ nguyên thứ tự hiển thị trên màn hình
            # (bao gồm cả thứ tự đã được user sort)
            if not self.log_viewer or not self.log_viewer.table_model:
                QMessageBox.warning(self, "Cảnh báo", "Chưa có dữ liệu để xuất")
                return
            
            # Lấy grouped_entries từ table model (đã được sort nếu user đã sort)
            grouped_entries = self.log_viewer.table_model.get_grouped_entries()
            if not grouped_entries:
                QMessageBox.warning(self, "Cảnh báo", "Chưa có dữ liệu để xuất")
                return
            
            try:
                self.log_viewer.export_entries(grouped_entries, file_path)
            except Exception as e:
                # Ví dụ: file đang mở trong Excel, không có quyền ghi, ổ đĩa đầy...
                logger.error(f"Lỗi khi xuất file {file_path}: {e}", exc_info=True)
                QMessageBox.critical(self, "Lỗi xuất file", str(e))
                return
            QMessageBox.information(self, "Thành công", f"Đã xuất {len(grouped_entries)} requests")
    
    def _clear_data(self):
        """Xóa dữ liệu"""
        reply = QMessageBox.question(
            self,
            "Xác nhận",
            "Bạn có chắc muốn xóa tất cả dữ liệu?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        
        if reply == QMessageBox.StandardButton.Yes:
            self.log_reader.clear()
            self.log_filter = None
            if self.log_viewer:
                self.log_viewer.clear()
            if self.filter_panel:
                self.filter_panel.clear_filters()
            self.status_label.setText("Đã xóa dữ liệu")
    
    def closeEvent(self, event):
        """Xử lý khi đóng cửa sổ"""
        self.log_reader.stop_loading()
        event.accept()

