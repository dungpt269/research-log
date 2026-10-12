"""
Trình xem log
"""
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTableView,
                             QLabel, QTextEdit, QSplitter, QHeaderView,
                             QAbstractItemView, QMessageBox)
from PyQt6.QtCore import Qt, QAbstractTableModel, QModelIndex, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPalette
from typing import List, Optional
from datetime import datetime

from models.log_entry import LogEntry
from models.grouped_log_entry import GroupedLogEntry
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
        
        # Table view
        self.table_view = QTableView()
        self.table_model = LogTableModel()
        self.table_view.setModel(self.table_model)
        
        # Cải thiện font cho table (monospace)
        table_font = QFont("Consolas", 10)
        if not table_font.exactMatch():
            table_font = QFont("Courier New", 10)
        if not table_font.exactMatch():
            table_font = QFont("monospace", 10)
        self.table_view.setFont(table_font)
        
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
        
        # Tăng row height để hiển thị nhiều dòng message
        self.table_view.verticalHeader().setDefaultSectionSize(60)
        
        # Cho phép wrap text trong cells
        self.table_view.setWordWrap(True)
        
        # Đặt độ rộng cột
        header = self.table_view.horizontalHeader()
        # Qt tính độ rộng cột bằng cách gọi data() cho số hàng này (mặc định 1000). Mỗi lần đổi bộ lọc phải tính lại cho
        # 9 cột nên với giá trị mặc định tốn ~190ms trên main thread, còn 100 hàng đầu thì ~20ms mà độ rộng gần như không đổi.
        header.setResizeContentsPrecision(100)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)  # Thời gian
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)  # REQUEST-ID
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)  # Method
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)  # Path
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)  # Số dòng log
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)  # Status
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)  # File nguồn
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)  # Dòng bắt đầu
        header.setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents)  # Dòng kết thúc
        
        # Cải thiện font cho header
        header_font = QFont()
        header_font.setBold(True)
        header_font.setPointSize(10)
        header.setFont(header_font)
        
        # Kết nối signal
        self.table_view.selectionModel().selectionChanged.connect(self._on_selection_changed)
        
        splitter.addWidget(self.table_view)
        
        # Detail view
        detail_group = QWidget()
        detail_layout = QVBoxLayout(detail_group)
        detail_layout.setContentsMargins(10, 10, 10, 10)
        detail_layout.setSpacing(8)
        
        detail_label = QLabel("Chi Tiết Log Entry:")
        detail_label_font = QFont()
        detail_label_font.setBold(True)
        detail_label_font.setPointSize(11)
        detail_label.setFont(detail_label_font)
        detail_label.setStyleSheet("color: #666666; padding: 5px 0px;")
        detail_layout.addWidget(detail_label)
        
        # Splitter chính để chia Request/Response và Log đầy đủ
        main_detail_splitter = QSplitter(Qt.Orientation.Vertical)
        
        # Splitter để chia Request và Response (phần trên)
        detail_splitter = QSplitter(Qt.Orientation.Horizontal)
        
        # Request field
        request_group = QWidget()
        request_layout = QVBoxLayout(request_group)
        request_layout.setContentsMargins(0, 0, 0, 0)
        
        request_label = QLabel("Request:")
        request_label_font = QFont()
        request_label_font.setBold(True)
        request_label_font.setPointSize(10)
        request_label.setFont(request_label_font)
        request_label.setStyleSheet("color: #666666; padding: 3px 0px;")
        request_layout.addWidget(request_label)
        
        self.request_text = QTextEdit()
        self.request_text.setReadOnly(True)
        # Cải thiện font cho detail text (monospace)
        detail_font = QFont("Consolas", 9)
        if not detail_font.exactMatch():
            detail_font = QFont("Courier New", 9)
        if not detail_font.exactMatch():
            detail_font = QFont("monospace", 9)
        self.request_text.setFont(detail_font)
        
        # Cải thiện style cho request text
        self.request_text.setStyleSheet("""
            QTextEdit {
                background-color: #fafafa;
                border: 1px solid #cccccc;
                border-radius: 4px;
                padding: 8px;
                line-height: 1.5;
                color: #444444;
            }
        """)
        request_layout.addWidget(self.request_text)
        detail_splitter.addWidget(request_group)
        
        # Response field
        response_group = QWidget()
        response_layout = QVBoxLayout(response_group)
        response_layout.setContentsMargins(0, 0, 0, 0)
        
        response_label = QLabel("Response:")
        response_label_font = QFont()
        response_label_font.setBold(True)
        response_label_font.setPointSize(10)
        response_label.setFont(response_label_font)
        response_label.setStyleSheet("color: #666666; padding: 3px 0px;")
        response_layout.addWidget(response_label)
        
        self.response_text = QTextEdit()
        self.response_text.setReadOnly(True)
        self.response_text.setFont(detail_font)
        
        # Cải thiện style cho response text
        self.response_text.setStyleSheet("""
            QTextEdit {
                background-color: #fafafa;
                border: 1px solid #cccccc;
                border-radius: 4px;
                padding: 8px;
                line-height: 1.5;
                color: #444444;
            }
        """)
        response_layout.addWidget(self.response_text)
        detail_splitter.addWidget(response_group)
        
        # Set splitter proportions (50% request, 50% response)
        detail_splitter.setSizes([400, 400])
        main_detail_splitter.addWidget(detail_splitter)
        
        # Log đầy đủ field (phần dưới)
        full_log_group = QWidget()
        full_log_layout = QVBoxLayout(full_log_group)
        full_log_layout.setContentsMargins(0, 0, 0, 0)
        
        full_log_label = QLabel("Log Đầy Đủ (Tất cả log cùng REQUEST-ID):")
        full_log_label_font = QFont()
        full_log_label_font.setBold(True)
        full_log_label_font.setPointSize(10)
        full_log_label.setFont(full_log_label_font)
        full_log_label.setStyleSheet("color: #666666; padding: 3px 0px;")
        full_log_layout.addWidget(full_log_label)
        
        self.full_log_text = QTextEdit()
        self.full_log_text.setReadOnly(True)
        self.full_log_text.setFont(detail_font)
        
        # Cải thiện style cho full log text
        self.full_log_text.setStyleSheet("""
            QTextEdit {
                background-color: #fafafa;
                border: 1px solid #cccccc;
                border-radius: 4px;
                padding: 8px;
                line-height: 1.5;
                color: #444444;
            }
        """)
        full_log_layout.addWidget(self.full_log_text)
        main_detail_splitter.addWidget(full_log_group)
        
        # Set splitter proportions (40% request/response, 60% full log)
        main_detail_splitter.setSizes([200, 300])
        
        detail_layout.addWidget(main_detail_splitter)
        
        splitter.addWidget(detail_group)
        
        # Set splitter proportions (70% table, 30% detail)
        splitter.setSizes([600, 300])
    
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
    
    def _extract_json_from_text(self, text: str) -> str:
        """
        Trích xuất JSON từ text (tìm sau [BODY REQUEST]: hoặc [BODY RESPONSE]:).
        Giữ nguyên format gốc của JSON để không làm mất khoảng trắng hoặc format khác.
        """
        import json
        import re
        
        # Tìm [BODY REQUEST]: hoặc [BODY RESPONSE]:
        body_match = re.search(r'\[BODY\s+(?:REQUEST|RESPONSE)\]:\s*\n?(.*)', text, re.DOTALL | re.IGNORECASE)
        if body_match:
            body_content = body_match.group(1).strip()
            # Tìm JSON object hoặc array
            # JSON có thể bắt đầu bằng { hoặc [
            json_match = re.search(r'(\{.*\}|\[.*\])', body_content, re.DOTALL)
            if json_match:
                json_str = json_match.group(1)
                # Validate JSON (chỉ để kiểm tra hợp lệ, không format lại)
                try:
                    json.loads(json_str)  # Chỉ validate, không lưu kết quả
                    # Trả về JSON gốc, giữ nguyên format
                    return json_str.strip()
                except json.JSONDecodeError:
                    # Nếu không parse được, trả về nguyên bản
                    return json_str.strip()
            else:
                # Không tìm thấy JSON, trả về nội dung sau [BODY ...]:
                return body_content.strip()
        
        # Nếu không có [BODY ...]:, tìm JSON trực tiếp trong text
        json_match = re.search(r'(\{.*\}|\[.*\])', text, re.DOTALL)
        if json_match:
            json_str = json_match.group(1)
            try:
                json.loads(json_str)  # Chỉ validate, không format lại
                # Trả về JSON gốc, giữ nguyên format
                return json_str.strip()
            except json.JSONDecodeError:
                return json_str.strip()
        
        return ""
    
    def _show_grouped_entry_detail(self, grouped_entry: GroupedLogEntry):
        """Hiển thị chi tiết grouped entry (tất cả log cùng REQUEST-ID)"""
        logger.debug(f"_show_grouped_entry_detail: Processing {len(grouped_entry.entries)} entries for REQUEST-ID: {grouped_entry.request_id}")
        
        entries = grouped_entry.entries
        
        # Tách request entries và response entries
        request_entries = []
        response_entries = []
        other_entries = []
        
        for entry in entries:
            if entry.log_type in ['REQUEST', 'PAYLOAD']:
                request_entries.append(entry)
            elif entry.log_type == 'RESPONSE':
                response_entries.append(entry)
            else:
                other_entries.append(entry)
        
        # Sắp xếp theo line_number
        request_entries.sort(key=lambda e: e.line_number)
        response_entries.sort(key=lambda e: e.line_number)
        other_entries.sort(key=lambda e: e.line_number)
        
        # Hiển thị Request JSON
        request_json = ""
        if request_entries:
            # Gộp tất cả request/payload entries
            request_text = '\n'.join(entry.raw_line if entry.raw_line else entry.message for entry in request_entries)
            request_json = self._extract_json_from_text(request_text)
        
        if not request_json:
            request_json = "(Không có JSON trong request)"
        
        self.request_text.setPlainText(request_json)
        
        # Hiển thị Response JSON
        response_json = ""
        if response_entries:
            # Gộp tất cả response entries
            response_text = '\n'.join(entry.raw_line if entry.raw_line else entry.message for entry in response_entries)
            response_json = self._extract_json_from_text(response_text)
        
        if not response_json:
            response_json = "(Không có JSON trong response)"
        
        self.response_text.setPlainText(response_json)
        
        # Hiển thị log đầy đủ (tất cả entries)
        all_entries_sorted = sorted(entries, key=lambda e: e.line_number)
        full_log_lines = []
        for entry in all_entries_sorted:
            full_log_lines.append(entry.raw_line if entry.raw_line else entry.message)
        full_log_content = '\n'.join(full_log_lines)
        
        # setPlainText hiển thị nguyên văn nên không được escape HTML (escape sẽ làm hiện "&lt;", "&amp;"...)
        self.full_log_text.setPlainText(full_log_content)
    
    def _show_entry_detail_grouped(self, selected_entry: LogEntry, related_entries: List[LogEntry]):
        """Hiển thị chi tiết tất cả entries cùng REQUEST-ID (giống format markdown) - DEPRECATED, dùng _show_grouped_entry_detail"""
        logger.debug(f"_show_entry_detail_grouped: Processing {len(related_entries)} entries")
        
        # Sắp xếp entries theo line_number
        related_entries.sort(key=lambda e: e.line_number)
        
        logger.debug(f"_show_entry_detail_grouped: First entry line: {related_entries[0].line_number if related_entries else 'N/A'}, Last entry line: {related_entries[-1].line_number if related_entries else 'N/A'}")
        
        # Tìm thông tin chung
        request_id = selected_entry.request_id
        first_entry = related_entries[0]
        last_entry = related_entries[-1]
        
        # Tìm file nguồn (nếu có trong entry)
        file_source = getattr(selected_entry, 'file_source', 'Unknown')
        
        detail_html = f"""
        <html>
        <head>
        <style>
        body {{ font-family: Consolas, monospace; font-size: 10pt; color: #1a1a1a; }}
        .label {{ font-weight: bold; color: #1a4d7a; }}
        .value {{ margin-left: 10px; color: #000000; }}
        .section {{ margin-top: 10px; padding: 10px; background-color: #f0f0f0; border-radius: 5px; }}
        .header {{ font-weight: bold; font-size: 12pt; color: #1a4d7a; margin-bottom: 10px; }}
        </style>
        </head>
        <body>
        <div class="header">Entry với REQUEST-ID: {request_id}</div>
        <div class="section">
        <div><span class="label">REQUEST-ID:</span> <span class="value">{request_id}</span></div>
        <div><span class="label">Dòng bắt đầu:</span> <span class="value">{first_entry.line_number}</span></div>
        <div><span class="label">Dòng kết thúc:</span> <span class="value">{last_entry.line_number}</span></div>
        <div><span class="label">Tổng số dòng:</span> <span class="value">{len(related_entries)}</span></div>
        """
        
        if first_entry.method:
            detail_html += f'<div><span class="label">Method:</span> <span class="value">{first_entry.method}</span></div>'
        
        if first_entry.path:
            detail_html += f'<div><span class="label">Path:</span> <span class="value">{first_entry.path}</span></div>'
        
        detail_html += """
        </div>
        <div class="section">
        <div class="label">Nội dung đầy đủ (tất cả log cùng REQUEST-ID):</div>
        <pre style="background-color: #ffffff; padding: 10px; border: 1px solid #ccc; overflow-x: auto; color: #1a1a1a; white-space: pre-wrap; word-wrap: break-word;">
        """
        
        # Nối tất cả raw_line của các entries
        all_lines = []
        for entry in related_entries:
            if entry.raw_line:
                all_lines.append(entry.raw_line)
            else:
                # Nếu không có raw_line, dùng message
                all_lines.append(entry.message)
        
        logger.debug(f"_show_entry_detail_grouped: Total lines to display: {len(all_lines)}")
        
        # Escape HTML
        all_content = '\n'.join(all_lines)
        all_content_escaped = all_content.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        detail_html += all_content_escaped
        
        detail_html += """
        </pre>
        </div>
        </body>
        </html>
        """
        
        # Deprecated method - không sử dụng nữa
        self.request_text.setPlainText("(Deprecated method)")
        self.response_text.setPlainText("(Deprecated method)")
    
    def _show_entry_detail(self, entry: LogEntry):
        """Hiển thị chi tiết entry đơn lẻ"""
        detail_html = f"""
        <html>
        <head>
        <style>
        body {{ font-family: Consolas, monospace; font-size: 10pt; color: #1a1a1a; }}
        .label {{ font-weight: bold; color: #1a4d7a; }}
        .value {{ margin-left: 10px; color: #000000; }}
        .section {{ margin-top: 10px; padding: 5px; background-color: #f0f0f0; }}
        </style>
        </head>
        <body>
        <div class="section">
        <div><span class="label">Dòng số:</span> <span class="value">{entry.line_number}</span></div>
        <div><span class="label">Thời gian:</span> <span class="value">{entry.timestamp.strftime("%Y-%m-%d %H:%M:%S.%f")}</span></div>
        <div><span class="label">Mức độ:</span> <span class="value">{entry.level}</span></div>
        <div><span class="label">Thread:</span> <span class="value">{entry.thread}</span></div>
        <div><span class="label">Class:</span> <span class="value">{entry.class_name}</span></div>
        """
        
        if entry.request_id:
            detail_html += f'<div><span class="label">REQUEST-ID:</span> <span class="value">{entry.request_id}</span></div>'
        
        if entry.log_type:
            detail_html += f'<div><span class="label">Loại log:</span> <span class="value">{entry.log_type}</span></div>'
        
        if entry.path:
            detail_html += f'<div><span class="label">Path:</span> <span class="value">{entry.path}</span></div>'
        
        if entry.method:
            detail_html += f'<div><span class="label">Method:</span> <span class="value">{entry.method}</span></div>'
        
        if entry.status:
            detail_html += f'<div><span class="label">Status:</span> <span class="value">{entry.status}</span></div>'
        
        detail_html += """
        </div>
        <div class="section">
        <div class="label">Nội dung đầy đủ:</div>
        <pre style="background-color: #ffffff; padding: 10px; border: 1px solid #ccc; overflow-x: auto; color: #1a1a1a; white-space: pre-wrap; word-wrap: break-word;">
        """
        
        # Escape HTML trong raw_line
        raw_line_escaped = entry.raw_line.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        
        # Hiển thị trong request hoặc response tùy theo log_type
        if entry.log_type in ['REQUEST', 'PAYLOAD']:
            self.request_text.setPlainText(raw_line_escaped)
            self.response_text.setPlainText("(Không có response entries)")
            self.full_log_text.setPlainText(raw_line_escaped)
        elif entry.log_type == 'RESPONSE':
            self.request_text.setPlainText("(Không có request entries)")
            self.response_text.setPlainText(raw_line_escaped)
            self.full_log_text.setPlainText(raw_line_escaped)
        else:
            # Entry không phải request hay response, hiển thị ở request
            self.request_text.setPlainText(raw_line_escaped)
            self.response_text.setPlainText("(Không có response entries)")
            self.full_log_text.setPlainText(raw_line_escaped)
    
    def clear(self):
        """Xóa tất cả entries"""
        self.set_entries([])
    
    def export_entries(self, grouped_entries: List[GroupedLogEntry], file_path: str):
        """Xuất grouped entries (theo request) ra file"""
        try:
            if file_path.endswith('.md'):
                self._export_markdown(grouped_entries, file_path)
            elif file_path.endswith('.csv'):
                self._export_csv(grouped_entries, file_path)
            else:
                # Default to markdown
                self._export_markdown(grouped_entries, file_path)
        except Exception as e:
            raise Exception(f"Lỗi khi xuất file: {e}")
    
    def _export_markdown(self, grouped_entries: List[GroupedLogEntry], file_path: str):
        """Xuất ra markdown format theo request"""
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write("# Log Entries (Theo Request)\n\n")
            f.write(f"Tổng số request: **{len(grouped_entries)}**\n\n")
            f.write("---\n\n")
            
            for idx, grouped_entry in enumerate(grouped_entries, 1):
                # Số thứ tự request
                f.write(f"## Request #{idx}\n\n")
                
                # File nguồn (sử dụng helper method)
                source_files = grouped_entry.get_source_files()
                source_file_str = ", ".join(source_files) if source_files else "N/A"
                f.write(f"**File nguồn:**\n{source_file_str}\n\n")
                
                # Dòng bắt đầu và kết thúc (sử dụng helper methods)
                start_line = grouped_entry.get_start_line()
                end_line = grouped_entry.get_end_line()
                if start_line is not None:
                    f.write(f"**Dòng bắt đầu:**\n{start_line}\n\n")
                if end_line is not None:
                    f.write(f"**Dòng kết thúc:**\n{end_line}\n\n")
                
                # Thời gian bắt đầu và kết thúc
                if grouped_entry.first_timestamp:
                    f.write(f"**Thời gian bắt đầu:**\n{grouped_entry.first_timestamp.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}\n\n")
                if grouped_entry.last_timestamp:
                    f.write(f"**Thời gian kết thúc:**\n{grouped_entry.last_timestamp.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}\n\n")
                
                # Thời gian xử lý (sử dụng helper method)
                processing_time_str = grouped_entry.get_processing_time()
                f.write(f"**Thời gian xử lý:**\n{processing_time_str if processing_time_str else 'N/A'}\n\n")
                
                # Request ID
                f.write(f"**REQUEST-ID:**\n`{grouped_entry.get_display_request_id()}`\n\n")
                
                # User ID (sử dụng helper method)
                user_ids = grouped_entry.get_user_ids()
                user_id_str = ", ".join(user_ids) if user_ids else "N/A"
                f.write(f"**User ID:**\n{user_id_str}\n\n")
                
                # Request body (từ REQUEST/PAYLOAD entries)
                request_entries = [e for e in grouped_entry.entries if e.log_type in ['REQUEST', 'PAYLOAD']]
                if request_entries:
                    request_content = '\n'.join(e.raw_line if e.raw_line else e.message for e in request_entries)
                    request_json = self._extract_json_from_text(request_content)
                    f.write("\n**Request Body:**\n\n")
                    f.write("```json\n")
                    f.write(request_json)
                    f.write("\n```\n\n")
                else:
                    f.write("\n**Request Body:** (Không có)\n\n")
                
                # Response body (từ RESPONSE entries)
                response_entries = [e for e in grouped_entry.entries if e.log_type == 'RESPONSE']
                if response_entries:
                    response_content = '\n'.join(e.raw_line if e.raw_line else e.message for e in response_entries)
                    response_json = self._extract_json_from_text(response_content)
                    f.write("**Response Body:**\n\n")
                    f.write("```json\n")
                    f.write(response_json)
                    f.write("\n```\n\n")
                else:
                    f.write("**Response Body:** (Không có)\n\n")
                
                # Log chi tiết (tất cả log cùng REQUEST-ID)
                f.write("**Log Chi Tiết:**\n\n")
                f.write("```\n")
                all_logs = grouped_entry.get_all_raw_lines()
                f.write(all_logs)
                f.write("\n```\n\n")
                
                f.write("---\n\n")
    
    def _export_csv(self, grouped_entries: List[GroupedLogEntry], file_path: str):
        """Xuất ra CSV format theo request"""
        import csv
        
        # utf-8-sig (có BOM) để Excel trên Windows nhận đúng UTF-8, không làm vỡ tiếng Việt
        with open(file_path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            # Header
            writer.writerow(['Số thứ tự', 'File nguồn', 'Dòng bắt đầu', 'Dòng kết thúc',
                           'Thời gian bắt đầu', 'Thời gian kết thúc', 'Thời gian xử lý', 'REQUEST-ID', 'User ID',
                           'Request Body', 'Response Body'])
            
            # Data
            for idx, grouped_entry in enumerate(grouped_entries, 1):
                # File nguồn (sử dụng helper method)
                source_files = grouped_entry.get_source_files()
                source_file_str = ", ".join(source_files) if source_files else "N/A"
                
                # Dòng bắt đầu và kết thúc (sử dụng helper methods)
                start_line = grouped_entry.get_start_line() or ""
                end_line = grouped_entry.get_end_line() or ""
                
                # Thời gian
                start_time = grouped_entry.first_timestamp.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3] if grouped_entry.first_timestamp else ""
                end_time = grouped_entry.last_timestamp.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3] if grouped_entry.last_timestamp else ""
                
                # Thời gian xử lý (sử dụng helper method)
                processing_time = grouped_entry.get_processing_time()
                
                # User ID (sử dụng helper method)
                user_ids = grouped_entry.get_user_ids()
                user_id_str = ", ".join(user_ids) if user_ids else "N/A"
                
                # Request body
                request_entries = [e for e in grouped_entry.entries if e.log_type in ['REQUEST', 'PAYLOAD']]
                request_json = ""
                if request_entries:
                    request_content = '\n'.join(e.raw_line if e.raw_line else e.message for e in request_entries)
                    request_json = self._extract_json_from_text(request_content)
                    request_json = request_json.replace('\n', ' ').replace('\r', ' ')[:1000]  # Giới hạn độ dài
                
                # Response body
                response_entries = [e for e in grouped_entry.entries if e.log_type == 'RESPONSE']
                response_json = ""
                if response_entries:
                    response_content = '\n'.join(e.raw_line if e.raw_line else e.message for e in response_entries)
                    response_json = self._extract_json_from_text(response_content)
                    response_json = response_json.replace('\n', ' ').replace('\r', ' ')[:1000]  # Giới hạn độ dài
                
                writer.writerow([
                    idx,
                    source_file_str,
                    start_line,
                    end_line,
                    start_time,
                    end_time,
                    processing_time,
                    grouped_entry.get_display_request_id(),
                    user_id_str,
                    request_json,
                    response_json
                ])

