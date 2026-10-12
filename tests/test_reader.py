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

        self.good = write_file(self.dir, "good.log", log_line("10:00:00.000", "INFO", "hello") + "\n"
                               + log_line("10:00:01.000", "ERROR", "boom") + "\n")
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

        self.reader.load_files([self.good], progress_callback=blocking_progress,
                               complete_callback=lambda total: self.complete_calls.append(total))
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


if __name__ == "__main__":
    unittest.main()
