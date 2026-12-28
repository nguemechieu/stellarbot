# Windows standalone candidate

The Windows x64 candidate job runs only after the six existing CI matrix jobs
succeed, preserving coverage, dependency audit and installed source/wheel checks.
It uses a pinned PyInstaller and hook release, plus a pinned NSIS version.
The full Python and Qt runtime is included; Python installation is not required
on the candidate device. The candidate is **unsigned and not published**.

CI builds the installer, installs it per user without requesting administrator
privileges, launches the actual installed GUI entry point with the app's offline
synthetic-account smoke test, and uninstalls it. It verifies that the candidate
payload is removed and a fixture in the separate user-data directory survives.
No funds, live network operations or operating-system vault entries are needed.
The installer never starts a bot or signs a transaction.

After CI passes, download the Windows installer candidate and manifest from the
exact commit's Actions run. Check the SHA-256 in the manifest against the
installer. The manifest identifies the commit, Python, packaging tool versions
and test result. This is traceable build evidence, **not** a guarantee of
byte-for-byte reproducibility across runner images or an Authenticode signature.

The installer creates a version-specific Start menu shortcut. Candidate versions
are isolated under LocalAppData; uninstall via Windows Apps settings or the
candidate uninstaller. Only files known to have shipped are removed. Account
settings, OS vault and separate application data are not removed. Same-version
reinstallation requires uninstalling the older candidate first.

Before public release: independently verify the exact installer on a physical
Windows device (including login, order lifecycle and vault checks), perform
license/dependency review, sign the production executable and installer with an
authorized code-signing certificate, verify signatures and obtain owner approval.
Do not publish this unsigned artifact as a stable release.
