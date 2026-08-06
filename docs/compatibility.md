# Compatibility

## Supported baseline

| Component | Supported / required |
|---|---|
| Python | 3.11 |
| exteraGram app | 12.5.1+ baseline |
| Plugin SDK | 1.4.4.3 through 1.4.5.1 |
| Intent manager | app 12.6.4 / build 66999+ |

The baseline follows the official SDK `1.4.4.3` documentation. App capabilities and SDK module
versions are separate: an SDK symbol can exist in stubs while the underlying app build is too old
to initialize it.

## Feature gates

| `Feature` | Minimum SDK | Effect |
|---|---:|---|
| `CORE_HOOKS` | 1.4.4.3 | Base lifecycle, event and Xposed wrapper runtime |
| `ACCOUNT_CLIENT` | 1.4.5.0 | `Client.from_host()` and `plugin.account()` |
| `ELYX` | 1.4.5.0 | Explicit marker for Elyx-dependent plugins |

Declare required capabilities on the plugin class:

```python
class Plugin(NoverPlugin):
    need_features = (Feature.ACCOUNT_CLIENT,)
```

`NoverPlugin.on_plugin_load()` calls `host_info.need(...)` before registrations. Missing features
raise `SdkError` with machine-readable details: feature names, required version and detected version.

## Version parsing

`SdkVersion` accepts two to four numeric components and normalizes to four:

```python
SdkVersion.parse("1.4.5") == SdkVersion.parse("1.4.5.0")
```

Pre-release suffixes after `-` are ignored for numeric feature comparison. Non-numeric core
components are rejected.

Desktop detection uses `NOVERLIB_SDK_VERSION` and defaults to `1.4.5.1`. Android detection reads
`_sdk_version.__version__` and `_sdk_version.__beta__`.

## Behavior on missing capability

NoverLib does not silently replace an unavailable feature with a different implementation. The
plugin is rejected during load. This is intentional: a plugin claiming to protect privacy, modify
requests or operate on a selected account must not appear enabled while its required backend is
absent.

Optional app-build capabilities which cannot be inferred from `_sdk_version`, such as intents,
fail during registration with `RegisterError` containing the original host/import error. Plugin
metadata should also declare the matching `__app_version__`.

## Host API differences covered by the facade

SDK `1.4.5.x` adds account-bound `AccountClient`, `get_client`, account scopes and account arguments
to client helpers. NoverLib exposes the new surface through `Client` and keeps it behind
`Feature.ACCOUNT_CLIENT`.

Core hook, Xposed, settings, menu, intent and file integration wrappers use the API shared by the
studied `1.4.4.3` and `1.4.5.1` stubs.

## Unsupported promises

- Telegram Java class names and overloads are not stable across arbitrary app versions.
- `PluginHarness` does not emulate Java reflection, MVEL filters or Telegram controllers.
- NoverLib `0.1.x` may add or adjust public API before `1.0.0`.
- Versions newer than `1.4.5.1` may work but are not claimed until their stubs and runtime are
  checked.
