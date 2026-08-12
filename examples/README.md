# Examples

Examples are complete plugin files with static ExteraGram metadata.

- `ghost_mode.py`: cancel typing and online-status requests.
- `control_center.py`: hook groups, conditions, time budgets, diagnostics and Java fallbacks.
- `menu_intent_file.py`: menu, deeplink and JSON file handlers.
- `xposed_title.py`: lazy reflection and a safe Xposed before hook.
- `toolbox.py`: typed settings, state, tasks, UI and outgoing messages together.
- `chat_lab.py`: chat/profile actions, decorations and session-only fake events.

Copy an example into its own project, update metadata and add a matching `nover.toml`. Java targets
in Xposed examples are version-sensitive and must be verified against the app builds you support.
