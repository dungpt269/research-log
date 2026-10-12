"""
Mô hình dữ liệu cho grouped log entry (nhiều log cùng REQUEST-ID)
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional
from models.log_entry import LogEntry


@dataclass
class GroupedLogEntry:
    """Đại diện cho một nhóm log entries cùng REQUEST-ID"""
    request_id: str
    entries: List[LogEntry] = field(default_factory=list)
    
    # Thông tin tổng hợp từ entries
    first_timestamp: Optional[datetime] = None
    last_timestamp: Optional[datetime] = None
    methods: List[str] = field(default_factory=list)
    paths: List[str] = field(default_factory=list)
    levels: List[str] = field(default_factory=list)
    status: Optional[int] = None
    
    def __post_init__(self):
        """Tính toán thông tin tổng hợp từ entries"""
        if not self.entries:
            return
        
        # Sắp xếp entries theo timestamp
        self.entries.sort(key=lambda e: (e.timestamp, e.line_number))
        
        # Lấy timestamp đầu và cuối
        self.first_timestamp = self.entries[0].timestamp
        self.last_timestamp = self.entries[-1].timestamp
        
        # Lấy các methods và paths duy nhất
        self.methods = list(set(e.method for e in self.entries if e.method))
        self.paths = list(set(e.path for e in self.entries if e.path))
        self.levels = list(set(e.level for e in self.entries if e.level))
        
        # Lấy status từ RESPONSE entry nếu có
        for entry in self.entries:
            if entry.log_type == 'RESPONSE' and entry.status:
                self.status = entry.status
                break
    
    def get_display_request_id(self) -> str:
        """REQUEST-ID để hiển thị; nhóm của entry không có REQUEST-ID có request_id rỗng"""
        return self.request_id if self.request_id else "(No REQUEST-ID)"

    def get_display_method(self) -> str:
        """Lấy method để hiển thị (ưu tiên REQUEST entry)"""
        for entry in self.entries:
            if entry.log_type == 'REQUEST' and entry.method:
                return entry.method
        return self.methods[0] if self.methods else ""
    
    def get_display_path(self) -> str:
        """Lấy path để hiển thị (ưu tiên REQUEST entry)"""
        for entry in self.entries:
            if entry.log_type == 'REQUEST' and entry.path:
                return entry.path
        return self.paths[0] if self.paths else ""
    
    def get_display_class(self) -> str:
        """Lấy class name để hiển thị (ưu tiên REQUEST entry)"""
        for entry in self.entries:
            if entry.log_type == 'REQUEST' and entry.class_name:
                return entry.class_name
        return self.entries[0].class_name if self.entries else ""
    
    def get_display_message(self) -> str:
        """Lấy message để hiển thị (từ REQUEST entry hoặc entry đầu tiên)"""
        for entry in self.entries:
            if entry.log_type == 'REQUEST':
                return entry.message[:200] + "..." if len(entry.message) > 200 else entry.message
        if self.entries:
            msg = self.entries[0].message
            return msg[:200] + "..." if len(msg) > 200 else msg
        return ""
    
    def get_all_raw_lines(self) -> str:
        """Lấy tất cả raw lines của các entries, sắp xếp theo line_number"""
        sorted_entries = sorted(self.entries, key=lambda e: e.line_number)
        return '\n'.join(e.raw_line if e.raw_line else e.message for e in sorted_entries)
    
    def get_processing_time(self) -> str:
        """
        Trả về thời gian xử lý dạng string
        
        Returns:
            String format: "Xms" hoặc "Xs Yms"
        """
        if self.first_timestamp and self.last_timestamp:
            delta = self.last_timestamp - self.first_timestamp
            total_ms = int(delta.total_seconds() * 1000)
            if total_ms < 1000:
                return f"{total_ms}ms"
            else:
                seconds = total_ms // 1000
                ms = total_ms % 1000
                return f"{seconds}s {ms}ms"
        return ""
    
    def get_processing_time_ms(self) -> int:
        """
        Trả về thời gian xử lý dạng milliseconds (để sort)
        
        Returns:
            Số milliseconds, hoặc 0 nếu không có timestamp
        """
        if self.first_timestamp and self.last_timestamp:
            delta = self.last_timestamp - self.first_timestamp
            return int(delta.total_seconds() * 1000)
        return 0
    
    def get_source_files(self) -> List[str]:
        """
        Trả về danh sách source files (đã sắp xếp)
        
        Returns:
            List các tên file nguồn
        """
        source_files = set()
        for entry in self.entries:
            if entry.source_file:
                source_files.add(entry.source_file)
        return sorted(source_files)
    
    def get_start_line(self) -> Optional[int]:
        """
        Trả về dòng bắt đầu (line number nhỏ nhất)
        
        Returns:
            Line number hoặc None nếu không có entries
        """
        if self.entries:
            sorted_entries = sorted(self.entries, key=lambda e: e.line_number)
            return sorted_entries[0].line_number
        return None
    
    def get_end_line(self) -> Optional[int]:
        """
        Trả về dòng kết thúc (line number lớn nhất)
        
        Returns:
            Line number hoặc None nếu không có entries
        """
        if self.entries:
            sorted_entries = sorted(self.entries, key=lambda e: e.line_number)
            return sorted_entries[-1].line_number
        return None
    
    def get_user_ids(self) -> List[str]:
        """
        Trả về danh sách user IDs (đã sắp xếp)
        
        Returns:
            List các user IDs
        """
        user_ids = set()
        for entry in self.entries:
            if entry.user_id:
                user_ids.add(entry.user_id)
        return sorted(user_ids)

