from __future__ import annotations

from typing import Any

import pytest

from noverlib import DialogButton, Ui


def test_desktop_ui_records_bulletins_copy_and_thread_calls() -> None:
    screen = Ui()
    called: list[str] = []

    assert screen.run(lambda: called.append("run")) is None
    screen.info("hello")
    screen.error("oops", fragment="fragment")
    screen.success("done")
    screen.copy("value")

    assert called == ["run"]
    assert [action.kind for action in screen.desktop_actions()] == [
        "run",
        "info",
        "error",
        "success",
        "copy",
        "copied",
    ]
    assert screen.desktop_actions()[2].values["fragment"] == "fragment"


def test_dialog_builder_records_complete_configuration() -> None:
    screen = Ui()
    clicked: list[int] = []

    result = (
        screen.dialog("context")
        .title("Delete?")
        .message("There is no undo")
        .positive("Delete", lambda _dialog, which: clicked.append(which), red=True)
        .negative("Cancel")
        .items(("one", "two"), lambda _dialog, which: clicked.append(which), icons=(1, 2))
        .cancelable(False, outside=False)
        .show()
    )

    assert result.kind == "dialog"
    assert result.values["title"] == "Delete?"
    assert result.values["items"] == ("one", "two")
    assert result.values["positive"] == DialogButton(
        "Delete", result.values["positive"].on_click, True
    )
    assert result.values["cancelable"] is False


def test_dialog_rejects_mismatched_icon_count() -> None:
    with pytest.raises(ValueError, match="same length"):
        Ui().dialog("context").items(("one", "two"), lambda *_: None, icons=(1,))


def test_confirm_is_a_shortcut_for_a_two_button_dialog() -> None:
    screen = Ui()

    result: Any = screen.confirm(
        "context",
        "Really?",
        "Absolutely really?",
        lambda *_: None,
        yes="Yep",
        no="Nope",
        dangerous=True,
    )

    assert result.values["positive"].text == "Yep"
    assert result.values["positive"].red is True
    assert result.values["negative"].text == "Nope"
