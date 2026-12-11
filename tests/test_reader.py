"""
Test cho core/log_reader.py
"""

import os
import tempfile
import threading
import unittest

from core.log_reader import LogReader
from tests.helpers import log_line, write_file


class LogReaderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

        self.good = write_file(
            self.dir,
            "good.log",
            log_line("10:00:00.000", "INFO", "hello") + "\n" + log_line("10:00:01.000", "ERROR", "boom") + "\n",
        )
        self.missing = os.path.join(self.dir, "missing.log")

        self.reader = LogReader()
        self.complete_calls = []
        self.progress_messages = []

    def load(self, paths, progress=None):
        self.reader.load_files(
            paths,
            progress_callback=progress or (lambda p, m: self.progress_messages.append(m)),
            complete_callback=lambda total: self.complete_calls.append(total),
        )
        self.reader._thread.join(timeout=10)
        self.assertFalse(self.reader._thread.is_alive(), "thread load không kết thúc")

    def test_loads_good_file(self):
        self.load([self.good])

        self.assertEqual(self.complete_calls, [2])
        self.assertEqual(self.reader.total_entries, 2)
        self.assertEqual(self.reader.errors, [])
        self.assertEqual(self.reader.loaded_files, [self.good])
        self.assertFalse(self.reader.is_loading)

    def test_one_bad_file_does_not_stop_the_others_and_error_is_reported(self):
        self.load([self.missing, self.good])

        self.assertEqual(self.complete_calls, [2])
        self.assertEqual(self.reader.loaded_files, [self.good])
        self.assertEqual(len(self.reader.errors), 1)
        self.assertIn("missing.log", self.reader.errors[0])

    def test_complete_callback_is_called_even_when_every_file_fails(self):
        self.load([self.missing])

        self.assertEqual(self.complete_calls, [0])
        self.assertEqual(len(self.reader.errors), 1)
        self.assertFalse(self.reader.is_loading)

    def test_complete_callback_is_called_when_building_indexes_fails(self):
        def broken_build():
            raise RuntimeError("index exploded")

        self.reader.indexer.build_indexes = broken_build

        self.load([self.good])

        self.assertEqual(self.complete_calls, [2])
        self.assertEqual(self.reader.errors, ["index exploded"])
        self.assertFalse(self.reader.is_loading)

    def test_errors_are_reset_on_next_load(self):
        self.load([self.missing])
        self.assertEqual(len(self.reader.errors), 1)

        self.load([self.good])
        self.assertEqual(self.reader.errors, [])

    def test_is_loading_is_set_before_load_files_returns(self):
        release = threading.Event()
        first_progress = threading.Event()

        def blocking_progress(progress, message):
            first_progress.set()
            release.wait(timeout=10)

        self.reader.load_files(
            [self.good],
            progress_callback=blocking_progress,
            complete_callback=lambda total: self.complete_calls.append(total),
        )
        first_thread = self.reader._thread
        try:
            self.assertTrue(self.reader.is_loading)
            self.assertTrue(first_progress.wait(timeout=10))

            # Lần gọi thứ hai khi đang load phải bị bỏ qua, không tạo thread mới
            self.reader.load_files([self.good])
            self.assertIs(self.reader._thread, first_thread)
        finally:
            release.set()
            first_thread.join(timeout=10)
        self.assertFalse(self.reader.is_loading)
        self.assertEqual(self.complete_calls, [2])


class LogReaderProgressTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        lines = [log_line("10:00:00.%03d" % (i % 1000), "INFO", f"message number {i}") for i in range(60000)]
        self.big = write_file(self._tmp.name, "big.log", "\n".join(lines) + "\n")
        self.small = write_file(self._tmp.name, "small.log", log_line("10:00:00.000", "INFO", "x") + "\n")

    def run_reader(self, paths, reader=None, progress=None):
        reader = reader or LogReader()
        progress_values, completes = [], []
        reader.load_files(
            paths,
            progress_callback=progress or (lambda value, message: progress_values.append(value)),
            complete_callback=lambda total: completes.append(total),
        )
        reader._thread.join(timeout=30)
        self.assertFalse(reader._thread.is_alive())
        return reader, progress_values, completes

    def test_progress_is_smooth_within_one_big_file_and_monotonic(self):
        reader, values, completes = self.run_reader([self.big])

        self.assertEqual(completes, [60000])
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[-1], 1.0)
        # Có các mốc ở giữa lúc đang đọc (không chỉ 0 -> 0.95 -> 1.0 như khi tính theo số file)
        reading = [v for v in values if 0 < v < LogReader.PARSE_PROGRESS_SHARE]
        self.assertGreaterEqual(len(reading), 2)
        self.assertLessEqual(max(v for v in values if v < 1.0), LogReader.PARSE_PROGRESS_SHARE)

    def test_progress_counts_bytes_across_several_files(self):
        reader, values, completes = self.run_reader([self.small, self.big])

        self.assertEqual(completes, [60001])
        self.assertEqual(values, sorted(values))
        # Mốc đầu tiên trong file lớn xuất hiện sau 20000/60000 dòng (~1/3 dung lượng). Tính theo byte thì tiến độ
        # chung xấp xỉ 1/3 phần dành cho việc đọc file, dù file nhỏ đứng trước (nếu tính theo số file sẽ ra ~0.48).
        self.assertAlmostEqual(values[1], LogReader.PARSE_PROGRESS_SHARE / 3, delta=0.03)

    def test_empty_files_complete_without_dividing_by_zero(self):
        empty = write_file(self._tmp.name, "empty.log", "")
        reader, values, completes = self.run_reader([empty])

        self.assertEqual(completes, [0])
        self.assertEqual(reader.errors, [])
        self.assertEqual(values[-1], 1.0)

    def test_stop_in_the_middle_of_a_file_ends_early_without_building_indexes(self):
        reader = LogReader()

        def stop_after_first_progress(value, message):
            if 0 < value < LogReader.PARSE_PROGRESS_SHARE:
                reader._stop_event.set()

        reader, values, completes = self.run_reader([self.big], reader, progress=stop_after_first_progress)

        self.assertEqual(len(completes), 1)
        self.assertLess(reader.total_entries, 60000)
        self.assertFalse(reader.indexer._built)
        self.assertEqual(reader.errors, [])
        self.assertFalse(reader.is_loading)


if __name__ == "__main__":
    unittest.main()
