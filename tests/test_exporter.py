"""
Test cho core/exporter.py
"""

import csv
import os
import tempfile
import unittest

from core.exporter import (
    ExportError,
    export_csv,
    export_entries,
    export_markdown,
    extract_body_json,
    extract_json_from_text,
)
from models.grouped_log_entry import GroupedLogEntry
from tests.helpers import make_entry

RID = "11111111-aaaa-bbbb-cccc-000000000001"


class ExtractJsonTests(unittest.TestCase):
    def test_json_after_body_marker(self):
        self.assertEqual(extract_json_from_text('LOGGING REQUEST\n[BODY REQUEST]:\n{"a": 1}'), '{"a": 1}')
        self.assertEqual(extract_json_from_text("x\n[BODY RESPONSE]:\n[1, 2]"), "[1, 2]")

    def test_marker_is_case_insensitive_and_tolerates_extra_whitespace(self):
        self.assertEqual(extract_json_from_text('[body  request]:   {"a": 1}'), '{"a": 1}')

    def test_pretty_printed_json_is_returned_as_written(self):
        pretty = '{\n  "a": 1,\n\n  "b": [1, 2]\n}'
        self.assertEqual(extract_json_from_text("[BODY REQUEST]:\n" + pretty + "\n"), pretty)

    def test_without_marker_the_json_is_searched_in_the_whole_text(self):
        self.assertEqual(extract_json_from_text('prefix {"a": 1} suffix'), '{"a": 1}')

    def test_marker_without_json_returns_the_text_after_it(self):
        self.assertEqual(extract_json_from_text("[BODY REQUEST]:\n  plain text body  \n"), "plain text body")

    def test_invalid_json_is_not_rejected(self):
        self.assertEqual(extract_json_from_text("[BODY REQUEST]: {broken"), "{broken")
        self.assertEqual(extract_json_from_text("[BODY REQUEST]: {broken}"), "{broken}")

    def test_nothing_to_extract(self):
        self.assertEqual(extract_json_from_text(""), "")
        self.assertEqual(extract_json_from_text("no json at all"), "")

    def test_extract_body_json_joins_entries_in_the_given_order(self):
        entries = [make_entry(1, message="LOGGING REQUEST"), make_entry(2, message='[BODY REQUEST]:\n{"a": 1}')]
        self.assertEqual(extract_body_json(entries), '{"a": 1}')
        self.assertEqual(extract_body_json([]), "")


def make_group(request_id=RID, with_request=True, with_response=True):
    entries = []
    if with_request:
        entries.append(
            make_entry(
                1,
                time="10:00:00.000",
                request_id=request_id,
                log_type="REQUEST",
                user_id="42",
                method="POST",
                path="/api/x",
                message='LOGGING REQUEST\n[BODY REQUEST]:\n{"a": 1}',
            )
        )
    if with_response:
        entries.append(
            make_entry(
                2,
                time="10:00:01.500",
                request_id=request_id,
                log_type="RESPONSE",
                status=200,
                message='LOGGING RESPONSE\n[BODY RESPONSE]:\n{\n  "ok": true\n}',
            )
        )
    return GroupedLogEntry(request_id=request_id, entries=entries)


class ExportFilesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def path(self, name):
        return os.path.join(self.dir, name)

    def read(self, name, encoding="utf-8"):
        # Đọc ở chế độ văn bản nên các ký tự xuống dòng kiểu Windows được đổi về "\n"
        with open(self.path(name), encoding=encoding) as f:
            return f.read()

    def test_markdown_content(self):
        export_markdown([make_group()], self.path("out.md"))
        content = self.read("out.md")

        self.assertIn("Tổng số request: **1**", content)
        self.assertIn("## Request #1", content)
        self.assertIn("**Thời gian xử lý:**\n1s 500ms", content)
        self.assertIn("**User ID:**\n42", content)
        self.assertIn('**Request Body:**\n\n```json\n{"a": 1}\n```', content)
        self.assertIn('**Response Body:**\n\n```json\n{\n  "ok": true\n}\n```', content)

    def test_markdown_for_a_group_without_request_or_response(self):
        export_markdown(
            [make_group(with_request=False, with_response=False), make_group(request_id="")], self.path("out.md")
        )
        content = self.read("out.md")

        self.assertIn("**Request Body:** (Không có)", content)
        self.assertIn("**Response Body:** (Không có)", content)
        self.assertIn("`(No REQUEST-ID)`", content)

    def test_csv_content_and_encoding(self):
        export_csv([make_group()], self.path("out.csv"))
        with open(self.path("out.csv"), "rb") as f:
            self.assertTrue(f.read(3) == b"\xef\xbb\xbf", "CSV phải có BOM UTF-8")
        rows = list(csv.reader(self.read("out.csv", "utf-8-sig").splitlines()))

        self.assertEqual(rows[0][:4], ["Số thứ tự", "File nguồn", "Dòng bắt đầu", "Dòng kết thúc"])
        row = dict(zip(rows[0], rows[1], strict=True))
        self.assertEqual(
            (row["Số thứ tự"], row["File nguồn"], row["Dòng bắt đầu"], row["Dòng kết thúc"]), ("1", "a.log", "1", "2")
        )
        self.assertEqual((row["REQUEST-ID"], row["User ID"], row["Thời gian xử lý"]), (RID, "42", "1s 500ms"))
        self.assertEqual(row["Request Body"], '{"a": 1}')
        self.assertEqual(row["Response Body"], '{   "ok": true }')  # xuống dòng được thay bằng dấu cách

    def test_csv_bodies_are_cut_at_1000_characters(self):
        long_body = '{"k": "' + "x" * 3000 + '"}'
        group = GroupedLogEntry(
            request_id=RID,
            entries=[make_entry(1, request_id=RID, log_type="REQUEST", message="[BODY REQUEST]:\n" + long_body)],
        )
        export_csv([group], self.path("out.csv"))
        row = list(csv.reader(self.read("out.csv", "utf-8-sig").splitlines()))[1]

        self.assertEqual(len(row[9]), 1000)
        self.assertEqual(row[10], "")

    def test_format_is_chosen_by_extension(self):
        export_entries([make_group()], self.path("a.csv"))
        export_entries([make_group()], self.path("a.md"))
        export_entries([make_group()], self.path("a.txt"))  # đuôi lạ -> markdown

        self.assertTrue(self.read("a.csv", "utf-8-sig").startswith("Số thứ tự,"))
        self.assertTrue(self.read("a.md").startswith("# Log Entries (Theo Request)"))
        self.assertEqual(self.read("a.txt"), self.read("a.md"))

    def test_failure_is_reported_as_export_error_with_the_cause(self):
        with self.assertRaises(ExportError) as caught:
            export_entries([make_group()], self.path("no-such-dir/out.md"))

        self.assertIn("Lỗi khi xuất file", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, OSError)


if __name__ == "__main__":
    unittest.main()
