#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ứng dụng Desktop Nghiên Cứu Log
Entry point của ứng dụng
"""
import sys
from pathlib import Path
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt

# Thêm thư mục gốc vào path
sys.path.insert(0, str(Path(__file__).parent))

# Setup logging trước khi import các modules khác
from utils.logger import setup_logging
setup_logging(debug_mode=False)  # Set True để bật debug logs khi cần debug

from ui.main_window import MainWindow


def main():
    """Hàm main"""
    app = QApplication(sys.argv)
    app.setApplicationName("Log Research App")
    
    # Tạo và hiển thị cửa sổ chính
    window = MainWindow()
    window.show()
    
    # Chạy ứng dụng
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

