"""
Test cho utils/cancellation.py
"""
import threading
import unittest

from utils.cancellation import CHECK_INTERVAL_MASK, OperationCancelled, iter_cancellable, raise_if_cancelled


class CancellationTests(unittest.TestCase):
    def test_raise_if_cancelled(self):
        raise_if_cancelled(None)
        event = threading.Event()
        raise_if_cancelled(event)
        event.set()
        with self.assertRaises(OperationCancelled):
            raise_if_cancelled(event)

    def test_without_event_the_iterable_is_returned_unchanged(self):
        items = [1, 2, 3]
        self.assertIs(iter_cancellable(items, None), items)

    def test_not_cancelled_yields_everything(self):
        self.assertEqual(list(iter_cancellable(range(50000), threading.Event())), list(range(50000)))

    def test_already_cancelled_stops_immediately(self):
        event = threading.Event()
        event.set()
        consumed = []
        with self.assertRaises(OperationCancelled):
            for item in iter_cancellable(range(10), event):
                consumed.append(item)
        self.assertEqual(consumed, [])

    def test_cancel_in_the_middle_is_noticed_at_the_next_check_point(self):
        event = threading.Event()
        consumed = 0
        with self.assertRaises(OperationCancelled):
            for item in iter_cancellable(range(10 * (CHECK_INTERVAL_MASK + 1)), event):
                consumed += 1
                if consumed == 100:
                    event.set()

        # Cờ hủy chỉ được kiểm tra mỗi CHECK_INTERVAL_MASK + 1 phần tử
        self.assertEqual(consumed, CHECK_INTERVAL_MASK + 1)


if __name__ == "__main__":
    unittest.main()
