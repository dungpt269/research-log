"""
Bảng điều khiển lọc
"""
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
                             QCheckBox, QDateTimeEdit, QLineEdit, QPushButton,
                             QGroupBox, QScrollArea, QMenu, QSizePolicy)
from PyQt6.QtCore import Qt, QDateTime, pyqtSignal, QTimer
from PyQt6.QtGui import QPalette, QColor
from typing import Optional

from core.log_filter import LogFilter
from ui import styles
from utils.logger import get_logger

logger = get_logger(__name__)


class FilterPanel(QWidget):
    """Bảng điều khiển lọc"""

    filter_changed = pyqtSignal()  # Signal khi filter thay đổi

    LEVELS = ['INFO', 'WARN', 'ERROR', 'DEBUG', 'TRACE']
    HTTP_METHODS = ['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'HEAD', 'OPTIONS']
    DEBOUNCE_MS = 300  # Thời gian chờ sau lần gõ phím cuối cùng trước khi lọc
    DATETIME_FORMAT = "yyyy-MM-dd HH:mm:ss"

    def __init__(self):
        super().__init__()
        self.log_filter: Optional[LogFilter] = None
        self._debounce_timer = QTimer()
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.timeout.connect(self._emit_filter_changed)

        self._setup_ui()

    # ---------- Dựng giao diện ----------

    def _setup_ui(self):
        """Thiết lập giao diện"""
        # Theme tối: background tối, text sáng
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(styles.DARK_BG))
        self.setPalette(palette)
        self.setStyleSheet(styles.dark_background())

        # Scroll area để tránh chồng chéo khi có nhiều filter
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setStyleSheet(styles.dark_background())

        # Container widget cho scroll
        scroll_widget = QWidget()
        scroll_widget.setStyleSheet(styles.dark_background())
        layout = QVBoxLayout(scroll_widget)
        layout.setSpacing(10)
        layout.setContentsMargins(10, 10, 10, 10)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(self._scroll)

        self._add_label(layout, "Bộ Lọc", styles.panel_title_label(), styles.make_font(13, bold=True))
        self._build_and_filters(layout)
        self._build_or_filters(layout)

        clear_button = QPushButton("Xóa Bộ Lọc")
        clear_button.clicked.connect(self.clear_filters)
        clear_button.setFont(styles.make_font(10))
        clear_button.setStyleSheet(styles.primary_button())
        button_layout = QHBoxLayout()
        button_layout.addWidget(clear_button)
        layout.addLayout(button_layout)

        layout.addStretch()
        self._scroll.setWidget(scroll_widget)

        self._fit_minimum_width()

    def _build_and_filters(self, layout: QVBoxLayout):
        """Các bộ lọc kết hợp bằng AND"""
        heading_font = styles.make_font(11, bold=True)
        self._add_label(layout, "📋 Bộ Lọc (Điều Kiện AND)", styles.heading_label(styles.AND_HEADING), heading_font)
        self._add_label(layout, "Các điều kiện lọc dưới đây được kết hợp bằng AND (và)", styles.info_label())

        # Level
        level_layout = self._add_group(layout, "Mức độ log (Level) (AND)")
        level_layout.setSpacing(6)
        self.level_checkboxes = {}
        for level in self.LEVELS:
            self.level_checkboxes[level] = self._make_checkbox(level, checked=True)  # Mặc định chọn tất cả
            level_layout.addWidget(self.level_checkboxes[level])

        # Khoảng thời gian
        time_layout = self._add_group(layout, "Khoảng thời gian (Time Range) (AND)")
        time_layout.setSpacing(6)
        time_layout.setContentsMargins(0, 5, 5, 5)  # Căn sát lề trái (margin trái = 0)
        self.start_time_edit = self._make_datetime_edit(QDateTime.currentDateTime().addDays(-1))
        self.end_time_edit = self._make_datetime_edit(QDateTime.currentDateTime())
        time_layout.addLayout(self._make_time_row("Bắt đầu:", self.start_time_edit))
        time_layout.addLayout(self._make_time_row("Kết thúc:", self.end_time_edit))
        self.time_filter_enabled = self._make_checkbox("Bật lọc thời gian")
        time_layout.addWidget(self.time_filter_enabled)

        # Class
        class_layout = self._add_group(layout, "Tên class (Class Name) (AND)")
        self.class_input = self._make_line_edit("Nhập tên class hoặc pattern...")
        class_layout.addWidget(self.class_input)
        self.class_regex_checkbox = self._make_checkbox("Sử dụng Regex")
        class_layout.addWidget(self.class_regex_checkbox)

        # REQUEST-ID
        request_id_layout = self._add_group(layout, "REQUEST-ID (AND)")
        self.request_id_input = self._make_line_edit("Nhập REQUEST-ID hoặc pattern...")
        request_id_layout.addWidget(self.request_id_input)
        # Mỗi dòng log không thuộc request nào (không có REQUEST-ID) là một hàng riêng trong bảng nếu không ẩn đi
        self.hide_no_request_id_checkbox = self._make_checkbox("Ẩn dòng không có REQUEST-ID")
        request_id_layout.addWidget(self.hide_no_request_id_checkbox)

        # HTTP method (chọn nhiều trong popup)
        method_layout = self._add_group(layout, "HTTP Method (AND)")
        self.method_button = QPushButton("Chọn Methods...")
        self.method_button.setFont(styles.make_font(10))
        self.method_button.setStyleSheet(styles.method_button())
        self.method_button.clicked.connect(self._show_method_popup)
        method_layout.addWidget(self.method_button)
        self.selected_methods = []

        # User ID
        user_id_layout = self._add_group(layout, "User ID (AND)")
        self.user_id_input = self._make_line_edit("Nhập User ID hoặc pattern...")
        user_id_layout.addWidget(self.user_id_input)

        # API path
        path_layout = self._add_group(layout, "API Path (AND)")
        self.path_input = self._make_line_edit("Nhập path hoặc pattern...")
        path_layout.addWidget(self.path_input)

    def _build_or_filters(self, layout: QVBoxLayout):
        """Các điều kiện tìm kiếm kết hợp bằng OR"""
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.NoFrame)
        separator.setFixedHeight(2)
        separator.setStyleSheet(styles.separator_line())
        layout.addWidget(separator)

        self._add_label(layout, "🔍 Tìm Kiếm (Điều Kiện OR)", styles.heading_label(styles.ACCENT),
                        styles.make_font(11, bold=True))
        self._add_label(layout, "Các điều kiện tìm kiếm dưới đây được kết hợp bằng OR (hoặc)", styles.info_label())

        request_layout = self._add_group(layout, "Tìm trong Request (OR)", accent=True)
        self.request_input = self._make_line_edit("Tìm kiếm trong request body...")
        request_layout.addWidget(self.request_input)

        response_layout = self._add_group(layout, "Tìm trong Response (OR)", accent=True)
        self.response_input = self._make_line_edit("Tìm kiếm trong response body...")
        response_layout.addWidget(self.response_input)

        keyword_layout = self._add_group(layout, "Tìm Kiếm Từ Khóa (OR)", accent=True)
        self.keyword_input = self._make_line_edit("Nhập từ khóa để tìm...")
        keyword_layout.addWidget(self.keyword_input)
        self._add_label(keyword_layout, 'Tìm chuỗi con, không phân biệt hoa thường. '
                        'Nhiều từ: phải chứa tất cả. Dùng "..." để tìm nguyên cụm.',
                        styles.hint_label(), word_wrap=True)

    @staticmethod
    def _add_label(layout, text: str, style: str, font=None, word_wrap: bool = False) -> QLabel:
        label = QLabel(text)
        if font is not None:
            label.setFont(font)
        label.setWordWrap(word_wrap)
        label.setStyleSheet(style)
        layout.addWidget(label)
        return label

    @staticmethod
    def _add_group(layout: QVBoxLayout, title: str, accent: bool = False) -> QVBoxLayout:
        """Thêm một khung nhóm vào layout và trả về layout bên trong khung để thêm widget"""
        group = QGroupBox(title)
        group.setStyleSheet(styles.group_box(accent))
        inner = QVBoxLayout()
        group.setLayout(inner)
        layout.addWidget(group)
        return inner

    def _make_line_edit(self, placeholder: str) -> QLineEdit:
        """Ô nhập văn bản; lọc lại sau khi người dùng ngừng gõ (debounce)"""
        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        edit.textChanged.connect(self._on_filter_changed_debounced)
        edit.setFont(styles.make_font(10))
        edit.setStyleSheet(styles.line_edit())
        return edit

    def _make_checkbox(self, text: str, checked: bool = False) -> QCheckBox:
        """Checkbox lọc ngay khi thay đổi (trạng thái ban đầu được đặt trước khi nối signal nên không kích hoạt lọc)"""
        checkbox = QCheckBox(text)
        checkbox.setChecked(checked)
        checkbox.stateChanged.connect(self._on_filter_changed)
        checkbox.setFont(styles.make_font(10))
        checkbox.setStyleSheet(styles.checkbox())
        return checkbox

    def _make_datetime_edit(self, value: QDateTime) -> QDateTimeEdit:
        edit = QDateTimeEdit()
        edit.setCalendarPopup(True)
        edit.setDateTime(value)
        edit.dateTimeChanged.connect(self._on_filter_changed)
        edit.setDisplayFormat(self.DATETIME_FORMAT)
        edit.setContentsMargins(0, 0, 0, 0)
        edit.setStyleSheet(styles.date_time_edit())
        return edit

    @staticmethod
    def _make_time_row(label_text: str, edit: QDateTimeEdit) -> QHBoxLayout:
        """Một dòng gồm nhãn và ô chọn ngày giờ, căn sát lề trái"""
        row = QHBoxLayout()
        row.setSpacing(0)
        row.setContentsMargins(0, 0, 0, 0)
        label = QLabel(label_text)
        label.setStyleSheet(styles.field_label())
        label.setFixedWidth(50)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(label, 0, Qt.AlignmentFlag.AlignLeft)
        row.addSpacing(4)
        row.addWidget(edit, 0, Qt.AlignmentFlag.AlignLeft)
        row.addStretch()  # Đẩy mọi thứ sang trái
        return row

    def _fit_minimum_width(self):
        """
        Độ rộng tối thiểu của panel đúng bằng độ rộng tối thiểu của nội dung (cộng thanh cuộn dọc),
        nên kéo hẹp tới mức tối thiểu cũng không bị cắt mép.
        """
        self.ensurePolished()  # Áp dụng stylesheet (font, padding...) trước khi đo
        content = self._scroll.widget()
        content.layout().activate()
        self.setMinimumWidth(content.minimumSizeHint().width() + self._scroll.verticalScrollBar().sizeHint().width())

        size_policy = QSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        size_policy.setHorizontalStretch(0)
        size_policy.setVerticalStretch(0)
        self.setSizePolicy(size_policy)

    # ---------- Xử lý thay đổi bộ lọc ----------

    def set_filter(self, log_filter: LogFilter):
        """Thiết lập log filter"""
        self.log_filter = log_filter

    def _on_filter_changed(self):
        """Khi filter thay đổi (không debounce)"""
        self._apply_filters()
        self._debounce_timer.stop()
        self._emit_filter_changed()

    def _on_filter_changed_debounced(self):
        """Khi filter thay đổi (có debounce)"""
        self._apply_filters()
        self._debounce_timer.stop()
        self._debounce_timer.start(self.DEBOUNCE_MS)

    def _emit_filter_changed(self):
        """Emit signal filter_changed"""
        self.filter_changed.emit()

    def _show_method_popup(self):
        """Hiển thị popup menu để chọn methods"""
        menu = QMenu(self.method_button)
        menu.setStyleSheet(styles.method_menu())

        for method in self.HTTP_METHODS:
            action = menu.addAction(method)
            action.setCheckable(True)
            action.setChecked(method in self.selected_methods)
            action.triggered.connect(lambda checked, m=method: self._toggle_method(m, checked))

        # Hiển thị menu dưới button
        menu.exec(self.method_button.mapToGlobal(self.method_button.rect().bottomLeft()))

    def _toggle_method(self, method: str, checked: bool):
        """Toggle method selection"""
        if checked:
            if method not in self.selected_methods:
                self.selected_methods.append(method)
        else:
            if method in self.selected_methods:
                self.selected_methods.remove(method)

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
        """Áp dụng các tiêu chí đang hiển thị trên panel vào LogFilter"""
        if not self.log_filter:
            # Bình thường khi khởi tạo UI hoặc khi chưa có dữ liệu
            return

        log_filter = self.log_filter
        log_filter.set_levels([level for level, checkbox in self.level_checkboxes.items() if checkbox.isChecked()])

        if self.time_filter_enabled.isChecked():
            log_filter.set_time_range(self.start_time_edit.dateTime().toPyDateTime(),
                                      self.end_time_edit.dateTime().toPyDateTime())
        else:
            log_filter.set_time_range(None, None)

        log_filter.set_class_filter(self.class_input.text().strip(), self.class_regex_checkbox.isChecked())
        log_filter.set_request_id_filter(self.request_id_input.text().strip())
        log_filter.set_only_with_request_id(self.hide_no_request_id_checkbox.isChecked())
        log_filter.set_method_filter(list(self.selected_methods))
        log_filter.set_user_id_filter(self.user_id_input.text().strip())
        log_filter.set_path_filter(self.path_input.text().strip())
        log_filter.set_request_search(self.request_input.text().strip())
        log_filter.set_response_search(self.response_input.text().strip())
        log_filter.set_keyword_search(self.keyword_input.text().strip())

    def clear_filters(self):
        """Xóa tất cả filters"""
        for checkbox in self.level_checkboxes.values():
            checkbox.setChecked(True)

        self.time_filter_enabled.setChecked(False)
        self.start_time_edit.setDateTime(QDateTime.currentDateTime().addDays(-1))
        self.end_time_edit.setDateTime(QDateTime.currentDateTime())

        self.class_input.clear()
        self.class_regex_checkbox.setChecked(False)
        self.request_id_input.clear()
        self.hide_no_request_id_checkbox.setChecked(False)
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
