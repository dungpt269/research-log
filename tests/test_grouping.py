"""
Test cho utils/group_entries.py
"""

import threading
import unittest

from tests.helpers import make_entry
from utils.cancellation import OperationCancelled
from utils.group_entries import group_entries_by_request_id

RID1 = "11111111-aaaa-bbbb-cccc-000000000001"
RID2 = "22222222-aaaa-bbbb-cccc-000000000002"


class GroupingTests(unittest.TestCase):
    def test_entries_without_request_id_are_never_merged_across_files(self):
        # Hai file trùng cả tên lẫn số dòng, đều không có REQUEST-ID
        entries = [
            make_entry(1, time="10:00:00.000", source_file="app.log", message="file1 line1"),
            make_entry(2, time="10:00:01.000", source_file="app.log", message="file1 line2"),
            make_entry(1, time="11:00:00.000", source_file="app.log", message="file2 line1"),
            make_entry(2, time="11:00:01.000", source_file="app.log", message="file2 line2"),
        ]

        groups = group_entries_by_request_id(entries)

        self.assertEqual(len(groups), 4)
        self.assertTrue(all(len(g.entries) == 1 for g in groups))

    def test_group_without_request_id_has_empty_id_and_readable_display(self):
        groups = group_entries_by_request_id([make_entry(12), make_entry(13)])

        self.assertEqual([g.request_id for g in groups], ["", ""])
        self.assertEqual([g.get_display_request_id() for g in groups], ["(No REQUEST-ID)"] * 2)

    def test_group_with_request_id_displays_it(self):
        group = group_entries_by_request_id([make_entry(1, request_id=RID1)])[0]

        self.assertEqual(group.request_id, RID1)
        self.assertEqual(group.get_display_request_id(), RID1)

    def test_group_contains_all_entries_of_request_even_if_only_one_matched_filter(self):
        all_entries = [
            make_entry(1, time="10:00:00.000", request_id=RID1, log_type="REQUEST"),
            make_entry(2, time="10:00:00.100", request_id=RID1),
            make_entry(3, time="10:00:00.200", request_id=RID1, log_type="RESPONSE"),
            make_entry(4, time="10:00:05.000", request_id=RID2),
            make_entry(5, time="10:00:06.000"),
        ]

        groups = group_entries_by_request_id([all_entries[1]], all_entries)

        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].request_id, RID1)
        self.assertEqual([e.line_number for e in groups[0].entries], [1, 2, 3])

    def test_groups_are_sorted_by_first_timestamp(self):
        entries = [
            make_entry(1, time="10:00:30.000", request_id=RID2),
            make_entry(2, time="10:00:10.000", request_id=RID1),
            make_entry(3, time="10:00:20.000"),
        ]

        groups = group_entries_by_request_id(entries)

        self.assertEqual([g.first_timestamp.strftime("%H:%M:%S") for g in groups], ["10:00:10", "10:00:20", "10:00:30"])

    def test_empty_input(self):
        self.assertEqual(group_entries_by_request_id([]), [])


class GroupingCancelTests(unittest.TestCase):
    def test_cancelled_grouping_raises(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(OperationCancelled):
            group_entries_by_request_id([make_entry(1, request_id=RID1)], cancel_event=event)

    def test_unset_event_does_not_change_the_result(self):
        entries = [make_entry(1, request_id=RID1), make_entry(2)]
        self.assertEqual(len(group_entries_by_request_id(entries, cancel_event=threading.Event())), 2)


if __name__ == "__main__":
    unittest.main()
