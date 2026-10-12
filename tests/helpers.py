"""
Hàm dùng chung cho các test
"""
import os
import time
from datetime import datetime
from typing import Iterable, List

from core.log_indexer import LogIndexer
from models.log_entry import LogEntry


def write_file(directory: str, name: str, text: str, newline: str = "\n") -> str:
    """Ghi file log vào directory và trả về đường dẫn"""
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\n", newline))
    return path


def log_line(time: str, level: str, message: str, thread: str = "http-nio-8080-exec-1",
             cls: str = "j.e.api.Foo") -> str:
    """Tạo một dòng log Spring Boot. time dạng 'HH:MM:SS.mmm' (ngày cố định 2025-12-18)"""
    return f"2025-12-18 {time}  {level} 100 --- [{thread}] {cls} : {message}"


def make_entry(line_number: int, time: str = "10:00:00.000", level: str = "INFO", request_id=None,
               log_type: str = "OTHER", message: str = "msg", source_file: str = "a.log",
               class_name: str = "j.e.api.Foo", **kwargs) -> LogEntry:
    """Tạo LogEntry nhanh cho test (không cần parse từ file)"""
    return LogEntry(
        line_number=line_number,
        timestamp=datetime.strptime(f"2025-12-18 {time}", "%Y-%m-%d %H:%M:%S.%f"),
        level=level,
        thread="t",
        class_name=class_name,
        message=message,
        request_id=request_id,
        log_type=log_type,
        source_file=source_file,
        **kwargs,
    )


def build_indexer(entries: Iterable[LogEntry]) -> LogIndexer:
    indexer = LogIndexer()
    for entry in entries:
        indexer.add_entry(entry)
    indexer.build_indexes()
    return indexer


def line_numbers(entries: List[LogEntry]) -> List[int]:
    return sorted(e.line_number for e in entries)


def wait_until(predicate, timeout: float = 10.0, app=None) -> bool:
    """Đợi predicate() trả về True (tối đa timeout giây); nếu có app (QApplication) thì xử lý sự kiện Qt trong lúc đợi"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if app is not None:
            app.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    if app is not None:
        app.processEvents()
    return predicate()
