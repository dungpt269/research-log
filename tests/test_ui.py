"""
Test cho phần giao diện (chạy Qt ở chế độ offscreen, không hiện cửa sổ)
"""
import logging
import os
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox
except ImportError:  # pragma: no cover
    QApplication = None

from tests.helpers import log_line, make_entry, write_file

RID = "11111111-aaaa-bbbb-cccc-000000000001"


@unittest.skipIf(QApplication is None, "PyQt6 chưa được cài")
class UiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])


class LogViewerTests(UiTestCase):
    def setUp(self):
        from ui.log_viewer import LogViewer
        self.viewer = LogViewer()
        self.entries = [
            make_entry(1, time="10:00:00.000", request_id=RID, log_type="REQUEST",
                       message='LOGGING REQUEST\n[BODY REQUEST]:\n{"note": "a<b && c>d"}'),
            make_entry(2, time="10:00:00.100", request_id=RID, message="List<String> & more"),
            make_entry(3, time="10:00:05.000", message="no request id here: Số thứ tự"),
        ]
        self.viewer.set_entries(self.entries)

    def group_with_id(self):
        return next(g for g in self.viewer.current_grouped_entries if g.request_id)

    def test_full_log_shows_special_characters_verbatim(self):
        self.viewer._show_grouped_entry_detail(self.group_with_id())

        text = self.viewer.full_log_text.toPlainText()
        self.assertIn("a<b && c>d", text)
        self.assertIn("List<String> & more", text)
        for escaped in ("&lt;", "&gt;", "&amp;"):
            self.assertNotIn(escaped, text)

    def test_table_shows_placeholder_for_entry_without_request_id(self):
        model = self.viewer.table_model
        shown = [model.data(model.index(row, 1)) for row in range(model.rowCount())]

        self.assertEqual(sorted(shown), sorted([RID, "(No REQUEST-ID)"]))

    def test_csv_export_is_excel_friendly_utf8_with_bom(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.csv")
            self.viewer.export_entries(self.viewer.table_model.get_grouped_entries(), path)

            with open(path, "rb") as f:
                raw = f.read()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "CSV phải có BOM UTF-8 để Excel nhận đúng tiếng Việt")
            content = raw.decode("utf-8-sig")
            self.assertIn("Số thứ tự", content.splitlines()[0])
            self.assertIn("(No REQUEST-ID)", content)
            self.assertIn(RID, content)

    def test_markdown_export_uses_placeholder_for_missing_request_id(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.md")
            self.viewer.export_entries(self.viewer.table_model.get_grouped_entries(), path)

            with open(path, encoding="utf-8") as f:
                content = f.read()
            self.assertIn("**REQUEST-ID:**\n`(No REQUEST-ID)`\n", content)
            self.assertNotIn("**REQUEST-ID:**\n``\n", content)  # không được để trống hoặc hiện số dòng


class MainWindowTests(UiTestCase):
    def setUp(self):
        from ui.main_window import MainWindow
        self.window = MainWindow()
        self.window.log_filter = object()  # đánh dấu "đã có dữ liệu" để _export_results không chặn sớm
        self.window.log_viewer.set_entries([make_entry(1, request_id=RID)])

    def test_export_failure_shows_error_dialog_instead_of_raising(self):
        with tempfile.TemporaryDirectory() as d:
            bad_path = os.path.join(d, "no-such-dir", "out.md")  # thư mục không tồn tại -> ghi file lỗi
            with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(bad_path, "")), \
                    mock.patch.object(QMessageBox, "critical") as critical, \
                    mock.patch.object(QMessageBox, "information") as information:
                self.window._export_results()  # không được ném exception

        critical.assert_called_once()
        information.assert_not_called()

    def test_export_success_shows_confirmation(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.md")
            with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(path, "")), \
                    mock.patch.object(QMessageBox, "critical") as critical, \
                    mock.patch.object(QMessageBox, "information") as information:
                self.window._export_results()
            self.assertTrue(os.path.exists(path))

        information.assert_called_once()
        critical.assert_not_called()

    def test_load_with_one_unreadable_file_end_to_end(self):
        """Chạy đúng đường load của app: thread nền -> QMetaObject.invokeMethod -> slot trong main thread"""
        with tempfile.TemporaryDirectory() as d:
            good = write_file(d, "good.log", log_line("10:00:00.000", "INFO", "hello") + "\n"
                              + log_line("10:00:01.000", "ERROR", "boom") + "\n")
            missing = os.path.join(d, "missing.log")

            with mock.patch.object(QMessageBox, "warning") as warning:
                self.window._load_files([good, missing])
                deadline = time.monotonic() + 15
                while not warning.called and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.app.processEvents()

        warning.assert_called_once()
        self.assertIn("missing.log", warning.call_args.args[2])
        self.assertTrue(self.window.progress_bar.isHidden(), "progress bar không được kẹt khi có file lỗi")
        self.assertEqual(self.window.log_viewer.table_model.rowCount(), 2)  # dữ liệu của file đọc được vẫn hiển thị

    def test_load_errors_are_shown_to_the_user(self):
        with mock.patch.object(QMessageBox, "warning") as warning:
            self.window._show_load_errors("missing.log: [Errno 2] No such file")

        warning.assert_called_once()
        self.assertIn("missing.log", warning.call_args.args[2])


class UncaughtExceptionHookTests(UiTestCase):
    def test_hook_reports_error_and_resets_reentrancy_flag(self):
        import main
        logging.getLogger('log_research_app').setLevel(logging.CRITICAL)  # import main gọi lại setup_logging

        with mock.patch.object(main, "QMessageBox") as message_box:
            try:
                raise ValueError("kaboom")
            except ValueError as e:
                main._handle_uncaught_exception(type(e), e, e.__traceback__)

        message_box.return_value.exec.assert_called_once()
        self.assertIn("kaboom", message_box.call_args.args[2])
        self.assertFalse(main._showing_error_dialog)

    def test_hook_does_not_stack_dialogs(self):
        import main
        logging.getLogger('log_research_app').setLevel(logging.CRITICAL)

        with mock.patch.object(main, "QMessageBox") as message_box, \
                mock.patch.object(main, "_showing_error_dialog", True):
            main._handle_uncaught_exception(ValueError, ValueError("again"), None)

        message_box.assert_not_called()


if __name__ == "__main__":
    unittest.main()
