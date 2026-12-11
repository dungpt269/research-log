"""
Test cho phần giao diện (chạy Qt ở chế độ offscreen, không hiện cửa sổ)
"""

import logging
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox
except ImportError:  # pragma: no cover
    QApplication = None

from core.exporter import export_entries
from tests.helpers import log_line, make_entry, wait_until, write_file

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
            make_entry(
                1,
                time="10:00:00.000",
                request_id=RID,
                log_type="REQUEST",
                message='LOGGING REQUEST\n[BODY REQUEST]:\n{"note": "a<b && c>d"}',
            ),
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
            export_entries(self.viewer.table_model.get_grouped_entries(), path)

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
            export_entries(self.viewer.table_model.get_grouped_entries(), path)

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
            with (
                mock.patch.object(QFileDialog, "getSaveFileName", return_value=(bad_path, "")),
                mock.patch.object(QMessageBox, "critical") as critical,
                mock.patch.object(QMessageBox, "information") as information,
            ):
                self.window._export_results()  # không được ném exception

        critical.assert_called_once()
        information.assert_not_called()

    def test_export_success_shows_confirmation(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.md")
            with (
                mock.patch.object(QFileDialog, "getSaveFileName", return_value=(path, "")),
                mock.patch.object(QMessageBox, "critical") as critical,
                mock.patch.object(QMessageBox, "information") as information,
            ):
                self.window._export_results()
            self.assertTrue(os.path.exists(path))

        information.assert_called_once()
        critical.assert_not_called()

    def test_load_with_one_unreadable_file_end_to_end(self):
        """Chạy đúng đường load của app: thread nền -> QMetaObject.invokeMethod -> slot trong main thread"""
        with tempfile.TemporaryDirectory() as d:
            good = write_file(
                d,
                "good.log",
                log_line("10:00:00.000", "INFO", "hello") + "\n" + log_line("10:00:01.000", "ERROR", "boom") + "\n",
            )
            missing = os.path.join(d, "missing.log")

            with mock.patch.object(QMessageBox, "warning") as warning:
                self.window._load_files([good, missing])
                self.assertTrue(wait_until(lambda: warning.called, app=self.app), "không có hộp thoại báo lỗi")
                # Lọc/nhóm chạy ở thread nền nên kết quả về sau một chút
                self.assertTrue(wait_until(lambda: self.window.log_viewer.table_model.rowCount() == 2, app=self.app))

        warning.assert_called_once()
        self.assertIn("missing.log", warning.call_args.args[2])
        self.assertTrue(self.window.progress_bar.isHidden(), "progress bar không được kẹt khi có file lỗi")

    def test_load_errors_are_shown_to_the_user(self):
        with mock.patch.object(QMessageBox, "warning") as warning:
            self.window._show_load_errors("missing.log: [Errno 2] No such file")

        warning.assert_called_once()
        self.assertIn("missing.log", warning.call_args.args[2])


class UncaughtExceptionHookTests(UiTestCase):
    def test_hook_reports_error_and_resets_reentrancy_flag(self):
        import main

        logging.getLogger("log_research_app").setLevel(logging.CRITICAL)  # import main gọi lại setup_logging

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

        logging.getLogger("log_research_app").setLevel(logging.CRITICAL)

        with (
            mock.patch.object(main, "QMessageBox") as message_box,
            mock.patch.object(main, "_showing_error_dialog", True),
        ):
            main._handle_uncaught_exception(ValueError, ValueError("again"), None)

        message_box.assert_not_called()


class FilterPanelTests(UiTestCase):
    def test_hide_no_request_id_checkbox_updates_the_filter_and_notifies(self):
        from core.log_filter import LogFilter
        from ui.filter_panel import FilterPanel
        from tests.helpers import build_indexer

        panel = FilterPanel()
        log_filter = LogFilter(build_indexer([make_entry(1)]))
        panel.set_filter(log_filter)
        changes = []
        panel.filter_changed.connect(lambda: changes.append(True))

        self.assertFalse(panel.hide_no_request_id_checkbox.isChecked(), "mặc định phải tắt để giữ nguyên hành vi cũ")
        panel.hide_no_request_id_checkbox.setChecked(True)

        self.assertTrue(log_filter.only_with_request_id)
        self.assertTrue(changes)

        panel.clear_filters()
        self.assertFalse(panel.hide_no_request_id_checkbox.isChecked())
        self.assertFalse(log_filter.only_with_request_id)


class MainWindowFilteringTests(UiTestCase):
    """Đường lọc đầy đủ: bộ lọc trên panel -> thread nền -> bảng và thanh trạng thái"""

    def setUp(self):
        from ui.main_window import MainWindow

        self.window = MainWindow()
        self.addCleanup(self.window.filter_runner.cancel, True)
        self.table = self.window.log_viewer.table_model

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.log = write_file(
            self._tmp.name,
            "app.log",
            (
                log_line(
                    "10:00:00.000",
                    "INFO",
                    f"LOGGING REQUEST [REQUEST-ID]: {RID} [USER-ID]: 42",
                    cls="j.e.api.LoggingFilter",
                )
                + "\n[METHOD]: GET\n[PATH]: /p\n"
                + log_line(
                    "10:00:00.500",
                    "INFO",
                    f"LOGGING RESPONSE [REQUEST-ID]: {RID} [STATUS]: 200",
                    cls="j.e.api.LoggingFilter",
                )
                + "\n"
                + log_line("10:00:01.000", "INFO", "plain one")
                + "\n"
                + log_line("10:00:02.000", "ERROR", "plain two")
                + "\n"
            ),
        )

    def load(self, path=None):
        self.window._load_files([path or self.log])
        self.assertTrue(wait_until(lambda: self.table.rowCount() > 0, app=self.app), "không có dữ liệu sau khi load")

    def rows(self, expected):
        return wait_until(lambda: self.table.rowCount() == expected, app=self.app)

    def status(self):
        return self.window.status_label.text()

    def test_load_shows_every_group_and_the_counts(self):
        self.load()

        self.assertTrue(self.rows(3))  # 1 request (2 dòng) + 2 dòng không có REQUEST-ID
        self.assertTrue(wait_until(lambda: "Nhóm: 3" in self.status(), app=self.app), self.status())
        self.assertIn("Tổng: 4 entries", self.status())
        self.assertIn("Đã lọc: 4 entries", self.status())

    def test_hide_lines_without_request_id_end_to_end(self):
        self.load()
        self.assertTrue(self.rows(3))

        self.window.filter_panel.hide_no_request_id_checkbox.setChecked(True)
        self.assertTrue(self.rows(1))
        self.assertTrue(wait_until(lambda: "Đã lọc: 2 entries" in self.status(), app=self.app), self.status())

        self.window.filter_panel.hide_no_request_id_checkbox.setChecked(False)
        self.assertTrue(self.rows(3))

    def test_level_filter_runs_in_background_and_updates_the_table(self):
        self.load()
        self.assertTrue(self.rows(3))

        for checkbox in self.window.filter_panel.level_checkboxes.values():
            checkbox.setChecked(False)

        self.assertTrue(self.rows(0))
        self.assertTrue(wait_until(lambda: "Đã lọc: 0 entries" in self.status(), app=self.app), self.status())

    def test_stale_results_are_ignored(self):
        self.load()
        self.assertTrue(self.rows(3))
        runner = self.window.filter_runner

        self.window._on_filter_finished(runner.generation - 1, 0, [])

        self.assertEqual(self.table.rowCount(), 3)

    def test_filter_failure_is_shown_in_the_status_bar_but_stale_failures_are_not(self):
        self.load()
        self.assertTrue(self.rows(3))
        wait_until(lambda: "Nhóm: 3" in self.status(), app=self.app)
        runner = self.window.filter_runner

        self.window._on_filter_failed(runner.generation - 1, "old failure")
        self.assertNotIn("old failure", self.status())

        self.window._on_filter_failed(runner.generation, "boom")
        self.assertEqual(self.status(), "Lỗi khi lọc: boom")

    def test_changing_filters_before_any_file_is_loaded_does_nothing(self):
        generation = self.window.filter_runner.generation

        self.window.filter_panel.hide_no_request_id_checkbox.setChecked(True)
        self.window._apply_filters()

        self.assertEqual(self.window.filter_runner.generation, generation)
        self.assertFalse(self.window.filter_runner.is_running)

    def test_clear_data_empties_the_table(self):
        self.load()
        self.assertTrue(self.rows(3))

        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window._clear_data()

        self.assertTrue(self.rows(0))
        self.assertEqual(self.status(), "Đã xóa dữ liệu")

    def test_loading_another_file_replaces_the_data(self):
        self.load()
        self.assertTrue(self.rows(3))
        other = write_file(self._tmp.name, "other.log", log_line("11:00:00.000", "INFO", "only line") + "\n")

        self.window._load_files([other])

        self.assertTrue(
            wait_until(lambda: self.table.rowCount() == 1 and "Tổng: 1 entries" in self.status(), app=self.app),
            self.status(),
        )


class ParsedBlockDisplayTests(UiTestCase):
    """Từ file log thật qua parser tới khung hiển thị và file xuất: không có dòng trống chen giữa các dòng"""

    PRETTY = '{\n  "a": 1,\n  "b": [1, 2]\n}'

    def setUp(self):
        from core.log_parser import parse_log_file
        from ui.log_viewer import LogViewer

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        path = write_file(
            self._tmp.name,
            "app.log",
            (
                log_line(
                    "10:00:00.000",
                    "INFO",
                    f"LOGGING REQUEST [REQUEST-ID]: {RID} [USER-ID]: 42",
                    cls="j.e.api.LoggingFilter",
                )
                + "\n[METHOD]: POST\n[PATH]: /api/x\n[BODY REQUEST]:\n"
                + self.PRETTY
                + "\n"
                + log_line(
                    "10:00:00.500",
                    "INFO",
                    f"LOGGING RESPONSE [REQUEST-ID]: {RID} [STATUS]: 200",
                    cls="j.e.api.LoggingFilter",
                )
                + "\n[BODY RESPONSE]:\n"
                + self.PRETTY
                + "\n"
            ),
        )
        self.viewer = LogViewer()
        self.viewer.set_entries(list(parse_log_file(path)))
        self.group = self.viewer.table_model.get_grouped_entries()[0]

    def test_request_and_response_panes_show_the_json_as_written(self):
        self.viewer._show_grouped_entry_detail(self.group)

        self.assertEqual(self.viewer.request_text.toPlainText(), self.PRETTY)
        self.assertEqual(self.viewer.response_text.toPlainText(), self.PRETTY)

    def test_full_log_has_no_blank_lines(self):
        self.viewer._show_grouped_entry_detail(self.group)

        lines = self.viewer.full_log_text.toPlainText().split("\n")
        self.assertNotIn("", lines)
        self.assertEqual(len(lines), 2 * (1 + 3 + 4) - 2)  # 2 header + METHOD/PATH/BODY + 2 x 4 dòng JSON

    def test_markdown_export_has_no_blank_lines_inside_the_log_section(self):
        path = os.path.join(self._tmp.name, "out.md")
        export_entries(self.viewer.table_model.get_grouped_entries(), path)

        with open(path, encoding="utf-8") as f:
            content = f.read()
        log_section = content.split("**Log Chi Tiết:**\n\n```\n")[1].split("\n```")[0]
        self.assertNotIn("\n\n", log_section)
        self.assertIn(self.PRETTY, content)


class LayoutAndStyleTests(UiTestCase):
    def test_filter_panel_is_not_clipped_at_its_minimum_width(self):
        from PyQt6.QtWidgets import QScrollArea
        from ui.filter_panel import FilterPanel

        panel = FilterPanel()
        scroll = panel.findChildren(QScrollArea)[0]
        panel.resize(panel.minimumWidth(), 1500)
        panel.grab()  # kích hoạt layout như khi hiển thị

        content = scroll.widget()
        self.assertLessEqual(
            content.minimumSizeHint().width(),
            scroll.viewport().width(),
            "nội dung rộng hơn vùng hiển thị nên các khung bị cắt mép phải",
        )
        self.assertLessEqual(content.width(), scroll.viewport().width())

    def test_widgets_apply_their_stylesheets_without_qt_warnings(self):
        from PyQt6.QtCore import qInstallMessageHandler
        from ui.filter_panel import FilterPanel
        from ui.log_viewer import LogViewer

        messages = []
        previous = qInstallMessageHandler(lambda mode, context, message: messages.append(message))
        try:
            for widget in (FilterPanel(), LogViewer()):
                widget.resize(600, 600)
                widget.grab()
        finally:
            qInstallMessageHandler(previous)

        warnings = [m for m in messages if "stylesheet" in m.lower() or "unknown property" in m.lower()]
        self.assertEqual(warnings, [])

    def test_method_popup_lists_every_method_with_the_current_selection(self):
        from PyQt6.QtWidgets import QMenu
        from ui.filter_panel import FilterPanel

        panel = FilterPanel()
        panel._toggle_method("POST", True)
        shown = []
        with mock.patch.object(
            QMenu,
            "exec",
            lambda menu, *args: shown.append([(action.text(), action.isChecked()) for action in menu.actions()]),
        ):
            panel._show_method_popup()

        self.assertEqual(shown, [[(m, m == "POST") for m in FilterPanel.HTTP_METHODS]])


if __name__ == "__main__":
    unittest.main()
