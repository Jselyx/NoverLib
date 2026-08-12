# Android smoke project

This plugin verifies single-file loading, lifecycle, state, typed settings, send registration, a
main-menu item, chat lifecycle, local chat service event and an Xposed after hook against the
connected ExteraGram build.

```powershell
nover check smoke
nover bundle smoke
nover dev ping smoke --adb C:\platform-tools\adb.exe
nover dev write smoke --adb C:\platform-tools\adb.exe --reload
```

Expected plugin logs include `NOVER_SMOKE_READY` and, when the app still provides
`BuildVars.isMainApp()`, `NOVER_SMOKE_XPOSED`. Sending a message logs `NOVER_SMOKE_SEND`. The main
menu item shows a success bulletin and logs `NOVER_SMOKE_MENU`.

Opening a chat logs `NOVER_SMOKE_CHAT_OPEN`. The chat menu action `NoverLib chat smoke` temporarily
changes the subtitle, inserts a five-second local service event and logs `NOVER_SMOKE_CHAT_ACTION`.
`NOVER_SMOKE_CHAT_CAPS` records which screen features were found in the installed app build.

The Java target comes from the official Xposed documentation, but it is only a probe and is marked
`optional=True`. If a newer app removes or changes it, NoverLib disables this handler, keeps its
`FindError` in diagnostics and continues loading the rest of the smoke plugin.
