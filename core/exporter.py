"""
Trích xuất body JSON từ log và xuất kết quả (theo request) ra file Markdown hoặc CSV
"""

import csv
import re
from typing import Iterable, List

from models.grouped_log_entry import GroupedLogEntry
from models.log_entry import LogEntry

REQUEST_LOG_TYPES = ("REQUEST", "PAYLOAD")
RESPONSE_LOG_TYPES = ("RESPONSE",)

# [BODY REQUEST]: hoặc [BODY RESPONSE]: và phần nội dung phía sau
_BODY_RE = re.compile(r"\[BODY\s+(?:REQUEST|RESPONSE)\]:\s*\n?(.*)", re.DOTALL | re.IGNORECASE)
# JSON object hoặc array (bắt đầu bằng { hoặc [)
_JSON_RE = re.compile(r"(\{.*\}|\[.*\])", re.DOTALL)

_TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S.%f"
_CSV_BODY_LIMIT = 1000  # Giới hạn độ dài body trong một ô CSV


class ExportError(Exception):
    """Không xuất được file"""


def extract_json_from_text(text: str) -> str:
    """
    Trích xuất JSON từ text (tìm sau [BODY REQUEST]: hoặc [BODY RESPONSE]:).
    Giữ nguyên format gốc của JSON để không làm mất khoảng trắng hoặc format khác;
    không kiểm tra JSON hợp lệ, nếu không giống JSON thì trả về nội dung sau [BODY ...]:.
    """
    body_match = _BODY_RE.search(text)
    if body_match:
        body_content = body_match.group(1).strip()
        json_match = _JSON_RE.search(body_content)
        return (json_match.group(1) if json_match else body_content).strip()

    # Không có [BODY ...]: thì tìm JSON trực tiếp trong text
    json_match = _JSON_RE.search(text)
    return json_match.group(1).strip() if json_match else ""


def extract_body_json(entries: Iterable[LogEntry]) -> str:
    """Gộp nội dung các entries (theo thứ tự đã cho) rồi trích xuất body JSON"""
    return extract_json_from_text("\n".join(e.raw_line if e.raw_line else e.message for e in entries))


def _entries_of_types(grouped_entry: GroupedLogEntry, log_types) -> List[LogEntry]:
    return [e for e in grouped_entry.entries if e.log_type in log_types]


def _format_time(timestamp) -> str:
    return timestamp.strftime(_TIMESTAMP_FORMAT)[:-3] if timestamp else ""


def export_entries(grouped_entries: List[GroupedLogEntry], file_path: str):
    """
    Xuất grouped entries (theo request) ra file. Định dạng chọn theo phần mở rộng (.csv, còn lại là Markdown).

    Raises:
        ExportError: Không ghi được file
    """
    try:
        if file_path.endswith(".csv"):
            export_csv(grouped_entries, file_path)
        else:
            export_markdown(grouped_entries, file_path)
    except Exception as e:
        raise ExportError(f"Lỗi khi xuất file: {e}") from e


def export_markdown(grouped_entries: List[GroupedLogEntry], file_path: str):
    """Xuất ra markdown format theo request"""
    with open(file_path, "w", encoding="utf-8") as f:
        f.write("# Log Entries (Theo Request)\n\n")
        f.write(f"Tổng số request: **{len(grouped_entries)}**\n\n")
        f.write("---\n\n")

        for idx, grouped_entry in enumerate(grouped_entries, 1):
            f.write(f"## Request #{idx}\n\n")

            source_files = grouped_entry.get_source_files()
            source_file_str = ", ".join(source_files) if source_files else "N/A"
            f.write(f"**File nguồn:**\n{source_file_str}\n\n")

            start_line = grouped_entry.get_start_line()
            end_line = grouped_entry.get_end_line()
            if start_line is not None:
                f.write(f"**Dòng bắt đầu:**\n{start_line}\n\n")
            if end_line is not None:
                f.write(f"**Dòng kết thúc:**\n{end_line}\n\n")

            if grouped_entry.first_timestamp:
                f.write(f"**Thời gian bắt đầu:**\n{_format_time(grouped_entry.first_timestamp)}\n\n")
            if grouped_entry.last_timestamp:
                f.write(f"**Thời gian kết thúc:**\n{_format_time(grouped_entry.last_timestamp)}\n\n")

            processing_time_str = grouped_entry.get_processing_time()
            f.write(f"**Thời gian xử lý:**\n{processing_time_str if processing_time_str else 'N/A'}\n\n")

            f.write(f"**REQUEST-ID:**\n`{grouped_entry.get_display_request_id()}`\n\n")

            user_ids = grouped_entry.get_user_ids()
            user_id_str = ", ".join(user_ids) if user_ids else "N/A"
            f.write(f"**User ID:**\n{user_id_str}\n\n")

            # Request body (từ REQUEST/PAYLOAD entries)
            request_entries = _entries_of_types(grouped_entry, REQUEST_LOG_TYPES)
            if request_entries:
                f.write("\n**Request Body:**\n\n")
                f.write("```json\n")
                f.write(extract_body_json(request_entries))
                f.write("\n```\n\n")
            else:
                f.write("\n**Request Body:** (Không có)\n\n")

            # Response body (từ RESPONSE entries)
            response_entries = _entries_of_types(grouped_entry, RESPONSE_LOG_TYPES)
            if response_entries:
                f.write("**Response Body:**\n\n")
                f.write("```json\n")
                f.write(extract_body_json(response_entries))
                f.write("\n```\n\n")
            else:
                f.write("**Response Body:** (Không có)\n\n")

            # Log chi tiết (tất cả log cùng REQUEST-ID)
            f.write("**Log Chi Tiết:**\n\n")
            f.write("```\n")
            f.write(grouped_entry.get_all_raw_lines())
            f.write("\n```\n\n")

            f.write("---\n\n")


def _csv_body(entries: List[LogEntry]) -> str:
    """Body JSON trên một dòng, cắt còn tối đa _CSV_BODY_LIMIT ký tự; rỗng nếu không có entry"""
    if not entries:
        return ""
    return extract_body_json(entries).replace("\n", " ").replace("\r", " ")[:_CSV_BODY_LIMIT]


def export_csv(grouped_entries: List[GroupedLogEntry], file_path: str):
    """Xuất ra CSV format theo request"""
    # utf-8-sig (có BOM) để Excel trên Windows nhận đúng UTF-8, không làm vỡ tiếng Việt
    with open(file_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "Số thứ tự",
                "File nguồn",
                "Dòng bắt đầu",
                "Dòng kết thúc",
                "Thời gian bắt đầu",
                "Thời gian kết thúc",
                "Thời gian xử lý",
                "REQUEST-ID",
                "User ID",
                "Request Body",
                "Response Body",
            ]
        )

        for idx, grouped_entry in enumerate(grouped_entries, 1):
            source_files = grouped_entry.get_source_files()
            user_ids = grouped_entry.get_user_ids()

            writer.writerow(
                [
                    idx,
                    ", ".join(source_files) if source_files else "N/A",
                    grouped_entry.get_start_line() or "",
                    grouped_entry.get_end_line() or "",
                    _format_time(grouped_entry.first_timestamp),
                    _format_time(grouped_entry.last_timestamp),
                    grouped_entry.get_processing_time(),
                    grouped_entry.get_display_request_id(),
                    ", ".join(user_ids) if user_ids else "N/A",
                    _csv_body(_entries_of_types(grouped_entry, REQUEST_LOG_TYPES)),
                    _csv_body(_entries_of_types(grouped_entry, RESPONSE_LOG_TYPES)),
                ]
            )
