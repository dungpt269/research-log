"""
Cửa sổ chính của ứng dụng
"""
from PyQt6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout,
                             QToolBar, QStatusBar, QFileDialog, QMessageBox,
                             QSplitter, QProgressBar, QLabel)
from PyQt6.QtCore import Qt, QMetaObject, Q_ARG, pyqtSlot
from PyQt6.QtGui import QAction
from typing import List
from ui.filter_panel import FilterPanel
from ui.filter_runner import FilterRunner
from ui.log_viewer import LogViewer
from core.exporter import export_entries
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
        # Lọc và nhóm chạy ở thread nền để giao diện không bị đứng khi dữ liệu lớn
        self.filter_runner = FilterRunner(self)
        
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
        
        # Độ rộng khởi động: panel lọc 460px, khung xem log 935px (các số lớn hơn một chút vì splitter trừ đi tay nắm kéo)
        splitter.setSizes([462, 940])
        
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
        
        # Kết quả lọc từ thread nền (slot là method của QObject nên được gọi trong main thread)
        self.filter_runner.finished.connect(self._on_filter_finished)
        self.filter_runner.failed.connect(self._on_filter_failed)
    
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
        # Dữ liệu cũ sắp bị thay thế: dừng hẳn việc lọc đang chạy và bỏ filter cũ cho đến khi load xong
        self.filter_runner.cancel(wait=True)
        self.log_filter = None
        
        self.status_label.setText("Đang tải files...")
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        
        # Load files trong background; các callback tự chuyển sang main thread bằng QMetaObject.invokeMethod
        self.log_reader.load_files(
            file_paths,
            progress_callback=self._on_load_progress,
            complete_callback=self._on_load_complete
        )
    
    @staticmethod
    def _invoke_in_main_thread(target, method: str, *args):
        """Gọi slot/method của widget trong main thread (an toàn khi gọi từ thread nền)"""
        QMetaObject.invokeMethod(target, method, Qt.ConnectionType.QueuedConnection, *args)
    
    def _on_load_progress(self, progress: float, message: str):
        """Callback khi có progress (được gọi từ thread nền)"""
        self._invoke_in_main_thread(self.progress_bar, "setValue", Q_ARG(int, int(progress * 100)))
        self._invoke_in_main_thread(self.status_label, "setText", Q_ARG(str, message))
    
    def _on_load_complete(self, total_entries: int):
        """Callback khi load xong (được gọi từ thread nền)"""
        logger.info(f"_on_load_complete: Called with {total_entries} entries")
        self._invoke_in_main_thread(self.progress_bar, "setVisible", Q_ARG(bool, False))
        status_text = f"Đã tải: {total_entries} entries từ {len(self.log_reader.loaded_files)} file(s)"
        self._invoke_in_main_thread(self.status_label, "setText", Q_ARG(str, status_text))
        
        # Khởi tạo filter và cập nhật UI trong main thread
        self._invoke_in_main_thread(self, "_initialize_after_load")
        
        # Báo lỗi (nếu có file không đọc được) sau khi UI đã hiển thị dữ liệu của các file còn lại
        if self.log_reader.errors:
            self._invoke_in_main_thread(self, "_show_load_errors", Q_ARG(str, "\n".join(self.log_reader.errors)))
    
    @pyqtSlot(str)
    def _show_load_errors(self, message: str):
        """Hiển thị lỗi phát sinh khi tải file (chạy trong main thread)"""
        QMessageBox.warning(self, "Lỗi khi tải file", f"Có lỗi khi tải log:\n\n{message}")
    
    @pyqtSlot()
    def _initialize_after_load(self):
        """Khởi tạo filter và hiển thị entries sau khi load xong"""
        self.log_filter = LogFilter(self.log_reader.indexer)
        
        # Kết nối filter với filter panel và đưa các tiêu chí đang hiển thị trên panel vào filter
        self.filter_panel.set_filter(self.log_filter)
        self.filter_panel._apply_filters()
        
        # Hiển thị tất cả entries
        self._apply_filters()
    
    def _on_filter_changed(self):
        """Khi filter thay đổi"""
        self._apply_filters()
    
    def _apply_filters(self):
        """Áp dụng filters: chạy lọc và nhóm ở thread nền, kết quả được hiển thị trong _on_filter_finished"""
        if not self.log_filter:
            return
        
        self.status_label.setText("Đang lọc...")
        self.filter_runner.start(self.log_filter)
    
    @pyqtSlot(int, int, object)
    def _on_filter_finished(self, generation: int, filtered_count: int, grouped_entries):
        """Nhận kết quả lọc từ thread nền (chạy trong main thread)"""
        if generation != self.filter_runner.generation:
            return  # Kết quả của lần lọc cũ, đã có lần lọc mới hơn
        
        self.log_viewer.set_grouped_entries(grouped_entries)
        
        total_entries = len(self.log_reader.indexer.entries)
        self.status_label.setText(
            f"Tổng: {total_entries} entries | Đã lọc: {filtered_count} entries | Nhóm: {len(grouped_entries)} requests")
    
    @pyqtSlot(int, str)
    def _on_filter_failed(self, generation: int, message: str):
        """Nhận lỗi từ thread nền (chạy trong main thread)"""
        if generation != self.filter_runner.generation:
            return
        self.status_label.setText(f"Lỗi khi lọc: {message}")
    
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
                export_entries(grouped_entries, file_path)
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
            self.filter_runner.cancel(wait=True)
            self.log_reader.clear()
            self.log_filter = None
            if self.log_viewer:
                self.log_viewer.clear()
            if self.filter_panel:
                self.filter_panel.clear_filters()
            self.status_label.setText("Đã xóa dữ liệu")
    
    def closeEvent(self, event):
        """Xử lý khi đóng cửa sổ"""
        self.filter_runner.cancel(wait=True)
        self.log_reader.stop_loading()
        event.accept()

