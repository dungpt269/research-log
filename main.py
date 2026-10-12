#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ứng dụng Desktop Nghiên Cứu Log
Entry point của ứng dụng
"""
import sys

# Ứng dụng dùng dataclass(slots=True) nên cần Python 3.10+; báo rõ ràng thay vì để lỗi import khó hiểu
if sys.version_info < (3, 10):
    sys.exit(f"Cần Python 3.10 trở lên (đang dùng {sys.version.split()[0]}).")

import traceback
from pathlib import Path
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import Qt

# Thêm thư mục gốc vào path
sys.path.insert(0, str(Path(__file__).parent))

# Setup logging trước khi import các modules khác
from utils.logger import setup_logging, get_logger
setup_logging(debug_mode=False)  # Set True để bật debug logs khi cần debug

from ui.main_window import MainWindow

logger = get_logger(__name__)

_showing_error_dialog = False


def _handle_uncaught_exception(exc_type, exc_value, exc_traceback):
    """
    Xử lý exception không được bắt.
    PyQt6 sẽ abort() cả ứng dụng nếu một slot ném exception mà sys.excepthook vẫn là mặc định,
    nên cần thay hook này để ghi log và báo lỗi cho người dùng thay vì thoát đột ngột.
    """
    global _showing_error_dialog

    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return

    logger.error("Uncaught exception", exc_info=(exc_type, exc_value, exc_traceback))

    # Tránh hiện chồng nhiều hộp thoại nếu lỗi lặp lại liên tục (ví dụ lỗi trong lúc vẽ bảng)
    if _showing_error_dialog or QApplication.instance() is None:
        return
    _showing_error_dialog = True
    try:
        details = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        box = QMessageBox(QMessageBox.Icon.Critical, "Lỗi không mong đợi",
                          f"{exc_type.__name__}: {exc_value}")
        box.setDetailedText(details)
        box.exec()
    finally:
        _showing_error_dialog = False


def main():
    """Hàm main"""
    sys.excepthook = _handle_uncaught_exception

    app = QApplication(sys.argv)
    app.setApplicationName("Log Research App")

    # Tạo và hiển thị cửa sổ chính
    window = MainWindow()
    window.show()
    
    # Chạy ứng dụng
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

