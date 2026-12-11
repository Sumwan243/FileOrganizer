
# Project Title

A brief description of what this project does and who it's for

<p align="center">
  <img src="assets/banner.png" alt="File Organizer" width="100%">
</p>

# File Organizer

A fast & lightweight automated file organizer with extensive customization.

![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Windows-lightgrey)

Point it at a folder like Downloads and it sorts files by type into the folders you choose. It runs as a small desktop app or from the command line, and has no dependencies beyond Python itself.

## Features

- **Watches only the folders you add.** It never scans a whole drive.
- **Tells you when new files show up** and asks whether to organize them.
- **Review before anything moves.** Skip individual files from the plan.
- **Fully customizable rules.** Edit categories and extensions, send files to a new folder or any existing folder, and choose sub-folders per category: by extension, month, year or first letter.
- **Exclude folders** per watched folder, by exact path or by name.
- **Optional backup** of every file before it is moved.
- **History and undo** for every run.
- **Safe by default.** Half-downloaded files are ignored, and name clashes are renamed instead of overwritten.
- Remembers your folders, rules and settings between launches.

## Run it

Requires Python 3.9+ (tkinter is included with the standard Windows installer).

```
python gui.py
```

## Build a Windows exe

```
build.bat
```

The exe is written to `dist/FileOrganizer.exe`.

## Command line

```
python organizer.py --init-config                 # write organizer_config.json to edit
python organizer.py --target ~/Downloads --dry-run
python organizer.py --target ~/Downloads --backup D:/backups
python organizer.py --target ~/Downloads --undo   # revert the last run
```

Useful flags: `--recursive`, `--exclude NAME_OR_PATH ...`.

## Rules

Each category has three settings:

| Field | Meaning |
|---|---|
| `extensions` | File types in the category, e.g. `[".mp3", ".wav"]` |
| `destination` | A name creates a folder inside the watched folder. An absolute path uses an existing folder anywhere. |
| `subfolders` | `none`, `extension`, `date`, `year` or `alpha` |

## Credits

Feather icon redrawn from [Feather](https://feathericons.com) (MIT, Cole Bemis).

## License

MIT
