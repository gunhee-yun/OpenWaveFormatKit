# Install an OWV plugin

A plugin is native code that runs with your user rights (OWV runs it in a helper process: a crash is contained, a
malicious library is not). So:

- Nothing in this kit installs a plugin automatically, and nothing writes to your real profile.
- Install only a library you built yourself from source you (or the user) read, and only after the user agreed.
- For a test run use a **throwaway profile** (the developer option below), so your real `~/.openwaveviewer/plugins` is neither read nor changed.

## Normal install: import into OWV

This is the user's own action, never the agent's. In OWV: Settings > Reader Manager > Import package, pick `<id>.owvplugin.zip` (`build.py` writes it; `check_package.py` checks it without OWV) or the manifest `<id>.owvplugin.json` next to the library, then approve. The reader stays installed after a restart. **Revoke approval** removes it. OWV asks again after any change.

## Developer option: isolated install

For a test run that leaves the real profile alone:

1. Build (`scripts/build.py`); run `dump.py`/`compare.py` and, if you have OWV, `check.py` first.
2. `python scripts/install_isolated.py build/ --id myfmt --target <scratch folder>`
   Copies the manifest and the library into `<scratch>/plugins/myfmt/` and creates an empty `<scratch>/home/`.
3. Open a **new** terminal window and set the variables the script prints (Windows: `USERPROFILE`, `APPDATA`,
   `LOCALAPPDATA`, `OPENWAVEVIEWER_PLUGIN_DIR`; Linux: `HOME`, `XDG_CONFIG_HOME`, `OPENWAVEVIEWER_PLUGIN_DIR`).
   They apply to that window only.
4. Start OWV from that window (as the OWV README says). Newer OWV versions list the reader as waiting: **you** approve it in
   Settings > Reader Manager (**Refresh** there finds a reader copied in while OWV runs; no restart). An agent never approves in your place.
   Then open a file with your extension.
5. Done: close the window and delete the scratch folder.

Why this isolates: OWV reads plugin folders from `OPENWAVEVIEWER_PLUGIN_DIR` first, then `plugins/` next to the program,
then `<home>/.openwaveviewer/plugins`. With `home` pointing at the scratch profile the last one is empty. OWV's own
bundled plugins are still available (they are verified against recorded checksums). (Behaviour of the OWV version this kit was written for;
adjust if your OWV version differs.)

