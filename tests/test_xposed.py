from importlib import import_module
from typing import Any, cast

import pytest

from noverlib import NoverPlugin, java, xposed
from noverlib.errors import FindError
from noverlib.xposed import FieldRef

xposed_module = import_module("noverlib.xposed")


class FakeMember:
    def __init__(self) -> None:
        self.accessible = False

    def setAccessible(self, value: bool) -> None:
        self.accessible = value


class FakeClass:
    def __init__(self) -> None:
        self.method = FakeMember()
        self.constructor = FakeMember()

    def getDeclaredMethod(self, name: str, *args: Any) -> FakeMember:
        if name != "work" or args:
            raise LookupError(name)
        return self.method

    def getDeclaredConstructor(self, *args: Any) -> FakeMember:
        if args:
            raise LookupError(args)
        return self.constructor


class FakeParam:
    def __init__(self, value: Any = "old") -> None:
        self.args = [value]
        self.thisObject = object()
        self.method = object()
        self._result: Any = None
        self.was_set = False

    def getResult(self) -> Any:
        return self._result

    def setResult(self, value: Any) -> None:
        self._result = value
        self.was_set = True


def test_lazy_method_is_resolved_only_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeClass()
    monkeypatch.setattr(xposed_module, "find_class", lambda name: fake)

    member = java.class_("demo.Work").method("work").resolve()

    assert member is fake.method
    assert member.accessible is True


def test_missing_method_has_actionable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xposed_module, "find_class", lambda name: FakeClass())

    with pytest.raises(FindError, match=r"demo\.Work\.missing"):
        java.class_("demo.Work").method("missing").resolve()


def test_replace_failure_keeps_original_method_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xposed_module, "find_class", lambda name: FakeClass())
    target = java.class_("demo.Work").method("work")

    class Plugin(NoverPlugin):
        @xposed.replace(target)
        def replace_work(self, call: Any) -> str:
            del call
            raise RuntimeError("no replacement today")

    plugin = Plugin()
    plugin.on_plugin_load()
    callback = plugin._desktop_xposed[0]["before"]
    param = FakeParam()
    callback(param)

    assert param.was_set is False


def test_replace_sets_result_after_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xposed_module, "find_class", lambda name: FakeClass())
    target = java.class_("demo.Work").method("work")

    class Plugin(NoverPlugin):
        @xposed.replace(target)
        def replace_work(self, call: Any) -> str:
            del call
            return "new"

    plugin = Plugin()
    plugin.on_plugin_load()
    param = FakeParam()
    plugin._desktop_xposed[0]["before"](param)

    assert param.getResult() == "new"


def test_instance_field_requires_an_object() -> None:
    field = FieldRef(java.class_("demo.Work"), "value")

    with pytest.raises(ValueError, match="instance"):
        field.get()


def test_constructor_cannot_be_replaced() -> None:
    target = java.class_("demo.Work").constructor()

    with pytest.raises(ValueError, match="cannot be replaced"):
        xposed.replace(target)


def test_class_any_uses_first_class_available_in_this_app_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeClass()

    def find(name: str) -> FakeClass:
        if name == "demo.NewWork":
            raise FindError("new class is absent")
        return fake

    monkeypatch.setattr(xposed_module, "find_class", find)

    member = java.class_any("demo.NewWork", "demo.OldWork").method("work").resolve()

    assert member is fake.method
    assert member.accessible is True


def test_first_method_uses_fallback_name_or_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeClass()
    monkeypatch.setattr(xposed_module, "find_class", lambda name: fake)
    owner = java.class_("demo.Work")
    target = java.first_method(owner.method("renamed"), owner.method("work"))

    member = target.resolve()

    assert member is fake.method


def test_first_method_registers_as_regular_xposed_hook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeClass()
    monkeypatch.setattr(xposed_module, "find_class", lambda name: fake)
    owner = java.class_("demo.Work")
    target = java.first_method(owner.method("renamed"), owner.method("work"))

    class Plugin(NoverPlugin):
        @xposed.before(target)
        def see_work(self, call: Any) -> None:
            del call

    plugin = Plugin()
    plugin.on_plugin_load()

    assert plugin._desktop_xposed[0]["member"] is fake.method


def test_method_candidates_report_every_failed_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xposed_module, "find_class", lambda name: FakeClass())
    owner = java.class_("demo.Work")
    target = java.first_method(owner.method("one"), owner.method("two"))

    with pytest.raises(FindError, match="none of the Java methods") as caught:
        target.resolve()

    assert caught.value.details["methods"] == "demo.Work.one | demo.Work.two"


def test_first_method_rejects_all_overloads_target() -> None:
    owner = java.class_("demo.Work")

    with pytest.raises(ValueError, match="exact methods"):
        java.first_method(owner.all_methods("work"))


def test_xposed_target_is_critical_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(xposed_module, "find_class", lambda name: FakeClass())
    target = java.class_("demo.Work").method("missing")

    class Plugin(NoverPlugin):
        @xposed.after(target)
        def critical_probe(self, call: Any) -> None:
            del call

    plugin = Plugin()

    with pytest.raises(FindError, match="missing"):
        plugin.on_plugin_load()

    assert plugin._nover_loaded is False


def test_optional_xposed_target_isolated_without_hiding_other_hooks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeClass()
    monkeypatch.setattr(xposed_module, "find_class", lambda name: fake)
    owner = java.class_("demo.Work")

    class Plugin(NoverPlugin):
        @xposed.after(owner.method("missing"), optional=True)
        def optional_probe(self, call: Any) -> None:
            del call

        @xposed.before(owner.method("work"))
        def working_probe(self, call: Any) -> None:
            del call

    plugin = Plugin()
    plugin.on_plugin_load()

    statuses = {status.name: status for status in plugin.handler_status()}
    missing = statuses["optional_probe"]
    assert plugin._nover_loaded is True
    assert missing.disabled is True
    assert missing.errors == 1
    assert missing.calls == 0
    assert missing.last_error is not None
    assert "FindError" in missing.last_error
    assert plugin._desktop_xposed[0]["member"] is fake.method
    assert any("optional_probe unavailable" in line for line in plugin._desktop_logs)
    assert plugin.enable_handler("optional_probe") is False


def test_optional_xposed_rejects_empty_host_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(xposed_module, "find_class", lambda name: FakeClass())
    target = java.class_("demo.Work").all_methods("missing")

    class Plugin(NoverPlugin):
        @xposed.before(target, optional=True)
        def optional_probe(self, call: Any) -> None:
            del call

    plugin = Plugin()
    monkeypatch.setattr(plugin, "hook_all_methods", lambda *args, **kwargs: [])
    plugin.on_plugin_load()

    status = plugin.handler_status()[0]
    assert status.disabled is True
    assert status.last_error is not None
    assert "RegisterError" in status.last_error


def test_optional_flag_rejects_truthy_non_bool() -> None:
    target = java.class_("demo.Work").method("work")

    with pytest.raises(TypeError, match="bool"):
        xposed.after(target, optional=cast(Any, "yes"))
