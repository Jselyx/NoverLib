# Security policy

NoverLib `0.1.x` is a preview. Report security issues privately to the repository owner rather than
publishing an exploit or user data in a public issue.

The ExteraGram development server can install, rewrite, enable, disable and remove plugin code.
Enable it only during development and expose it only through a controlled ADB connection.

Single-file bundles execute the embedded NoverLib source with normal Python privileges inside the
plugin process. Build bundles from a trusted checkout and verify release artifacts before sharing.

Plugin authors remain responsible for permission use, network requests, Telegram data handling and
version-sensitive Java hooks in their own plugins.
