import pytest

from noverlib.decorators import HookKind, get_handler_info, on


def test_named_decorator_keeps_registration_data() -> None:
    @on.request("TL_one", "TL_two", priority=5, max_errors=2)
    def handler(event: object) -> None:
        del event

    info = get_handler_info(handler)

    assert len(info) == 1
    assert info[0].kind is HookKind.REQUEST
    assert info[0].names == ("TL_one", "TL_two")
    assert info[0].priority == 5
    assert info[0].max_errors == 2


def test_same_function_can_listen_to_multiple_events() -> None:
    @on.resume
    @on.app("start", max_errors=4)
    def handler(event: object) -> None:
        del event

    info = get_handler_info(handler)

    assert {item.app_event for item in info} == {"start", "resume"}


def test_empty_named_hook_is_rejected_at_declaration_boundary() -> None:
    with pytest.raises(ValueError, match="at least one"):
        on.update()
