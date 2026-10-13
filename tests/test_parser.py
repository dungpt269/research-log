"""
Test cho core/log_parser.py
"""

import json
import os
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
        text = log_line("10:00:00.300", "ERROR", "Unexpected failure") + "\n" + self.STACK_TRACE + "\n"
        entries = parse(text)

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry.level, "ERROR")
        self.assertTrue(entry.message.startswith("Unexpected failure\n"))
        for fragment in (
            "NullPointerException",
            "OrderService.java:10",
            "Caused by: java.io.IOException",
            "... 3 more",
        ):
            self.assertIn(fragment, entry.message)
            self.assertIn(fragment, entry.raw_line)

    def test_entries_after_stack_trace_are_parsed_with_correct_line_numbers(self):
        text = (
            log_line("10:00:00.100", "INFO", "before")
            + "\n"
            + log_line("10:00:00.300", "ERROR", "failure")
            + "\n"
            + self.STACK_TRACE
            + "\n"
            + log_line("10:00:00.500", "INFO", "after")
            + "\n"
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
            "\n" + log_line("10:00:00.200", "INFO", "next") + "\n"
        )
        entries = parse(text)

        self.assertEqual(entries[0].message, "multi line\nfirst\n\nsecond")
        self.assertEqual(entries[1].message, "next")

    def test_stack_trace_words_are_searchable_by_keyword_index(self):
        text = log_line("10:00:00.300", "ERROR", "Unexpected failure") + "\n" + self.STACK_TRACE + "\n"
        indexer = build_indexer(parse(text))

        self.assertEqual(indexer.get_entries_by_keyword("NullPointerException"), {0})

    def test_crlf_line_endings(self):
        text = (
            log_line("10:00:00.300", "ERROR", "failure")
            + "\n"
            + self.STACK_TRACE
            + "\n"
            + log_line("10:00:00.500", "INFO", "after")
            + "\n"
        )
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
            log_line(
                "10:00:00.100",
                "INFO",
                f"LOGGING REQUEST [REQUEST-ID]: {RID} [USER-ID]: 42",
                cls="j.e.api.LoggingFilter",
            )
            + "\n"
            "[METHOD]: POST\n"
            "[PATH]: /api/orders\n"
            "[BODY REQUEST]:\n"
            '{"orderId": 777}\n'
            + log_line("10:00:00.250", "INFO", "processing order")
            + "\n"
            + log_line(
                "10:00:00.400",
                "INFO",
                f"LOGGING RESPONSE [REQUEST-ID]: {RID} [STATUS]: 500",
                cls="j.e.api.LoggingFilter",
            )
            + "\n"
            "[BODY RESPONSE]:\n"
            '{"error": "failed"}\n'
        )
        entries = parse(text)

        self.assertEqual([e.log_type for e in entries], ["REQUEST", "OTHER", "RESPONSE"])
        request, other, response = entries
        self.assertEqual(
            (request.request_id, request.method, request.path, request.user_id), (RID, "POST", "/api/orders", "42")
        )
        self.assertIn('{"orderId": 777}', request.raw_line)
        self.assertNotIn("orderId", other.message)
        self.assertEqual((response.request_id, response.status), (RID, 500))
        self.assertIn('{"error": "failed"}', response.raw_line)


class ErrorPropagationTests(unittest.TestCase):
    def test_missing_file_raises_instead_of_being_swallowed(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FileNotFoundError):
                list(parse_log_file(d + "/does-not-exist.log"))


class BlockBoundaryTests(unittest.TestCase):
    """Các trường hợp biên của block REQUEST/PAYLOAD/RESPONSE (kỳ vọng lấy từ hành vi của parser trước khi viết lại)"""

    def test_header_on_the_next_line_when_message_is_empty(self):
        text = (
            log_line("10:00:00.100", "INFO", "", cls="j.e.api.LoggingFilter") + "\n"
            f"LOGGING REQUEST [REQUEST-ID]: {RID} [USER-ID]: 42\n"
            "[METHOD]: POST\n[PATH]: /api/x\n[BODY REQUEST]:\n"
            '{"a": 1}\n' + log_line("10:00:01.000", "INFO", "next") + "\n"
        )
        entries = parse(text)

        self.assertEqual([e.log_type for e in entries], ["REQUEST", "OTHER"])
        request = entries[0]
        self.assertEqual(
            (request.request_id, request.user_id, request.method, request.path), (RID, "42", "POST", "/api/x")
        )
        self.assertIn('{"a": 1}', request.raw_line)
        self.assertEqual(entries[1].line_number, 7)

    def test_block_is_limited_to_the_first_50_lines_after_the_header(self):
        body = "\n".join(f"line{i}" for i in range(70))
        text = (
            log_line("10:00:00.100", "INFO", f"LOGGING RESPONSE [REQUEST-ID]: {RID} [STATUS]: 200")
            + "\n"
            + body
            + "\n"
            + log_line("10:00:01.000", "INFO", "next")
            + "\n"
        )
        entries = parse(text)

        self.assertEqual([e.log_type for e in entries], ["RESPONSE", "OTHER"])
        self.assertEqual(entries[0].status, 200)
        self.assertIn("line49", entries[0].message)
        self.assertNotIn("line50", entries[0].message)
        self.assertEqual(entries[1].line_number, 72)

    def test_block_ends_at_blank_line_followed_by_a_new_entry(self):
        text = (
            log_line("10:00:00.100", "INFO", f"LOGGING REQUEST [REQUEST-ID]: {RID}") + "\n"
            "[METHOD]: GET\n[PATH]: /p\n[BODY]:\n\n" + log_line("10:00:01.000", "INFO", "next") + "\n"
        )
        entries = parse(text)

        self.assertEqual([e.log_type for e in entries], ["REQUEST", "OTHER"])
        self.assertEqual(entries[1].line_number, 6)
        self.assertEqual(entries[1].message, "next")

    def test_block_header_without_timestamp_ends_the_current_block(self):
        text = (
            log_line("10:00:00.100", "INFO", f"LOGGING REQUEST [REQUEST-ID]: {RID}") + "\n"
            "[METHOD]: GET\n"
            "LOGGING RESPONSE [REQUEST-ID]: x [STATUS]: 200\n"
            "body\n"
        )
        entries = parse(text)

        self.assertEqual(len(entries), 1)
        self.assertNotIn("LOGGING RESPONSE", entries[0].message)

    def test_block_lines_keep_their_text_and_order(self):
        text = (
            log_line("10:00:00.100", "INFO", f"LOGGING REQUEST [REQUEST-ID]: {RID}") + "\n"
            '[METHOD]: GET\n[PATH]: /p\n[BODY REQUEST]:\n{"k": 1}\n'
        )
        message = parse(text)[0].message

        positions = [
            message.index(part)
            for part in ("LOGGING REQUEST", "[METHOD]: GET", "[PATH]: /p", "[BODY REQUEST]:", '{"k": 1}')
        ]
        self.assertEqual(positions, sorted(positions))


class StreamingAndMemoryTests(unittest.TestCase):
    def test_file_without_trailing_newline(self):
        entries = parse(log_line("10:00:00.100", "INFO", "a") + "\n" + log_line("10:00:00.200", "INFO", "last"))

        self.assertEqual([e.message for e in entries], ["a", "last"])

    def test_utf8_bom_does_not_hide_the_first_entry(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bom.log")
            with open(path, "wb") as f:
                f.write(b"\xef\xbb\xbf" + (log_line("10:00:00.100", "INFO", "first") + "\n").encode("utf-8"))
            entries = list(parse_log_file(path))

        self.assertEqual([e.message for e in entries], ["first"])
        self.assertEqual(entries[0].line_number, 1)

    def test_empty_blank_and_junk_files(self):
        self.assertEqual(parse(""), [])
        self.assertEqual(parse("\n\n   \n"), [])
        self.assertEqual(parse("a\nb\nc"), [])

    def test_repeated_strings_share_one_object(self):
        entries = parse(log_line("10:00:00.100", "INFO", "a") + "\n" + log_line("10:00:00.200", "INFO", "b") + "\n")

        first, second = entries
        self.assertIsNot(first.message, second.message)
        for attribute in ("level", "thread", "class_name", "source_file"):
            self.assertIs(getattr(first, attribute), getattr(second, attribute), attribute)

    def test_block_message_and_raw_line_are_the_same_object(self):
        text = log_line("10:00:00.100", "INFO", f"LOGGING REQUEST [REQUEST-ID]: {RID}") + "\n[METHOD]: GET\n"
        entry = parse(text)[0]

        self.assertIs(entry.message, entry.raw_line)

    def test_progress_reports_bytes_up_to_the_file_size_and_stop_works(self):
        with tempfile.TemporaryDirectory() as d:
            lines = [log_line("10:00:00.%03d" % (i % 1000), "INFO", f"message number {i}") for i in range(50000)]
            path = write_file(d, "big.log", "\n".join(lines) + "\n")
            size = os.path.getsize(path)

            reports = []
            count = sum(
                1 for _ in parse_log_file(path, progress_callback=lambda read, total: reports.append((read, total)))
            )
            self.assertEqual(count, 50000)
            self.assertGreaterEqual(len(reports), 3)
            self.assertTrue(all(total == size for _, total in reports))
            reads = [read for read, _ in reports]
            self.assertEqual(reads, sorted(reads))
            self.assertLess(reads[0], size)
            self.assertEqual(reads[-1], size)

            # Yêu cầu dừng: parser phải dừng sớm (ở lần kiểm tra kế tiếp) mà không báo lỗi
            stopped = sum(1 for _ in parse_log_file(path, should_stop=lambda: True))
            self.assertLess(stopped, 50000)
            self.assertGreater(stopped, 0)


class BlockTextFormatTests(unittest.TestCase):
    """Các dòng của block được nối bằng đúng một ký tự xuống dòng (không chèn dòng trống giữa các dòng)"""

    REQUEST_HEADER = f"LOGGING REQUEST [REQUEST-ID]: {RID} [USER-ID]: 42"

    def request_block(self, body_lines):
        return log_line(
            "10:00:00.100", "INFO", self.REQUEST_HEADER, cls="j.e.api.LoggingFilter"
        ) + "\n" "[METHOD]: POST\n[PATH]: /api/x\n[BODY REQUEST]:\n" + "".join(line + "\n" for line in body_lines)

    def test_lines_are_joined_without_blank_lines_in_between(self):
        entry = parse(self.request_block(['{"a": 1}']))[0]

        expected = (
            log_line("10:00:00.100", "INFO", self.REQUEST_HEADER, cls="j.e.api.LoggingFilter")
            + '\n[METHOD]: POST\n[PATH]: /api/x\n[BODY REQUEST]:\n{"a": 1}'
        )
        self.assertEqual(entry.message, expected)
        self.assertEqual(entry.raw_line, expected)

    def test_pretty_printed_json_body_keeps_its_original_lines(self):
        body = ["{", '  "a": 1,', '  "b": [1, 2]', "}"]
        message = parse(self.request_block(body))[0].message

        self.assertTrue(message.endswith("[BODY REQUEST]:\n" + "\n".join(body)))
        self.assertEqual(json.loads("\n".join(message.split("\n")[-4:])), {"a": 1, "b": [1, 2]})

    def test_a_blank_line_inside_the_body_stays_a_single_blank_line(self):
        message = parse(self.request_block(["{", '  "a": 1,', "", '  "b": 2', "}"]))[0].message

        self.assertTrue(message.endswith('{\n  "a": 1,\n\n  "b": 2\n}'))
        self.assertNotIn("\n\n\n", message)

    def test_no_blank_line_between_header_lines(self):
        message = parse(self.request_block(["x"]))[0].message

        self.assertNotIn("\n\n", message)

    def test_trailing_blank_lines_are_trimmed(self):
        # Block ngắn (dưới 3 dòng) nên các dòng trống phía sau vẫn được đọc vào block rồi mới bị cắt bỏ
        header = log_line("10:00:00.100", "INFO", f"LOGGING RESPONSE [REQUEST-ID]: {RID} [STATUS]: 200")
        entries = parse(header + "\n\n\n" + log_line("10:00:01.000", "INFO", "next") + "\n")

        self.assertEqual(entries[0].message, header)
        self.assertEqual(entries[1].line_number, 4)

        at_end_of_file = parse(header + "\n\n\n")
        self.assertEqual(at_end_of_file[0].message, header)

    def test_header_on_the_next_line_is_joined_with_a_single_newline(self):
        first = log_line("10:00:00.100", "INFO", "", cls="j.e.api.LoggingFilter")
        entry = parse(first + "\n" + self.REQUEST_HEADER + "\n[METHOD]: GET\n")[0]

        self.assertEqual(entry.message, first + "\n" + self.REQUEST_HEADER + "\n[METHOD]: GET")

    def test_crlf_files_give_the_same_text_as_lf_files(self):
        text = self.request_block(["{", '  "a": 1', "}"])

        lf = parse(text)[0].message
        crlf = parse(text, newline="\r\n")[0].message
        self.assertEqual(crlf, lf)
        self.assertNotIn("\r", crlf)

    def test_block_limited_to_50_lines_has_exactly_51_lines_of_text(self):
        header = log_line("10:00:00.100", "INFO", f"LOGGING RESPONSE [REQUEST-ID]: {RID} [STATUS]: 200")
        message = parse(header + "\n" + "\n".join(f"line{i}" for i in range(70)) + "\n")[0].message

        self.assertEqual(message.split("\n"), [header] + [f"line{i}" for i in range(50)])


if __name__ == "__main__":
    unittest.main()
