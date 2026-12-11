#!/usr/bin/env python3
"""
gui.py - minimal GUI for organizer.py (tkinter, no third-party dependencies).

Only folders you add are ever scanned. While the window is open it re-checks
those folders every few seconds and tells you when new files are waiting.
Everything (folders, rules, settings, history) is remembered between runs.
"""
import copy
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

import organizer as org

APP = "FileOrganizer"

C = dict(
    bg="#000000", surface="#0a0a0a", raised="#111111", border="#262626", border_hi="#454545",
    text="#ededed", muted="#a1a1a1", dim="#707070", accent="#52a8ff", ok="#46a758",
    danger="#ff6166", sel="#1c1c1c",
)
F = {}


# ---------------------------------------------------------------- state ----

def data_dir() -> Path:
    override = os.environ.get("FILE_ORGANIZER_HOME")
    if override:
        p = Path(override)
    else:
        base = os.environ.get("APPDATA")
        p = Path(base) / APP if base else Path.home() / ".file_organizer"
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_state() -> dict:
    return {
        "folders": [],  # {"path", "recursive", "exclude": []}
        "categories": copy.deepcopy(org.DEFAULT_CONFIG["categories"]),
        "other": copy.deepcopy(org.DEFAULT_CONFIG["other"]),
        "on_conflict": "rename",
        "backup": {"enabled": True, "dir": str(data_dir() / "backups")},
        "interval": 10,
        "history": [],
        "geometry": None,
    }


def load_state() -> dict:
    st = default_state()
    path = data_dir() / "state.json"
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        for k, v in saved.items():
            if k == "backup" and isinstance(v, dict):
                st["backup"].update(v)
            elif k in st:
                st[k] = v
    except FileNotFoundError:
        pass
    except Exception:  # unreadable file: keep it aside, start fresh
        try:
            path.replace(path.with_suffix(".corrupt"))
        except OSError:
            pass
    return st


def save_state(st: dict):
    path = data_dir() / "state.json"
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, path)


def open_path(p):
    p = str(p)
    try:
        if sys.platform.startswith("win"):
            os.startfile(p)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", p])
        else:
            subprocess.Popen(["xdg-open", p])
    except Exception as e:
        messagebox.showerror(APP, f"Couldn't open {p}\n\n{e}")


def short_path(p: str, limit: int = 52) -> str:
    return p if len(p) <= limit else p[:16] + " … " + p[-(limit - 19):]


def pick_font(root, *names):
    have = set(tkfont.families(root))
    for n in names:
        if n in have:
            return n
    return "TkDefaultFont"


def dark_titlebar(win):
    """Windows 10/11 dark title bar. Silently does nothing elsewhere."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


# -------------------------------------------------------------- widgets ----

class Btn(tk.Label):
    KINDS = {
        "primary": dict(bg="#ededed", fg="#000000", edge="#ededed", hbg="#ffffff", hedge="#ffffff"),
        "secondary": dict(bg=C["bg"], fg=C["text"], edge=C["border"], hbg=C["raised"], hedge=C["border_hi"]),
        "ghost": dict(bg=C["bg"], fg=C["muted"], edge=C["bg"], hbg=C["raised"], hedge=C["raised"]),
        "danger": dict(bg=C["bg"], fg=C["danger"], edge=C["border"], hbg=C["raised"], hedge=C["danger"]),
    }

    def __init__(self, parent, text, command=None, kind="secondary", bg=None):
        self.k = dict(self.KINDS[kind])
        if bg and kind in ("secondary", "ghost", "danger"):
            self.k["bg"] = bg
            if kind == "ghost":
                self.k["edge"] = bg
        super().__init__(parent, text=text, font=F["ui"], bg=self.k["bg"], fg=self.k["fg"], padx=14, pady=5,
                         cursor="hand2", highlightthickness=1, highlightbackground=self.k["edge"],
                         highlightcolor=self.k["edge"])
        self.command, self.enabled = command, True
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonRelease-1>", self._click)

    def _enter(self, _):
        if self.enabled:
            self.config(bg=self.k["hbg"], highlightbackground=self.k["hedge"])

    def _leave(self, _):
        if self.enabled:
            self.config(bg=self.k["bg"], highlightbackground=self.k["edge"])

    def _click(self, e):
        if self.enabled and self.command and 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            self.command()

    def set_enabled(self, on: bool):
        self.enabled = on
        self.config(fg=self.k["fg"] if on else C["dim"], cursor="hand2" if on else "arrow",
                    bg=self.k["bg"], highlightbackground=self.k["edge"] if on else C["border"])

    def set_text(self, text):
        self.config(text=text)


class Toggle(tk.Canvas):
    def __init__(self, parent, value=False, command=None, bg=None):
        super().__init__(parent, width=38, height=22, bg=bg or C["bg"], highlightthickness=0, cursor="hand2")
        self.value, self.command = bool(value), command
        self.bind("<Button-1>", self._flip)
        self._draw()

    def _flip(self, _):
        self.value = not self.value
        self._draw()
        if self.command:
            self.command(self.value)

    def get(self):
        return self.value

    def _draw(self):
        self.delete("all")
        on = self.value
        track = "#ededed" if on else C["raised"]
        edge = "#ededed" if on else C["border_hi"]
        self.create_oval(1, 1, 21, 21, fill=track, outline=edge)
        self.create_oval(17, 1, 37, 21, fill=track, outline=edge)
        self.create_rectangle(11, 1, 27, 21, fill=track, outline=track)
        self.create_line(11, 1, 27, 1, fill=edge)
        self.create_line(11, 21, 27, 21, fill=edge)
        x = 27 if on else 11
        self.create_oval(x - 7, 4, x + 7, 18, fill="#000000" if on else C["muted"], outline="")


class Feather(tk.Canvas):
    """Feather glyph, redrawn from the Feather icon set (MIT, (c) Cole Bemis) on its 24x24 grid."""

    def __init__(self, parent, size=20, color="#ededed", bg=None):
        super().__init__(parent, width=size, height=size, bg=bg or C["bg"], highlightthickness=0)
        s = size / 24.0
        pts = []
        for i in range(0, 25):  # semicircle (16,8) r=6, from 45deg back round to -135deg
            a = math.radians(45 - i * 7.5)
            pts += [16 + 6 * math.cos(a), 8 + 6 * math.sin(a)]
        pts += [5, 10.5, 5, 19, 13.5, 19, pts[0], pts[1]]
        kw = dict(fill=color, width=max(1.5, 2 * s), capstyle="round", joinstyle="round")
        self.create_line(*[v * s for v in pts], **kw)
        self.create_line(16 * s, 8 * s, 2 * s, 22 * s, **kw)
        self.create_line(17.5 * s, 15 * s, 9 * s, 15 * s, **kw)


class Field(tk.Entry):
    def __init__(self, parent, **kw):
        super().__init__(parent, bg=C["surface"], fg=C["text"], insertbackground=C["text"], relief="flat",
                         highlightthickness=1, highlightbackground=C["border"], highlightcolor=C["border_hi"],
                         disabledbackground=C["surface"], disabledforeground=C["dim"],
                         readonlybackground=C["surface"], font=F["ui"], **kw)


def label(parent, text, kind="text", bg=None, **kw):
    fonts = {"text": ("ui", "text"), "bold": ("bold", "text"), "muted": ("ui", "muted"),
             "small": ("small", "muted"), "dim": ("small", "dim"), "title": ("title", "text")}
    f, col = fonts[kind]
    return tk.Label(parent, text=text, font=F[f], fg=C[col], bg=bg or C["bg"], anchor="w", **kw)


def hline(parent, bg=None):
    return tk.Frame(parent, height=1, bg=bg or C["border"])


def box(parent, **kw):
    return tk.Frame(parent, bg=C["surface"], highlightthickness=1, highlightbackground=C["border"], **kw)


def make_tree(parent, columns, widths, height=10):
    wrap = tk.Frame(parent, bg=C["surface"], highlightthickness=1, highlightbackground=C["border"])
    tree = ttk.Treeview(wrap, columns=[c[0] for c in columns], show="headings", height=height,
                        selectmode="extended")
    for (cid, title), w in zip(columns, widths):
        tree.heading(cid, text=title, anchor="w")
        tree.column(cid, width=w, anchor="w", stretch=(w >= 200))
    sb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)
    return wrap, tree


class Dialog(tk.Toplevel):
    def __init__(self, app, title, w, h, resizable=False):
        super().__init__(app)
        self.app = app
        self.configure(bg=C["bg"])
        self.title(title)
        self.transient(app)
        self.resizable(resizable, resizable)
        x = app.winfo_rootx() + max(0, (app.winfo_width() - w) // 2)
        y = app.winfo_rooty() + max(0, (app.winfo_height() - h) // 3)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(w if not resizable else 480, h if not resizable else 320)
        self.bind("<Escape>", lambda _e: self.destroy())
        dark_titlebar(self)
        self.update_idletasks()
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def footer(self):
        bar = tk.Frame(self, bg=C["bg"])
        bar.pack(side="bottom", fill="x")
        hline(bar).pack(fill="x")
        inner = tk.Frame(bar, bg=C["bg"])
        inner.pack(fill="x", padx=20, pady=12)
        return inner


class AskText(Dialog):
    def __init__(self, app, title, prompt, on_ok):
        super().__init__(app, title, 420, 170)
        self.on_ok = on_ok
        body = tk.Frame(self, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=20, pady=(20, 0))
        label(body, prompt, "muted").pack(anchor="w", pady=(0, 8))
        self.e = Field(body)
        self.e.pack(fill="x", ipady=5)
        self.e.focus_set()
        self.e.bind("<Return>", lambda _e: self.ok())
        f = self.footer()
        Btn(f, "Add", self.ok, "primary").pack(side="right")
        Btn(f, "Cancel", self.destroy).pack(side="right", padx=(0, 8))

    def ok(self):
        v = self.e.get().strip()
        if v:
            self.on_ok(v)
        self.destroy()


class Tab(tk.Frame):
    def __init__(self, parent, text, command):
        super().__init__(parent, bg=C["bg"])
        self.lbl = tk.Label(self, text=text, font=F["ui"], bg=C["bg"], fg=C["muted"], padx=12, pady=8, cursor="hand2")
        self.bar = tk.Frame(self, height=2, bg=C["bg"])
        self.lbl.pack()
        self.bar.pack(fill="x")
        self.lbl.bind("<Button-1>", lambda _e: command())
        self.lbl.bind("<Enter>", lambda _e: self.lbl.config(fg=C["text"]))
        self.lbl.bind("<Leave>", lambda _e: self.lbl.config(fg=C["text"] if self.active else C["muted"]))
        self.active = False

    def set_active(self, on):
        self.active = on
        self.lbl.config(fg=C["text"] if on else C["muted"])
        self.bar.config(bg="#ededed" if on else C["bg"])


# -------------------------------------------------------------- dialogs ----

HINTS = {
    "none": "Files go straight into the destination folder.",
    "extension": "One folder per extension, e.g.  Documents/PDF",
    "date": "One folder per month modified, e.g.  Documents/2026-12",
    "year": "One folder per year modified, e.g.  Documents/2026",
    "alpha": "One folder per first letter, e.g.  Documents/A",
}


class RuleDialog(Dialog):
    def __init__(self, app, name, rule, is_other, taken_names, on_save):
        super().__init__(app, "Edit rule" if (name or is_other) else "New category", 520, 470 if is_other else 500)
        self.is_other, self.on_save, self.orig, self.taken = is_other, on_save, name, taken_names
        rule = rule or {"extensions": [], "destination": "", "subfolders": "none"}
        body = tk.Frame(self, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=20, pady=(18, 0))

        if is_other:
            r = tk.Frame(body, bg=C["bg"])
            r.pack(fill="x", pady=(0, 14))
            tk.Frame(r, bg=C["bg"]).pack(side="right")
            self.enabled = Toggle(r, rule.get("enabled", True))
            self.enabled.pack(side="right")
            label(r, "Move files that match no category").pack(side="left")
        else:
            label(body, "Name", "small").pack(anchor="w")
            self.name = Field(body)
            self.name.insert(0, name or "")
            self.name.pack(fill="x", ipady=5, pady=(4, 12))
            label(body, "Extensions", "small").pack(anchor="w")
            self.exts = Field(body)
            self.exts.insert(0, " ".join(rule.get("extensions", [])))
            self.exts.pack(fill="x", ipady=5, pady=(4, 2))
            label(body, "Separate with spaces or commas, e.g.  .jpg .png .webp", "dim").pack(anchor="w", pady=(0, 12))

        label(body, "Destination folder", "small").pack(anchor="w")
        row = tk.Frame(body, bg=C["bg"])
        row.pack(fill="x", pady=(4, 2))
        self.dest = Field(row)
        self.dest.insert(0, rule.get("destination", ""))
        Btn(row, "Browse", self.browse).pack(side="right", padx=(8, 0))
        self.dest.pack(side="left", fill="x", expand=True, ipady=5)
        label(body, "A name creates that folder inside each watched folder. Browse to use an existing folder anywhere.",
              "dim", wraplength=470, justify="left").pack(anchor="w", pady=(0, 12))

        label(body, "Sub-folders", "small").pack(anchor="w")
        self.sub = ttk.Combobox(body, values=list(org.SUBFOLDER_MODES), state="readonly")
        self.sub.set(rule.get("subfolders", "none"))
        self.sub.pack(fill="x", pady=(4, 2), ipady=3)
        self.hint = label(body, "", "dim")
        self.hint.pack(anchor="w")
        self.sub.bind("<<ComboboxSelected>>", lambda _e: self.upd())
        self.upd()

        f = self.footer()
        Btn(f, "Save", self.save, "primary").pack(side="right")
        Btn(f, "Cancel", self.destroy).pack(side="right", padx=(0, 8))

    def upd(self):
        self.hint.config(text=HINTS.get(self.sub.get(), ""))

    def browse(self):
        d = filedialog.askdirectory(parent=self, title="Choose destination folder")
        if d:
            self.dest.delete(0, "end")
            self.dest.insert(0, str(Path(d)))

    def save(self):
        dest = self.dest.get().strip()
        if self.is_other and not self.enabled.get() and not dest:
            dest = "Other"
        if not dest:
            return messagebox.showwarning(APP, "Choose a destination folder.", parent=self)
        if not Path(dest).expanduser().is_absolute() and any(c in dest for c in '<>:"|?*'):
            return messagebox.showwarning(APP, 'Folder names can\'t contain  < > : " | ? *', parent=self)
        rule = {"destination": dest, "subfolders": self.sub.get()}
        if self.is_other:
            rule["enabled"] = self.enabled.get()
            self.on_save("__other__", rule)
        else:
            name = self.name.get().strip()
            if not name:
                return messagebox.showwarning(APP, "Give the category a name.", parent=self)
            if name != self.orig and name in self.taken:
                return messagebox.showwarning(APP, f"A category called \"{name}\" already exists.", parent=self)
            raw = self.exts.get().replace(",", " ").split()
            exts = []
            for x in raw:
                x = x.lower() if x.startswith(".") else "." + x.lower()
                if x != "." and x not in exts:
                    exts.append(x)
            if not exts:
                return messagebox.showwarning(APP, "Add at least one extension.", parent=self)
            rule["extensions"] = exts
            self.on_save(name, rule, self.orig)
        self.destroy()


class FolderDialog(Dialog):
    def __init__(self, app, folder, on_save):
        super().__init__(app, "Folder settings", 540, 520)
        self.folder, self.on_save = folder, on_save
        body = tk.Frame(self, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=20, pady=(18, 0))
        label(body, folder["path"], "bold", wraplength=490, justify="left").pack(anchor="w", pady=(0, 16))

        r = tk.Frame(body, bg=C["bg"])
        r.pack(fill="x")
        self.rec = Toggle(r, folder.get("recursive", False))
        self.rec.pack(side="right")
        left = tk.Frame(r, bg=C["bg"])
        left.pack(side="left", fill="x", expand=True)
        label(left, "Include sub-folders").pack(anchor="w")
        label(left, "Also sorts files inside existing sub-folders, pulling them out of where they are now.",
              "dim", wraplength=400, justify="left").pack(anchor="w")

        hline(body).pack(fill="x", pady=16)
        label(body, "Never scan these", "bold").pack(anchor="w")
        label(body, "A folder you pick is skipped exactly. A name (like node_modules) is skipped wherever it appears.",
              "dim", wraplength=490, justify="left").pack(anchor="w", pady=(2, 8))
        wrap = tk.Frame(body, bg=C["surface"], highlightthickness=1, highlightbackground=C["border"])
        wrap.pack(fill="both", expand=True)
        self.lb = tk.Listbox(wrap, bg=C["surface"], fg=C["text"], selectbackground=C["sel"], selectforeground=C["text"],
                             relief="flat", highlightthickness=0, font=F["ui"], activestyle="none")
        self.lb.pack(fill="both", expand=True, padx=8, pady=6)
        for x in folder.get("exclude", []):
            self.lb.insert("end", x)
        bar = tk.Frame(body, bg=C["bg"])
        bar.pack(fill="x", pady=(8, 0))
        Btn(bar, "Add folder…", self.add_folder).pack(side="left")
        Btn(bar, "Add name…", self.add_name).pack(side="left", padx=8)
        Btn(bar, "Remove", self.remove, "ghost").pack(side="left")

        f = self.footer()
        Btn(f, "Save", self.save, "primary").pack(side="right")
        Btn(f, "Cancel", self.destroy).pack(side="right", padx=(0, 8))

    def _add(self, v):
        if v not in self.lb.get(0, "end"):
            self.lb.insert("end", v)

    def add_folder(self):
        d = filedialog.askdirectory(parent=self, initialdir=self.folder["path"], title="Folder to skip")
        if d:
            self._add(str(Path(d)))

    def add_name(self):
        AskText(self.app, "Add name", "Folder name to skip anywhere", self._add)

    def remove(self):
        for i in reversed(self.lb.curselection()):
            self.lb.delete(i)

    def save(self):
        self.folder["recursive"] = self.rec.get()
        self.folder["exclude"] = list(self.lb.get(0, "end"))
        self.on_save()
        self.destroy()


class PreviewDialog(Dialog):
    def __init__(self, app, folder):
        super().__init__(app, "Review", 820, 580, resizable=True)
        self.folder, self.target = folder, Path(folder["path"])
        cfg = app.cfg_for(folder)
        self.overwrite = cfg["on_conflict"] == "overwrite"
        self.moves, self.skipped = org.plan_moves(self.target, cfg, settle=4)

        head = tk.Frame(self, bg=C["bg"])
        head.pack(fill="x", padx=20, pady=(18, 10))
        label(head, "Review", "title").pack(anchor="w")
        self.sub = label(head, "", "muted")
        self.sub.pack(anchor="w", pady=(2, 0))

        f = self.footer()
        self.go = Btn(f, "", self.run, "primary")
        self.go.pack(side="right")
        Btn(f, "Cancel", self.destroy).pack(side="right", padx=(0, 8))
        Btn(f, "Skip selected", self.skip_sel, "ghost").pack(side="left")
        self.bk = Toggle(f, app.S["backup"]["enabled"])
        self.bk.pack(side="left", padx=(16, 8))
        label(f, "Back up first", "muted").pack(side="left")

        wrap, self.tree = make_tree(self, [("file", "File"), ("cat", "Category"), ("dest", "Moves to")],
                                    [260, 130, 380], 14)
        wrap.pack(fill="both", expand=True, padx=20, pady=(0, 0))
        self.tree.bind("<Delete>", lambda _e: self.skip_sel())
        for i, (src, dst, cat) in enumerate(self.moves):
            self.tree.insert("", "end", iid=str(i), values=(self.rel(src), cat, self.rel(dst.parent) + os.sep))
        self.refresh()

    def rel(self, p):
        try:
            return str(Path(p).relative_to(self.target))
        except ValueError:
            return str(p)

    def refresh(self):
        n = len(self.tree.get_children())
        if self.moves:
            self.sub.config(text=f"{n} file(s) in {self.target.name or self.target}. "
                                 "Select rows and press Delete to leave them where they are.")
        else:
            self.sub.config(text="Nothing to organize here.")
        self.go.set_text(f"Organize {n} file{'s' if n != 1 else ''}")
        self.go.set_enabled(n > 0)

    def skip_sel(self):
        for iid in self.tree.selection():
            self.tree.delete(iid)
        self.refresh()

    def run(self):
        keep = [self.moves[int(i)] for i in self.tree.get_children()]
        if not keep:
            return
        backup = self.app.S["backup"]["dir"] if self.bk.get() else None
        self.go.set_enabled(False)
        self.go.set_text("Moving…")
        app, target, overwrite = self.app, self.target, self.overwrite

        def work():
            try:
                rec = org.apply_moves(keep, target, backup, overwrite)
            except Exception as e:  # e.g. backup folder unwritable
                rec = {"moves": [], "errors": [str(e)], "time": datetime.now().isoformat(timespec="seconds"),
                       "target": str(target), "created": [], "backup": None}
            app.q.put(lambda: app.finish_run(rec, self))

        threading.Thread(target=work, daemon=True).start()


# ------------------------------------------------------------------ app ----

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        try:
            if sys.platform.startswith("win"):
                import ctypes
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        sans = pick_font(self, "Geist", "Inter", "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue",
                         "DejaVu Sans")
        F.update(ui=(sans, 10), bold=(sans, 10, "bold"), small=(sans, 9), title=(sans, 14, "bold"))
        self.title(APP)
        self.configure(bg=C["bg"])
        self.S = load_state()
        self.q = queue.Queue()
        self.pending, self.dismissed = {}, {}
        self.scanning = False
        self._status_job = None

        self.geometry(self.S.get("geometry") or "900x640")
        self.minsize(760, 520)
        self.setup_style()
        dark_titlebar(self)
        self.build()
        self.show("folders")
        self.refresh_all()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self.pump)
        self.after(300, self.tick)

    # ---- plumbing
    def pump(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.after(100, self.pump)

    def save(self):
        try:
            save_state(self.S)
        except OSError as e:
            messagebox.showerror(APP, f"Couldn't save settings:\n{e}")

    def on_close(self):
        self.S["geometry"] = self.geometry()
        self.save()
        self.destroy()

    def setup_style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        st.configure("Treeview", background=C["surface"], fieldbackground=C["surface"], foreground=C["text"],
                     rowheight=32, borderwidth=0, font=F["ui"], relief="flat")
        st.map("Treeview", background=[("selected", C["sel"])], foreground=[("selected", C["text"])])
        st.configure("Treeview.Heading", background=C["bg"], foreground=C["muted"], relief="flat", borderwidth=0,
                     font=F["small"], padding=(8, 8))
        st.map("Treeview.Heading", background=[("active", C["bg"])])
        st.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
            "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})], "sticky": "ns"})])
        st.configure("Vertical.TScrollbar", background=C["border"], troughcolor=C["surface"], borderwidth=0,
                     relief="flat", width=8, bordercolor=C["surface"], lightcolor=C["border"], darkcolor=C["border"])
        st.map("Vertical.TScrollbar", background=[("active", C["border_hi"])])
        st.configure("TCombobox", fieldbackground=C["surface"], background=C["raised"], foreground=C["text"],
                     arrowcolor=C["muted"], bordercolor=C["border"], lightcolor=C["border"], darkcolor=C["border"],
                     selectbackground=C["surface"], selectforeground=C["text"], padding=4)
        st.map("TCombobox", fieldbackground=[("readonly", C["surface"])], foreground=[("readonly", C["text"])],
               bordercolor=[("focus", C["border_hi"])], background=[("active", C["raised"])])
        self.option_add("*TCombobox*Listbox.background", C["surface"])
        self.option_add("*TCombobox*Listbox.foreground", C["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", C["sel"])
        self.option_add("*TCombobox*Listbox.selectForeground", C["text"])
        self.option_add("*TCombobox*Listbox.font", F["ui"])

    # ---- layout
    def build(self):
        hdr = tk.Frame(self, bg=C["bg"])
        hdr.pack(fill="x")
        top = tk.Frame(hdr, bg=C["bg"])
        top.pack(fill="x", padx=24, pady=(16, 6))
        Feather(top, 20).pack(side="left")
        label(top, "Organizer", "bold").pack(side="left", padx=(8, 0))
        self.status = label(top, "", "small")
        self.status.pack(side="right")
        tabs = tk.Frame(hdr, bg=C["bg"])
        tabs.pack(fill="x", padx=18)
        self.tabs = {}
        for key, text in (("folders", "Folders"), ("rules", "Rules"), ("history", "History"), ("settings", "Settings")):
            t = Tab(tabs, text, lambda k=key: self.show(k))
            t.pack(side="left")
            self.tabs[key] = t
        hline(hdr).pack(fill="x")

        self.banner_host = tk.Frame(self, bg=C["bg"])
        self.banner_host.pack(fill="x")
        self.banner = None

        self.body = tk.Frame(self, bg=C["bg"])
        self.body.pack(fill="both", expand=True, padx=24)
        self.pages = {k: tk.Frame(self.body, bg=C["bg"]) for k in self.tabs}
        self.build_folders()
        self.build_rules()
        self.build_history()
        self.build_settings()

    def show(self, key):
        for k, p in self.pages.items():
            p.pack_forget()
            self.tabs[k].set_active(k == key)
        self.pages[key].pack(fill="both", expand=True)

    def set_status(self, text, ms=6000):
        self.status.config(text=text)
        if self._status_job:
            self.after_cancel(self._status_job)
        self._status_job = self.after(ms, lambda: self.status.config(text="")) if ms else None

    def heading(self, parent, title, sub, action=None):
        row = tk.Frame(parent, bg=C["bg"])
        row.pack(fill="x", pady=(22, 14))
        left = tk.Frame(row, bg=C["bg"])
        left.pack(side="left")
        label(left, title, "title").pack(anchor="w")
        label(left, sub, "muted").pack(anchor="w", pady=(2, 0))
        if action:
            Btn(row, action[0], action[1], "primary").pack(side="right", anchor="n")
        return row

    # ---- Folders
    def build_folders(self):
        p = self.pages["folders"]
        self.heading(p, "Watched folders", "Only folders you add here are ever scanned.",
                     ("Add folder", self.add_folder))
        self.folder_list = tk.Frame(p, bg=C["bg"])
        self.folder_list.pack(fill="both", expand=True)

    def refresh_folders(self):
        for w in self.folder_list.winfo_children():
            w.destroy()
        folders = self.S["folders"]
        if not folders:
            e = box(self.folder_list)
            e.pack(fill="x")
            label(e, "No folders yet", "bold", bg=C["surface"]).pack(anchor="w", padx=20, pady=(20, 2))
            label(e, "Add Downloads, Desktop or any folder you want kept tidy. Nothing else is touched.", "muted",
                  bg=C["surface"]).pack(anchor="w", padx=20, pady=(0, 20))
            return
        for f in folders:
            path = f["path"]
            n = len(self.pending.get(path) or ())
            missing = not Path(path).is_dir()
            row = box(self.folder_list)
            row.pack(fill="x", pady=(0, 8))
            inner = tk.Frame(row, bg=C["surface"])
            inner.pack(fill="x", padx=16, pady=12)
            right = tk.Frame(inner, bg=C["surface"])
            right.pack(side="right")
            Btn(right, "Remove", lambda f=f: self.remove_folder(f), "ghost", bg=C["surface"]).pack(side="right")
            Btn(right, "Settings", lambda f=f: self.folder_settings(f), "secondary", bg=C["surface"]).pack(
                side="right", padx=8)
            rv = Btn(right, "Review", lambda f=f: self.review(f), "primary" if n else "secondary",
                     bg=C["surface"])
            rv.pack(side="right")
            if missing:
                rv.set_enabled(False)
            left = tk.Frame(inner, bg=C["surface"])
            left.pack(side="left", fill="x", expand=True)
            label(left, short_path(path), "bold", bg=C["surface"]).pack(anchor="w")
            if missing:
                txt, col = "Folder not found", C["danger"]
            elif path not in self.pending:
                txt, col = "Checking…", C["dim"]
            elif n:
                txt, col = f"{n} file{'s' if n != 1 else ''} waiting", C["accent"]
            else:
                txt, col = "All sorted", C["ok"]
            meta = []
            if f.get("recursive"):
                meta.append("includes sub-folders")
            if f.get("exclude"):
                meta.append(f"{len(f['exclude'])} excluded")
            line = tk.Frame(left, bg=C["surface"])
            line.pack(anchor="w", pady=(3, 0))
            tk.Label(line, text=txt, font=F["small"], fg=col, bg=C["surface"]).pack(side="left")
            if meta:
                tk.Label(line, text="  ·  " + "  ·  ".join(meta), font=F["small"], fg=C["dim"],
                         bg=C["surface"]).pack(side="left")

    def add_folder(self):
        d = filedialog.askdirectory(parent=self, title="Choose a folder to keep organized")
        if not d:
            return
        p = Path(d).resolve()
        if p.parent == p:
            return messagebox.showwarning(APP, "That's a whole drive. Pick a specific folder like Downloads so "
                                               "scans stay fast and safe.")
        sp = str(p)
        if any(os.path.normcase(f["path"]) == os.path.normcase(sp) for f in self.S["folders"]):
            return self.set_status("Already watching that folder")
        self.S["folders"].append({"path": sp, "recursive": False, "exclude": []})
        self.save()
        self.refresh_folders()
        self.scan()

    def remove_folder(self, f):
        if messagebox.askyesno(APP, f"Stop watching this folder?\n\n{f['path']}\n\nYour files are not touched.",
                               parent=self):
            self.S["folders"].remove(f)
            self.pending.pop(f["path"], None)
            self.save()
            self.refresh_folders()
            self.update_banner()

    def folder_settings(self, f):
        def done():
            self.save()
            self.pending.pop(f["path"], None)
            self.refresh_folders()
            self.scan()

        FolderDialog(self, f, done)

    def review(self, f):
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            PreviewDialog(self, f)
        finally:
            self.config(cursor="")

    # ---- Rules
    def build_rules(self):
        p = self.pages["rules"]
        self.heading(p, "Rules", "Which file types go where. Applies to every watched folder.",
                     ("Add category", lambda: self.edit_rule(None)))
        bar = tk.Frame(p, bg=C["bg"])
        bar.pack(side="bottom", fill="x", pady=14)
        Btn(bar, "Edit", lambda: self.edit_rule(self.sel_rule())).pack(side="left")
        Btn(bar, "Delete", self.delete_rule, "ghost").pack(side="left", padx=8)
        Btn(bar, "Reset to defaults", self.reset_rules, "ghost").pack(side="right")
        wrap, self.rule_tree = make_tree(
            p, [("name", "Category"), ("exts", "Extensions"), ("dest", "Destination"), ("sub", "Sub-folders")],
            [140, 300, 170, 100], 5)
        wrap.pack(fill="both", expand=True)
        self.rule_tree.bind("<Double-1>", lambda _e: self.edit_rule(self.sel_rule()))

    def refresh_rules(self):
        t = self.rule_tree
        t.delete(*t.get_children())
        for name, r in self.S["categories"].items():
            t.insert("", "end", iid=name, values=(name, " ".join(r.get("extensions", [])), r["destination"],
                                                  r.get("subfolders", "none")))
        o = self.S["other"]
        t.insert("", "end", iid="__other__", values=(
            "Everything else", "any other type" if o.get("enabled", True) else "off — left alone",
            o.get("destination", ""), o.get("subfolders", "none")))

    def sel_rule(self):
        s = self.rule_tree.selection()
        return s[0] if s else None

    def edit_rule(self, name):
        is_other = name == "__other__"
        rule = self.S["other"] if is_other else self.S["categories"].get(name)
        RuleDialog(self, name if not is_other else None, rule, is_other, set(self.S["categories"]), self.save_rule)

    def save_rule(self, name, rule, orig=None):
        if name == "__other__":
            self.S["other"] = rule
        else:
            cats = self.S["categories"]
            if orig and orig != name:  # rename keeps position
                cats = {(name if k == orig else k): (rule if k == orig else v) for k, v in cats.items()}
                self.S["categories"] = cats
            else:
                cats[name] = rule
        self.save()
        self.refresh_rules()
        self.scan()

    def delete_rule(self):
        n = self.sel_rule()
        if not n or n == "__other__":
            return self.set_status("Select a category to delete (turn off “Everything else” by editing it)")
        if messagebox.askyesno(APP, f"Delete the “{n}” category?\nIts files will fall under “Everything else”.",
                               parent=self):
            self.S["categories"].pop(n, None)
            self.save()
            self.refresh_rules()
            self.scan()

    def reset_rules(self):
        if messagebox.askyesno(APP, "Replace all rules with the defaults?", parent=self):
            d = default_state()
            self.S["categories"], self.S["other"] = d["categories"], d["other"]
            self.save()
            self.refresh_rules()
            self.scan()

    # ---- History
    def build_history(self):
        p = self.pages["history"]
        self.heading(p, "History", "Every run is logged here so you can put things back.")
        bar = tk.Frame(p, bg=C["bg"])
        bar.pack(side="bottom", fill="x", pady=14)
        Btn(bar, "Undo selected run", self.undo_selected).pack(side="left")
        Btn(bar, "Open backup", self.open_backup, "ghost").pack(side="left", padx=8)
        wrap, self.hist_tree = make_tree(
            p, [("time", "When"), ("folder", "Folder"), ("files", "Files"), ("backup", "Backup")],
            [140, 300, 60, 240], 5)
        wrap.pack(fill="both", expand=True)

    def refresh_history(self):
        t = self.hist_tree
        t.delete(*t.get_children())
        for i, r in enumerate(self.S["history"]):
            when = r["time"].replace("T", "  ")[:17]
            t.insert("", "end", iid=str(i), values=(when, r["target"], len(r["moves"]), r.get("backup") or "—"))

    def sel_run(self):
        s = self.hist_tree.selection()
        return int(s[0]) if s else None

    def undo_selected(self):
        i = self.sel_run()
        if i is None:
            return self.set_status("Select a run first")
        rec = self.S["history"][i]
        if not messagebox.askyesno(APP, f"Move {len(rec['moves'])} file(s) back to where they were?", parent=self):
            return

        def work():
            res = org.undo_run(rec)
            self.q.put(lambda: self.after_undo(rec, res))

        threading.Thread(target=work, daemon=True).start()

    def after_undo(self, rec, res):
        restored, missing = res
        if rec in self.S["history"]:
            self.S["history"].remove(rec)
        self.save()
        self.refresh_history()
        self.set_status(f"Restored {restored} file{'s' if restored != 1 else ''}"
                        + (f" ({missing} no longer there)" if missing else ""))
        self.scan()

    def open_backup(self):
        i = self.sel_run()
        b = self.S["history"][i].get("backup") if i is not None else None
        if b and Path(b).exists():
            open_path(b)
        else:
            self.set_status("That run has no backup")

    # ---- Settings
    def build_settings(self):
        p = self.pages["settings"]
        self.heading(p, "Settings", "Saved automatically.")
        self.setting_widgets = {}

        def row(title, desc):
            r = tk.Frame(p, bg=C["bg"])
            r.pack(fill="x", pady=10)
            right = tk.Frame(r, bg=C["bg"])
            right.pack(side="right")
            left = tk.Frame(r, bg=C["bg"])
            left.pack(side="left", fill="x", expand=True)
            label(left, title).pack(anchor="w")
            label(left, desc, "dim", wraplength=430, justify="left").pack(anchor="w")
            hline(p).pack(fill="x")
            return right

        r = row("Back up before organizing", "Copies each file to the backup folder first. Uses extra disk space.")
        Toggle(r, self.S["backup"]["enabled"], self.set_backup_enabled).pack()

        r = row("Backup folder", "Where backup copies are kept.")
        self.bk_entry = Field(r, width=34)
        self.bk_entry.insert(0, self.S["backup"]["dir"])
        self.bk_entry.config(state="readonly")
        self.bk_entry.pack(side="left", ipady=4)
        Btn(r, "Change", self.change_backup_dir).pack(side="left", padx=(8, 0))
        Btn(r, "Open", lambda: (Path(self.S["backup"]["dir"]).mkdir(parents=True, exist_ok=True),
                                open_path(self.S["backup"]["dir"])), "ghost").pack(side="left")

        r = row("Check for new files every", "Seconds between background checks while the app is open.")
        self.interval = tk.Spinbox(r, from_=5, to=600, width=5, bg=C["surface"], fg=C["text"], relief="flat",
                                   insertbackground=C["text"], buttonbackground=C["raised"], font=F["ui"],
                                   highlightthickness=1, highlightbackground=C["border"],
                                   highlightcolor=C["border_hi"], command=self.set_interval)
        self.interval.delete(0, "end")
        self.interval.insert(0, str(self.S["interval"]))
        self.interval.pack(ipady=4)
        self.interval.bind("<FocusOut>", lambda _e: self.set_interval())
        self.interval.bind("<Return>", lambda _e: self.set_interval())

        r = row("If a file with that name already exists", "Applies when a file is moved into a folder.")
        self.conflict_map = {"Keep both (rename)": "rename", "Skip the file": "skip", "Overwrite": "overwrite"}
        self.conflict = ttk.Combobox(r, values=list(self.conflict_map), state="readonly", width=20)
        self.conflict.set(next(k for k, v in self.conflict_map.items() if v == self.S["on_conflict"]))
        self.conflict.pack(ipady=3)
        self.conflict.bind("<<ComboboxSelected>>", self.set_conflict)

        r = row("App data", "Rules, folders and history live here.")
        Btn(r, "Open", lambda: open_path(data_dir()), "ghost").pack()

    def set_backup_enabled(self, v):
        self.S["backup"]["enabled"] = v
        self.save()

    def change_backup_dir(self):
        d = filedialog.askdirectory(parent=self, title="Backup folder", initialdir=self.S["backup"]["dir"])
        if d:
            self.S["backup"]["dir"] = str(Path(d))
            self.bk_entry.config(state="normal")
            self.bk_entry.delete(0, "end")
            self.bk_entry.insert(0, self.S["backup"]["dir"])
            self.bk_entry.config(state="readonly")
            self.save()
            self.scan()

    def set_interval(self):
        try:
            v = max(5, min(600, int(self.interval.get())))
        except ValueError:
            v = self.S["interval"]
        self.interval.delete(0, "end")
        self.interval.insert(0, str(v))
        self.S["interval"] = v
        self.save()

    def set_conflict(self, _e=None):
        self.S["on_conflict"] = self.conflict_map[self.conflict.get()]
        self.save()
        self.scan()

    # ---- scanning / notifications
    def cfg_for(self, f):
        excl = list(f.get("exclude", []))
        excl.append(self.S["backup"]["dir"])  # never re-sort our own backups
        return {"categories": copy.deepcopy(self.S["categories"]), "other": copy.deepcopy(self.S["other"]),
                "on_conflict": self.S["on_conflict"], "recursive": f.get("recursive", False),
                "skip_hidden": True, "exclude_folders": excl}

    def tick(self):
        self.scan()
        self.after(int(self.S["interval"]) * 1000, self.tick)

    def scan(self):
        if self.scanning or not self.S["folders"]:
            return
        jobs = [(f["path"], self.cfg_for(f)) for f in self.S["folders"]]
        self.scanning = True

        def work():
            res = {}
            for path, cfg in jobs:
                p = Path(path)
                if not p.is_dir():
                    res[path] = set()
                    continue
                try:
                    moves, _ = org.plan_moves(p, cfg, settle=4)
                    res[path] = {str(m[0]) for m in moves}
                except Exception:
                    res[path] = set()
            self.q.put(lambda: self.on_scan(res))

        threading.Thread(target=work, daemon=True).start()

    def on_scan(self, res):
        self.scanning = False
        self.pending = res
        for path in list(self.dismissed):  # forget dismissals for files that are gone
            self.dismissed[path] &= res.get(path, set())
        self.refresh_folders()
        self.update_banner()

    def new_counts(self):
        out = {}
        for path, files in self.pending.items():
            new = files - self.dismissed.get(path, set())
            if new:
                out[path] = len(new)
        return out

    def update_banner(self):
        total_all = sum(len(v) for v in self.pending.values())
        self.title(f"{APP} ({total_all})" if total_all else APP)
        new = self.new_counts()
        if self.banner:
            self.banner.destroy()
            self.banner = None
        if not new:
            return
        total = sum(new.values())
        where = (Path(next(iter(new))).name or next(iter(new))) if len(new) == 1 else f"{len(new)} folders"
        b = tk.Frame(self.banner_host, bg=C["raised"], highlightthickness=1, highlightbackground=C["border"])
        b.pack(fill="x", padx=24, pady=(14, 0))
        inner = tk.Frame(b, bg=C["raised"])
        inner.pack(fill="x", padx=16, pady=10)
        tk.Label(inner, text="●", fg=C["accent"], bg=C["raised"], font=F["small"]).pack(side="left")
        tk.Label(inner, text=f"  {total} new file{'s' if total != 1 else ''} in {where}. Organize now?",
                 font=F["ui"], fg=C["text"], bg=C["raised"]).pack(side="left")
        Btn(inner, "Dismiss", self.dismiss, "ghost", bg=C["raised"]).pack(side="right")
        Btn(inner, "Review", lambda: self.review_new(new), "primary").pack(side="right", padx=8)
        self.banner = b

    def dismiss(self):
        for path, files in self.pending.items():
            self.dismissed[path] = set(files)
        self.update_banner()

    def review_new(self, new):
        if len(new) == 1:
            path = next(iter(new))
            f = next((x for x in self.S["folders"] if x["path"] == path), None)
            if f:
                return self.review(f)
        self.show("folders")

    def finish_run(self, rec, dlg):
        if dlg.winfo_exists():
            dlg.destroy()
        if rec["moves"]:
            self.S["history"].insert(0, rec)
            del self.S["history"][30:]
            self.save()
            self.refresh_history()
        n = len(rec["moves"])
        self.set_status(f"Moved {n} file{'s' if n != 1 else ''}")
        if rec["errors"]:
            shown = "\n".join(rec["errors"][:8]) + (f"\n…and {len(rec['errors']) - 8} more" if len(rec["errors"]) > 8 else "")
            messagebox.showwarning(APP, f"{len(rec['errors'])} file(s) were not moved:\n\n{shown}", parent=self)
        self.scan()

    def refresh_all(self):
        self.refresh_folders()
        self.refresh_rules()
        self.refresh_history()


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
