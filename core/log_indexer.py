"""
Indexer để xây dựng index cho tìm kiếm và lọc nhanh
"""
from typing import Dict, List, Set, Optional
from datetime import datetime
from collections import defaultdict

from models.log_entry import LogEntry
from utils.logger import get_logger

logger = get_logger(__name__)


class LogIndexer:
    """Xây dựng và quản lý các index cho log entries"""
    
    def __init__(self):
        self.entries: List[LogEntry] = []
        
        # Indexes
        self.timestamp_index: List[tuple[datetime, int]] = []  # (timestamp, entry_index)
        self.level_index: Dict[str, Set[int]] = defaultdict(set)  # level -> set of entry indices
        self.class_index: Dict[str, Set[int]] = defaultdict(set)  # class -> set of entry indices
        self.path_index: Dict[str, Set[int]] = defaultdict(set)  # path -> set of entry indices
        self.method_index: Dict[str, Set[int]] = defaultdict(set)  # method -> set of entry indices
        self.request_id_index: Dict[str, Set[int]] = defaultdict(set)  # request_id -> set of entry indices
        self.user_id_index: Dict[str, Set[int]] = defaultdict(set)  # user_id -> set of entry indices
        self.keyword_index: Dict[str, Set[int]] = defaultdict(set)  # keyword -> set of entry indices
        
        # Inverted index cho tìm kiếm nhanh
        self._built = False
    
    def add_entry(self, entry: LogEntry) -> int:
        """
        Thêm entry vào indexer
        Trả về index của entry
        """
        index = len(self.entries)
        self.entries.append(entry)
        return index
    
    def build_indexes(self):
        """Xây dựng tất cả các index"""
        # Luôn rebuild indexes để đảm bảo đồng bộ với entries
        # if self._built:
        #     return
        
        logger.debug(f"Building indexes for {len(self.entries)} entries")
        self.timestamp_index.clear()
        self.level_index.clear()
        self.class_index.clear()
        self.path_index.clear()
        self.method_index.clear()
        self.request_id_index.clear()
        self.user_id_index.clear()
        self.keyword_index.clear()
        
        for idx, entry in enumerate(self.entries):
            # Timestamp index
            self.timestamp_index.append((entry.timestamp, idx))
            
            # Level index
            if entry.level:
                self.level_index[entry.level].add(idx)
            
            # Class index
            if entry.class_name:
                self.class_index[entry.class_name].add(idx)
            
            # Path index
            if entry.path:
                self.path_index[entry.path].add(idx)
            
            # Method index
            if entry.method:
                self.method_index[entry.method].add(idx)
            
            # Request ID index
            if entry.request_id:
                self.request_id_index[entry.request_id].add(idx)
            
            # User ID index
            if entry.user_id:
                self.user_id_index[entry.user_id].add(idx)
            
            # Keyword index - index các từ trong message
            if entry.message:
                words = self._extract_words(entry.message.lower())
                for word in words:
                    if len(word) >= 3:  # Chỉ index từ có ít nhất 3 ký tự
                        self.keyword_index[word].add(idx)
        
        # Sắp xếp timestamp index
        self.timestamp_index.sort(key=lambda x: x[0])
        
        self._built = True
        logger.debug(f"Indexes built. Level index has {len(self.level_index)} levels: {list(self.level_index.keys())}")
        if self.level_index:
            for level, indices in self.level_index.items():
                logger.debug(f"Level {level}: {len(indices)} entries")
    
    def _extract_words(self, text: str) -> Set[str]:
        """Trích xuất các từ từ text"""
        import re
        # Tách theo các ký tự không phải chữ số
        words = re.findall(r'\b\w+\b', text)
        return set(words)
    
    def get_entries_by_level(self, levels: List[str]) -> Set[int]:
        """Lấy các entry indices theo level"""
        result = set()
        for level in levels:
            if level in self.level_index:
                result.update(self.level_index[level])
        # Debug
        if not result and levels:
            logger.debug(f"No entries found for levels {levels}")
            logger.debug(f"Available levels: {list(self.level_index.keys())}")
        return result
    
    def get_entries_by_class(self, class_pattern: str, use_regex: bool = False) -> Set[int]:
        """Lấy các entry indices theo class pattern"""
        if not class_pattern:
            return set()
        
        result = set()
        if use_regex:
            import re
            try:
                pattern = re.compile(class_pattern, re.IGNORECASE)
                for class_name, indices in self.class_index.items():
                    if pattern.search(class_name):
                        result.update(indices)
            except re.error:
                return set()
        else:
            # Exact match hoặc contains
            class_pattern_lower = class_pattern.lower()
            for class_name, indices in self.class_index.items():
                if class_pattern_lower in class_name.lower():
                    result.update(indices)
        
        return result
    
    def get_entries_by_path(self, path_pattern: str) -> Set[int]:
        """Lấy các entry indices theo path pattern"""
        if not path_pattern:
            return set()
        
        result = set()
        path_pattern_lower = path_pattern.lower()
        # Debug
        logger.debug(f"Searching for pattern '{path_pattern}'")
        logger.debug(f"Available paths in index: {list(self.path_index.keys())[:10]}")
        for path, indices in self.path_index.items():
            if path_pattern_lower in path.lower():
                result.update(indices)
                logger.debug(f"Found match '{path}' with {len(indices)} entries")
        
        logger.debug(f"Total matches: {len(result)} entries")
        return result
    
    def get_entries_by_method(self, method_pattern: str) -> Set[int]:
        """Lấy các entry indices theo method pattern"""
        if not method_pattern:
            return set()
        
        result = set()
        method_pattern_lower = method_pattern.lower()
        for method, indices in self.method_index.items():
            if method_pattern_lower in method.lower():
                result.update(indices)
        return result
    
    def get_entries_by_request_id(self, request_id_pattern: str) -> Set[int]:
        """Lấy các entry indices theo request_id pattern"""
        if not request_id_pattern:
            return set()
        
        result = set()
        request_id_pattern_lower = request_id_pattern.lower()
        for request_id, indices in self.request_id_index.items():
            if request_id_pattern_lower in request_id.lower():
                result.update(indices)
        return result
    
    def get_entries_by_user_id(self, user_id_pattern: str) -> Set[int]:
        """Lấy các entry indices theo user_id pattern"""
        if not user_id_pattern:
            return set()
        
        result = set()
        user_id_pattern_lower = user_id_pattern.lower()
        for user_id, indices in self.user_id_index.items():
            if user_id_pattern_lower in user_id.lower():
                result.update(indices)
        return result
    
    def get_entries_by_methods(self, methods: List[str]) -> Set[int]:
        """Lấy các entry indices theo danh sách methods (multi-select)"""
        if not methods:
            return set()
        
        result = set()
        methods_lower = [m.lower() for m in methods]
        for method, indices in self.method_index.items():
            if method.lower() in methods_lower:
                result.update(indices)
        return result
    
    def get_entries_by_time_range(self, start_time: Optional[datetime], end_time: Optional[datetime]) -> Set[int]:
        """Lấy các entry indices trong khoảng thời gian"""
        if not self.timestamp_index:
            return set()
        
        result = set()
        
        # Binary search để tìm range
        start_idx = 0
        end_idx = len(self.timestamp_index)
        
        if start_time:
            # Tìm vị trí bắt đầu
            for i, (ts, idx) in enumerate(self.timestamp_index):
                if ts >= start_time:
                    start_idx = i
                    break
        
        if end_time:
            # Tìm vị trí kết thúc
            for i in range(len(self.timestamp_index) - 1, -1, -1):
                ts, idx = self.timestamp_index[i]
                if ts <= end_time:
                    end_idx = i + 1
                    break
        
        # Lấy các indices trong range
        for i in range(start_idx, end_idx):
            _, idx = self.timestamp_index[i]
            result.add(idx)
        
        return result
    
    def get_entries_by_keyword(self, keyword: str) -> Set[int]:
        """Lấy các entry indices chứa keyword"""
        if not keyword:
            return set()
        
        keyword_lower = keyword.lower()
        words = self._extract_words(keyword_lower)
        
        if not words:
            # Nếu không tách được từ, tìm trong toàn bộ message
            result = set()
            for idx, entry in enumerate(self.entries):
                if keyword_lower in entry.message.lower():
                    result.add(idx)
            return result
        
        # Tìm intersection của các từ
        result = None
        for word in words:
            if word in self.keyword_index:
                if result is None:
                    result = self.keyword_index[word].copy()
                else:
                    result &= self.keyword_index[word]
            else:
                # Nếu một từ không có trong index, không có kết quả
                return set()
        
        return result if result is not None else set()
    
    def get_entries_by_request_id(self, request_id: str) -> Set[int]:
        """Lấy các entry indices theo REQUEST-ID"""
        if not request_id:
            return set()
        return self.request_id_index.get(request_id, set()).copy()
    
    def search_in_message(self, search_text: str, case_sensitive: bool = False) -> Set[int]:
        """Tìm kiếm text trong message"""
        if not search_text:
            return set()
        
        result = set()
        if not case_sensitive:
            search_text = search_text.lower()
        
        for idx, entry in enumerate(self.entries):
            message = entry.message if case_sensitive else entry.message.lower()
            if search_text in message:
                result.add(idx)
        
        return result
    
    def clear(self):
        """Xóa tất cả entries và indexes"""
        self.entries.clear()
        self.timestamp_index.clear()
        self.level_index.clear()
        self.class_index.clear()
        self.path_index.clear()
        self.request_id_index.clear()
        self.keyword_index.clear()
        self._built = False

