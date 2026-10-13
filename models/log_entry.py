"""
Mô hình dữ liệu cho log entry
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


# slots=True: không tạo __dict__ cho mỗi entry (tiết kiệm RAM đáng kể vì có hàng trăm nghìn entry). Cần Python 3.10+.
@dataclass(slots=True)
class LogEntry:
    """Đại diện cho một dòng log entry"""

    line_number: int
    timestamp: datetime
    level: str
    thread: str
    class_name: str
    message: str
    request_id: Optional[str] = None
    user_id: Optional[str] = None
    log_type: Optional[str] = None  # 'REQUEST', 'PAYLOAD', 'RESPONSE', 'DREAM', 'OTHER'
    path: Optional[str] = None
    method: Optional[str] = None
    status: Optional[int] = None
    raw_line: str = ""  # Dòng gốc để hiển thị
    source_file: Optional[str] = None  # File nguồn của log entry

    def __post_init__(self):
        """Xử lý sau khi khởi tạo"""
        if not self.raw_line:
            self.raw_line = self.message
