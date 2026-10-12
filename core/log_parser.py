"""
Parser để phân tích log entries từ file Spring Boot
"""
import os
import re
import sys
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Callable, Deque, Iterator, List, Optional

from models.log_entry import LogEntry
from utils.logger import get_logger

logger = get_logger(__name__)

_intern = sys.intern

# Phần timestamp dạng "YYYY-MM-DD HH:MM:SS.mmm", mỗi thành phần là một group để dựng datetime không cần strptime
_TIMESTAMP_PATTERN = r'(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2}):(\d{2})\.(\d{3})'

# Dòng log chuẩn Spring Boot, ví dụ:
# 2025-12-18 00:00:00.000  INFO 27517 --- [pool-4-thread-1] j.e.apiserver.schedule.Batch008Schedule  : Batch B008 Schedule start check = true
_LOG_LINE_RE = re.compile(
    r'^' + _TIMESTAMP_PATTERN + r'\s+(\w+)\s+(\d+)\s+---\s+\[([^\]]+)\]\s+([^\s:]+(?:\.[^\s:]+)*)\s*:\s*(.*)$'
)
# Dòng không có class name (chỉ có message sau thread)
_LOG_LINE_SIMPLE_RE = re.compile(
    r'^' + _TIMESTAMP_PATTERN + r'\s+(\w+)\s+(\d+)\s+---\s+\[([^\]]+)\]\s+(.*)$'
)

# Dòng mở đầu một log entry mới: "<timestamp> LEVEL PID --- [thread] ..."
# Mọi dòng không khớp pattern này (stack trace, "Caused by:", message nhiều dòng...) là phần nối tiếp
# của entry đứng trước nó.
_ENTRY_START_RE = re.compile(
    r'^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3}\s+\w+\s+\d+\s+---\s+\[[^\]]+\]'
)
# Dòng bắt đầu bằng timestamp (dùng để xác định điểm kết thúc của block REQUEST/PAYLOAD/RESPONSE)
_TIMESTAMP_PREFIX_RE = re.compile(r'^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}')

_REQUEST_ID_BRACKET_RE = re.compile(r'\[REQUEST-ID\]:\s*([a-f0-9\-]+)', re.IGNORECASE)
_REQUEST_ID_DREAM_RE = re.compile(r'DREAM\s+-\s+([a-f0-9\-]+)', re.IGNORECASE)
_USER_ID_RE = re.compile(r'\[USER-ID\]:\s*(\d+)', re.IGNORECASE)
_STATUS_RE = re.compile(r'\[STATUS\]:\s*(\d+)')
_METHOD_RE = re.compile(r'\[METHOD\]:\s*(\w+)')
_PATH_RE = re.compile(r'\[PATH\]:\s*([^\s]+)')

_BLOCK_HEADERS = ('LOGGING REQUEST', 'LOGGING PAYLOAD', 'LOGGING RESPONSE')
_BLOCK_LOG_TYPES = ('REQUEST', 'PAYLOAD', 'RESPONSE')
_MAX_BLOCK_LINES = 50

# Cứ mỗi bấy nhiêu dòng thì báo tiến độ / kiểm tra yêu cầu dừng
_CHECK_EVERY_LINES = 20000


def extract_request_id(line: str) -> Optional[str]:
    """Trích xuất REQUEST-ID từ dòng log"""
    # Pattern: [REQUEST-ID]: <uuid>
    match = _REQUEST_ID_BRACKET_RE.search(line)
    if match:
        return match.group(1)

    # Pattern: DREAM - <uuid>
    match = _REQUEST_ID_DREAM_RE.search(line)
    if match:
        return match.group(1)

    return None


def extract_user_id(line: str) -> Optional[str]:
    """Trích xuất USER-ID từ dòng log"""
    # Pattern: [USER-ID]: <number>
    match = _USER_ID_RE.search(line)
    if match:
        return _intern(match.group(1))
    return None


def parse_log_line(line: str, line_number: int) -> Optional[LogEntry]:
    """
    Phân tích một dòng log Spring Boot
    Format: YYYY-MM-DD HH:MM:SS.mmm  LEVEL PID --- [thread] class : message
    """
    line = line.rstrip('\n')
    if not line.strip():
        return None

    match = _LOG_LINE_RE.match(line)
    if match:
        year, month, day, hour, minute, second, millis, level, _pid, thread, class_name, message = match.groups()
    else:
        # Có thể là dòng không có class name (chỉ có message sau thread)
        match = _LOG_LINE_SIMPLE_RE.match(line)
        if not match:
            return None
        year, month, day, hour, minute, second, millis, level, _pid, thread, message = match.groups()
        class_name = "Unknown"

    try:
        timestamp = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second), int(millis) * 1000)
    except ValueError:
        # Fallback nếu ngày giờ không hợp lệ (ví dụ tháng 13)
        timestamp = datetime.now()

    # Xác định log_type
    log_type = 'OTHER'
    request_id = None
    path = None
    method = None
    status = None

    # Kiểm tra các loại log đặc biệt
    if 'LOGGING REQUEST' in line:
        log_type = 'REQUEST'
        request_id = extract_request_id(line)
        # METHOD và PATH nằm trong các dòng tiếp theo (được xử lý khi đọc block)
    elif 'LOGGING PAYLOAD' in line:
        log_type = 'PAYLOAD'
        request_id = extract_request_id(line)
    elif 'LOGGING RESPONSE' in line:
        log_type = 'RESPONSE'
        request_id = extract_request_id(line)
        # Tìm STATUS
        status_match = _STATUS_RE.search(line)
        if status_match:
            try:
                status = int(status_match.group(1))
            except ValueError:
                pass
    elif 'DREAM' in line:
        log_type = 'DREAM'
        request_id = extract_request_id(line)

    # Tìm METHOD và PATH trong message
    if '[METHOD]:' in message:
        method_match = _METHOD_RE.search(message)
        if method_match:
            method = _intern(method_match.group(1))

    if '[PATH]:' in message:
        path_match = _PATH_RE.search(message)
        if path_match:
            path = _intern(path_match.group(1))

    # Tìm USER-ID
    user_id = extract_user_id(line)

    # Các giá trị lặp lại rất nhiều lần được intern để cả triệu entry dùng chung một object chuỗi
    return LogEntry(
        line_number=line_number,
        timestamp=timestamp,
        level=_intern(level),
        thread=_intern(thread),
        class_name=_intern(class_name),
        message=message,
        request_id=request_id,
        user_id=user_id,
        log_type=log_type,
        path=path,
        method=method,
        status=status,
        raw_line=line
    )


class _LineReader:
    """Đọc lần lượt từng dòng, cho phép xem trước (peek) các dòng kế tiếp mà không tiêu thụ chúng"""

    def __init__(self, lines: Iterator[str]):
        self._lines = lines
        self._buffer: Deque[str] = deque()
        self.line_count = 0  # Số dòng đã tiêu thụ

    def peek(self, offset: int = 0) -> Optional[str]:
        """Xem dòng thứ offset kể từ dòng hiện tại (0 = dòng kế tiếp sẽ được đọc). None nếu hết file."""
        while len(self._buffer) <= offset:
            line = next(self._lines, None)
            if line is None:
                return None
            self._buffer.append(line)
        return self._buffer[offset]

    def next_line(self) -> Optional[str]:
        """Tiêu thụ và trả về dòng hiện tại. None nếu hết file."""
        if self.peek() is None:
            return None
        self.line_count += 1
        return self._buffer.popleft()


def _has_block_header(line: str) -> bool:
    return 'LOGGING REQUEST' in line or 'LOGGING PAYLOAD' in line or 'LOGGING RESPONSE' in line


def _read_entry(reader: _LineReader, source_file: Optional[str] = None) -> Optional[LogEntry]:
    """
    Đọc một log entry (có thể gồm nhiều dòng) từ reader.
    Trả về None nếu dòng hiện tại không phải dòng log hợp lệ (dòng đó vẫn được tiêu thụ),
    hoặc nếu đã hết file.
    """
    # Bỏ qua dòng trống
    while True:
        line = reader.peek()
        if line is None:
            return None
        if line.strip():
            break
        reader.next_line()

    line_number = reader.line_count + 1
    first_line = reader.next_line()
    entry = parse_log_line(first_line, line_number)
    if entry is None:
        # Không phải dòng log chuẩn (dòng rác, hoặc phần nối tiếp không thuộc entry nào) -> bỏ qua
        return None

    if source_file:
        entry.source_file = source_file

    # Message rỗng: header LOGGING REQUEST/PAYLOAD/RESPONSE có thể nằm ở dòng tiếp theo
    if not entry.message.strip():
        next_line = reader.peek()
        if next_line is not None:
            next_line = next_line.strip()
            if 'LOGGING REQUEST' in next_line:
                entry.log_type = 'REQUEST'
                entry.request_id = extract_request_id(next_line)
            elif 'LOGGING PAYLOAD' in next_line:
                entry.log_type = 'PAYLOAD'
                entry.request_id = extract_request_id(next_line)
            elif 'LOGGING RESPONSE' in next_line:
                entry.log_type = 'RESPONSE'
                entry.request_id = extract_request_id(next_line)

    # Block LOGGING REQUEST/PAYLOAD/RESPONSE: đọc thêm các dòng của block
    if entry.log_type in _BLOCK_LOG_TYPES:
        # Các dòng được bỏ ký tự xuống dòng ở cuối để khi nối bằng '\n' không sinh thêm dòng trống giữa các dòng
        block_lines = [first_line.rstrip('\r\n')]

        # Nếu message rỗng, dòng tiếp theo có thể là header của block
        if not entry.message.strip():
            next_line = reader.peek()
            if next_line is not None and _has_block_header(next_line):
                block_lines.append(reader.next_line().rstrip('\r\n'))

        # Đọc cho đến khi gặp dòng log mới (có timestamp), block mới, hoặc hết block
        while True:
            line = reader.peek()
            if line is None:
                break
            # Dừng nếu gặp dòng log mới (có timestamp)
            if _TIMESTAMP_PREFIX_RE.match(line):
                break
            # Dừng nếu gặp block mới (nhưng không phải dòng đầu tiên ngay sau dòng đầu của entry)
            if reader.line_count > line_number and _has_block_header(line):
                break
            # Dừng nếu gặp dòng trống và đã đọc ít nhất 3 dòng, mà dòng sau đó là log mới
            if not line.strip() and len(block_lines) >= 3:
                following = reader.peek(1)
                if following is not None and _TIMESTAMP_PREFIX_RE.match(following):
                    break

            block_lines.append(reader.next_line().rstrip('\r\n'))

            # Giới hạn độ dài block
            if len(block_lines) > _MAX_BLOCK_LINES:
                break

        # Bỏ các dòng trống ở cuối block (dòng trống ở giữa, ví dụ trong body JSON, vẫn được giữ)
        while len(block_lines) > 1 and not block_lines[-1].strip():
            block_lines.pop()

        # message và raw_line của block giống hệt nhau nên dùng chung một object chuỗi
        block_text = '\n'.join(block_lines)
        entry.message = block_text
        entry.raw_line = block_text

        # Trích xuất thông tin từ block
        if not entry.request_id:
            entry.request_id = extract_request_id(block_text)

        if not entry.method:
            method_match = _METHOD_RE.search(block_text)
            if method_match:
                entry.method = _intern(method_match.group(1))

        if not entry.path:
            path_match = _PATH_RE.search(block_text)
            if path_match:
                entry.path = _intern(path_match.group(1))

        if not entry.user_id:
            entry.user_id = extract_user_id(block_text)

        # Tìm STATUS cho RESPONSE
        if entry.log_type == 'RESPONSE' and not entry.status:
            status_match = _STATUS_RE.search(block_text)
            if status_match:
                try:
                    entry.status = int(status_match.group(1))
                except ValueError:
                    pass

        return entry

    # Entry thường: gom các dòng nối tiếp (stack trace, message nhiều dòng) cho đến khi gặp entry mới
    continuation_lines: List[str] = []
    while True:
        line = reader.peek()
        if line is None or _ENTRY_START_RE.match(line):
            break
        continuation_lines.append(reader.next_line().rstrip('\r\n'))

    # Bỏ các dòng trống ở cuối (dòng trống ở giữa stack trace vẫn được giữ)
    while continuation_lines and not continuation_lines[-1].strip():
        continuation_lines.pop()

    if continuation_lines:
        suffix = '\n' + '\n'.join(continuation_lines)
        entry.message += suffix
        entry.raw_line += suffix

    return entry


def parse_log_file(file_path: str,
                   progress_callback: Optional[Callable[[int, int], None]] = None,
                   should_stop: Optional[Callable[[], bool]] = None) -> Iterator[LogEntry]:
    """
    Parse file log và trả về iterator của LogEntry.
    File được đọc từng dòng nên không phải nạp toàn bộ nội dung vào bộ nhớ.

    Args:
        file_path: Đường dẫn file log
        progress_callback: Được gọi định kỳ với (số byte đã đọc, tổng số byte của file)
        should_stop: Được gọi định kỳ; nếu trả về True thì dừng đọc sớm (các entry đã yield vẫn hợp lệ)

    Raises:
        OSError: Không mở/đọc được file
    """
    try:
        source_file = Path(file_path).name  # Chỉ lấy tên file, không lấy đường dẫn đầy đủ
        total_bytes = os.path.getsize(file_path)

        # utf-8-sig: bỏ BOM ở đầu file (nếu có) để dòng đầu tiên vẫn được nhận diện
        with open(file_path, 'r', encoding='utf-8-sig', errors='ignore') as f:
            reader = _LineReader(iter(f))
            parsed_count = 0
            skipped_count = 0
            next_check = _CHECK_EVERY_LINES

            while reader.peek() is not None:
                entry = _read_entry(reader, source_file)
                if entry is not None:
                    yield entry
                    parsed_count += 1
                else:
                    skipped_count += 1

                if reader.line_count >= next_check:
                    next_check = reader.line_count + _CHECK_EVERY_LINES
                    if should_stop is not None and should_stop():
                        return
                    if progress_callback is not None:
                        progress_callback(f.buffer.tell(), total_bytes)

            if progress_callback is not None:
                progress_callback(total_bytes, total_bytes)

        # Debug output (chỉ in khi parse xong file)
        if parsed_count > 0 or skipped_count > 1000:
            logger.debug("Parsed %d entries, skipped %d lines from %s", parsed_count, skipped_count, file_path)

    except Exception as e:
        logger.error(f"Lỗi khi parse file {file_path}: {e}", exc_info=True)
        # Ném lại để nơi gọi (LogReader) biết file này lỗi và báo cho người dùng
        raise


def parse_log_files(file_paths: List[str]) -> Iterator[LogEntry]:
    """
    Parse nhiều file log
    """
    for file_path in file_paths:
        yield from parse_log_file(file_path)
