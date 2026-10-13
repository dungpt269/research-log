"""
Màu sắc, font và stylesheet dùng chung của giao diện
"""

from PyQt6.QtGui import QFont

# ---------- Bảng lọc (theme tối) ----------
DARK_BG = "#2b2b2b"
LIGHT_TEXT = "#e0e0e0"
BORDER = "#555555"
ACCENT = "#4a90e2"
ACCENT_HOVER = "#357abd"
ACCENT_PRESSED = "#2968a3"
INPUT_BG = "#3a3a3a"
AND_HEADING = "#e0a040"
MUTED_TEXT = "#aaaaaa"
SEPARATOR = "#888888"

# ---------- Khung xem log (theme sáng) ----------
DETAIL_LABEL = "#666666"


def make_font(point_size: int, bold: bool = False) -> QFont:
    font = QFont()
    font.setPointSize(point_size)
    font.setBold(bold)
    return font


def monospace_font(point_size: int) -> QFont:
    """Font monospace đầu tiên có sẵn trên máy: Consolas, Courier New, rồi monospace của hệ thống"""
    font = QFont("Consolas", point_size)
    if not font.exactMatch():
        font = QFont("Courier New", point_size)
    if not font.exactMatch():
        font = QFont("monospace", point_size)
    return font


# ---------- Bảng lọc ----------
def dark_background() -> str:
    return f"background-color: {DARK_BG};"


def group_box(accent: bool = False) -> str:
    """Khung nhóm bộ lọc; accent=True là kiểu viền xanh dùng cho các ô tìm kiếm (OR)"""
    border = ACCENT if accent else BORDER
    title_color = ACCENT if accent else LIGHT_TEXT
    return f"""
        QGroupBox {{
            font-weight: bold;
            font-size: 11pt;
            border: 2px solid {border};
            border-radius: 5px;
            margin-top: 10px;
            padding-top: 10px;
            color: {LIGHT_TEXT};
            background-color: {DARK_BG};
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 10px;
            padding: 0 5px;
            color: {title_color};
        }}
    """


def checkbox() -> str:
    return f"""
        QCheckBox {{
            padding: 3px;
            color: {LIGHT_TEXT};
        }}
        QCheckBox::indicator {{
            border: 1px solid {BORDER};
            background-color: {DARK_BG};
        }}
        QCheckBox::indicator:checked {{
            background-color: {ACCENT};
        }}
    """


def line_edit() -> str:
    return f"""
        QLineEdit {{
            padding: 6px;
            border: 1px solid {BORDER};
            border-radius: 3px;
            background-color: {INPUT_BG};
            color: {LIGHT_TEXT};
        }}
        QLineEdit:focus {{
            border: 2px solid {ACCENT};
        }}
    """


def date_time_edit() -> str:
    return f"""
        QDateTimeEdit {{
            padding: 3px;
            color: {LIGHT_TEXT};
            background-color: {INPUT_BG};
            border: 1px solid {BORDER};
            border-radius: 3px;
            min-width: 120px;
            max-width: 180px;
            margin: 0px;
        }}
        QDateTimeEdit:focus {{
            border: 2px solid {ACCENT};
        }}
    """


def method_button() -> str:
    return f"""
        QPushButton {{
            padding: 6px;
            border: 1px solid {BORDER};
            border-radius: 3px;
            background-color: {INPUT_BG};
            color: {LIGHT_TEXT};
            text-align: left;
        }}
        QPushButton:hover {{
            border: 2px solid {ACCENT};
        }}
    """


def method_menu() -> str:
    return f"""
        QMenu {{
            background-color: {INPUT_BG};
            border: 1px solid {BORDER};
            border-radius: 3px;
            padding: 5px;
        }}
        QMenu::item {{
            padding: 5px 20px;
            color: {LIGHT_TEXT};
        }}
        QMenu::item:selected {{
            background-color: {ACCENT};
        }}
    """


def primary_button() -> str:
    return f"""
        QPushButton {{
            padding: 8px 16px;
            background-color: {ACCENT};
            color: white;
            border: none;
            border-radius: 4px;
            font-weight: bold;
        }}
        QPushButton:hover {{
            background-color: {ACCENT_HOVER};
        }}
        QPushButton:pressed {{
            background-color: {ACCENT_PRESSED};
        }}
    """


def panel_title_label() -> str:
    return f"color: {LIGHT_TEXT}; padding: 5px 0px;"


def heading_label(color: str) -> str:
    """Tiêu đề của một nhóm điều kiện (AND: vàng cam, OR: xanh)"""
    return f"color: {color}; padding: 5px 0px; background-color: {DARK_BG};"


def info_label() -> str:
    """Dòng chú thích nghiêng nhỏ dưới tiêu đề nhóm điều kiện"""
    return f"color: {MUTED_TEXT}; font-size: 9pt; padding: 0px 0px 10px 0px; font-style: italic;"


def hint_label() -> str:
    """Dòng gợi ý nghiêng nhỏ nằm trong một khung nhóm"""
    return f"color: {MUTED_TEXT}; font-size: 9pt; font-style: italic; padding: 2px 0px; background-color: {DARK_BG};"


def field_label() -> str:
    return f"color: {LIGHT_TEXT}; padding: 0px; margin: 0px;"


def separator_line() -> str:
    return f"background-color: {SEPARATOR}; border: none;"


# ---------- Khung xem log ----------
def detail_title_label() -> str:
    return f"color: {DETAIL_LABEL}; padding: 5px 0px;"


def detail_field_label() -> str:
    return f"color: {DETAIL_LABEL}; padding: 3px 0px;"


def detail_text_edit() -> str:
    return """
        QTextEdit {
            background-color: #fafafa;
            border: 1px solid #cccccc;
            border-radius: 4px;
            padding: 8px;
            color: #444444;
        }
    """
