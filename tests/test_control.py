from __future__ import annotations

from typing import Any

import pytest

from noverlib.control import get_hook_control, hook_group, run_if, time_limit


def test_control_decorators_compose_in_any_order() -> None:
    def first(event: object) -> bool:
        return event == "first"

    def second(event: object) -> bool:
        return event == "second"

    @hook_group("privacy.typing")
    @run_if(first)
    @time_limit(12.5, max_slow=4)
    @run_if(second)
    def handler(event: Any) -> None:
        del event

    control = get_hook_control(handler)

    assert control.group == "privacy.typing"
    assert control.checks == (second, first)
    assert control.time_limit_ms == 12.5
    assert control.max_slow == 4


@pytest.mark.parametrize("name", ["", ".privacy", "privacy.", "privacy..typing", "has space"])
def test_group_name_rejects_values_that_break_public_controls(name: str) -> None:
    with pytest.raises(ValueError, match="hook group"):
        hook_group(name)


@pytest.mark.parametrize("milliseconds", [0, -1, float("inf"), float("nan")])
def test_time_limit_requires_a_real_positive_budget(milliseconds: float) -> None:
    with pytest.raises(ValueError, match="time limit"):
        time_limit(milliseconds)


def test_run_if_requires_callable() -> None:
    with pytest.raises(TypeError, match="callable"):
        run_if(None)  # type: ignore[arg-type]
