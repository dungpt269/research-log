"""
Bộ test của Log Research App.

Chạy từ thư mục gốc dự án:
    python -m unittest discover -s tests -t . -v
(hoặc `pytest` nếu đã cài)
"""

import logging

from utils.logger import setup_logging

# Nhiều test cố ý tạo lỗi (file không tồn tại, export thất bại...) nên tắt log của app để output test gọn
setup_logging()
logging.getLogger("log_research_app").setLevel(logging.CRITICAL)
