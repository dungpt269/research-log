"""
Parser để phân tích log entries từ file Spring Boot
"""
import re
from datetime import datetime
from typing import List, Optional, Iterator

from models.log_entry import LogEntry
from utils.logger import get_logger

logger = get_logger(__name__)

# Dòng mở đầu một log entry mới: "<timestamp> LEVEL PID --- [thread] ..."
# Mọi dòng không khớp pattern này (stack trace, "Caused by:", message nhiều dòng...) là phần nối tiếp
# của entry đứng trước nó.
_ENTRY_START_RE = re.compile(
    r'^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3}\s+\w+\s+\d+\s+---\s+\[[^\]]+\]'
)


def extract_request_id(line: str) -> Optional[str]:
    """Trích xuất REQUEST-ID từ dòng log"""
    # Pattern: [REQUEST-ID]: <uuid>
    match = re.search(r'\[REQUEST-ID\]:\s*([a-f0-9\-]+)', line, re.IGNORECASE)
    if match:
        return match.group(1)
    
    # Pattern: DREAM - <uuid>
    match = re.search(r'DREAM\s+-\s+([a-f0-9\-]+)', line, re.IGNORECASE)
    if match:
        return match.group(1)
    
    return None


def extract_user_id(line: str) -> Optional[str]:
    """Trích xuất USER-ID từ dòng log"""
    # Pattern: [USER-ID]: <number>
    match = re.search(r'\[USER-ID\]:\s*(\d+)', line, re.IGNORECASE)
    if match:
        return match.group(1)
    return None


def parse_log_line(line: str, line_number: int) -> Optional[LogEntry]:
    """
    Phân tích một dòng log Spring Boot
    Format: YYYY-MM-DD HH:MM:SS.mmm  LEVEL PID --- [thread] class : message
    """
    line = line.rstrip('\n')
    if not line.strip():
        return None
    
    # Pattern cho dòng log chuẩn Spring Boot
    # 2025-12-18 00:00:00.000  INFO 27517 --- [pool-4-thread-1] j.e.apiserver.schedule.Batch008Schedule  : Batch B008 Schedule start check = true
    pattern = r'^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3})\s+(\w+)\s+(\d+)\s+---\s+\[([^\]]+)\]\s+([^\s:]+(?:\.[^\s:]+)*)\s*:\s*(.*)$'
    
    match = re.match(pattern, line)
    if not match:
        # Có thể là dòng tiếp theo của log entry trước đó (multi-line)
        # Hoặc là dòng trong block LOGGING REQUEST/RESPONSE
        # Hoặc dòng không có class name (chỉ có message sau :)
        # Thử pattern đơn giản hơn
        pattern_simple = r'^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3})\s+(\w+)\s+(\d+)\s+---\s+\[([^\]]+)\]\s+(.*)$'
        match = re.match(pattern_simple, line)
        if not match:
            return None
        else:
            timestamp_str, level, pid, thread, message = match.groups()
            class_name = "Unknown"
    else:
        timestamp_str, level, pid, thread, class_name, message = match.groups()
    
    try:
        timestamp = datetime.strptime(timestamp_str, '%Y-%m-%d %H:%M:%S.%f')
    except ValueError:
        # Fallback nếu format không đúng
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
        # Tìm METHOD và PATH trong các dòng tiếp theo (sẽ được xử lý trong block parser)
    elif 'LOGGING PAYLOAD' in line:
        log_type = 'PAYLOAD'
        request_id = extract_request_id(line)
    elif 'LOGGING RESPONSE' in line:
        log_type = 'RESPONSE'
        request_id = extract_request_id(line)
        # Tìm STATUS
        status_match = re.search(r'\[STATUS\]:\s*(\d+)', line)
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
        method_match = re.search(r'\[METHOD\]:\s*(\w+)', message)
        if method_match:
            method = method_match.group(1)
    
    if '[PATH]:' in message:
        path_match = re.search(r'\[PATH\]:\s*([^\s]+)', message)
        if path_match:
            path = path_match.group(1)
    
    # Tìm USER-ID
    user_id = extract_user_id(line)
    
    return LogEntry(
        line_number=line_number,
        timestamp=timestamp,
        level=level,
        thread=thread,
        class_name=class_name,
        message=message,
        request_id=request_id,
        user_id=user_id,
        log_type=log_type,
        path=path,
        method=method,
        status=status,
        raw_line=line
    )


def parse_log_block(lines: List[str], start_idx: int, source_file: str = None) -> tuple[Optional[LogEntry], int]:
    """
    Phân tích một block log (có thể là multi-line)
    Trả về (LogEntry, end_index)
    """
    if start_idx >= len(lines):
        return None, start_idx
    
    # Bỏ qua dòng trống
    while start_idx < len(lines) and not lines[start_idx].strip():
        start_idx += 1
    
    if start_idx >= len(lines):
        return None, start_idx
    
    # Thử parse dòng đầu tiên
    entry = parse_log_line(lines[start_idx], start_idx + 1)
    
    # Gán source_file nếu có
    if entry and source_file:
        entry.source_file = source_file
    
    if entry is None:
        # Không phải dòng log chuẩn, có thể là dòng trong block hoặc dòng không hợp lệ
        # Skip dòng này và tiếp tục
        return None, start_idx + 1
    
    # Kiểm tra nếu message rỗng hoặc chỉ có whitespace, có thể LOGGING REQUEST nằm ở dòng tiếp theo
    if not entry.message.strip() and start_idx + 1 < len(lines):
        next_line = lines[start_idx + 1].strip()
        if 'LOGGING REQUEST' in next_line:
            entry.log_type = 'REQUEST'
            entry.request_id = extract_request_id(next_line)
        elif 'LOGGING PAYLOAD' in next_line:
            entry.log_type = 'PAYLOAD'
            entry.request_id = extract_request_id(next_line)
        elif 'LOGGING RESPONSE' in next_line:
            entry.log_type = 'RESPONSE'
            entry.request_id = extract_request_id(next_line)
    
    # Nếu là block LOGGING REQUEST/PAYLOAD/RESPONSE, đọc thêm các dòng
    if entry.log_type in ['REQUEST', 'PAYLOAD', 'RESPONSE']:
        # Đọc block cho đến khi gặp dòng trống hoặc dòng log mới
        block_lines = [lines[start_idx]]
        i = start_idx + 1
        
        # Nếu message rỗng, dòng tiếp theo có thể là LOGGING REQUEST header
        if not entry.message.strip() and i < len(lines):
            next_line = lines[i]
            if 'LOGGING REQUEST' in next_line or 'LOGGING PAYLOAD' in next_line or 'LOGGING RESPONSE' in next_line:
                block_lines.append(next_line)
                i += 1
        
        while i < len(lines):
            line = lines[i]
            # Dừng nếu gặp dòng log mới (có timestamp)
            if re.match(r'^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}', line):
                break
            # Dừng nếu gặp block mới (nhưng không phải dòng đầu tiên của block hiện tại)
            if i > start_idx + 1 and ('LOGGING REQUEST' in line or 'LOGGING PAYLOAD' in line or 'LOGGING RESPONSE' in line):
                break
            # Dừng nếu gặp dòng trống và đã đọc ít nhất 3 dòng
            if not line.strip() and len(block_lines) >= 3:
                # Kiểm tra xem dòng tiếp theo có phải là log mới không
                if i + 1 < len(lines) and re.match(r'^\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}', lines[i + 1]):
                    break
            
            block_lines.append(line)
            i += 1
            
            # Giới hạn độ dài block
            if len(block_lines) > 50:
                break
        
        # Cập nhật message với toàn bộ block
        entry.message = '\n'.join(block_lines)
        entry.raw_line = '\n'.join(block_lines)
        
        # Trích xuất thông tin từ block
        block_text = '\n'.join(block_lines)
        
        # Tìm REQUEST-ID
        if not entry.request_id:
            entry.request_id = extract_request_id(block_text)
        
        # Tìm METHOD
        if not entry.method:
            method_match = re.search(r'\[METHOD\]:\s*(\w+)', block_text)
            if method_match:
                entry.method = method_match.group(1)
        
        # Tìm PATH
        if not entry.path:
            path_match = re.search(r'\[PATH\]:\s*([^\s]+)', block_text)
            if path_match:
                entry.path = path_match.group(1)
        
        # Tìm USER-ID
        if not entry.user_id:
            entry.user_id = extract_user_id(block_text)
        
        # Tìm STATUS cho RESPONSE
        if entry.log_type == 'RESPONSE' and not entry.status:
            status_match = re.search(r'\[STATUS\]:\s*(\d+)', block_text)
            if status_match:
                try:
                    entry.status = int(status_match.group(1))
                except ValueError:
                    pass
        
        return entry, i

    # Entry thường: gom các dòng nối tiếp (stack trace, message nhiều dòng) cho đến khi gặp entry mới
    i = start_idx + 1
    continuation_lines = []
    while i < len(lines) and not _ENTRY_START_RE.match(lines[i]):
        continuation_lines.append(lines[i].rstrip('\r\n'))
        i += 1

    # Bỏ các dòng trống ở cuối (dòng trống ở giữa stack trace vẫn được giữ)
    while continuation_lines and not continuation_lines[-1].strip():
        continuation_lines.pop()

    if continuation_lines:
        suffix = '\n' + '\n'.join(continuation_lines)
        entry.message += suffix
        entry.raw_line += suffix

    return entry, i


def parse_log_file(file_path: str) -> Iterator[LogEntry]:
    """
    Parse file log và trả về iterator của LogEntry
    Sử dụng generator để không load toàn bộ vào memory
    """
    try:
        from pathlib import Path
        source_file = Path(file_path).name  # Chỉ lấy tên file, không lấy đường dẫn đầy đủ
        
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
        
        i = 0
        parsed_count = 0
        skipped_count = 0
        while i < len(lines):
            entry, next_idx = parse_log_block(lines, i, source_file)
            if entry:
                yield entry
                parsed_count += 1
            else:
                skipped_count += 1
            i = next_idx
        
        # Debug output (chỉ in khi parse xong file)
        if parsed_count > 0 or skipped_count > 1000:
            logger.debug(f"Parsed {parsed_count} entries, skipped {skipped_count} lines from {file_path}")
            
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

