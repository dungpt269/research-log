"""
Test cho ui/filter_runner.py (lọc và nhóm ở thread nền)
"""

import os
import threading
import types
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtCore import QObject, pyqtSlot
    from PyQt6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None
    QObject = object

    def pyqtSlot(*args, **kwargs):
        return lambda function: function


from core.log_filter import LogFilter
from tests.helpers import build_indexer, make_entry, wait_until
from utils.cancellation import OperationCancelled

RID = "11111111-aaaa-bbbb-cccc-000000000001"


class Receiver(QObject):
    """Nhận signal của FilterRunner. Slot của QObject được gọi trong thread của QObject (main thread)"""

    def __init__(self):
        super().__init__()
        self.finished = []
        self.failed = []
        self.threads = []

    @pyqtSlot(int, int, object)
    def on_finished(self, generation, count, grouped):
        self.finished.append((generation, count, grouped))
        self.threads.append(threading.current_thread())

    @pyqtSlot(int, str)
    def on_failed(self, generation, message):
        self.failed.append((generation, message))


class StubFilter:
    """Giả lập LogFilter để điều khiển thời điểm apply_filters kết thúc"""

    def __init__(self, behaviour):
        self.indexer = types.SimpleNamespace(entries=[])
        self.started = threading.Event()
        self._behaviour = behaviour

    def snapshot(self):
        return self

    def apply_filters(self, cancel_event):
        self.started.set()
        return self._behaviour(cancel_event)


def block_until_cancelled(cancel_event):
    cancel_event.wait(10)
    raise OperationCancelled()


def fail_with_boom(cancel_event):
    raise RuntimeError("boom")


def fail_after_cancel(cancel_event):
    cancel_event.wait(10)
    raise RuntimeError("late failure")


@unittest.skipIf(QApplication is None, "PyQt6 chưa được cài")
class FilterRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from ui.filter_runner import FilterRunner

        self.runner = FilterRunner()
        self.receiver = Receiver()
        self.runner.finished.connect(self.receiver.on_finished)
        self.runner.failed.connect(self.receiver.on_failed)
        self.addCleanup(self.runner.cancel, True)

        self.indexer = build_indexer(
            [
                make_entry(1, level="INFO", time="10:00:00.000"),
                make_entry(2, level="ERROR", time="10:00:01.000", request_id=RID, log_type="REQUEST"),
                make_entry(3, level="INFO", time="10:00:02.000", request_id=RID, log_type="RESPONSE"),
            ]
        )

    def settle(self):
        """Cho các signal đang chờ trong hàng đợi sự kiện được xử lý"""
        wait_until(lambda: False, timeout=0.1, app=self.app)

    def test_result_is_computed_in_background_and_delivered_on_the_main_thread(self):
        log_filter = LogFilter(self.indexer)
        log_filter.set_levels(["ERROR"])

        generation = self.runner.start(log_filter)

        self.assertTrue(wait_until(lambda: self.receiver.finished, app=self.app))
        delivered_generation, filtered_count, grouped = self.receiver.finished[0]
        self.assertEqual(delivered_generation, generation)
        self.assertEqual(delivered_generation, self.runner.generation)
        self.assertEqual(filtered_count, 1)
        # Nhóm có đủ mọi entry của request, kể cả entry không khớp bộ lọc
        self.assertEqual([len(g.entries) for g in grouped], [2])
        self.assertEqual(self.receiver.threads, [threading.main_thread()])
        self.assertEqual(self.receiver.failed, [])

    def test_unfiltered_run_returns_every_group(self):
        self.runner.start(LogFilter(self.indexer))

        self.assertTrue(wait_until(lambda: self.receiver.finished, app=self.app))
        _, filtered_count, grouped = self.receiver.finished[0]
        self.assertEqual((filtered_count, len(grouped)), (3, 2))

    def test_uses_the_criteria_as_they_were_when_started(self):
        log_filter = LogFilter(self.indexer)
        log_filter.set_levels(["ERROR"])

        self.runner.start(log_filter)
        log_filter.set_levels([])  # người dùng đổi bộ lọc ngay sau đó: không ảnh hưởng lần chạy đã bắt đầu

        self.assertTrue(wait_until(lambda: self.receiver.finished, app=self.app))
        self.assertEqual(self.receiver.finished[0][1], 1)

    def test_starting_again_cancels_the_previous_run_and_only_the_latest_result_is_delivered(self):
        blocking = StubFilter(block_until_cancelled)
        self.runner.start(blocking)
        self.assertTrue(blocking.started.wait(10))
        first_thread = self.runner._thread

        second_generation = self.runner.start(LogFilter(self.indexer))

        self.assertTrue(wait_until(lambda: self.receiver.finished, app=self.app))
        first_thread.join(timeout=10)
        self.assertFalse(first_thread.is_alive(), "lần chạy cũ phải dừng khi bị hủy")
        self.settle()
        self.assertEqual([g for g, _, _ in self.receiver.finished], [second_generation])
        self.assertEqual(self.receiver.failed, [])

    def test_cancel_with_wait_stops_the_thread_and_suppresses_the_result(self):
        blocking = StubFilter(block_until_cancelled)
        generation = self.runner.start(blocking)
        self.assertTrue(blocking.started.wait(10))
        self.assertTrue(self.runner.is_running)

        self.runner.cancel(wait=True)

        self.assertFalse(self.runner.is_running)
        self.assertGreater(self.runner.generation, generation)
        self.settle()
        self.assertEqual((self.receiver.finished, self.receiver.failed), ([], []))

    def test_failure_is_reported_with_the_generation(self):
        generation = self.runner.start(StubFilter(fail_with_boom))

        self.assertTrue(wait_until(lambda: self.receiver.failed, app=self.app))
        self.assertEqual(self.receiver.failed, [(generation, "boom")])
        self.assertEqual(self.receiver.finished, [])

    def test_failure_of_a_cancelled_run_is_not_reported(self):
        blocking = StubFilter(fail_after_cancel)
        self.runner.start(blocking)
        self.assertTrue(blocking.started.wait(10))

        self.runner.cancel(wait=True)

        self.settle()
        self.assertEqual((self.receiver.finished, self.receiver.failed), ([], []))

    def test_generation_increases_with_every_start(self):
        first = self.runner.start(LogFilter(self.indexer))
        second = self.runner.start(LogFilter(self.indexer))

        self.assertGreater(second, first)
        self.assertEqual(self.runner.generation, second)


if __name__ == "__main__":
    unittest.main()
