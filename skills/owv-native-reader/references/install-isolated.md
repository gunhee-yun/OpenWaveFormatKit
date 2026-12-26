# Install into an isolated OWV plugin directory

A plugin is native code that runs with your user rights (OWV runs it in a helper process: a crash is contained, a
malicious library is not). So:

- Nothing in this kit installs a plugin automatically, and nothing writes to your real profile.
- Install only a library you built yourself from source you (or the user) read, and only after the user agreed.
- Use a **throwaway profile**, so your real `~/.openwaveviewer/plugins` is neither read nor changed.

## Steps for a package

`build.py` also writes `<id>.owvplugin.zip`; `check_package.py` checks it without OWV. Importing it into the user's own OWV (Help > About > Readers > Import package) is the user's action, never the agent's. OWV asks for approval, asks again after any change, and offers **Revert to previous**, **Use bundled** and **Revoke approval**. For a test run use the steps below, which leave the real profile alone.

## Steps

1. Build (`scripts/build.py`); run `dump.py`/`compare.py` and, if you have OWV, `check.py` first.
2. `python scripts/install_isolated.py build/ --id myfmt --target <scratch folder>`
   Copies the manifest and the library into `<scratch>/plugins/myfmt/` and creates an empty `<scratch>/home/`.
3. Open a **new** terminal window and set the variables the script prints (Windows: `USERPROFILE`, `APPDATA`,
   `LOCALAPPDATA`, `OPENWAVEVIEWER_PLUGIN_DIR`; Linux: `HOME`, `XDG_CONFIG_HOME`, `OPENWAVEVIEWER_PLUGIN_DIR`).
   They apply to that window only.
4. Start OWV from that window (as the OWV README says) and open a file with your extension. A plugin is loaded the
   first time such a file is opened.
5. Done: close the window and delete the scratch folder.

Why this isolates: OWV reads plugin folders from `OPENWAVEVIEWER_PLUGIN_DIR` first, then `plugins/` next to the program,
then `<home>/.openwaveviewer/plugins`. With `home` pointing at the scratch profile the last one is empty. OWV's own
bundled plugins are still available (they are verified against recorded checksums). (Behaviour of the OWV version this kit was written for;
adjust if your OWV version differs.)

