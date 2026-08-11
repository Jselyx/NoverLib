from __future__ import annotations

from noverlib import (
    Call,
    NoverPlugin,
    RequestEvent,
    hook_group,
    java,
    on,
    run_if,
    time_limit,
    xposed,
)

__id__ = "nover_control_center"
__name__ = "Nover Control Center"
__description__ = "Shows groups, conditions, time limits, diagnostics and Java fallbacks"
__author__ = "NoverLib"
__version__ = "1.0.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=12.5.1"
__sdk_version__ = ">=1.4.4.3"
__requirements__: list[str] = []


def is_main_account(event: RequestEvent) -> bool:
    return event.account == 0


# у этого класса уже две временные линии как в городе в котором меня нет
# в первой разработчики спокойно оставили имя на месте
# во второй сценаристу стало скучно и он передвинул весь пакет
# я просто проверю обе потому что вычислять штайнера по номеру сборки не нанимался
ActionBar = java.class_any(
    "org.telegram.ui.ActionBar.ActionBar",
    "org.telegram.ui.Components.ActionBar",
)
set_title = java.first_method(
    ActionBar.method("setTitle", "java.lang.CharSequence"),
    ActionBar.method("setTitle", "java.lang.String"),
)


class ControlCenterPlugin(NoverPlugin):
    @hook_group("privacy")
    @run_if(is_main_account)
    @time_limit(20, max_slow=3)
    @on.request("TL_messages_setTyping", priority=100)
    def block_typing(self, event: RequestEvent):
        return event.cancel("typing disabled")

    @hook_group("appearance")
    @time_limit(8, max_slow=2)
    @xposed.before(set_title)
    def prefix_title(self, call: Call) -> None:
        if call.args and call.args[0] is not None:
            call.args[0] = f"[Nover] {call.args[0]}"

    def pause_privacy(self) -> bool:
        return self.disable_group("privacy")

    def resume_privacy(self) -> bool:
        return self.enable_group("privacy", reset_handlers=True)

    def health(self) -> str:
        snapshot = self.status()
        # анко бы щас спросила а где все цифры и была бы права
        return ", ".join(
            f"{group.name}: calls={group.calls}, errors={group.errors}, "
            f"skipped={group.skipped}, max={group.max_ms:.2f}ms"
            for group in snapshot.groups
        )
