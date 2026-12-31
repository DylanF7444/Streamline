"""Import review validates local rows and cannot apply an edited, unreviewed file."""

import pytest

from personal_hub.ui.desktop.import_dialog import ImportDialog
from personal_hub.ui.desktop.main_window import create_main_window

pytestmark = pytest.mark.ui


def test_import_review_keeps_issues_visible_and_requires_review_after_edit(qtbot):
    dialog = ImportDialog(default_target="tasks")
    qtbot.addWidget(dialog)
    dialog.content_input.setPlainText('title\nRead chapter\n""\nPlan tomorrow')
    dialog.show()
    dialog.import_button.click()
    assert dialog.payload() is None
    assert dialog.preview_table.isVisible()
    assert dialog.import_button.text() == "Import valid rows"
    dialog.content_input.setPlainText("title\nChanged task")
    dialog.import_button.click()
    assert dialog.payload() is None
    assert dialog.preview_table.item(0, 1).text() == "Changed task"
    dialog.import_button.click()
    assert dialog.payload()["content"] == "title\nChanged task"


def test_import_review_does_not_accept_a_file_with_no_valid_rows(qtbot):
    dialog = ImportDialog(default_target="tasks")
    qtbot.addWidget(dialog)
    dialog.content_input.setPlainText("wrong_column\nExample")
    dialog.show()
    dialog.import_button.click()
    assert dialog.payload() is None
    assert dialog.import_button.text() == "Review import"
    assert "0 valid row" in dialog.status_label.text()


def test_import_review_clears_and_closes_on_mask_or_lock(qtbot):
    window = create_main_window(close_to_tray=False)
    qtbot.addWidget(window)
    for state in ("mask", "lock"):
        dialog = ImportDialog(parent=window)
        qtbot.addWidget(dialog)
        dialog.content_input.setPlainText("title\nPrivate imported work")
        dialog.show()
        dialog.import_button.click()
        assert dialog.preview_table.rowCount() == 1
        if state == "mask":
            window.set_privacy_masked(True)
        else:
            window.set_locked(True)
        assert not dialog.isVisible()
        assert dialog.payload() is None
        assert not dialog.content_input.toPlainText()
        assert dialog.preview_table.rowCount() == 0
        window.set_privacy_masked(False)
        window.set_locked(False)
