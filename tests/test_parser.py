"""
Test cho core/log_parser.py
"""
import tempfile
import unittest

from core.log_parser import parse_log_file
from tests.helpers import build_indexer, log_line, write_file

RID = "11111111-aaaa-bbbb-cccc-000000000001"


def parse(text: str, newline: str = "\n"):
    with tempfile.TemporaryDirectory() as d:
        return list(parse_log_file(write_file(d, "app.log", text, newline)))


class ContinuationLineTests(unittest.TestCase):
    """Dòng không bắt đầu bằng timestamp phải được gộp vào entry đứng trước (stack trace, message nhiều dòng)"""

    STACK_TRACE = (
        "java.lang.NullPointerException: boom\n"
        "\tat j.e.api.OrderService.run(OrderService.java:10)\n"
        "\tat j.e.api.Controller.post(Controller.java:55)\n"
        "Caused by: java.io.IOException: disk\n"
        "\t... 3 more"
    )

    def test_stack_trace_is_merged_into_error_entry(self):
        text = (log_line("10:00:00.300", "ERROR", "Unexpected failure") + "\n" + self.STACK_TRACE + "\n")
        entries = parse(text)

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry.level, "ERROR")
        self.assertTrue(entry.message.startswith("Unexpected failure\n"))
        for fragment in ("NullPointerException", "OrderService.java:10", "Caused by: java.io.IOException", "... 3 more"):
            self.assertIn(fragment, entry.message)
            self.assertIn(fragment, entry.raw_line)

    def test_entries_after_stack_trace_are_parsed_with_correct_line_numbers(self):
        text = (
            log_line("10:00:00.100", "INFO", "before") + "\n"
            + log_line("10:00:00.300", "ERROR", "failure") + "\n"
            + self.STACK_TRACE + "\n"
            + log_line("10:00:00.500", "INFO", "after") + "\n"
        )
        entries = parse(text)

        self.assertEqual([e.message.split("\n")[0] for e in entries], ["before", "failure", "after"])
        self.assertEqual([e.line_number for e in entries], [1, 2, 8])
        self.assertNotIn("Exception", entries[0].message)
        self.assertNotIn("Exception", entries[2].message)

    def test_trailing_blank_lines_are_trimmed_but_inner_blank_lines_kept(self):
        text = (
            log_line("10:00:00.100", "WARN", "multi line") + "\n"
            "first\n"
            "\n"
            "second\n"
            "\n"
            "\n"
            + log_line("10:00:00.200", "INFO", "next") + "\n"
        )
        entries = parse(text)

        self.assertEqual(entries[0].message, "multi line\nfirst\n\nsecond")
        self.assertEqual(entries[1].message, "next")

    def test_stack_trace_words_are_searchable_by_keyword_index(self):
        text = (log_line("10:00:00.300", "ERROR", "Unexpected failure") + "\n" + self.STACK_TRACE + "\n")
        indexer = build_indexer(parse(text))

        self.assertEqual(indexer.get_entries_by_keyword("NullPointerException"), {0})

    def test_crlf_line_endings(self):
        text = (log_line("10:00:00.300", "ERROR", "failure") + "\n" + self.STACK_TRACE + "\n"
                + log_line("10:00:00.500", "INFO", "after") + "\n")
        entries = parse(text, newline="\r\n")

        self.assertEqual(len(entries), 2)
        self.assertNotIn("\r", entries[0].message)
        self.assertIn("OrderService.java:10", entries[0].message)

    def test_lines_before_first_entry_are_skipped(self):
        text = "garbage header\nanother garbage line\n" + log_line("10:00:00.100", "INFO", "hello") + "\n"
        entries = parse(text)

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].message, "hello")
        self.assertEqual(entries[0].line_number, 3)


class RequestBlockTests(unittest.TestCase):
    """Việc gộp dòng nối tiếp không được làm thay đổi cách parse block REQUEST/RESPONSE"""

    def test_request_and_response_blocks_still_parsed(self):
        text = (
            log_line("10:00:00.100", "INFO", f"LOGGING REQUEST [REQUEST-ID]: {RID} [USER-ID]: 42",
                     cls="j.e.api.LoggingFilter") + "\n"
            "[METHOD]: POST\n"
            "[PATH]: /api/orders\n"
            "[BODY REQUEST]:\n"
            '{"orderId": 777}\n'
            + log_line("10:00:00.250", "INFO", "processing order") + "\n"
            + log_line("10:00:00.400", "INFO", f"LOGGING RESPONSE [REQUEST-ID]: {RID} [STATUS]: 500",
                       cls="j.e.api.LoggingFilter") + "\n"
            "[BODY RESPONSE]:\n"
            '{"error": "failed"}\n'
        )
        entries = parse(text)

        self.assertEqual([e.log_type for e in entries], ["REQUEST", "OTHER", "RESPONSE"])
        request, other, response = entries
        self.assertEqual((request.request_id, request.method, request.path, request.user_id),
                         (RID, "POST", "/api/orders", "42"))
        self.assertIn('{"orderId": 777}', request.raw_line)
        self.assertNotIn("orderId", other.message)
        self.assertEqual((response.request_id, response.status), (RID, 500))
        self.assertIn('{"error": "failed"}', response.raw_line)


class ErrorPropagationTests(unittest.TestCase):
    def test_missing_file_raises_instead_of_being_swallowed(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FileNotFoundError):
                list(parse_log_file(d + "/does-not-exist.log"))


if __name__ == "__main__":
    unittest.main()
