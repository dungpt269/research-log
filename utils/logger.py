"""
Logging utility cho ứng dụng
"""
import logging
import sys
from pathlib import Path
from typing import Optional

# Tạo logger cho toàn bộ ứng dụng
_logger: Optional[logging.Logger] = None


def setup_logging(debug_mode: bool = False, log_file: Optional[str] = None):
    """
    Thiết lập logging system
    
    Args:
        debug_mode: Nếu True, hiển thị DEBUG level logs
        log_file: Đường dẫn file log (nếu None, chỉ log ra console)
    """
    global _logger
    
    # Tạo logger
    logger = logging.getLogger('log_research_app')
    
    # Set level
    if debug_mode:
        logger.setLevel(logging.DEBUG)
    else:
        logger.setLevel(logging.INFO)
    
    # Tạo formatter
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG if debug_mode else logging.INFO)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    
    # File handler (nếu có)
    if log_file:
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    
    # Không propagate lên root logger
    logger.propagate = False
    
    _logger = logger
    return logger


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """
    Lấy logger instance
    
    Args:
        name: Tên module (nếu None, dùng logger chính)
    
    Returns:
        Logger instance
    """
    if _logger is None:
        # Tự động setup nếu chưa được setup
        setup_logging()
    
    if name:
        return logging.getLogger(f'log_research_app.{name}')
    return _logger

