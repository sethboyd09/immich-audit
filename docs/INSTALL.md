# Installation and first audit

This guide takes you from nothing to a finished audit of your Google Photos Takeout
against your Immich server. Pick one path:

- [Without Claude](#without-claude): you type the commands yourself (about 15 minutes).
- [With Claude](#with-claude): Claude Code installs it and explains the results, and you
  type only the one command that uses your API key.

Supported Immich versions: **3.2.x, 3.3.x and 3.4.x** (tested on 3.2.4, 3.3.6 and 3.4.2).
To see yours, open Immich in a browser and look at the version shown at the bottom
of the side menu.

## What you need first

1. **Your Google Takeout.** Go to [takeout.google.com](https://takeout.google.com),
   click **Deselect all**, tick **Google Photos**, choose `.zip` and the largest file
   size, and export. Download every part (`takeout-...-001.zip`, `-002.zip`, ...) into
   one folder. You do not need to unzip them.
2. **An Immich API key.** In Immich, click your profile picture → **Account Settings**
   → **API Keys** → **New API Key**. Give it a name such as `immich-audit` and tick only
   **asset.read**, **album.read** and **user.read**. Copy the key somewhere safe for a
   few minutes; Immich shows it only once. This key can read your library but cannot
   change anything.
3. **Your Immich address**, the same one you open in the browser, for example
   `http://192.168.1.50:2283` or `https://photos.example.com`.

## Without Claude

### 1. Install Python 3.12 or later

| System | How |
|---|---|
| Windows | `winget install Python.Python.3.12` in PowerShell, or the installer from [python.org](https://www.python.org/downloads/) (tick **Add python.exe to PATH**) |
| macOS | `brew install python@3.12`, or the installer from [python.org](https://www.python.org/downloads/) |
| Linux | Your package manager, e.g. `sudo apt install python3.12 python3.12-venv` |

Close and reopen your terminal afterwards. Check it with `python --version`
(`python3 --version` on macOS and Linux).

### 2. Install pipx and immich-audit

pipx installs command-line tools in their own isolated space, so they never touch
your other Python software.

```console
python -m pip install --user pipx
python -m pipx ensurepath
```

Close and reopen the terminal, then:

```console
pipx install https://github.com/sethboyd09/immich-audit/archive/refs/heads/main.zip
immich-audit --version
```

(Use `python3` instead of `python` on macOS and Linux.)

### 3. Run the audit

Give the tool each Takeout ZIP with its own `--takeout`, and give every part of the
same export the same label before the `=` (here `export1`). If you already unzipped
the Takeout, pass the unzipped folder once instead. Choose a new file name for
`--out`; the tool never overwrites an existing report.

Windows (PowerShell), a Takeout in two parts:

```powershell
immich-audit scan --takeout "export1=C:\Users\you\Downloads\takeout-001.zip" --takeout "export1=C:\Users\you\Downloads\takeout-002.zip" --server http://192.168.1.50:2283 --out audit.json --text
```

macOS / Linux, every part in one folder:

```console
cd ~/Downloads/Takeout
immich-audit scan $(for f in takeout-*.zip; do printf -- '--takeout export1=%s ' "$PWD/$f"; done) --server http://192.168.1.50:2283 --out audit.json --text
```

It asks for your API key; paste it and press Enter (nothing is shown while you
paste, which is normal). To avoid the prompt, set it first:
`$env:IMMICH_API_KEY = "your-key"` in PowerShell, or `export IMMICH_API_KEY=your-key`
on macOS and Linux.

If you imported with immich-go, add `--profile immich-go` so metadata is compared
the way immich-go maps Takeout fields.

### 4. Read the result

The last line looks like:

```text
complete=true issues=2 info=1 limitations=0
```

| You see | It means |
|---|---|
| `complete=true issues=0` | Everything in your Takeout is in Immich with matching dates, places and albums. |
| `complete=true issues=N` | The audit finished and found N problems. They are listed in `audit.json`. |
| `complete=false` | Part of the audit could not run (see `limitations` in `audit.json`); fix the cause and run again. |

`audit.json` is plain text; open it in any editor and search for `"kind"`. The
[README](../README.md#what-it-finds) explains each kind. Each finding shows the
Takeout file, the Immich asset, and for metadata differences the expected and
actual values.

The report contains your file names, captions and locations. Keep it private.

### Troubleshooting

| Problem | Fix |
|---|---|
| `immich-audit: command not found` | Close and reopen the terminal after `pipx ensurepath`. |
| Exit code 4, unsupported version | Your Immich is older than 3.2 or newer than 3.4. Update Immich, or wait for a release that supports it. |
| Exit code 4, access denied | The API key lacks `asset.read`, `album.read` or `user.read`. Create a new key with all three. |
| Exit code 3 | The `--out` file already exists, a path is wrong, or no key was given. Use a new report name. |
| `Warning: Immich adapter tested on 3.x.y` | Your patch version differs from the tested one. The audit still runs; this is a notice only. |

To update later: `pipx upgrade immich-audit` (or `pipx install --force` with the URL above).
To remove: `pipx uninstall immich-audit`.

## With Claude

You need [Claude Code](https://claude.com/claude-code) (the terminal app or the Code
tab of the Claude desktop app) opened in a folder of your choice.

**Keep your API key out of the chat.** Claude never needs to see it. The tool reads
the key from your own terminal, and the report never contains it.

### 1. Ask Claude to install it

Paste this into Claude:

> Install immich-audit from https://github.com/sethboyd09/immich-audit using pipx,
> following docs/INSTALL.md in that repository. Install Python 3.12 and pipx first if
> they are missing. Then run `immich-audit --version` to confirm it works. Do not
> run a scan; I will run that myself.

Claude asks before installing anything.

### 2. Run the scan yourself

Ask Claude for the exact command:

> My Takeout ZIPs are in `C:\Users\you\Downloads\Takeout` and my Immich is at
> `http://192.168.1.50:2283`. I imported with immich-go. Give me the immich-audit
> command to run in my own terminal, writing the report to `audit.json`.

Run that command in your own terminal window (not through Claude) and paste your
API key when it asks.

### 3. Ask Claude to explain the report

> Read `audit.json` and explain the results in plain language: how many photos are
> missing, which have wrong dates or locations, and which albums did not carry over.
> Group them and tell me what I should do about each group. Do not change or delete
> anything.

Claude can also list the missing files so you can upload just those, or check a
specific photo you are worried about. The tool itself never changes your library, so
any fix (uploading missing photos, correcting dates) is a separate step that you
approve.

## Updating Immich later

When you upgrade Immich, update immich-audit too (`pipx upgrade immich-audit`). If
your new Immich version is not supported yet, the tool says so and exits with code 4
instead of guessing.
