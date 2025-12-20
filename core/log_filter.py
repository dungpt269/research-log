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
    
    def __init__(self, indexer: LogIndexer):
        self.indexer = indexer
        
        # Filter criteria
        self.levels: List[str] = []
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
        self.levels = []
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
        # Filter theo level (chỉ áp dụng nếu có ít nhất 1 level được chọn)
        # Nếu levels là list rỗng, coi như không filter theo level
        if self.levels and len(self.levels) > 0:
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
        
        # ========== TÌM KIẾM TỪ KHÓA (AND) ==========
        # Tìm entries chứa keyword trong message
        if self.keyword_search:
            has_filter = True
            keyword_indices = self.indexer.get_entries_by_keyword(self.keyword_search)
            if result_indices is None:
                result_indices = keyword_indices
            else:
                result_indices &= keyword_indices
        
        # ========== TÌM KIẾM TRONG REQUEST/RESPONSE (AND) ==========
        # Logic: Tất cả điều kiện là AND
        # - Nếu có cả request_search và response_search: tìm REQUEST-ID thỏa CẢ HAI điều kiện (AND)
        # - Nếu chỉ có một trong hai: tìm REQUEST-ID thỏa điều kiện đó, rồi lấy TẤT CẢ entries cùng REQUEST-ID
        if self.request_search and self.response_search:
            # Cả hai điều kiện: tìm REQUEST-ID thỏa CẢ HAI (AND logic)
            has_filter = True
            request_request_ids = self._get_request_ids_by_request_search(self.request_search)
            response_request_ids = self._get_request_ids_by_response_search(self.response_search)
            # Intersection: REQUEST-ID phải thỏa CẢ HAI điều kiện
            matching_request_ids = request_request_ids & response_request_ids
            # Lấy tất cả entries của các REQUEST-IDs này
            combined_indices = set()
            for idx, entry in enumerate(self.indexer.entries):
                if entry.request_id and entry.request_id in matching_request_ids:
                    combined_indices.add(idx)
            
            if result_indices is None:
                result_indices = combined_indices
            else:
                result_indices &= combined_indices
        else:
            # Chỉ có một trong hai: vẫn lấy TẤT CẢ entries cùng REQUEST-ID để nhất quán
            if self.request_search:
                has_filter = True
                # Tìm các REQUEST-IDs có chứa text trong request/payload
                request_request_ids = self._get_request_ids_by_request_search(self.request_search)
                # Lấy TẤT CẢ entries cùng REQUEST-ID (không chỉ REQUEST/PAYLOAD)
                request_indices = set()
                for idx, entry in enumerate(self.indexer.entries):
                    if entry.request_id and entry.request_id in request_request_ids:
                        request_indices.add(idx)
                
                if result_indices is None:
                    result_indices = request_indices
                else:
                    result_indices &= request_indices
            
            if self.response_search:
                has_filter = True
                # Tìm các REQUEST-IDs có chứa text trong response
                response_request_ids = self._get_request_ids_by_response_search(self.response_search)
                # Lấy TẤT CẢ entries cùng REQUEST-ID (không chỉ RESPONSE)
                response_indices = set()
                for idx, entry in enumerate(self.indexer.entries):
                    if entry.request_id and entry.request_id in response_request_ids:
                        response_indices.add(idx)
                
                if result_indices is None:
                    result_indices = response_indices
                else:
                    result_indices &= response_indices
        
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
        """Lấy các REQUEST-IDs có chứa search_text trong request/payload"""
        result = set()
        search_lower = search_text.lower()
        
        for entry in self.indexer.entries:
            if entry.request_id:
                search_content = ""
                if entry.raw_line:
                    search_content = entry.raw_line.lower()
                elif entry.message:
                    search_content = entry.message.lower()
                
                if search_content and search_lower in search_content:
                    result.add(entry.request_id)
        
        return result
    
    def _get_request_ids_by_response_search(self, search_text: str) -> Set[str]:
        """Lấy các REQUEST-IDs có chứa search_text trong response"""
        result = set()
        search_lower = search_text.lower()
        
        for entry in self.indexer.entries:
            if entry.log_type == 'RESPONSE' and entry.request_id:
                search_content = ""
                if entry.raw_line:
                    search_content = entry.raw_line.lower()
                elif entry.message:
                    search_content = entry.message.lower()
                
                if search_content and search_lower in search_content:
                    result.add(entry.request_id)
        
        return result
    
    def get_filtered_count(self) -> int:
        """Lấy số lượng entries sau khi filter"""
        return len(self.apply_filters())

