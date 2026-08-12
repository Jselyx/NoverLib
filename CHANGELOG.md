# Changelog

All notable changes will be documented here. The format follows Keep a Changelog where practical.

## 0.1.0 - preview

### Added

- Declarative lifecycle, request, response, update, update-container and send hooks.
- Typed `Decision` contract with keep, cancel, change and change-final strategies.
- Consecutive-error isolation and per-handler diagnostics.
- Runtime hook groups with pause, resume and aggregate diagnostics.
- Conditional handlers shared by high-level, integration and Xposed hooks.
- Per-handler performance budgets with consecutive slow-call isolation.
- Lazy Java reflection references and safe Xposed before, after and replace decorators.
- Ordered Java class and exact-method fallbacks for version compatibility.
- Explicit optional Xposed targets with isolated registration failures and critical-by-default
  behavior.
- Account-bound client facade with SDK feature gates.
- Typed settings descriptors and desktop setting rows.
- Declarative menu, intent and file-open integrations.
- Bulletin, clipboard, UI-thread and dialog facade.
- JSON state stores with atomic desktop writes and broken-state backup.
- Named once, delayed and repeating background tasks with unload cleanup.
- Desktop plugin and Xposed test harness.
- Project generator, static checker, vendor tree, deterministic zip and single-file bundle.
- ADB forwarding and ExteraGram development-server client.
- Chat and profile tools for per-account wallpapers, badges, aliases, colors and headers.
- Local-only fake messages, service events, calls, typing, presence and read states with TTL.
- Typed chat/profile actions and events plus per-feature three-error isolation.
- Russian guides, English API reference and complete control examples.
