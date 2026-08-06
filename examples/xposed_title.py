from __future__ import annotations

from noverlib import Call, NoverPlugin, java, xposed

__id__ = "nover_title"
__name__ = "Nover Title"
__description__ = "Adds a prefix to ActionBar titles through Xposed"
__author__ = "NoverLib"
__version__ = "1.0.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=12.5.1"
__sdk_version__ = ">=1.4.4.3"
__requirements__: list[str] = []

ActionBar = java.class_("org.telegram.ui.ActionBar.ActionBar")
set_title = ActionBar.method("setTitle", "java.lang.CharSequence")


class NoverTitlePlugin(NoverPlugin):
    @xposed.before(set_title, max_errors=3)
    def prefix(self, call: Call) -> None:
        if call.args and call.args[0] is not None:
            # это мб java строка мб еще какая хуйня f string сам разберется
            # три каста ради заголовка не сегодня
            call.args[0] = f"[Nover] {call.args[0]}"
