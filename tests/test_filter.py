"""
Test cho core/log_indexer.py và core/log_filter.py
"""
import unittest
from datetime import datetime

from core.log_filter import LogFilter
from tests.helpers import build_indexer, line_numbers, make_entry

RID1 = "11111111-aaaa-bbbb-cccc-000000000001"
RID2 = "22222222-aaaa-bbbb-cccc-000000000002"


def at(time: str) -> datetime:
    return datetime.strptime(f"2025-12-18 {time}", "%Y-%m-%d %H:%M:%S.%f")


class TimeRangeTests(unittest.TestCase):
    def setUp(self):
        # Cố tình thêm không theo thứ tự thời gian để chắc chắn index tự sort
        self.indexer = build_indexer([
            make_entry(2, time="10:00:10.000"),
            make_entry(1, time="10:00:00.000"),
            make_entry(3, time="10:00:20.000"),
        ])
        self.filter = LogFilter(self.indexer)

    def apply(self, start, end):
        self.filter.set_time_range(start, end)
        return line_numbers(self.filter.apply_filters())

    def test_start_after_all_entries_returns_nothing(self):
        self.assertEqual(self.apply(at("11:00:00.000"), None), [])

    def test_end_before_all_entries_returns_nothing(self):
        self.assertEqual(self.apply(None, at("09:00:00.000")), [])

    def test_both_bounds_outside_range_on_same_side(self):
        self.assertEqual(self.apply(at("11:00:00.000"), at("12:00:00.000")), [])
        self.assertEqual(self.apply(at("08:00:00.000"), at("09:00:00.000")), [])

    def test_bounds_are_inclusive(self):
        self.assertEqual(self.apply(at("10:00:10.000"), at("10:00:20.000")), [2, 3])

    def test_start_only_and_end_only(self):
        self.assertEqual(self.apply(at("10:00:05.000"), None), [2, 3])
        self.assertEqual(self.apply(None, at("10:00:15.000")), [1, 2])

    def test_range_wider_than_log_returns_everything(self):
        self.assertEqual(self.apply(at("00:00:00.000"), at("23:59:59.000")), [1, 2, 3])

    def test_start_after_end_returns_nothing(self):
        self.assertEqual(self.apply(at("10:00:20.000"), at("10:00:00.000")), [])

    def test_indexer_methods_directly(self):
        self.assertEqual(self.indexer.get_entries_by_time_range(None, None), {0, 1, 2})
        self.assertEqual(self.indexer.get_entries_by_time_range(at("11:00:00.000"), None), set())


class RequestIdFilterTests(unittest.TestCase):
    def setUp(self):
        self.filter = LogFilter(build_indexer([
            make_entry(1, request_id=RID1),
            make_entry(2, request_id=RID1),
            make_entry(3, request_id=RID2),
            make_entry(4),
        ]))

    def apply(self, pattern):
        self.filter.set_request_id_filter(pattern)
        return line_numbers(self.filter.apply_filters())

    def test_prefix_pattern_matches(self):
        self.assertEqual(self.apply(RID1[:8]), [1, 2])

    def test_substring_and_case_insensitive(self):
        self.assertEqual(self.apply("AAAA-BBBB-CCCC-000000000002"), [3])

    def test_full_id_matches(self):
        self.assertEqual(self.apply(RID2), [3])

    def test_unknown_pattern_matches_nothing(self):
        self.assertEqual(self.apply("zzzz"), [])


class LevelFilterTests(unittest.TestCase):
    def setUp(self):
        self.filter = LogFilter(build_indexer([
            make_entry(1, level="INFO"),
            make_entry(2, level="ERROR"),
            make_entry(3, level="WARN"),
        ]))

    def test_no_level_filter_by_default(self):
        self.assertIsNone(self.filter.levels)
        self.assertEqual(line_numbers(self.filter.apply_filters()), [1, 2, 3])

    def test_unchecking_every_level_returns_nothing(self):
        self.filter.set_levels([])
        self.assertEqual(self.filter.apply_filters(), [])

    def test_selected_levels_only(self):
        self.filter.set_levels(["ERROR", "WARN"])
        self.assertEqual(line_numbers(self.filter.apply_filters()), [2, 3])

    def test_clear_filters_removes_level_filter(self):
        self.filter.set_levels([])
        self.filter.clear_filters()
        self.assertIsNone(self.filter.levels)
        self.assertEqual(line_numbers(self.filter.apply_filters()), [1, 2, 3])


class RequestResponseSearchTests(unittest.TestCase):
    def setUp(self):
        self.filter = LogFilter(build_indexer([
            make_entry(1, request_id=RID1, log_type="REQUEST", message="LOGGING REQUEST\n{\"orderId\": 777}"),
            make_entry(2, request_id=RID1, log_type="OTHER", message="processing"),
            make_entry(3, request_id=RID1, log_type="RESPONSE", status=500,
                       message="LOGGING RESPONSE\n{\"error\": \"order failed\"}"),
            make_entry(4, request_id=RID2, log_type="PAYLOAD", message="LOGGING PAYLOAD\n{\"payload\": \"special\"}"),
            make_entry(5, request_id=RID2, log_type="RESPONSE", status=200, message="LOGGING RESPONSE\n{\"ok\": true}"),
        ]))

    def test_request_search_finds_text_in_request_body(self):
        self.filter.set_request_search("orderId")
        # Trả về cả nhóm (mọi entry cùng REQUEST-ID)
        self.assertEqual(line_numbers(self.filter.apply_filters()), [1, 2, 3])

    def test_request_search_finds_text_in_payload(self):
        self.filter.set_request_search("special")
        self.assertEqual(line_numbers(self.filter.apply_filters()), [4, 5])

    def test_request_search_does_not_match_text_that_only_exists_in_response(self):
        self.filter.set_request_search("order failed")
        self.assertEqual(self.filter.apply_filters(), [])

    def test_response_search_still_finds_text_in_response_body(self):
        self.filter.set_response_search("order failed")
        self.assertEqual(line_numbers(self.filter.apply_filters()), [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
