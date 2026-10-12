"""
Bảng điều khiển lọc
"""
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QCheckBox, QDateTimeEdit, QLineEdit, QPushButton,
                             QGroupBox, QComboBox, QScrollArea, QListWidget, QListWidgetItem,
                             QMenu, QSizePolicy)
from PyQt6.QtCore import Qt, QDateTime, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QPalette, QColor, QFontMetrics
from typing import List, Optional
from datetime import datetime

from core.log_filter import LogFilter
from utils.logger import get_logger

logger = get_logger(__name__)


class FilterPanel(QWidget):
    """Bảng điều khiển lọc"""
    
    filter_changed = pyqtSignal()  # Signal khi filter thay đổi
    
    def __init__(self):
        super().__init__()
        self.log_filter: Optional[LogFilter] = None
        self._debounce_timer = QTimer()
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.timeout.connect(self._emit_filter_changed)
        
        self._setup_ui()
    
    def _setup_ui(self):
        """Thiết lập giao diện"""
        # Theme tối: background tối, text sáng
        dark_bg = "#2b2b2b"
        light_text = "#e0e0e0"
        border_color = "#555555"
        
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(43, 43, 43))  # #2b2b2b
        self.setPalette(palette)
        self.setStyleSheet(f"background-color: {dark_bg};")
        
        # Scroll area để tránh chồng chéo khi có nhiều filter
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet(f"background-color: {dark_bg};")
        
        # Container widget cho scroll
        scroll_widget = QWidget()
        scroll_widget.setStyleSheet(f"background-color: {dark_bg};")
        scroll_layout = QVBoxLayout(scroll_widget)
        scroll_layout.setSpacing(10)
        scroll_layout.setContentsMargins(10, 10, 10, 10)
        
        # Main layout cho filter panel
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll)
        
        # Title
        title = QLabel("Bộ Lọc")
        title_font = QFont()
        title_font.setBold(True)
        title_font.setPointSize(13)
        title.setFont(title_font)
        title.setStyleSheet(f"color: {light_text}; padding: 5px 0px;")
        scroll_layout.addWidget(title)
        
        # AND filters label
        and_label = QLabel("📋 Bộ Lọc (Điều Kiện AND)")
        and_label_font = QFont()
        and_label_font.setBold(True)
        and_label_font.setPointSize(11)
        and_label.setFont(and_label_font)
        and_label.setStyleSheet(f"color: #e0a040; padding: 5px 0px; background-color: {dark_bg};")
        scroll_layout.addWidget(and_label)
        
        and_info_label = QLabel("Các điều kiện lọc dưới đây được kết hợp bằng AND (và)")
        and_info_label.setStyleSheet(f"color: #aaaaaa; font-size: 9pt; padding: 0px 0px 10px 0px; font-style: italic;")
        scroll_layout.addWidget(and_info_label)
        
        # Level filter
        level_group = QGroupBox("Mức độ log (Level) (AND)")
        level_group.setStyleSheet(f"""
            QGroupBox {{
                font-weight: bold;
                font-size: 11pt;
                border: 2px solid {border_color};
                border-radius: 5px;
                margin-top: 10px;
                padding-top: 10px;
                color: {light_text};
                background-color: {dark_bg};
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
                color: {light_text};
            }}
        """)
        level_layout = QVBoxLayout()
        level_layout.setSpacing(6)
        
        self.level_checkboxes = {}
        checkbox_font = QFont()
        checkbox_font.setPointSize(10)
        for level in ['INFO', 'WARN', 'ERROR', 'DEBUG', 'TRACE']:
            checkbox = QCheckBox(level)
            checkbox.blockSignals(True)  # Block signals khi khởi tạo
            checkbox.setChecked(True)  # Mặc định chọn tất cả
            checkbox.blockSignals(False)  # Unblock signals
            checkbox.stateChanged.connect(self._on_filter_changed)
            # Cải thiện font
            checkbox.setFont(checkbox_font)
            checkbox.setStyleSheet(f"""
                QCheckBox {{
                    padding: 3px;
                    color: {light_text};
                }}
                QCheckBox::indicator {{
                    border: 1px solid {border_color};
                    background-color: {dark_bg};
                }}
                QCheckBox::indicator:checked {{
                    background-color: #4a90e2;
                }}
            """)
            self.level_checkboxes[level] = checkbox
            level_layout.addWidget(checkbox)
        
        level_group.setLayout(level_layout)
        scroll_layout.addWidget(level_group)
        
        # Time range filter
        time_group = QGroupBox("Khoảng thời gian (Time Range) (AND)")
        time_group.setStyleSheet(level_group.styleSheet())
        time_layout = QVBoxLayout()
        time_layout.setSpacing(6)
        time_layout.setContentsMargins(0, 5, 5, 5)  # Căn sát lề trái (margin trái = 0)
        
        # Start time
        start_layout = QHBoxLayout()
        start_layout.setSpacing(0)  # Không có spacing để sát với box chọn ngày
        start_layout.setContentsMargins(0, 0, 0, 0)
        start_label = QLabel("Bắt đầu:")
        start_label.setStyleSheet(f"color: {light_text}; padding: 0px; margin: 0px;")
        start_label.setFixedWidth(50)  # Giảm width
        start_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)  # Căn trái
        start_layout.addWidget(start_label, 0, Qt.AlignmentFlag.AlignLeft)  # Căn sát lề trái
        self.start_time_edit = QDateTimeEdit()
        self.start_time_edit.setCalendarPopup(True)
        self.start_time_edit.setDateTime(QDateTime.currentDateTime().addDays(-1))
        self.start_time_edit.dateTimeChanged.connect(self._on_filter_changed)
        self.start_time_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.start_time_edit.setContentsMargins(0, 0, 0, 0)  # Loại bỏ margins
        self.start_time_edit.setStyleSheet(f"""
            QDateTimeEdit {{
                padding: 3px;
                color: {light_text};
                background-color: #3a3a3a;
                border: 1px solid {border_color};
                border-radius: 3px;
                min-width: 120px;
                max-width: 180px;
                margin: 0px;
            }}
            QDateTimeEdit:focus {{
                border: 2px solid #4a90e2;
            }}
        """)
        start_layout.addSpacing(4)  # Thêm spacing nhỏ giữa label và box
        start_layout.addWidget(self.start_time_edit, 0, Qt.AlignmentFlag.AlignLeft)  # Căn trái, không stretch
        start_layout.addStretch()  # Thêm stretch ở cuối để đẩy mọi thứ sang trái
        time_layout.addLayout(start_layout)
        
        # End time
        end_layout = QHBoxLayout()
        end_layout.setSpacing(0)  # Không có spacing để sát với box chọn ngày
        end_layout.setContentsMargins(0, 0, 0, 0)
        end_label = QLabel("Kết thúc:")
        end_label.setStyleSheet(f"color: {light_text}; padding: 0px; margin: 0px;")
        end_label.setFixedWidth(50)  # Giảm width
        end_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)  # Căn trái
        end_layout.addWidget(end_label, 0, Qt.AlignmentFlag.AlignLeft)  # Căn sát lề trái
        self.end_time_edit = QDateTimeEdit()
        self.end_time_edit.setCalendarPopup(True)
        self.end_time_edit.setDateTime(QDateTime.currentDateTime())
        self.end_time_edit.dateTimeChanged.connect(self._on_filter_changed)
        self.end_time_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.end_time_edit.setContentsMargins(0, 0, 0, 0)  # Loại bỏ margins
        self.end_time_edit.setStyleSheet(f"""
            QDateTimeEdit {{
                padding: 3px;
                color: {light_text};
                background-color: #3a3a3a;
                border: 1px solid {border_color};
                border-radius: 3px;
                min-width: 120px;
                max-width: 180px;
                margin: 0px;
            }}
            QDateTimeEdit:focus {{
                border: 2px solid #4a90e2;
            }}
        """)
        end_layout.addSpacing(4)  # Thêm spacing nhỏ giữa label và box
        end_layout.addWidget(self.end_time_edit, 0, Qt.AlignmentFlag.AlignLeft)  # Căn trái, không stretch
        end_layout.addStretch()  # Thêm stretch ở cuối để đẩy mọi thứ sang trái
        time_layout.addLayout(end_layout)
        
        # Enable/Disable time filter
        self.time_filter_enabled = QCheckBox("Bật lọc thời gian")
        self.time_filter_enabled.blockSignals(True)  # Block signals khi khởi tạo
        self.time_filter_enabled.setChecked(False)
        self.time_filter_enabled.blockSignals(False)  # Unblock signals
        self.time_filter_enabled.stateChanged.connect(self._on_filter_changed)
        self.time_filter_enabled.setFont(checkbox_font)
        self.time_filter_enabled.setStyleSheet(f"""
            QCheckBox {{
                padding: 3px;
                color: {light_text};
            }}
            QCheckBox::indicator {{
                border: 1px solid {border_color};
                background-color: {dark_bg};
            }}
            QCheckBox::indicator:checked {{
                background-color: #4a90e2;
            }}
        """)
        time_layout.addWidget(self.time_filter_enabled)
        
        time_group.setLayout(time_layout)
        scroll_layout.addWidget(time_group)
        
        # Class filter
        class_group = QGroupBox("Tên class (Class Name) (AND)")
        class_group.setStyleSheet(level_group.styleSheet())
        class_layout = QVBoxLayout()
        
        self.class_input = QLineEdit()
        self.class_input.setPlaceholderText("Nhập tên class hoặc pattern...")
        self.class_input.textChanged.connect(self._on_filter_changed_debounced)
        # Cải thiện font và style
        input_font = QFont()
        input_font.setPointSize(10)
        self.class_input.setFont(input_font)
        self.class_input.setStyleSheet(f"""
            QLineEdit {{
                padding: 6px;
                border: 1px solid {border_color};
                border-radius: 3px;
                background-color: #3a3a3a;
                color: {light_text};
            }}
            QLineEdit:focus {{
                border: 2px solid #4a90e2;
            }}
            QLineEdit::placeholder {{
                color: #888888;
            }}
        """)
        class_layout.addWidget(self.class_input)
        
        self.class_regex_checkbox = QCheckBox("Sử dụng Regex")
        self.class_regex_checkbox.stateChanged.connect(self._on_filter_changed)
        self.class_regex_checkbox.setFont(checkbox_font)
        self.class_regex_checkbox.setStyleSheet(f"""
            QCheckBox {{
                padding: 3px;
                color: {light_text};
            }}
            QCheckBox::indicator {{
                border: 1px solid {border_color};
                background-color: {dark_bg};
            }}
            QCheckBox::indicator:checked {{
                background-color: #4a90e2;
            }}
        """)
        class_layout.addWidget(self.class_regex_checkbox)
        
        class_group.setLayout(class_layout)
        scroll_layout.addWidget(class_group)
        
        # Request ID filter
        request_id_group = QGroupBox("REQUEST-ID (AND)")
        request_id_group.setStyleSheet(class_group.styleSheet())
        request_id_layout = QVBoxLayout()
        
        self.request_id_input = QLineEdit()
        self.request_id_input.setPlaceholderText("Nhập REQUEST-ID hoặc pattern...")
        self.request_id_input.textChanged.connect(self._on_filter_changed_debounced)
        self.request_id_input.setFont(input_font)
        self.request_id_input.setStyleSheet(self.class_input.styleSheet())
        request_id_layout.addWidget(self.request_id_input)
        
        # Ẩn các dòng log không thuộc request nào (không có REQUEST-ID), mỗi dòng đó nếu không ẩn sẽ là một hàng trong bảng
        self.hide_no_request_id_checkbox = QCheckBox("Ẩn dòng không có REQUEST-ID")
        self.hide_no_request_id_checkbox.stateChanged.connect(self._on_filter_changed)
        self.hide_no_request_id_checkbox.setFont(checkbox_font)
        self.hide_no_request_id_checkbox.setStyleSheet(self.class_regex_checkbox.styleSheet())
        request_id_layout.addWidget(self.hide_no_request_id_checkbox)
        
        request_id_group.setLayout(request_id_layout)
        scroll_layout.addWidget(request_id_group)
        
        # Method filter (Multiple Select with Popup)
        method_group = QGroupBox("HTTP Method (AND)")
        method_group.setStyleSheet(class_group.styleSheet())
        method_layout = QVBoxLayout()
        
        # Button để mở popup
        self.method_button = QPushButton("Chọn Methods...")
        self.method_button.setFont(input_font)
        self.method_button.setStyleSheet(f"""
            QPushButton {{
                padding: 6px;
                border: 1px solid {border_color};
                border-radius: 3px;
                background-color: #3a3a3a;
                color: {light_text};
                text-align: left;
            }}
            QPushButton:hover {{
                border: 2px solid #4a90e2;
            }}
        """)
        self.method_button.clicked.connect(self._show_method_popup)
        method_layout.addWidget(self.method_button)
        
        # Lưu danh sách methods đã chọn
        self.selected_methods = []
        self.method_checkboxes = {}
        
        method_group.setLayout(method_layout)
        scroll_layout.addWidget(method_group)
        
        # User ID filter
        user_id_group = QGroupBox("User ID (AND)")
        user_id_group.setStyleSheet(class_group.styleSheet())
        user_id_layout = QVBoxLayout()
        
        self.user_id_input = QLineEdit()
        self.user_id_input.setPlaceholderText("Nhập User ID hoặc pattern...")
        self.user_id_input.textChanged.connect(self._on_filter_changed_debounced)
        self.user_id_input.setFont(input_font)
        self.user_id_input.setStyleSheet(self.class_input.styleSheet())
        user_id_layout.addWidget(self.user_id_input)
        
        user_id_group.setLayout(user_id_layout)
        scroll_layout.addWidget(user_id_group)
        
        # Path filter
        path_group = QGroupBox("API Path (AND)")
        path_group.setStyleSheet(class_group.styleSheet())
        path_layout = QVBoxLayout()
        
        self.path_input = QLineEdit()
        self.path_input.setPlaceholderText("Nhập path hoặc pattern...")
        self.path_input.textChanged.connect(self._on_filter_changed_debounced)
        self.path_input.setFont(input_font)
        self.path_input.setStyleSheet(self.class_input.styleSheet())
        path_layout.addWidget(self.path_input)
        
        path_group.setLayout(path_layout)
        scroll_layout.addWidget(path_group)
        
        # Separator label cho OR filters
        or_separator = QLabel("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        or_separator.setStyleSheet(f"color: #888888; font-size: 9pt; padding: 5px 0px;")
        scroll_layout.addWidget(or_separator)
        
        or_label = QLabel("🔍 Tìm Kiếm (Điều Kiện OR)")
        or_label_font = QFont()
        or_label_font.setBold(True)
        or_label_font.setPointSize(11)
        or_label.setFont(or_label_font)
        or_label.setStyleSheet(f"color: #4a90e2; padding: 5px 0px; background-color: {dark_bg};")
        scroll_layout.addWidget(or_label)
        
        or_info_label = QLabel("Các điều kiện tìm kiếm dưới đây được kết hợp bằng OR (hoặc)")
        or_info_label.setStyleSheet(f"color: #aaaaaa; font-size: 9pt; padding: 0px 0px 10px 0px; font-style: italic;")
        scroll_layout.addWidget(or_info_label)
        
        # Request search
        request_group = QGroupBox("Tìm trong Request (OR)")
        request_group.setStyleSheet(f"""
            QGroupBox {{
                font-weight: bold;
                font-size: 11pt;
                border: 2px solid #4a90e2;
                border-radius: 5px;
                margin-top: 10px;
                padding-top: 10px;
                color: {light_text};
                background-color: {dark_bg};
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
                color: #4a90e2;
            }}
        """)
        request_layout = QVBoxLayout()
        
        self.request_input = QLineEdit()
        self.request_input.setPlaceholderText("Tìm kiếm trong request body...")
        self.request_input.textChanged.connect(self._on_filter_changed_debounced)
        self.request_input.setFont(input_font)
        self.request_input.setStyleSheet(self.class_input.styleSheet())
        request_layout.addWidget(self.request_input)
        
        request_group.setLayout(request_layout)
        scroll_layout.addWidget(request_group)
        
        # Response search
        response_group = QGroupBox("Tìm trong Response (OR)")
        response_group.setStyleSheet(request_group.styleSheet())
        response_layout = QVBoxLayout()
        
        self.response_input = QLineEdit()
        self.response_input.setPlaceholderText("Tìm kiếm trong response body...")
        self.response_input.textChanged.connect(self._on_filter_changed_debounced)
        self.response_input.setFont(input_font)
        self.response_input.setStyleSheet(self.class_input.styleSheet())
        response_layout.addWidget(self.response_input)
        
        response_group.setLayout(response_layout)
        scroll_layout.addWidget(response_group)
        
        # Keyword search
        keyword_group = QGroupBox("Tìm Kiếm Từ Khóa (OR)")
        keyword_group.setStyleSheet(request_group.styleSheet())
        keyword_layout = QVBoxLayout()
        
        self.keyword_input = QLineEdit()
        self.keyword_input.setPlaceholderText("Nhập từ khóa để tìm...")
        self.keyword_input.textChanged.connect(self._on_filter_changed_debounced)
        self.keyword_input.setFont(input_font)
        self.keyword_input.setStyleSheet(self.class_input.styleSheet())
        keyword_layout.addWidget(self.keyword_input)

        keyword_hint = QLabel('Tìm chuỗi con, không phân biệt hoa thường. '
                              'Nhiều từ: phải chứa tất cả. Dùng "..." để tìm nguyên cụm.')
        keyword_hint.setWordWrap(True)
        keyword_hint.setStyleSheet("color: #aaaaaa; font-size: 9pt; font-style: italic; "
                                   f"padding: 2px 0px; background-color: {dark_bg};")
        keyword_layout.addWidget(keyword_hint)

        keyword_group.setLayout(keyword_layout)
        scroll_layout.addWidget(keyword_group)
        
        # Buttons
        button_layout = QHBoxLayout()
        
        clear_button = QPushButton("Xóa Bộ Lọc")
        clear_button.clicked.connect(self.clear_filters)
        # Cải thiện style cho button
        button_font = QFont()
        button_font.setPointSize(10)
        clear_button.setFont(button_font)
        clear_button.setStyleSheet(f"""
            QPushButton {{
                padding: 8px 16px;
                background-color: #4a90e2;
                color: white;
                border: none;
                border-radius: 4px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: #357abd;
            }}
            QPushButton:pressed {{
                background-color: #2968a3;
            }}
        """)
        button_layout.addWidget(clear_button)
        
        scroll_layout.addLayout(button_layout)
        
        # Spacer
        scroll_layout.addStretch()
        
        # Set scroll widget
        scroll.setWidget(scroll_widget)
        
        # Tính toán và set minimum width dựa trên text dài nhất
        self._set_minimum_width()
    
    def _set_minimum_width(self):
        """Tính toán và set minimum width dựa trên text dài nhất trong filter panel"""
        # Danh sách tất cả các text cần kiểm tra
        texts = [
            "Bộ Lọc",
            "📋 Bộ Lọc (Điều Kiện AND)",
            "Các điều kiện lọc dưới đây được kết hợp bằng AND (và)",
            "Mức độ log (Level) (AND)",
            "Khoảng thời gian (Time Range) (AND)",
            "Bắt đầu:",
            "Kết thúc:",
            "Bật lọc thời gian",
            "Tên class (Class Name) (AND)",
            "Nhập tên class hoặc pattern...",
            "Sử dụng Regex",
            "REQUEST-ID (AND)",
            "Nhập REQUEST-ID hoặc pattern...",
            "HTTP Method (AND)",
            "Chọn Methods...",
            "User ID (AND)",
            "Nhập User ID hoặc pattern...",
            "API Path (AND)",
            "Nhập path hoặc pattern...",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            "🔍 Tìm Kiếm (Điều Kiện OR)",
            "Các điều kiện tìm kiếm dưới đây được kết hợp bằng OR (hoặc)",
            "Tìm trong Request (OR)",
            "Tìm trong Response (OR)",
            "Tìm Kiếm Từ Khóa (OR)",
            "Xóa Bộ Lọc",
            "yyyy-MM-dd HH:mm:ss",  # Format của datetime
        ]
        
        # Sử dụng font mặc định hoặc font của title để tính toán
        font = QFont()
        font.setPointSize(11)  # Font size của group box
        font.setBold(True)
        metrics = QFontMetrics(font)
        
        max_width = 0
        for text in texts:
            width = metrics.horizontalAdvance(text)
            if width > max_width:
                max_width = width
        
        # Thêm padding và margins (giảm để có chiều rộng tối thiểu nhỏ hơn)
        # scroll_layout margins: 10px mỗi bên = 20px
        # group box padding và border: ~10px
        # Thêm một chút buffer: ~20px
        total_padding = 20 + 10 + 20
        
        min_width = max_width + total_padding
        # Giảm chiều rộng tối thiểu xuống 2/3
        min_width = int(min_width * 2 / 3)
        
        # Set minimum width cho filter panel (cho phép resize lớn hơn)
        self.setMinimumWidth(min_width)
        
        # Cho phép resize bằng cách set size policy
        size_policy = QSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        size_policy.setHorizontalStretch(0)
        size_policy.setVerticalStretch(0)
        self.setSizePolicy(size_policy)
    
    def set_filter(self, log_filter: LogFilter):
        """Thiết lập log filter"""
        self.log_filter = log_filter
        self._apply_filters_to_ui()
    
    def _apply_filters_to_ui(self):
        """Áp dụng filter settings vào UI (nếu có)"""
        if not self.log_filter:
            return
        # Có thể load lại settings từ filter nếu cần
        pass
    
    def _on_filter_changed(self):
        """Khi filter thay đổi (không debounce)"""
        self._apply_filters()
        self._debounce_timer.stop()
        self._emit_filter_changed()
    
    def _on_filter_changed_debounced(self):
        """Khi filter thay đổi (có debounce)"""
        self._apply_filters()
        # Debounce 300ms
        self._debounce_timer.stop()
        self._debounce_timer.start(300)
    
    def _emit_filter_changed(self):
        """Emit signal filter_changed"""
        self.filter_changed.emit()
    
    def _show_method_popup(self):
        """Hiển thị popup menu để chọn methods"""
        # Lấy theme colors
        light_text = "#e0e0e0"
        border_color = "#555555"
        
        # Tạo menu
        menu = QMenu(self.method_button)
        menu.setStyleSheet(f"""
            QMenu {{
                background-color: #3a3a3a;
                border: 1px solid {border_color};
                border-radius: 3px;
                padding: 5px;
            }}
            QMenu::item {{
                padding: 5px 20px;
                color: {light_text};
            }}
            QMenu::item:selected {{
                background-color: #4a90e2;
            }}
        """)
        
        # Danh sách methods
        methods = ['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'HEAD', 'OPTIONS']
        
        # Tạo checkboxes cho mỗi method
        for method in methods:
            action = menu.addAction(method)
            action.setCheckable(True)
            action.setChecked(method in self.selected_methods)
            action.triggered.connect(lambda checked, m=method: self._toggle_method(m, checked))
        
        # Hiển thị menu dưới button
        button_rect = self.method_button.rect()
        menu_pos = self.method_button.mapToGlobal(button_rect.bottomLeft())
        menu.exec(menu_pos)
    
    def _toggle_method(self, method: str, checked: bool):
        """Toggle method selection"""
        if checked:
            if method not in self.selected_methods:
                self.selected_methods.append(method)
        else:
            if method in self.selected_methods:
                self.selected_methods.remove(method)
        
        # Cập nhật button text
        self._update_method_button_text()
        self._on_filter_changed()
    
    def _update_method_button_text(self):
        """Cập nhật text của button để hiển thị số lượng methods đã chọn"""
        if not self.selected_methods:
            self.method_button.setText("Chọn Methods...")
        elif len(self.selected_methods) == 1:
            self.method_button.setText(f"Method: {self.selected_methods[0]}")
        else:
            self.method_button.setText(f"Methods ({len(self.selected_methods)}): {', '.join(self.selected_methods)}")
    
    def _apply_filters(self):
        """Áp dụng filters vào LogFilter"""
        if not self.log_filter:
            # Đây là bình thường khi khởi tạo UI, không cần warning
            logger.debug("FilterPanel._apply_filters: No log_filter set (normal during initialization)")
            return
        
        # Level filter
        selected_levels = [level for level, checkbox in self.level_checkboxes.items() 
                          if checkbox.isChecked()]
        # Debug
        logger.debug(f"FilterPanel._apply_filters: Selected levels: {selected_levels}")
        logger.debug(f"FilterPanel._apply_filters: Checkbox states: {[(level, cb.isChecked()) for level, cb in self.level_checkboxes.items()]}")
        self.log_filter.set_levels(selected_levels)
        
        # Time range filter
        if self.time_filter_enabled.isChecked():
            start_time = self.start_time_edit.dateTime().toPyDateTime()
            end_time = self.end_time_edit.dateTime().toPyDateTime()
            self.log_filter.set_time_range(start_time, end_time)
        else:
            self.log_filter.set_time_range(None, None)
        
        # Class filter
        class_pattern = self.class_input.text().strip()
        use_regex = self.class_regex_checkbox.isChecked()
        self.log_filter.set_class_filter(class_pattern, use_regex)
        
        # Request ID filter
        request_id_pattern = self.request_id_input.text().strip()
        self.log_filter.set_request_id_filter(request_id_pattern)
        self.log_filter.set_only_with_request_id(self.hide_no_request_id_checkbox.isChecked())
        
        # Method filter (tags)
        self.log_filter.set_method_filter(self.selected_methods)
        
        # User ID filter
        user_id_pattern = self.user_id_input.text().strip()
        self.log_filter.set_user_id_filter(user_id_pattern)
        
        # Path filter
        path_pattern = self.path_input.text().strip()
        self.log_filter.set_path_filter(path_pattern)
        
        # Request search
        request_search = self.request_input.text().strip()
        self.log_filter.set_request_search(request_search)
        
        # Response search
        response_search = self.response_input.text().strip()
        self.log_filter.set_response_search(response_search)
        
        # Keyword search
        keyword_search = self.keyword_input.text().strip()
        self.log_filter.set_keyword_search(keyword_search)
    
    def clear_filters(self):
        """Xóa tất cả filters"""
        # Reset level checkboxes
        for checkbox in self.level_checkboxes.values():
            checkbox.setChecked(True)
        
        # Reset time
        self.time_filter_enabled.setChecked(False)
        self.start_time_edit.setDateTime(QDateTime.currentDateTime().addDays(-1))
        self.end_time_edit.setDateTime(QDateTime.currentDateTime())
        
        # Clear text inputs
        self.class_input.clear()
        self.class_regex_checkbox.setChecked(False)
        self.request_id_input.clear()
        self.hide_no_request_id_checkbox.setChecked(False)
        # Clear method selection
        self.selected_methods.clear()
        self._update_method_button_text()
        self.user_id_input.clear()
        self.path_input.clear()
        self.request_input.clear()
        self.response_input.clear()
        self.keyword_input.clear()
        
        # Apply và emit
        if self.log_filter:
            self.log_filter.clear_filters()
        self._on_filter_changed()

