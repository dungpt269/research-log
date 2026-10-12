"""
Mô hình dữ liệu cho grouped log entry (nhiều log cùng REQUEST-ID)
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Sequence
from models.log_entry import LogEntry


@dataclass(slots=True)
class GroupedLogEntry:
    """Đại diện cho một nhóm log entries cùng REQUEST-ID"""
    request_id: str
    entries: List[LogEntry] = field(default_factory=list)

    # Thông tin tổng hợp từ entries (tính một lần trong __post_init__)
    first_timestamp: Optional[datetime] = None
    last_timestamp: Optional[datetime] = None
    # Dùng tuple (tuple rỗng được dùng chung) thay vì list để không cấp phát danh sách rỗng cho từng nhóm
    methods: Sequence[str] = ()
    paths: Sequence[str] = ()
    levels: Sequence[str] = ()
    status: Optional[int] = None

    # Giá trị được bảng gọi cho từng ô và khi sort nên tính sẵn, không tính lại mỗi lần gọi getter
    _start_line: Optional[int] = field(default=None, init=False, repr=False, compare=False)
    _end_line: Optional[int] = field(default=None, init=False, repr=False, compare=False)
    _source_files: Sequence[str] = field(default=(), init=False, repr=False, compare=False)
    _user_ids: Sequence[str] = field(default=(), init=False, repr=False, compare=False)
    _processing_time_ms: int = field(default=0, init=False, repr=False, compare=False)
    _display_method: str = field(default="", init=False, repr=False, compare=False)
    _display_path: str = field(default="", init=False, repr=False, compare=False)
    _display_class: str = field(default="", init=False, repr=False, compare=False)

    def __post_init__(self):
        """Tính toán thông tin tổng hợp từ entries trong một lượt duyệt"""
        if not self.entries:
            return

        entries = self.entries

        # Đường nhanh cho nhóm chỉ có một entry (chiếm đa số khi log có nhiều dòng không thuộc request nào)
        if len(entries) == 1:
            entry = entries[0]
            self.first_timestamp = self.last_timestamp = entry.timestamp
            self.methods = (entry.method,) if entry.method else ()
            self.paths = (entry.path,) if entry.path else ()
            self.levels = (entry.level,) if entry.level else ()
            self._source_files = (entry.source_file,) if entry.source_file else ()
            self._user_ids = (entry.user_id,) if entry.user_id else ()
            self._start_line = self._end_line = entry.line_number
            if entry.log_type == 'RESPONSE' and entry.status:
                self.status = entry.status
            self._display_method = entry.method or ""
            self._display_path = entry.path or ""
            self._display_class = entry.class_name
            return

        # Sắp xếp entries theo timestamp
        entries.sort(key=lambda e: (e.timestamp, e.line_number))
        self.first_timestamp = entries[0].timestamp
        self.last_timestamp = entries[-1].timestamp

        methods = set()
        paths = set()
        levels = set()
        source_files = set()
        user_ids = set()
        start_line = end_line = entries[0].line_number
        request_method = request_path = request_class = None  # Lấy từ REQUEST entry đầu tiên có giá trị

        for entry in entries:
            if entry.method:
                methods.add(entry.method)
            if entry.path:
                paths.add(entry.path)
            if entry.level:
                levels.add(entry.level)
            if entry.source_file:
                source_files.add(entry.source_file)
            if entry.user_id:
                user_ids.add(entry.user_id)

            line_number = entry.line_number
            if line_number < start_line:
                start_line = line_number
            elif line_number > end_line:
                end_line = line_number

            # Lấy status từ RESPONSE entry đầu tiên có status
            if self.status is None and entry.log_type == 'RESPONSE' and entry.status:
                self.status = entry.status

            if entry.log_type == 'REQUEST':
                if request_method is None and entry.method:
                    request_method = entry.method
                if request_path is None and entry.path:
                    request_path = entry.path
                if request_class is None and entry.class_name:
                    request_class = entry.class_name

        self.methods = tuple(sorted(methods))
        self.paths = tuple(sorted(paths))
        self.levels = tuple(sorted(levels))
        self._source_files = tuple(sorted(source_files))
        self._user_ids = tuple(sorted(user_ids))
        self._start_line = start_line
        self._end_line = end_line
        self._processing_time_ms = int((self.last_timestamp - self.first_timestamp).total_seconds() * 1000)

        # Ưu tiên giá trị của REQUEST entry, nếu không có thì lấy giá trị đầu tiên
        self._display_method = request_method or (self.methods[0] if self.methods else "")
        self._display_path = request_path or (self.paths[0] if self.paths else "")
        self._display_class = request_class or entries[0].class_name

    def get_display_request_id(self) -> str:
        """REQUEST-ID để hiển thị; nhóm của entry không có REQUEST-ID có request_id rỗng"""
        return self.request_id if self.request_id else "(No REQUEST-ID)"

    def get_display_method(self) -> str:
        """Lấy method để hiển thị (ưu tiên REQUEST entry)"""
        return self._display_method

    def get_display_path(self) -> str:
        """Lấy path để hiển thị (ưu tiên REQUEST entry)"""
        return self._display_path

    def get_display_class(self) -> str:
        """Lấy class name để hiển thị (ưu tiên REQUEST entry)"""
        return self._display_class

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
            total_ms = self._processing_time_ms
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
        return self._processing_time_ms

    def get_source_files(self) -> Sequence[str]:
        """
        Trả về danh sách source files (đã sắp xếp)

        Returns:
            Các tên file nguồn
        """
        return self._source_files

    def get_start_line(self) -> Optional[int]:
        """
        Trả về dòng bắt đầu (line number nhỏ nhất)

        Returns:
            Line number hoặc None nếu không có entries
        """
        return self._start_line

    def get_end_line(self) -> Optional[int]:
        """
        Trả về dòng kết thúc (line number lớn nhất)

        Returns:
            Line number hoặc None nếu không có entries
        """
        return self._end_line

    def get_user_ids(self) -> Sequence[str]:
        """
        Trả về danh sách user IDs (đã sắp xếp)

        Returns:
            Các user IDs
        """
        return self._user_ids
