"""
Tiện ích để hủy một tác vụ chạy lâu (lọc, nhóm...) từ thread khác
"""

import threading
from typing import Iterable, Iterator, Optional, TypeVar

T = TypeVar("T")

# Chỉ kiểm tra cờ hủy mỗi 16384 phần tử để chi phí không đáng kể
CHECK_INTERVAL_MASK = 0x3FFF


class OperationCancelled(Exception):
    """Tác vụ bị hủy giữa chừng"""


def raise_if_cancelled(cancel_event: Optional[threading.Event]):
    """Ném OperationCancelled nếu cancel_event đã được set"""
    if cancel_event is not None and cancel_event.is_set():
        raise OperationCancelled()


def _watch_cancel(items: Iterable[T], cancel_event: threading.Event) -> Iterator[T]:
    for count, item in enumerate(items):
        if not count & CHECK_INTERVAL_MASK and cancel_event.is_set():
            raise OperationCancelled()
        yield item


def iter_cancellable(items: Iterable[T], cancel_event: Optional[threading.Event]) -> Iterable[T]:
    """
    Duyệt items như bình thường, nhưng ném OperationCancelled nếu cancel_event được set trong lúc duyệt.
    Nếu không có cancel_event thì trả về nguyên items (không thêm chi phí).
    """
    if cancel_event is None:
        return items
    return _watch_cancel(items, cancel_event)
