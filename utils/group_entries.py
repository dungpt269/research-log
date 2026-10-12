"""
Utility để nhóm log entries theo REQUEST-ID
"""
import threading
from typing import List, Dict, Hashable, Optional
from datetime import datetime
from models.log_entry import LogEntry
from models.grouped_log_entry import GroupedLogEntry
from utils.cancellation import iter_cancellable


def _group_key(entry: LogEntry) -> Hashable:
    """
    Khóa nhóm của một entry.
    - Entry có REQUEST-ID: nhóm theo REQUEST-ID.
    - Entry không có REQUEST-ID: mỗi entry là một nhóm riêng. Khóa dựa trên định danh object, không dựa trên
      line_number/tên file vì hai file khác nhau (kể cả trùng tên ở hai thư mục) có thể có cùng số dòng.
    """
    if entry.request_id:
        return entry.request_id
    return id(entry)


def group_entries_by_request_id(entries: List[LogEntry], all_entries: List[LogEntry] = None,
                                cancel_event: Optional[threading.Event] = None) -> List[GroupedLogEntry]:
    """
    Nhóm các log entries theo REQUEST-ID

    Args:
        entries: Danh sách các log entries đã filter (để xác định grouped entries nào cần hiển thị)
        all_entries: Danh sách TẤT CẢ log entries (để group đầy đủ tất cả log của mỗi request)
                    Nếu None, sẽ dùng entries
        cancel_event: Nếu được set trong lúc đang nhóm thì ném OperationCancelled

    Returns:
        Danh sách các GroupedLogEntry (mỗi entry đại diện cho một request)
        Chỉ bao gồm những grouped entries có ít nhất một entry trong entries (filtered)
        Nhưng mỗi grouped entry sẽ chứa TẤT CẢ entries từ all_entries có cùng REQUEST-ID
        Nhóm của các entry không có REQUEST-ID có request_id rỗng ("") và chỉ gồm đúng một entry.
    """
    # Nếu không có all_entries, dùng entries
    if all_entries is None:
        all_entries = entries

    # Các khóa nhóm cần hiển thị (có ít nhất một entry nằm trong filtered entries)
    wanted_keys = {_group_key(entry) for entry in iter_cancellable(entries, cancel_event)}

    # Nhóm entries từ all_entries theo khóa, bỏ qua các nhóm không cần hiển thị
    grouped_dict: Dict[Hashable, List[LogEntry]] = {}
    for entry in iter_cancellable(all_entries, cancel_event):
        key = _group_key(entry)
        if key in wanted_keys:
            grouped_dict.setdefault(key, []).append(entry)

    grouped_entries = []
    for key, entry_list in iter_cancellable(grouped_dict.items(), cancel_event):
        request_id = key if isinstance(key, str) else ""
        grouped_entries.append(GroupedLogEntry(request_id=request_id, entries=entry_list))

    # Sắp xếp theo timestamp đầu tiên
    grouped_entries.sort(key=lambda g: g.first_timestamp if g.first_timestamp else datetime.min)

    return grouped_entries
