from noverlib import (
    Action,
    NoverError,
    RequestEvent,
    StateError,
    cancel,
    change,
    change_final,
    keep,
)


def test_decision_helpers_have_one_predictable_shape() -> None:
    assert keep().action is Action.KEEP
    assert cancel("nope").reason == "nope"
    assert change("new").value == "new"
    assert change_final(42).action is Action.CHANGE_FINAL


def test_event_exposes_same_decision_helpers() -> None:
    event = RequestEvent(plugin=object(), name="TL_test", account=1, request="old")

    assert event.cancel().action is Action.CANCEL
    assert event.change("new").value == "new"


def test_public_errors_are_available_from_package_root() -> None:
    assert issubclass(StateError, NoverError)
