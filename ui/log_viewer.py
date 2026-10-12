"""
Trình xem log
"""
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QTableView,
                             QLabel, QTextEdit, QSplitter, QHeaderView,
                             QAbstractItemView)
from PyQt6.QtCore import Qt, QAbstractTableModel, QModelIndex
from PyQt6.QtGui import QColor, QPalette
from typing import List
from datetime import datetime

from core.exporter import REQUEST_LOG_TYPES, RESPONSE_LOG_TYPES, extract_body_json
from models.log_entry import LogEntry
from models.grouped_log_entry import GroupedLogEntry
from ui import styles
from utils.logger import get_logger

logger = get_logger(__name__)


class LogTableModel(QAbstractTableModel):
    """Model cho bảng log - hiển thị grouped entries (mỗi entry là một request)"""
    
    def __init__(self, grouped_entries: List[GroupedLogEntry] = None):
        super().__init__()
        self.grouped_entries: List[GroupedLogEntry] = grouped_entries or []
        self._column_headers = ["Thời gian", "REQUEST-ID", "Method", "Path", "Số dòng log", "Status", 
                                "File nguồn", "Dòng bắt đầu", "Dòng kết thúc", "Thời gian xử lý"]
    
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        count = len(self.grouped_entries)
        # Debug
        if count > 0 and count < 10:
            logger.debug(f"LogTableModel.rowCount: {count} grouped entries")
        return count
    
    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._column_headers)
    
    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self._column_headers[section]
        return None
    
    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        
        row = index.row()
        if row >= len(self.grouped_entries):
            # Debug
            if row < len(self.grouped_entries) + 10:  # Chỉ debug cho vài dòng đầu
                logger.debug(f"LogTableModel.data: row {row} >= len(grouped_entries) {len(self.grouped_entries)}")
            return None
        
        grouped_entry = self.grouped_entries[row]
        col = index.column()
        
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:  # Thời gian
                if grouped_entry.first_timestamp:
                    return grouped_entry.first_timestamp.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                return ""
            elif col == 1:  # REQUEST-ID
                return grouped_entry.get_display_request_id()
            elif col == 2:  # Method
                return grouped_entry.get_display_method()
            elif col == 3:  # Path
                return grouped_entry.get_display_path()
            elif col == 4:  # Số dòng log
                return str(len(grouped_entry.entries))
            elif col == 5:  # Status
                return str(grouped_entry.status) if grouped_entry.status else ""
            elif col == 6:  # File nguồn
                source_files = grouped_entry.get_source_files()
                return ", ".join(source_files) if source_files else "N/A"
            elif col == 7:  # Dòng bắt đầu
                start_line = grouped_entry.get_start_line()
                return str(start_line) if start_line is not None else ""
            elif col == 8:  # Dòng kết thúc
                end_line = grouped_entry.get_end_line()
                return str(end_line) if end_line is not None else ""
            elif col == 9:  # Thời gian xử lý
                return grouped_entry.get_processing_time()
        
        # UserRole để sorting - trả về giá trị gốc
        elif role == Qt.ItemDataRole.UserRole:
            if col == 0:  # Thời gian - trả về datetime object hoặc None
                return grouped_entry.first_timestamp
            elif col == 4:  # Số dòng log - trả về int
                return len(grouped_entry.entries)
            elif col == 5:  # Status - trả về int hoặc None
                return grouped_entry.status if grouped_entry.status else 0
            # Các cột khác trả về string để sort
            elif col == 1:  # REQUEST-ID
                return grouped_entry.request_id if grouped_entry.request_id else ""
            elif col == 2:  # Method
                return grouped_entry.get_display_method()
            elif col == 3:  # Path
                return grouped_entry.get_display_path()
            elif col == 6:  # File nguồn
                source_files = grouped_entry.get_source_files()
                return ", ".join(source_files) if source_files else ""
            elif col == 7:  # Dòng bắt đầu
                return grouped_entry.get_start_line() or 0
            elif col == 8:  # Dòng kết thúc
                return grouped_entry.get_end_line() or 0
            elif col == 9:  # Thời gian xử lý - trả về milliseconds để sort
                return grouped_entry.get_processing_time_ms()
        
        elif role == Qt.ItemDataRole.ForegroundRole:
            # Màu chữ theo status hoặc level
            if grouped_entry.status:
                if grouped_entry.status >= 500:
                    return QColor(200, 0, 0)  # Đỏ đậm cho lỗi server
                elif grouped_entry.status >= 400:
                    return QColor(180, 100, 0)  # Cam đậm cho lỗi client
            # Nếu có ERROR level trong entries
            if 'ERROR' in grouped_entry.levels:
                return QColor(200, 0, 0)  # Đỏ đậm
            elif 'WARN' in grouped_entry.levels:
                return QColor(180, 100, 0)  # Cam đậm
            return QColor(0, 0, 0)  # Đen mặc định
        
        elif role == Qt.ItemDataRole.BackgroundRole:
            # Màu nền theo status hoặc level
            if grouped_entry.status:
                if grouped_entry.status >= 500:
                    return QColor(255, 230, 230)  # Đỏ nhạt
                elif grouped_entry.status >= 400:
                    return QColor(255, 250, 230)  # Vàng nhạt
            if 'ERROR' in grouped_entry.levels:
                return QColor(255, 230, 230)  # Đỏ nhạt
            elif 'WARN' in grouped_entry.levels:
                return QColor(255, 250, 230)  # Vàng nhạt
        
        elif role == Qt.ItemDataRole.ToolTipRole:
            # Tooltip hiển thị thông tin đầy đủ
            tooltip = f"REQUEST-ID: {grouped_entry.get_display_request_id()}\n"
            tooltip += f"Số dòng log: {len(grouped_entry.entries)}\n"
            tooltip += f"Method: {', '.join(grouped_entry.methods) if grouped_entry.methods else 'N/A'}\n"
            tooltip += f"Path: {', '.join(grouped_entry.paths) if grouped_entry.paths else 'N/A'}\n"
            tooltip += f"Status: {grouped_entry.status if grouped_entry.status else 'N/A'}\n"
            tooltip += f"Levels: {', '.join(grouped_entry.levels)}"
            return tooltip
        
        return None
    
    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder):
        """Sort model theo column"""
        if column < 0 or column >= len(self._column_headers):
            return
        
        reverse = (order == Qt.SortOrder.DescendingOrder)
        
        if column == 0:  # Thời gian - sort theo datetime
            self.grouped_entries.sort(
                key=lambda e: e.first_timestamp if e.first_timestamp else datetime.min,
                reverse=reverse
            )
        elif column == 4:  # Số dòng log - sort theo số
            self.grouped_entries.sort(
                key=lambda e: len(e.entries),
                reverse=reverse
            )
        elif column == 5:  # Status - sort theo số
            self.grouped_entries.sort(
                key=lambda e: e.status if e.status else 0,
                reverse=reverse
            )
        else:  # Các cột khác - sort theo string
            if column == 1:  # REQUEST-ID
                self.grouped_entries.sort(
                    key=lambda e: e.request_id if e.request_id else "",
                    reverse=reverse
                )
            elif column == 2:  # Method
                self.grouped_entries.sort(
                    key=lambda e: e.get_display_method(),
                    reverse=reverse
                )
            elif column == 3:  # Path
                self.grouped_entries.sort(
                    key=lambda e: e.get_display_path(),
                    reverse=reverse
                )
            elif column == 6:  # File nguồn
                self.grouped_entries.sort(
                    key=lambda e: ", ".join(e.get_source_files()) if e.get_source_files() else "",
                    reverse=reverse
                )
            elif column == 7:  # Dòng bắt đầu
                self.grouped_entries.sort(
                    key=lambda e: e.get_start_line() or 0,
                    reverse=reverse
                )
            elif column == 8:  # Dòng kết thúc
                self.grouped_entries.sort(
                    key=lambda e: e.get_end_line() or 0,
                    reverse=reverse
                )
            elif column == 9:  # Thời gian xử lý
                self.grouped_entries.sort(
                    key=lambda e: e.get_processing_time_ms(),
                    reverse=reverse
                )
        
        self.layoutChanged.emit()
    
    def set_grouped_entries(self, grouped_entries: List[GroupedLogEntry]):
        """Cập nhật grouped entries"""
        logger.debug(f"LogTableModel.set_grouped_entries: Setting {len(grouped_entries)} grouped entries")
        self.beginResetModel()
        self.grouped_entries = grouped_entries
        self.endResetModel()
        logger.debug(f"LogTableModel: After reset, rowCount() = {self.rowCount()}")
    
    def get_grouped_entries(self) -> List[GroupedLogEntry]:
        """Lấy grouped entries hiện tại (sau khi sort)"""
        return self.grouped_entries


class LogViewer(QWidget):
    """Trình xem log với bảng và chi tiết"""
    
    def __init__(self):
        super().__init__()
        self.current_grouped_entries: List[GroupedLogEntry] = []
        self.all_entries: List[LogEntry] = []  # Tất cả entries (chưa filter) để tìm related entries
        self._setup_ui()
    
    def _setup_ui(self):
        """Thiết lập giao diện"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # Splitter để chia bảng và chi tiết
        splitter = QSplitter(Qt.Orientation.Vertical)
        layout.addWidget(splitter)
        splitter.addWidget(self._build_table())
        splitter.addWidget(self._build_detail_panel())

        # Set splitter proportions (70% table, 30% detail)
        splitter.setSizes([600, 300])

    def _build_table(self) -> QTableView:
        """Bảng các request"""
        self.table_model = LogTableModel()
        self.table_view = QTableView()
        self.table_view.setModel(self.table_model)
        self.table_view.setFont(styles.monospace_font(10))

        # Cấu hình table
        self.table_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setSortingEnabled(True)
        self.table_view.verticalHeader().setVisible(False)

        # Cải thiện màu sắc cho table
        palette = self.table_view.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(255, 255, 255))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(248, 248, 248))
        palette.setColor(QPalette.ColorRole.Text, QColor(0, 0, 0))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(100, 150, 255))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
        self.table_view.setPalette(palette)

        self.table_view.verticalHeader().setDefaultSectionSize(60)  # Chiều cao mỗi hàng
        self.table_view.setWordWrap(True)

        # Độ rộng cột tự co giãn theo nội dung (trừ cột "Thời gian xử lý" ở cuối)
        header = self.table_view.horizontalHeader()
        # Qt tính độ rộng cột bằng cách gọi data() cho số hàng này (mặc định 1000). Mỗi lần đổi bộ lọc phải tính lại cho
        # 9 cột nên với giá trị mặc định tốn ~190ms trên main thread, còn 100 hàng đầu thì ~20ms mà độ rộng gần như không đổi.
        header.setResizeContentsPrecision(100)
        for column in range(self.table_model.columnCount() - 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setFont(styles.make_font(10, bold=True))

        self.table_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        return self.table_view

    def _build_detail_panel(self) -> QWidget:
        """Khung chi tiết: Request và Response cạnh nhau ở trên, toàn bộ log của request ở dưới"""
        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(10, 10, 10, 10)
        detail_layout.setSpacing(8)

        title = QLabel("Chi Tiết Log Entry:")
        title.setFont(styles.make_font(11, bold=True))
        title.setStyleSheet(styles.detail_title_label())
        detail_layout.addWidget(title)

        main_splitter = QSplitter(Qt.Orientation.Vertical)

        request_response_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.request_text = self._add_detail_section(request_response_splitter, "Request:")
        self.response_text = self._add_detail_section(request_response_splitter, "Response:")
        request_response_splitter.setSizes([400, 400])  # 50% request, 50% response
        main_splitter.addWidget(request_response_splitter)

        self.full_log_text = self._add_detail_section(main_splitter, "Log Đầy Đủ (Tất cả log cùng REQUEST-ID):")
        main_splitter.setSizes([200, 300])  # 40% request/response, 60% full log

        detail_layout.addWidget(main_splitter)
        return detail

    @staticmethod
    def _add_detail_section(splitter: QSplitter, title: str) -> QTextEdit:
        """Thêm một khung chỉ đọc có tiêu đề vào splitter và trả về ô văn bản"""
        section = QWidget()
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)

        label = QLabel(title)
        label.setFont(styles.make_font(10, bold=True))
        label.setStyleSheet(styles.detail_field_label())
        section_layout.addWidget(label)

        text_edit = QTextEdit()
        text_edit.setReadOnly(True)
        text_edit.setFont(styles.monospace_font(9))
        text_edit.setStyleSheet(styles.detail_text_edit())
        section_layout.addWidget(text_edit)

        splitter.addWidget(section)
        return text_edit

    def set_entries(self, entries: List[LogEntry], all_entries: List[LogEntry] = None):
        """Thiết lập entries để hiển thị - sẽ nhóm theo REQUEST-ID từ TẤT CẢ entries"""
        from utils.group_entries import group_entries_by_request_id
        
        # Lưu tất cả entries để tìm related entries
        if all_entries is not None:
            self.all_entries = all_entries
        else:
            # Nếu không có all_entries, dùng entries
            self.all_entries = entries
        
        # Nhóm entries theo REQUEST-ID: 
        # - entries: filtered entries (để xác định grouped entries nào cần hiển thị)
        # - all_entries: tất cả entries (để group đầy đủ tất cả log của mỗi request)
        grouped_entries = group_entries_by_request_id(entries, self.all_entries)
        self.set_grouped_entries(grouped_entries)

    def set_grouped_entries(self, grouped_entries: List[GroupedLogEntry]):
        """
        Hiển thị các nhóm đã được tính sẵn (ví dụ từ thread nền).
        Chỉ cập nhật model và view nên đủ nhẹ để chạy trên main thread.
        """
        self.current_grouped_entries = grouped_entries

        logger.debug("LogViewer.set_grouped_entries: Setting %d grouped entries", len(grouped_entries))
        self.table_model.set_grouped_entries(grouped_entries)

        # Scroll to top
        if grouped_entries:
            self.table_view.scrollToTop()
    
    def _on_selection_changed(self):
        """Khi selection thay đổi"""
        selected = self.table_view.selectionModel().selectedRows()
        if not selected:
            self.request_text.clear()
            self.response_text.clear()
            self.full_log_text.clear()
            return
        
        row = selected[0].row()
        if row < len(self.current_grouped_entries):
            grouped_entry = self.current_grouped_entries[row]
            # Hiển thị tất cả entries trong grouped entry
            self._show_grouped_entry_detail(grouped_entry)
    
    def _show_grouped_entry_detail(self, grouped_entry: GroupedLogEntry):
        """Hiển thị chi tiết grouped entry (tất cả log cùng REQUEST-ID)"""
        entries = sorted(grouped_entry.entries, key=lambda e: e.line_number)
        request_entries = [e for e in entries if e.log_type in REQUEST_LOG_TYPES]
        response_entries = [e for e in entries if e.log_type in RESPONSE_LOG_TYPES]

        self.request_text.setPlainText(extract_body_json(request_entries) or "(Không có JSON trong request)")
        self.response_text.setPlainText(extract_body_json(response_entries) or "(Không có JSON trong response)")

        # setPlainText hiển thị nguyên văn nên không được escape HTML (escape sẽ làm hiện "&lt;", "&amp;"...)
        self.full_log_text.setPlainText('\n'.join(e.raw_line if e.raw_line else e.message for e in entries))

    def clear(self):
        """Xóa tất cả entries"""
        self.set_entries([])
    