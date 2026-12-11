#!/usr/bin/env python3
"""
organizer.py - core engine + command line for the file organizer.

The GUI (gui.py) imports this module; it also works on its own:

  python organizer.py --init-config                 # writes organizer_config.json
  python organizer.py --target ~/Downloads --dry-run
  python organizer.py --target ~/Downloads [--backup D:/backups]
  python organizer.py --target ~/Downloads --undo   # revert the last run

Category rule fields
  extensions   list of extensions, e.g. [".jpg", ".png"]
  destination  relative name  -> folder created inside the target
               absolute path  -> any pre-existing folder anywhere
  subfolders   none | extension | date | year | alpha
"""
import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

CONFIG_NAME = "organizer_config.json"
LOG_NAME = ".organizer_log.json"
SUBFOLDER_MODES = ("none", "extension", "date", "year", "alpha")
# Half-downloaded / temp files are never touched
PARTIAL_EXTS = {".crdownload", ".part", ".partial", ".tmp", ".download", ".opdownload", ".!ut"}

DEFAULT_CONFIG = {
    "target": None,
    "recursive": False,
    "skip_hidden": True,
    "on_conflict": "rename",  # rename | skip | overwrite
    # Folder names (skipped anywhere) or absolute paths (skipped exactly)
    "exclude_folders": ["node_modules", ".git"],
    "categories": {
        "Images": {
            "extensions": [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".heic", ".tiff", ".ico", ".raw"],
            "destination": "Images",
            "subfolders": "none",
        },
        "Videos": {
            "extensions": [".mp4", ".mkv", ".mov", ".avi", ".wmv", ".flv", ".webm", ".m4v"],
            "destination": "Videos",
            "subfolders": "none",
        },
        "Audio": {
            "extensions": [".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".mid", ".midi"],
            "destination": "Audio",
            "subfolders": "extension",
        },
        "Documents": {
            "extensions": [".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md", ".epub"],
            "destination": "Documents",
            "subfolders": "extension",
        },
        "Spreadsheets": {
            "extensions": [".xls", ".xlsx", ".csv", ".ods", ".tsv"],
            "destination": "Spreadsheets",
            "subfolders": "none",
        },
        "Presentations": {
            "extensions": [".ppt", ".pptx", ".odp", ".key"],
            "destination": "Presentations",
            "subfolders": "none",
        },
        "Archives": {
            "extensions": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"],
            "destination": "Archives",
            "subfolders": "none",
        },
        "Code": {
            "extensions": [".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".java", ".kt", ".dart",
                           ".php", ".c", ".cpp", ".cs", ".go", ".rs", ".json", ".xml", ".yml", ".yaml", ".sql", ".sh"],
            "destination": "Code",
            "subfolders": "extension",
        },
        "Installers": {
            "extensions": [".exe", ".msi", ".apk", ".dmg", ".deb", ".iso"],
            "destination": "Installers",
            "subfolders": "none",
        },
        "Music Projects": {
            "extensions": [".als", ".flp", ".logicx", ".ptx", ".rpp", ".adg", ".amxd", ".fxp", ".fxb"],
            "destination": "Music Projects",
            "subfolders": "extension",
        },
        "Fonts": {
            "extensions": [".ttf", ".otf", ".woff", ".woff2"],
            "destination": "Fonts",
            "subfolders": "none",
        },
    },
    # Files whose type isn't in any category. Set "enabled": false to leave them alone.
    "other": {"enabled": True, "destination": "Other", "subfolders": "extension"},
}


# ---------- helpers ----------

def load_config(path: Path) -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if not path.exists():
        return cfg
    with open(path, encoding="utf-8") as f:
        user = json.load(f)
    cfg.update({k: v for k, v in user.items() if k not in ("categories", "other")})
    if "categories" in user:
        cfg["categories"] = user["categories"]  # user list replaces defaults entirely
    if "other" in user:
        cfg["other"] = user["other"]
    return cfg


def build_ext_map(cfg):
    m = {}
    for name, rule in cfg["categories"].items():
        for ext in rule.get("extensions", []):
            ext = ext.lower()
            m[ext if ext.startswith(".") else "." + ext] = (name, rule)
    return m


def resolve_dest(target: Path, destination: str) -> Path:
    p = Path(destination).expanduser()
    return p if p.is_absolute() else target / p


def subfolder_for(mode: str, file: Path) -> str:
    ext = file.suffix.lower().lstrip(".") or "no_extension"
    if mode == "extension":
        return ext.upper()
    if mode == "date":
        return datetime.fromtimestamp(file.stat().st_mtime).strftime("%Y-%m")
    if mode == "year":
        return datetime.fromtimestamp(file.stat().st_mtime).strftime("%Y")
    if mode == "alpha":
        c = file.stem[:1].upper()
        return c if c.isalpha() else "#"
    return ""


def _norm(p) -> Path:
    return Path(os.path.normcase(str(p)))


def split_excludes(items):
    """-> (set of folder names, list of normalized absolute paths)"""
    names, paths = set(), []
    for ex in items or []:
        if not ex:
            continue
        p = Path(ex).expanduser()
        if p.is_absolute():
            paths.append(_norm(p))
        else:
            names.add(os.path.normcase(ex))
    return names, paths


def is_excluded(path: Path, target: Path, ex_names: set, ex_paths: list) -> bool:
    try:
        rel_parts = path.relative_to(target).parts
    except ValueError:
        rel_parts = (path.name,)
    if any(os.path.normcase(part) in ex_names for part in rel_parts):
        return True
    n = _norm(path)
    return any(ex == n or ex in n.parents for ex in ex_paths)


def unique_path(p: Path, taken=()) -> Path:
    if not p.exists() and p not in taken:
        return p
    i = 1
    while True:
        cand = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not cand.exists() and cand not in taken:
            return cand
        i += 1


def iter_files(target: Path, cfg: dict, protected: set):
    ex_names, ex_paths = split_excludes(cfg.get("exclude_folders"))
    recursive = cfg.get("recursive", False)
    skip_hidden = cfg.get("skip_hidden", True)
    stack = [target]
    while stack:
        folder = stack.pop()
        try:
            entries = list(folder.iterdir())
        except (PermissionError, FileNotFoundError):
            continue
        for e in entries:
            if skip_hidden and e.name.startswith("."):
                continue
            if is_excluded(e, target, ex_names, ex_paths):
                continue
            try:
                if e.is_dir():
                    if recursive and e not in protected and not e.is_symlink():
                        stack.append(e)
                elif e.is_file():
                    if e.name in (LOG_NAME, CONFIG_NAME):
                        continue
                    yield e
            except OSError:
                continue


# ---------- engine ----------

def plan_moves(target: Path, cfg: dict, settle: float = 0):
    """Work out what would move. Touches nothing.

    settle: ignore files modified in the last N seconds (still being written).
    Returns (moves, skipped) where moves = [(src, dst, category)].
    """
    target = Path(target)
    ext_map = build_ext_map(cfg)
    other = cfg.get("other", {})
    on_conflict = cfg.get("on_conflict", "rename")

    protected = set()
    for rule in list(cfg["categories"].values()) + [other]:
        if rule.get("destination"):
            protected.add(resolve_dest(target, rule["destination"]))

    now = time.time()
    moves, taken, skipped = [], set(), 0
    for f in iter_files(target, cfg, protected):
        if f.suffix.lower() in PARTIAL_EXTS:
            continue
        if settle:
            try:
                if now - f.stat().st_mtime < settle:
                    continue
            except OSError:
                continue

        hit = ext_map.get(f.suffix.lower())
        if hit:
            cat, rule = hit
        elif other.get("enabled", True) and other.get("destination"):
            cat, rule = "Other", other
        else:
            skipped += 1
            continue

        dest_dir = resolve_dest(target, rule["destination"])
        sub = subfolder_for(rule.get("subfolders", "none"), f)
        if sub:
            dest_dir = dest_dir / sub
        if f.parent == dest_dir:  # already in the right place
            continue

        dest = dest_dir / f.name
        if dest.exists() or dest in taken:
            if on_conflict == "skip":
                continue
            if on_conflict == "rename":
                dest = unique_path(dest, taken)
        taken.add(dest)
        moves.append((f, dest, cat))
    return moves, skipped


def _missing_ancestors(d: Path):
    out = []
    while not d.exists():
        out.append(d)
        if d.parent == d:
            break
        d = d.parent
    return out


def apply_moves(moves, target, backup_dir=None, overwrite=False, progress=None):
    """Perform the moves. Returns a run record (used for undo/history)."""
    target = Path(target)
    bdir = None
    if backup_dir:
        bdir = Path(backup_dir).expanduser() / f"{datetime.now():%Y-%m-%d_%H%M%S}_{target.name or 'root'}"
    done, errors, created = [], [], set()
    for i, (src, dst, _cat) in enumerate(moves, 1):
        try:
            if bdir:  # backup first; if it fails the file is NOT moved
                rel = src.relative_to(target) if target in src.parents else Path(src.name)
                b = bdir / rel
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, b)
            created.update(_missing_ancestors(dst.parent))
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                if overwrite:
                    dst.unlink()
                else:  # appeared since the plan was made - never clobber
                    dst = unique_path(dst)
            shutil.move(str(src), str(dst))
            done.append({"from": str(src), "to": str(dst)})
        except Exception as e:  # keep going, report at the end
            errors.append(f"{src.name}: {e}")
        if progress:
            progress(i, len(moves))
    return {
        "time": datetime.now().isoformat(timespec="seconds"),
        "target": str(target),
        "moves": done,
        "created": sorted(str(p) for p in created),
        "backup": str(bdir) if bdir and bdir.exists() else None,
        "errors": errors,
    }


def undo_run(rec):
    """Move files of a run record back. Returns (restored, missing)."""
    restored = missing = 0
    for m in reversed(rec.get("moves", [])):
        src, dst = Path(m["to"]), Path(m["from"])
        if not src.exists():
            missing += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(unique_path(dst)))
        restored += 1
    # remove folders this run created, deepest first, only if empty
    for d in sorted((Path(p) for p in rec.get("created", [])), key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()
        except OSError:
            pass
    return restored, missing


# ---------- command line ----------

def cli_organize(target: Path, cfg: dict, dry_run: bool, backup_dir=None):
    moves, skipped = plan_moves(target, cfg)
    if not moves:
        print("Nothing to move.")
        return
    for src, dst, cat in moves:
        rel = dst.relative_to(target) if target in dst.parents else dst
        print(f"  [{cat}] {src.name}  ->  {rel}")
    print(f"\n{'Would move' if dry_run else 'Moving'} {len(moves)} file(s)."
          + (f" {skipped} left uncategorized." if skipped else ""))
    if dry_run:
        print("Dry run only - nothing was changed. Remove --dry-run to apply.")
        return
    rec = apply_moves(moves, target, backup_dir, cfg.get("on_conflict") == "overwrite")
    for e in rec["errors"]:
        print("  ! " + e)
    with open(target / LOG_NAME, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=2)
    print(f"Moved {len(rec['moves'])} file(s)."
          + (f" Backup: {rec['backup']}" if rec["backup"] else "")
          + f"\nRevert with: --target \"{target}\" --undo")


def cli_undo(target: Path):
    log_path = target / LOG_NAME
    if not log_path.exists():
        print("No undo log found in that folder.")
        return
    with open(log_path, encoding="utf-8") as fh:
        rec = json.load(fh)
    restored, missing = undo_run(rec)
    log_path.unlink()
    print(f"Restored {restored} file(s)." + (f" {missing} were missing." if missing else ""))


def main():
    ap = argparse.ArgumentParser(description="Auto-categorize files by type.")
    ap.add_argument("--target", help="Folder to organize (overrides config)")
    ap.add_argument("--config", default=CONFIG_NAME, help=f"Config file (default: {CONFIG_NAME})")
    ap.add_argument("--exclude", nargs="*", default=[], help="Extra folders to skip (names or absolute paths)")
    ap.add_argument("--recursive", action="store_true", help="Also scan sub-folders")
    ap.add_argument("--backup", metavar="DIR", help="Copy files into DIR before moving them")
    ap.add_argument("--dry-run", action="store_true", help="Preview without moving anything")
    ap.add_argument("--undo", action="store_true", help="Revert the last run in the target folder")
    ap.add_argument("--init-config", action="store_true", help="Write a default config file and exit")
    args = ap.parse_args()

    cfg_path = Path(args.config)
    if args.init_config:
        if cfg_path.exists():
            print(f"{cfg_path} already exists - not overwriting.")
        else:
            cfg_path.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
            print(f"Wrote {cfg_path}. Edit it, then run the script.")
        return

    cfg = load_config(cfg_path)
    if args.recursive:
        cfg["recursive"] = True
    cfg["exclude_folders"] = list(cfg.get("exclude_folders", [])) + args.exclude

    t = args.target or cfg.get("target")
    if not t:
        sys.exit("No target folder. Use --target PATH or set \"target\" in the config.")
    target = Path(t).expanduser().resolve()
    if not target.is_dir():
        sys.exit(f"Not a folder: {target}")

    if args.undo:
        cli_undo(target)
    else:
        print(f"Organizing: {target}\n")
        cli_organize(target, cfg, args.dry_run, args.backup)


if __name__ == "__main__":
    main()
