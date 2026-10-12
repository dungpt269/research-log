"""
Test cho core/log_indexer.py và core/log_filter.py
"""
import unittest
from datetime import datetime

from core.log_filter import LogFilter
from core.log_indexer import parse_keyword_terms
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


class ParseKeywordTermsTests(unittest.TestCase):
    def test_words_are_split_lowercased_and_deduplicated_in_order(self):
        self.assertEqual(parse_keyword_terms("Order  FAILED order"), ["order", "failed"])

    def test_quoted_phrase_is_one_term_and_keeps_inner_spaces(self):
        self.assertEqual(parse_keyword_terms('"Unexpected failure" user-id'), ["unexpected failure", "user-id"])

    def test_unclosed_quote_takes_the_rest_of_the_text(self):
        self.assertEqual(parse_keyword_terms('abc "unexpected fail'), ["abc", "unexpected fail"])

    def test_nothing_usable(self):
        for text in ("", "   ", '""', '"'):
            self.assertEqual(parse_keyword_terms(text), [], repr(text))


class KeywordSearchTests(unittest.TestCase):
    def setUp(self):
        self.indexer = build_indexer([
            make_entry(1, message="Unexpected failure\njava.lang.NullPointerException: boom\n\tat j.e.api.OrderService.run(OrderService.java:10)"),
            make_entry(2, message="LOGGING REQUEST [REQUEST-ID]: abc [USER-ID]: 42"),
            make_entry(3, message="order failed for user 7"),
            make_entry(4, message="failed to load order"),
            make_entry(5, level="ERROR", message="Batch started"),
        ])
        self.filter = LogFilter(self.indexer)

    def search(self, keyword):
        return sorted(i + 1 for i in self.indexer.get_entries_by_keyword(keyword))

    def test_matches_part_of_a_word(self):
        self.assertEqual(self.search("Exception"), [1])
        self.assertEqual(self.search("NullPointer"), [1])
        self.assertEqual(self.search("rderSer"), [1])

    def test_case_insensitive(self):
        self.assertEqual(self.search("nullpointerexception"), [1])
        self.assertEqual(self.search("BATCH"), [5])

    def test_short_terms_and_punctuation(self):
        self.assertEqual(self.search("id"), [2])
        self.assertEqual(self.search("user-id"), [2])
        self.assertEqual(self.search("OrderService.java:10"), [1])
        self.assertEqual(self.search("[REQUEST-ID]: abc"), [2])

    def test_searches_stack_trace_lines_of_multiline_message(self):
        self.assertEqual(self.search("at j.e.api"), [1])

    def test_several_words_must_all_be_present_in_any_order(self):
        self.assertEqual(self.search("order failed"), [3, 4])
        self.assertEqual(self.search("failed order"), [3, 4])
        self.assertEqual(self.search("order failed user"), [3])

    def test_quoted_phrase_matches_only_the_exact_phrase(self):
        self.assertEqual(self.search('"order failed"'), [3])
        self.assertEqual(self.search('"failed order"'), [])
        self.assertEqual(self.search('"order failed" user'), [3])
        self.assertEqual(self.search('"unexpected failure"'), [1])

    def test_unknown_or_unusable_keyword_matches_nothing(self):
        for keyword in ("zzzqqq", "", "   ", '""'):
            self.assertEqual(self.search(keyword), [], repr(keyword))

    def test_works_through_log_filter_and_combines_with_and_filters(self):
        self.filter.set_keyword_search("Exception")
        self.assertEqual(line_numbers(self.filter.apply_filters()), [1])

        self.filter.set_keyword_search("order")
        self.filter.set_levels(["ERROR"])  # keyword khớp 1, 3, 4 nhưng chỉ entry 5 có level ERROR
        self.assertEqual(self.filter.apply_filters(), [])

    def test_empty_indexer(self):
        indexer = build_indexer([])
        self.assertEqual(indexer.get_entries_by_keyword("anything"), set())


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
