"""
Test cho models/log_entry.py và models/grouped_log_entry.py
"""

import unittest

from models.grouped_log_entry import GroupedLogEntry
from tests.helpers import make_entry

RID = "11111111-aaaa-bbbb-cccc-000000000001"


class LogEntryTests(unittest.TestCase):
    def test_uses_slots_so_entries_have_no_per_instance_dict(self):
        entry = make_entry(1)
        self.assertFalse(hasattr(entry, "__dict__"))
        with self.assertRaises(AttributeError):
            entry.something_new = 1

    def test_raw_line_defaults_to_message(self):
        self.assertEqual(make_entry(1, message="hello").raw_line, "hello")
        self.assertEqual(make_entry(1, message="hello", raw_line="full line").raw_line, "full line")


class GroupedLogEntrySummaryTests(unittest.TestCase):
    def setUp(self):
        # Cố tình đưa vào không theo thứ tự thời gian và số dòng
        self.group = GroupedLogEntry(
            request_id=RID,
            entries=[
                make_entry(
                    30,
                    time="10:00:02.500",
                    request_id=RID,
                    log_type="RESPONSE",
                    status=500,
                    level="ERROR",
                    source_file="b.log",
                    user_id="7",
                ),
                make_entry(
                    10,
                    time="10:00:00.000",
                    request_id=RID,
                    log_type="REQUEST",
                    level="INFO",
                    method="POST",
                    path="/api/x",
                    source_file="a.log",
                    user_id="42",
                ),
                make_entry(
                    20,
                    time="10:00:01.000",
                    request_id=RID,
                    level="DEBUG",
                    method="GET",
                    path="/api/other",
                    source_file="a.log",
                ),
            ],
        )

    def test_entries_are_sorted_by_time(self):
        self.assertEqual([e.line_number for e in self.group.entries], [10, 20, 30])

    def test_aggregates(self):
        g = self.group
        self.assertEqual(
            (g.first_timestamp.strftime("%H:%M:%S.%f")[:-3], g.last_timestamp.strftime("%H:%M:%S.%f")[:-3]),
            ("10:00:00.000", "10:00:02.500"),
        )
        self.assertEqual(list(g.methods), ["GET", "POST"])
        self.assertEqual(list(g.paths), ["/api/other", "/api/x"])
        self.assertEqual(list(g.levels), ["DEBUG", "ERROR", "INFO"])
        self.assertEqual(g.status, 500)
        self.assertEqual((g.get_start_line(), g.get_end_line()), (10, 30))
        self.assertEqual(list(g.get_source_files()), ["a.log", "b.log"])
        self.assertEqual(list(g.get_user_ids()), ["42", "7"])
        self.assertEqual((g.get_processing_time_ms(), g.get_processing_time()), (2500, "2s 500ms"))

    def test_display_values_prefer_the_request_entry(self):
        g = self.group
        self.assertEqual(g.get_display_method(), "POST")
        self.assertEqual(g.get_display_path(), "/api/x")

    def test_display_values_fall_back_when_there_is_no_request_entry(self):
        g = GroupedLogEntry(
            request_id=RID,
            entries=[
                make_entry(1, time="10:00:00.000", request_id=RID, method="PUT", path="/p"),
                make_entry(2, time="10:00:01.000", request_id=RID, method="GET", path="/a"),
            ],
        )
        self.assertEqual((g.get_display_method(), g.get_display_path()), ("GET", "/a"))

    def test_short_processing_time_format(self):
        g = GroupedLogEntry(
            request_id=RID,
            entries=[
                make_entry(1, time="10:00:00.000", request_id=RID),
                make_entry(2, time="10:00:00.120", request_id=RID),
            ],
        )
        self.assertEqual(g.get_processing_time(), "120ms")

    def test_getters_return_cached_values_not_recomputed_ones(self):
        self.assertIs(self.group.get_source_files(), self.group.get_source_files())
        self.assertIs(self.group.get_user_ids(), self.group.get_user_ids())

    def test_has_no_per_instance_dict(self):
        self.assertFalse(hasattr(self.group, "__dict__"))


class SingleEntryGroupTests(unittest.TestCase):
    """Nhóm một entry đi theo đường nhanh, kết quả phải giống nhóm nhiều entry"""

    def test_plain_entry(self):
        g = GroupedLogEntry(
            request_id="", entries=[make_entry(5, time="10:00:03.000", level="WARN", source_file="a.log")]
        )

        self.assertEqual(g.get_display_request_id(), "(No REQUEST-ID)")
        self.assertEqual((g.get_start_line(), g.get_end_line()), (5, 5))
        self.assertEqual((g.get_processing_time_ms(), g.get_processing_time()), (0, "0ms"))
        self.assertEqual(list(g.levels), ["WARN"])
        self.assertEqual(list(g.get_source_files()), ["a.log"])
        self.assertEqual(list(g.get_user_ids()), [])
        self.assertEqual((list(g.methods), list(g.paths)), ([], []))
        self.assertEqual((g.get_display_method(), g.get_display_path()), ("", ""))
        self.assertIsNone(g.status)
        self.assertEqual(g.first_timestamp, g.last_timestamp)

    def test_response_entry_sets_status_and_request_entry_sets_display_values(self):
        response = GroupedLogEntry(
            request_id=RID, entries=[make_entry(1, request_id=RID, log_type="RESPONSE", status=404)]
        )
        request = GroupedLogEntry(
            request_id=RID,
            entries=[make_entry(2, request_id=RID, log_type="REQUEST", method="DELETE", path="/x", user_id="9")],
        )

        self.assertEqual(response.status, 404)
        self.assertEqual((request.get_display_method(), request.get_display_path()), ("DELETE", "/x"))
        self.assertEqual(list(request.get_user_ids()), ["9"])

    def test_empty_group(self):
        g = GroupedLogEntry(request_id=RID)

        self.assertIsNone(g.get_start_line())
        self.assertIsNone(g.get_end_line())
        self.assertEqual(g.get_processing_time(), "")
        self.assertEqual(g.get_processing_time_ms(), 0)
        self.assertEqual(list(g.get_source_files()), [])


if __name__ == "__main__":
    unittest.main()
