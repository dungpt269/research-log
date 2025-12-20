"""
Utility để nhóm log entries theo REQUEST-ID
"""
from typing import List, Dict
from datetime import datetime
from models.log_entry import LogEntry
from models.grouped_log_entry import GroupedLogEntry


def group_entries_by_request_id(entries: List[LogEntry], all_entries: List[LogEntry] = None) -> List[GroupedLogEntry]:
    """
    Nhóm các log entries theo REQUEST-ID
    
    Args:
        entries: Danh sách các log entries đã filter (để xác định grouped entries nào cần hiển thị)
        all_entries: Danh sách TẤT CẢ log entries (để group đầy đủ tất cả log của mỗi request)
                    Nếu None, sẽ dùng entries
        
    Returns:
        Danh sách các GroupedLogEntry (mỗi entry đại diện cho một request)
        Chỉ bao gồm những grouped entries có ít nhất một entry trong entries (filtered)
        Nhưng mỗi grouped entry sẽ chứa TẤT CẢ entries từ all_entries có cùng REQUEST-ID
    """
    # Nếu không có all_entries, dùng entries
    if all_entries is None:
        all_entries = entries
    
    # Tạo set các REQUEST-ID từ filtered entries để biết grouped entries nào cần hiển thị
    filtered_request_ids = set()
    for entry in entries:
        if entry.request_id:
            filtered_request_ids.add(entry.request_id)
        else:
            # Entry không có REQUEST-ID, tạo fake id
            fake_request_id = f"_NO_REQUEST_ID_{entry.line_number}"
            filtered_request_ids.add(fake_request_id)
    
    # Nhóm TẤT CẢ entries từ all_entries theo REQUEST-ID
    grouped_dict: Dict[str, List[LogEntry]] = {}
    
    for entry in all_entries:
        # Nếu entry có REQUEST-ID, thêm vào nhóm tương ứng
        if entry.request_id:
            if entry.request_id not in grouped_dict:
                grouped_dict[entry.request_id] = []
            grouped_dict[entry.request_id].append(entry)
        # Nếu entry không có REQUEST-ID, tạo một nhóm riêng với key là line_number
        else:
            # Tạo một REQUEST-ID giả dựa trên line_number để nhóm các entry không có REQUEST-ID
            fake_request_id = f"_NO_REQUEST_ID_{entry.line_number}"
            if fake_request_id not in grouped_dict:
                grouped_dict[fake_request_id] = []
            grouped_dict[fake_request_id].append(entry)
    
    # Tạo GroupedLogEntry từ mỗi nhóm, nhưng chỉ lấy những nhóm có ít nhất một entry trong filtered
    grouped_entries = []
    for request_id, entry_list in grouped_dict.items():
        # Chỉ thêm grouped entry nếu có ít nhất một entry trong filtered entries
        if request_id in filtered_request_ids:
            # Bỏ prefix "_NO_REQUEST_ID_" nếu là fake request id
            display_request_id = request_id.replace("_NO_REQUEST_ID_", "") if request_id.startswith("_NO_REQUEST_ID_") else request_id
            grouped_entry = GroupedLogEntry(request_id=display_request_id, entries=entry_list)
            grouped_entries.append(grouped_entry)
    
    # Sắp xếp theo timestamp đầu tiên
    grouped_entries.sort(key=lambda g: g.first_timestamp if g.first_timestamp else datetime.min)
    
    return grouped_entries

