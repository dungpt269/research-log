"""
Logic lọc log entries
"""
from typing import List, Set, Optional
from datetime import datetime

from models.log_entry import LogEntry
from core.log_indexer import LogIndexer
from utils.logger import get_logger

logger = get_logger(__name__)


class LogFilter:
    """Quản lý và áp dụng các bộ lọc"""

    # log_type chứa request body (khớp với cách LogViewer tách khung Request)
    REQUEST_LOG_TYPES = ('REQUEST', 'PAYLOAD')

    def __init__(self, indexer: LogIndexer):
        self.indexer = indexer
        
        # Filter criteria
        # None = không lọc theo level; [] = đã bỏ chọn hết level -> không entry nào khớp
        self.levels: Optional[List[str]] = None
        self.start_time: Optional[datetime] = None
        self.end_time: Optional[datetime] = None
        self.class_pattern: str = ""
        self.class_use_regex: bool = False
        self.path_pattern: str = ""
        self.methods: List[str] = []  # Multi-select methods
        self.request_id_pattern: str = ""
        self.user_id_pattern: str = ""
        self.request_search: str = ""
        self.response_search: str = ""
        self.keyword_search: str = ""
    
    def set_levels(self, levels: List[str]):
        """Thiết lập filter theo level"""
        self.levels = levels
    
    def set_time_range(self, start_time: Optional[datetime], end_time: Optional[datetime]):
        """Thiết lập filter theo khoảng thời gian"""
        self.start_time = start_time
        self.end_time = end_time
    
    def set_class_filter(self, pattern: str, use_regex: bool = False):
        """Thiết lập filter theo class"""
        self.class_pattern = pattern
        self.class_use_regex = use_regex
    
    def set_path_filter(self, pattern: str):
        """Thiết lập filter theo path"""
        self.path_pattern = pattern
    
    def set_method_filter(self, methods: List[str]):
        """Thiết lập filter theo methods (multi-select)"""
        self.methods = methods
    
    def set_request_id_filter(self, pattern: str):
        """Thiết lập filter theo request_id"""
        self.request_id_pattern = pattern
    
    def set_user_id_filter(self, pattern: str):
        """Thiết lập filter theo user_id"""
        self.user_id_pattern = pattern
    
    def set_request_search(self, search_text: str):
        """Thiết lập tìm kiếm trong request"""
        self.request_search = search_text
    
    def set_response_search(self, search_text: str):
        """Thiết lập tìm kiếm trong response"""
        self.response_search = search_text
    
    def set_keyword_search(self, keyword: str):
        """Thiết lập tìm kiếm từ khóa"""
        self.keyword_search = keyword
    
    def clear_filters(self):
        """Xóa tất cả filters"""
        self.levels = None
        self.start_time = None
        self.end_time = None
        self.class_pattern = ""
        self.class_use_regex = False
        self.path_pattern = ""
        self.methods = []
        self.request_id_pattern = ""
        self.user_id_pattern = ""
        self.request_search = ""
        self.response_search = ""
        self.keyword_search = ""
    
    def apply_filters(self) -> List[LogEntry]:
        """
        Áp dụng tất cả filters và trả về danh sách entries phù hợp.
        
        QUAN TRỌNG: Tất cả các điều kiện filter được kết hợp bằng logic AND.
        Một entry chỉ được hiển thị nếu thỏa mãn TẤT CẢ các điều kiện filter đã được thiết lập.
        
        Logic:
        - Mỗi filter được áp dụng độc lập, trả về set các entry indices
        - Các sets được kết hợp bằng phép giao (intersection, &=) để đảm bảo AND logic
        - Request/Response search: tìm REQUEST-ID thỏa điều kiện, rồi lấy TẤT CẢ entries cùng REQUEST-ID
        """
        if not self.indexer.entries:
            logger.debug("No entries in indexer")
            return []
        
        # Đảm bảo indexes đã được build
        if not self.indexer._built:
            logger.debug("Indexes not built, building now...")
            self.indexer.build_indexes()
        
        # Bắt đầu với tất cả indices
        # Logic AND: Mỗi filter được áp dụng và kết hợp bằng phép giao (&=)
        result_indices: Optional[Set[int]] = None
        has_filter = False
        
        # ========== FILTER THEO LEVEL (AND) ==========
        # levels là None -> không filter theo level.
        # levels là list rỗng (người dùng bỏ chọn hết) -> không có entry nào thỏa, kết quả rỗng.
        if self.levels is not None:
            has_filter = True
            level_indices = self.indexer.get_entries_by_level(self.levels)
            if result_indices is None:
                result_indices = level_indices
            else:
                result_indices &= level_indices
        
        # ========== FILTER THEO THỜI GIAN (AND) ==========
        if self.start_time or self.end_time:
            has_filter = True
            time_indices = self.indexer.get_entries_by_time_range(self.start_time, self.end_time)
            if result_indices is None:
                result_indices = time_indices
            else:
                result_indices &= time_indices
        
        # ========== FILTER THEO CLASS (AND) ==========
        if self.class_pattern:
            has_filter = True
            class_indices = self.indexer.get_entries_by_class(self.class_pattern, self.class_use_regex)
            if result_indices is None:
                result_indices = class_indices
            else:
                result_indices &= class_indices
        
        # ========== FILTER THEO PATH (AND) ==========
        if self.path_pattern:
            has_filter = True
            path_indices = self.indexer.get_entries_by_path(self.path_pattern)
            if result_indices is None:
                result_indices = path_indices
            else:
                result_indices &= path_indices
        
        # ========== FILTER THEO METHOD (AND) ==========
        # Multi-select: entries phải có method nằm trong danh sách đã chọn
        if self.methods:
            has_filter = True
            method_indices = self.indexer.get_entries_by_methods(self.methods)
            if result_indices is None:
                result_indices = method_indices
            else:
                result_indices &= method_indices
        
        # ========== FILTER THEO REQUEST-ID (AND) ==========
        if self.request_id_pattern:
            has_filter = True
            request_id_indices = self.indexer.get_entries_by_request_id(self.request_id_pattern)
            if result_indices is None:
                result_indices = request_id_indices
            else:
                result_indices &= request_id_indices
        
        # ========== FILTER THEO USER-ID (AND) ==========
        # Tương tự request/response search: tìm các REQUEST-ID có user_id khớp, 
        # rồi lấy tất cả entries cùng REQUEST-ID để hiển thị đầy đủ
        if self.user_id_pattern:
            has_filter = True
            # Tìm các entries có user_id khớp
            user_id_indices = self.indexer.get_entries_by_user_id(self.user_id_pattern)
            # Lấy các REQUEST-ID từ các entries này
            matching_request_ids = set()
            for idx in user_id_indices:
                entry = self.indexer.entries[idx]
                if entry.request_id:
                    matching_request_ids.add(entry.request_id)
            # Lấy tất cả entries cùng REQUEST-ID
            user_id_filtered_indices = set()
            for idx, entry in enumerate(self.indexer.entries):
                if entry.request_id and entry.request_id in matching_request_ids:
                    user_id_filtered_indices.add(idx)
            
            if result_indices is None:
                result_indices = user_id_filtered_indices
            else:
                result_indices &= user_id_filtered_indices
        
        # ========== TÌM KIẾM: REQUEST, RESPONSE, KEYWORD (OR) ==========
        # Logic: Request search, Response search, Keyword search là OR với nhau
        # Kết hợp với các filter AND ở trên: (AND filters) AND (OR filters)
        search_or_indices = None
        has_search_filter = False
        
        # Tìm kiếm trong Request
        if self.request_search:
            has_search_filter = True
            request_request_ids = self._get_request_ids_by_request_search(self.request_search)
            request_indices = set()
            for idx, entry in enumerate(self.indexer.entries):
                if entry.request_id and entry.request_id in request_request_ids:
                    request_indices.add(idx)
            
            if search_or_indices is None:
                search_or_indices = request_indices
            else:
                search_or_indices |= request_indices  # OR logic
        
        # Tìm kiếm trong Response
        if self.response_search:
            has_search_filter = True
            response_request_ids = self._get_request_ids_by_response_search(self.response_search)
            response_indices = set()
            for idx, entry in enumerate(self.indexer.entries):
                if entry.request_id and entry.request_id in response_request_ids:
                    response_indices.add(idx)
            
            if search_or_indices is None:
                search_or_indices = response_indices
            else:
                search_or_indices |= response_indices  # OR logic
        
        # Tìm kiếm từ khóa
        if self.keyword_search:
            has_search_filter = True
            keyword_indices = self.indexer.get_entries_by_keyword(self.keyword_search)
            
            if search_or_indices is None:
                search_or_indices = keyword_indices
            else:
                search_or_indices |= keyword_indices  # OR logic
        
        # Kết hợp OR filters với AND filters
        if has_search_filter and search_or_indices is not None:
            has_filter = True
            if result_indices is None:
                result_indices = search_or_indices
            else:
                result_indices &= search_or_indices  # AND với các filter khác
        
        # Nếu không có filter nào được áp dụng, trả về tất cả
        if not has_filter or result_indices is None:
            result_indices = set(range(len(self.indexer.entries)))
            logger.debug(f"No filter applied, returning all {len(result_indices)} entries")
        else:
            logger.debug(f"has_filter={has_filter}, result_indices size={len(result_indices)}")
            if len(result_indices) == 0:
                logger.warning("Filter returned empty set!")
                logger.debug(f"levels={self.levels}, class='{self.class_pattern}', path='{self.path_pattern}'")
                logger.debug(f"keyword='{self.keyword_search}', request='{self.request_search}', response='{self.response_search}'")
                # Kiểm tra xem có phải do level filter không
                if self.levels:
                    level_indices = self.indexer.get_entries_by_level(self.levels)
                    logger.debug(f"Level filter alone returns {len(level_indices)} entries")
        
        # Chuyển indices thành LogEntry objects
        result = [self.indexer.entries[idx] for idx in sorted(result_indices)]
        
        logger.debug(f"Returning {len(result)} entries")
        return result
    
    def _get_request_ids_by_request_search(self, search_text: str) -> Set[str]:
        """Lấy các REQUEST-IDs có chứa search_text trong request/payload (không tìm trong response)"""
        result = set()
        search_lower = search_text.lower()

        for entry in self.indexer.entries:
            if entry.request_id and entry.log_type in self.REQUEST_LOG_TYPES:
                search_content = ""
                if entry.raw_line:
                    search_content = entry.raw_line.lower()
                elif entry.message:
                    search_content = entry.message.lower()
                
                if search_content and search_lower in search_content:
                    result.add(entry.request_id)
        
        return result
    
    def _get_request_ids_by_response_search(self, search_text: str) -> Set[str]:
        """
        Lấy các REQUEST-IDs có chứa search_text trong response.
        
        Logic:
        1. Chỉ tìm trong các REQUEST-ID có ít nhất một entry là RESPONSE (đảm bảo đây là response, không phải request)
        2. Tìm kiếm trong tất cả entries cùng REQUEST-ID (vì response body có thể nằm ở bất kỳ entry nào)
        3. Normalize khoảng trắng khi so sánh để tìm được text dù có format khác nhau
        """
        result = set()
        search_lower = search_text.lower()
        
        # Normalize search text: loại bỏ khoảng trắng thừa để tìm được dù format khác nhau
        # Ví dụ: "examinationLotId": 62234 vs "examinationLotId":62234
        import re
        search_normalized = re.sub(r'\s+', ' ', search_lower.strip())
        
        # Nhóm entries theo REQUEST-ID và kiểm tra xem REQUEST-ID có entry RESPONSE không
        request_id_to_entries = {}
        request_id_has_response = {}  # REQUEST-ID -> có entry RESPONSE không
        
        for entry in self.indexer.entries:
            if entry.request_id:
                if entry.request_id not in request_id_to_entries:
                    request_id_to_entries[entry.request_id] = []
                    request_id_has_response[entry.request_id] = False
                request_id_to_entries[entry.request_id].append(entry)
                # Đánh dấu nếu có entry RESPONSE
                if entry.log_type == 'RESPONSE' or entry.status is not None:
                    request_id_has_response[entry.request_id] = True
        
        # Chỉ tìm trong các REQUEST-ID có entry RESPONSE
        for request_id, entries in request_id_to_entries.items():
            # Bỏ qua nếu REQUEST-ID không có entry RESPONSE
            if not request_id_has_response.get(request_id, False):
                continue
            
            # Tìm kiếm trong tất cả entries cùng REQUEST-ID
            for entry in entries:
                search_content = ""
                if entry.raw_line:
                    search_content = entry.raw_line.lower()
                elif entry.message:
                    search_content = entry.message.lower()
                
                if not search_content:
                    continue
                
                # Normalize content: loại bỏ khoảng trắng thừa
                content_normalized = re.sub(r'\s+', ' ', search_content)
                
                # Tìm kiếm với cả original và normalized
                if search_lower in search_content or search_normalized in content_normalized:
                    result.add(request_id)
                    logger.debug(f"Found match for REQUEST-ID: {request_id[:8]}... (log_type: {entry.log_type}, has_status: {entry.status is not None})")
                    break  # Đã tìm thấy, không cần tìm tiếp trong REQUEST-ID này
        
        logger.debug(f"_get_request_ids_by_response_search: Found {len(result)} REQUEST-IDs matching '{search_text}'")
        if len(result) == 0:
            logger.debug(f"No matches found. Search text: '{search_text}'")
            # Debug: kiểm tra xem có bao nhiêu REQUEST-ID có entry RESPONSE
            response_count = sum(1 for has_resp in request_id_has_response.values() if has_resp)
            logger.debug(f"Total REQUEST-IDs with RESPONSE entries: {response_count}")
        
        return result
    
    def get_filtered_count(self) -> int:
        """Lấy số lượng entries sau khi filter"""
        return len(self.apply_filters())

