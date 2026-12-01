"""
GitHub Transfer Tool V9 — UI Prototype
Standalone Tkinter prototype. Uses sample data only.
Does NOT import, modify, or connect to the original V8 engine.
Python 3.x; standard library only.
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import datetime

from engine_v9.desktop_application_factory import create_default_v9_application
from engine_v9.desktop_bootstrap import AsyncDesktopBootstrap
from engine_v9.tkinter_root_adapter import TkinterRootLifecycleAdapter

APP_TITLE = "GitHub Transfer Tool — Prototype"
VERSION = "V9 UI Prototype"

SAMPLE_REPOS = [
    {"name": "mandarin_app", "owner": "RuslanAlimuddin", "branch": "main", "private": False, "updated": "Hari ini"},
    {"name": "kalkulator_material", "owner": "RuslanAlimuddin", "branch": "pengembangan-mesin-hitung", "private": False, "updated": "Kemarin"},
    {"name": "budaya", "owner": "RuslanAlimuddin", "branch": "main", "private": False, "updated": "2 hari lalu"},
    {"name": "GitHub_Transfer_Tool", "owner": "RuslanAlimuddin", "branch": "main", "private": False, "updated": "Hari ini"},
]
SAMPLE_FILES = [
    ("📁", "docs", "Folder", "—", "Hari ini"),
    ("📁", "src", "Folder", "—", "Kemarin"),
    ("📄", "README.md", "Markdown", "4 KB", "Hari ini"),
    ("📄", "engine.py", "Python", "28 KB", "Kemarin"),
    ("📄", "config.json", "JSON", "2 KB", "3 hari lalu"),
    ("📄", "requirements.txt", "Text", "1 KB", "3 hari lalu"),
]

class TransferToolPrototype:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1420x880")
        self.root.minsize(1120, 720)
        self.theme = "dark"
        self.skin = "modern_dark"
        self.skin_return_page = "Dashboard"
        self.current_page = "Dashboard"
        self.file_mode = "dual"
        self.selected_repo = tk.StringVar(value="mandarin_app")
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Mode prototipe — belum terhubung ke GitHub")
        self._build_style()
        self._build_shell()
        self.show_page("Dashboard")

    def set_lifecycle_status(self, message):
        """Update the existing status bar; callers must be on the Tk main thread."""
        self.status_var.set(message)

    def palette(self):
        palettes = {
            "modern_dark": {
                "bg": "#0d1628", "panel": "#142238", "panel2": "#1b2d48",
                "surface": "#263b5a", "text": "#edf4ff", "muted": "#9aacc5",
                "border": "#304766", "accent": "#3295f5", "accent_hover": "#1878d4",
                "green": "#32c48d", "red": "#ed6878", "yellow": "#e8b85c",
                "input": "#0b1424", "selected": "#214c78"
            },
            "winamp_classic": {
                "bg": "#090b0d", "panel": "#171b1d", "panel2": "#292f31",
                "surface": "#3b4445", "text": "#e6eceb", "muted": "#a6b2ae",
                "border": "#697574", "accent": "#b4d93c", "accent_hover": "#d1f45b",
                "green": "#8bd33f", "red": "#e35c51", "yellow": "#e5c34f",
                "input": "#080b0c", "selected": "#34452a"
            },
            "cyber_neon": {
                "bg": "#090817", "panel": "#15112b", "panel2": "#21183d",
                "surface": "#302052", "text": "#f5efff", "muted": "#b6a6d8",
                "border": "#6542a0", "accent": "#ed42df", "accent_hover": "#ff72ed",
                "green": "#43f5c1", "red": "#ff557f", "yellow": "#f7ce58",
                "input": "#0c0a1c", "selected": "#44245f"
            }
        }
        selected = dict(palettes.get(self.skin, palettes["modern_dark"]))
        if self.theme == "light":
            selected.update({
                "bg": "#edf2f8", "panel": "#ffffff", "panel2": "#e2eaf4",
                "surface": "#d8e2ef", "text": "#172338", "muted": "#52647b",
                "border": "#b8c8dc", "input": "#ffffff", "selected": "#c9def5"
            })
        return selected

    def _build_style(self):
        p = self.palette()
        self.root.configure(bg=p["bg"])
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background=p["panel"], foreground=p["text"],
                        fieldbackground=p["panel"], rowheight=32, borderwidth=0)
        style.configure("Treeview.Heading", background=p["panel2"], foreground=p["muted"],
                        font=("Segoe UI", 9, "bold"), relief="flat")
        style.map("Treeview", background=[("selected", p["selected"])],
                  foreground=[("selected", p["text"])])
        style.configure("TCombobox", fieldbackground=p["input"], background=p["panel2"],
                        foreground=p["text"], arrowcolor=p["text"])
        style.configure("TProgressbar", troughcolor=p["surface"], background=p["accent"])

    def _clear(self, widget):
        for child in widget.winfo_children():
            child.destroy()

    def _build_shell(self):
        # Buang shell lama saat skin/tema diganti agar tidak menumpuk.
        if hasattr(self, "shell") and self.shell.winfo_exists():
            self.shell.destroy()
        p = self.palette()
        self.shell = tk.Frame(self.root, bg=p["bg"])
        self.shell.pack(fill="both", expand=True)

        # Header tiap skin memiliki karakter visual berbeda.
        header_height = 48 if self.skin == "winamp_classic" else (66 if self.skin == "cyber_neon" else 76)
        self.header = tk.Frame(self.shell, bg=p["panel"], height=header_height,
                               highlightbackground=p["border"], highlightthickness=1)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)

        brand = tk.Frame(self.header, bg=p["panel"])
        brand.pack(side="left", padx=16 if self.skin == "winamp_classic" else 22)
        brand_text = "▣" if self.skin == "winamp_classic" else ("✦" if self.skin == "cyber_neon" else "◈")
        brand_font = 20 if self.skin == "winamp_classic" else 25
        tk.Label(brand, text=brand_text, font=("Segoe UI", brand_font, "bold"),
                 bg=p["panel"], fg=p["accent"]).pack(side="left", padx=(0, 10))
        titles = tk.Frame(brand, bg=p["panel"])
        titles.pack(side="left")
        title_font = 12 if self.skin == "winamp_classic" else 15
        tk.Label(titles, text="GitHub Transfer Tool V9", font=("Segoe UI", title_font, "bold"),
                 bg=p["panel"], fg=p["text"]).pack(anchor="w")
        subtitle = {
            "modern_dark": "REPOSITORY MANAGEMENT WORKSPACE",
            "winamp_classic": "CLASSIC FILE & REPOSITORY CONTROL",
            "cyber_neon": "NEON COMMAND CENTER  /  REPOSITORY SYSTEM"
        }[self.skin]
        tk.Label(titles, text=subtitle, font=("Segoe UI", 7, "bold"),
                 bg=p["panel"], fg=p["muted"]).pack(anchor="w")

        self.search_entry = tk.Entry(self.header, textvariable=self.search_var,
                                     font=("Segoe UI", 9), relief="flat",
                                     bg=p["input"], fg=p["text"], insertbackground=p["text"])
        self.search_entry.pack(side="left", fill="x", expand=True, padx=18, ipady=7)
        self.search_entry.insert(0, "Cari repository, file, folder, atau aktivitas...")
        self.search_entry.bind("<FocusIn>", self._search_focus)
        self.search_entry.bind("<Return>", lambda e: self.show_page("Search Center"))
        self._header_button("◈ Skin Manager", self.open_skin_manager).pack(side="right", padx=8)
        self._header_button("☼ Tema", self.toggle_theme).pack(side="right", padx=5)

        if self.skin == "winamp_classic":
            menu = tk.Frame(self.shell, bg=p["panel2"], height=27,
                            highlightbackground=p["border"], highlightthickness=1)
            menu.pack(fill="x")
            menu.pack_propagate(False)
            for label in ("File", "View", "Repository", "Tools", "Help"):
                tk.Label(menu, text=label, bg=p["panel2"], fg=p["text"],
                         font=("Segoe UI", 8, "bold")).pack(side="left", padx=12, pady=5)

        self.body = tk.Frame(self.shell, bg=p["bg"])
        self.body.pack(fill="both", expand=True)

        if self.skin == "cyber_neon":
            # Cyber Neon memakai navigasi horizontal, bukan sidebar.
            self._build_top_navigation(self.body)
            self.content = tk.Frame(self.body, bg=p["bg"])
            self.content.pack(fill="both", expand=True)
        else:
            side_width = 190 if self.skin == "winamp_classic" else 238
            self.sidebar = tk.Frame(self.body, bg=p["panel"], width=side_width,
                                    highlightbackground=p["border"], highlightthickness=1)
            self.sidebar.pack(side="left", fill="y")
            self.sidebar.pack_propagate(False)
            self.content = tk.Frame(self.body, bg=p["bg"])
            self.content.pack(side="left", fill="both", expand=True)
            self._build_sidebar()

        self.statusbar = tk.Frame(self.shell, bg=p["panel2"], height=30,
                                  highlightbackground=p["border"], highlightthickness=1)
        self.statusbar.pack(fill="x")
        self.statusbar.pack_propagate(False)
        tk.Label(self.statusbar, textvariable=self.status_var, bg=p["panel2"],
                 fg=p["muted"], font=("Segoe UI", 8)).pack(side="left", padx=16, pady=6)
        tk.Label(self.statusbar, text=f"{self.skin.replace('_', ' ').title()}  •  {VERSION}  •  Data contoh",
                 bg=p["panel2"], fg=p["muted"], font=("Segoe UI", 8)).pack(side="right", padx=16)

    def _build_top_navigation(self, parent):
        p = self.palette()
        nav = tk.Frame(parent, bg=p["panel2"], height=43,
                       highlightbackground=p["border"], highlightthickness=1)
        nav.pack(fill="x")
        nav.pack_propagate(False)
        self.nav_buttons = {}
        items = [
            ("Dashboard", "⌂", "Home"), ("Repository Manager", "▣", "Repos"),
            ("File Manager", "▤", "Files"), ("Transfer Center", "⇄", "Transfer"),
            ("Branch Manager", "⑂", "Branches"), ("Backup Center", "▧", "Backup"),
            ("Comparison Center", "⇆", "Compare"), ("Search Center", "⌕", "Search"),
            ("Activity History", "◷", "History"), ("Security Center", "⬡", "Security"),
            ("Settings", "⚙", "Settings")
        ]
        for name, icon, label in items:
            button = tk.Button(nav, text=f"{icon} {label}",
                               command=lambda n=name: self.show_page(n),
                               relief="flat", bd=0, padx=8, pady=9,
                               bg=p["panel2"], fg=p["text"],
                               activebackground=p["selected"], activeforeground=p["text"],
                               font=("Segoe UI", 8, "bold"), cursor="hand2")
            button.pack(side="left", padx=1)
            self.nav_buttons[name] = button

    def _header_button(self, text, command):
        p = self.palette()
        return tk.Button(self.header, text=text, command=command, relief="flat",
                         bd=0, padx=12, pady=9, bg=p["panel2"], fg=p["text"],
                         activebackground=p["surface"], activeforeground=p["text"],
                         font=("Segoe UI", 9, "bold"), cursor="hand2")

    def _build_sidebar(self):
        p = self.palette()
        self._clear(self.sidebar)
        tk.Label(self.sidebar, text="WORKSPACE", bg=p["panel"], fg=p["muted"],
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=20, pady=(22, 10))
        groups = [
            ("UTAMA", [("▦", "Dashboard")]),
            ("PENGELOLAAN", [("▣", "Repository Manager"), ("▤", "File Manager"),
                             ("⇄", "Transfer Center"), ("⑂", "Branch Manager")]),
            ("ALAT", [("▧", "Backup Center"), ("⇆", "Comparison Center"),
                      ("⌕", "Search Center")]),
            ("PENGAWASAN", [("◷", "Activity History"), ("⬡", "Security Center")]),
            ("APLIKASI", [("⚙", "Settings")]),
        ]
        self.nav_buttons = {}
        for group, items in groups:
            tk.Label(self.sidebar, text=group, bg=p["panel"], fg=p["muted"],
                     font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=20, pady=(14, 5))
            for icon, name in items:
                b = tk.Button(self.sidebar, text=f"  {icon}    {name}", anchor="w",
                              command=lambda n=name: self.show_page(n), relief="flat",
                              bd=0, padx=14, pady=10, bg=p["panel"], fg=p["text"],
                              activebackground=p["surface"], activeforeground=p["text"],
                              font=("Segoe UI", 9), cursor="hand2")
                b.pack(fill="x", padx=9, pady=1)
                self.nav_buttons[name] = b
        tk.Frame(self.sidebar, bg=p["border"], height=1).pack(fill="x", padx=16, pady=18)
        tk.Label(self.sidebar, text="KONEKSI GITHUB", bg=p["panel"], fg=p["muted"],
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=20)
        tk.Label(self.sidebar, text="●  Belum terhubung", bg=p["panel"], fg=p["yellow"],
                 font=("Segoe UI", 9)).pack(anchor="w", padx=20, pady=8)

    def _search_focus(self, event):
        if self.search_entry.get().strip() == "Cari repository, file, folder, atau aktivitas...":
            self.search_entry.delete(0, "end")

    def toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self._build_style()
        self._build_shell()
        self.show_page(self.current_page)

    def open_skin_manager(self):
        self.skin_return_page = self.current_page
        self.show_page("Skin Manager")

    def apply_skin(self, skin_id):
        if skin_id not in ("modern_dark", "winamp_classic", "cyber_neon"):
            return
        self.skin = skin_id
        self.theme = "dark"
        self._build_style()
        self._build_shell()
        self.show_page(self.skin_return_page)

    def page_skin_manager(self):
        p = self.palette()
        self._page_header("Skin Manager", "Pilih tampilan aplikasi. Pergantian skin tidak mengubah data atau mesin fungsi.")
        intro = self._panel(self.content, "Satu mesin, tiga tampilan",
                            "Setiap skin memiliki tata letak dan karakter visual berbeda. Semua halaman aplikasi tetap tersedia.")
        intro.pack(fill="x", padx=28, pady=(0, 14))
        tk.Label(intro, text="Skin aktif: " + self.skin.replace("_", " ").title(),
                 bg=p["panel"], fg=p["accent"], font=("Segoe UI", 10, "bold")).pack(anchor="w")

        choices = [
            ("modern_dark", "4. Modern Dark", "Tampilan utama: profesional, sidebar kiri, ruang kerja luas.",
             "#0d1628", "#3295f5"),
            ("winamp_classic", "1. Winamp Classic", "Panel klasik metalik, menu bar, tombol tegas, nuansa retro.",
             "#090b0d", "#b4d93c"),
            ("cyber_neon", "2. Cyber Neon", "Navigasi horizontal, panel futuristik, aksen neon ungu dan cyan.",
             "#090817", "#ed42df")
        ]
        grid = tk.Frame(self.content, bg=p["bg"])
        grid.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        for index, (skin_id, title, description, base, accent) in enumerate(choices):
            card = tk.Frame(grid, bg=p["panel"], padx=16, pady=16,
                            highlightbackground=accent, highlightthickness=2)
            card.grid(row=index // 3, column=index % 3, sticky="nsew", padx=7, pady=7)
            preview = tk.Frame(card, bg=base, height=82,
                               highlightbackground=accent, highlightthickness=1)
            preview.pack(fill="x", pady=(0, 12))
            preview.pack_propagate(False)
            tk.Label(preview, text="GITHUB TRANSFER TOOL", bg=base, fg="#ffffff",
                     font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=10, pady=(9, 3))
            tk.Label(preview, text="▣  Dashboard     ⇄  Transfer     ▤  Files",
                     bg=base, fg=accent, font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=10)
            tk.Label(card, text=title, bg=p["panel"], fg=p["text"],
                     font=("Segoe UI", 11, "bold")).pack(anchor="w")
            tk.Label(card, text=description, bg=p["panel"], fg=p["muted"],
                     font=("Segoe UI", 8), wraplength=250, justify="left").pack(anchor="w", pady=(6, 12))
            action_text = "Sedang digunakan" if self.skin == skin_id else "Terapkan skin"
            self._button(card, action_text,
                         lambda sid=skin_id: self.apply_skin(sid),
                         primary=(self.skin != skin_id)).pack(anchor="w")
        for column in range(3):
            grid.grid_columnconfigure(column, weight=1)
        grid.grid_rowconfigure(0, weight=1)

    def _page_header(self, title, subtitle, actions=None):
        p = self.palette()
        top = tk.Frame(self.content, bg=p["bg"])
        top.pack(fill="x", padx=28, pady=(25, 18))
        left = tk.Frame(top, bg=p["bg"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=title, bg=p["bg"], fg=p["text"],
                 font=("Segoe UI", 21, "bold")).pack(anchor="w")
        tk.Label(left, text=subtitle, bg=p["bg"], fg=p["muted"],
                 font=("Segoe UI", 9)).pack(anchor="w", pady=(4, 0))
        if actions:
            right = tk.Frame(top, bg=p["bg"])
            right.pack(side="right")
            for label, cmd, primary in actions:
                self._button(right, label, cmd, primary).pack(side="left", padx=4)

    def _button(self, parent, text, command, primary=False, danger=False):
        p = self.palette()
        bg = p["red"] if danger else (p["accent"] if primary else p["panel2"])
        fg = "#ffffff" if primary or danger else p["text"]
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                         padx=13, pady=9, bg=bg, fg=fg, activebackground=p["accent_hover"],
                         activeforeground="#ffffff", font=("Segoe UI", 9, "bold"),
                         cursor="hand2")

    def _card(self, parent, title, value, note, accent=None):
        p = self.palette()
        box = tk.Frame(parent, bg=p["panel"], padx=18, pady=16,
                       highlightbackground=p["border"], highlightthickness=1)
        tk.Label(box, text=title.upper(), bg=p["panel"], fg=p["muted"],
                 font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(box, text=value, bg=p["panel"], fg=accent or p["text"],
                 font=("Segoe UI", 23, "bold")).pack(anchor="w", pady=(7, 2))
        tk.Label(box, text=note, bg=p["panel"], fg=p["muted"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        return box

    def _panel(self, parent, title, subtitle=None):
        p = self.palette()
        box = tk.Frame(parent, bg=p["panel"], padx=16, pady=14,
                       highlightbackground=p["border"], highlightthickness=1)
        tk.Label(box, text=title, bg=p["panel"], fg=p["text"],
                 font=("Segoe UI", 11, "bold")).pack(anchor="w")
        if subtitle:
            tk.Label(box, text=subtitle, bg=p["panel"], fg=p["muted"],
                     font=("Segoe UI", 8)).pack(anchor="w", pady=(3, 10))
        return box

    def _tree(self, parent, columns, headings, height=9):
        p = self.palette()
        tree = ttk.Treeview(parent, columns=columns, show="headings", height=height)
        for col, heading, width in headings:
            tree.heading(col, text=heading)
            tree.column(col, width=width, anchor="w")
        return tree

    def show_page(self, name):
        self.current_page = name
        p = self.palette()
        self._clear(self.content)
        for n, b in getattr(self, "nav_buttons", {}).items():
            b.configure(bg=p["selected"] if n == name else p["panel"],
                        fg=p["accent"] if n == name else p["text"])
        method = {
            "Dashboard": self.page_dashboard,
            "Repository Manager": self.page_repositories,
            "File Manager": self.page_files,
            "Transfer Center": self.page_transfer,
            "Branch Manager": self.page_branches,
            "Backup Center": self.page_backup,
            "Comparison Center": self.page_comparison,
            "Search Center": self.page_search,
            "Activity History": self.page_history,
            "Security Center": self.page_security,
            "Settings": self.page_settings,
            "Skin Manager": self.page_skin_manager,
        }.get(name, self.page_dashboard)
        method()

    def page_dashboard(self):
        p = self.palette()
        self._page_header("Dashboard", "Ringkasan workspace dan aktivitas pengelolaan repository.",
                          [("+ Repository", self._not_connected, True)])
        cards = tk.Frame(self.content, bg=p["bg"])
        cards.pack(fill="x", padx=28)
        for title, val, note, color in [
            ("Repository", "04", "Repository contoh", p["accent"]),
            ("Branch", "04", "Branch utama contoh", p["green"]),
            ("Aktivitas", "12", "Catatan simulasi", p["yellow"]),
            ("Backup", "02", "Arsip contoh", p["accent"]),
        ]:
            self._card(cards, title, val, note, color).pack(side="left", fill="x", expand=True, padx=(0, 12))
        lower = tk.Frame(self.content, bg=p["bg"])
        lower.pack(fill="both", expand=True, padx=28, pady=20)
        left = self._panel(lower, "Repository terakhir", "Pilih repository untuk membuka File Manager.")
        left.pack(side="left", fill="both", expand=True, padx=(0, 10))
        tree = self._tree(left, ("repo", "branch", "updated"),
                          [("repo", "Repository", 210), ("branch", "Branch", 190), ("updated", "Terakhir diperbarui", 130)], 8)
        for r in SAMPLE_REPOS:
            tree.insert("", "end", values=(r["name"], r["branch"], r["updated"]))
        tree.pack(fill="both", expand=True, pady=(10, 0))
        tree.bind("<Double-1>", lambda e: self.show_page("File Manager"))
        right = self._panel(lower, "Aktivitas terbaru", "Contoh tampilan log operasi.")
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        for time, title, detail in [
            ("09:42", "Repository dibuka", "mandarin_app · main"),
            ("09:18", "Perbandingan selesai", "kalkulator_material"),
            ("Kemarin", "Backup dibuat", "budaya.zip"),
            ("Kemarin", "File dipindahkan", "docs/ → arsip/"),
        ]:
            row = tk.Frame(right, bg=p["panel"])
            row.pack(fill="x", pady=8)
            tk.Label(row, text=time, bg=p["panel"], fg=p["accent"],
                     font=("Segoe UI", 8, "bold"), width=9, anchor="w").pack(side="left")
            detailbox = tk.Frame(row, bg=p["panel"])
            detailbox.pack(side="left", fill="x", expand=True)
            tk.Label(detailbox, text=title, bg=p["panel"], fg=p["text"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w")
            tk.Label(detailbox, text=detail, bg=p["panel"], fg=p["muted"],
                     font=("Segoe UI", 8)).pack(anchor="w")

    def page_repositories(self):
        p = self.palette()
        self._page_header("Repository Manager", "Kelola repository, identitas, favorit, dan status perlindungan.",
                          [("＋ Buat repository", self._not_connected, True), ("Ganti nama", self._not_connected, False)])
        box = self._panel(self.content, "Daftar repository", "Data berikut hanya contoh untuk menguji tata letak.")
        box.pack(fill="both", expand=True, padx=28, pady=(0, 24))
        toolbar = tk.Frame(box, bg=p["panel"])
        toolbar.pack(fill="x", pady=(0, 12))
        tk.Label(toolbar, text="Cari:", bg=p["panel"], fg=p["muted"]).pack(side="left")
        ent = tk.Entry(toolbar, bg=p["input"], fg=p["text"], relief="flat", width=32)
        ent.pack(side="left", padx=8, ipady=7)
        self._button(toolbar, "Terapkan filter", lambda: None).pack(side="left")
        tree = self._tree(box, ("name", "owner", "branch", "visibility", "updated"),
                          [("name", "Repository", 220), ("owner", "Pemilik", 190),
                           ("branch", "Branch utama", 230), ("visibility", "Akses", 100),
                           ("updated", "Pembaruan", 130)], 12)
        for r in SAMPLE_REPOS:
            tree.insert("", "end", values=(r["name"], r["owner"], r["branch"],
                                           "Publik" if not r["private"] else "Privat", r["updated"]))
        tree.pack(fill="both", expand=True)

    def page_files(self):
        p = self.palette()
        self._page_header("File Manager", "Jelajahi file dan folder. Ganti mode satu panel atau dua panel sesuai pekerjaan.",
                          [("＋ Upload", self._not_connected, True), ("Download", self._not_connected, False)])
        controls = tk.Frame(self.content, bg=p["bg"])
        controls.pack(fill="x", padx=28, pady=(0, 12))
        tk.Label(controls, text="Repository", bg=p["bg"], fg=p["muted"]).pack(side="left")
        repo = ttk.Combobox(controls, textvariable=self.selected_repo,
                            values=[r["name"] for r in SAMPLE_REPOS], state="readonly", width=25)
        repo.pack(side="left", padx=8)
        tk.Label(controls, text="Branch: main", bg=p["bg"], fg=p["muted"]).pack(side="left", padx=15)
        self._button(controls, "▤ Satu panel", lambda: self._set_file_mode("single"),
                     self.file_mode == "single").pack(side="right", padx=3)
        self._button(controls, "▥ Dua panel", lambda: self._set_file_mode("dual"),
                     self.file_mode == "dual").pack(side="right", padx=3)
        work = tk.Frame(self.content, bg=p["bg"])
        work.pack(fill="both", expand=True, padx=28, pady=(0, 20))
        if self.file_mode == "single":
            self._file_panel(work, "ISI REPOSITORY", "Repository aktif")
        else:
            self._file_panel(work, "SUMBER", "mandarin_app").pack(side="left", fill="both", expand=True, padx=(0, 8))
            self._file_panel(work, "TUJUAN", "kalkulator_material").pack(side="left", fill="both", expand=True, padx=(8, 0))

    def _set_file_mode(self, mode):
        self.file_mode = mode
        self.show_page("File Manager")

    def _file_panel(self, parent, title, repo_name):
        p = self.palette()
        panel = self._panel(parent, title, repo_name + "  •  Branch: main")
        panel.pack(fill="both", expand=True)
        path = tk.Frame(panel, bg=p["panel"])
        path.pack(fill="x", pady=(0, 10))
        tk.Label(path, text="⌂  /  docs  /", bg=p["panel"], fg=p["muted"],
                 font=("Segoe UI", 9)).pack(side="left")
        self._button(path, "⟳", self._not_connected).pack(side="right")
        tree = self._tree(panel, ("check", "name", "type", "size", "modified"),
                          [("check", "Pilih", 48), ("name", "Nama", 190),
                           ("type", "Jenis", 100), ("size", "Ukuran", 75),
                           ("modified", "Diubah", 100)], 10)
        for icon, name, typ, size, mod in SAMPLE_FILES:
            tree.insert("", "end", values=("☐", icon + "  " + name, typ, size, mod))
        tree.pack(fill="both", expand=True)
        actions = tk.Frame(panel, bg=p["panel"])
        actions.pack(fill="x", pady=(12, 0))
        for label in ("Rename", "Pindahkan", "Salin", "Hapus", "Copy Link"):
            self._button(actions, label, self._not_connected).pack(side="left", padx=(0, 5))
        return panel

    def page_transfer(self):
        p = self.palette()
        self._page_header("Transfer Center", "Salin atau pindahkan item antar-repository dengan pemeriksaan sebelum eksekusi.",
                          [("Mulai simulasi", self._dry_run, False), ("Transfer", self._confirm_transfer, True)])
        area = tk.Frame(self.content, bg=p["bg"])
        area.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        self._transfer_side(area, "SUMBER", "mandarin_app").pack(side="left", fill="both", expand=True, padx=(0, 9))
        self._transfer_side(area, "TUJUAN", "kalkulator_material").pack(side="left", fill="both", expand=True, padx=(9, 0))
        summary = self._panel(self.content, "Ringkasan transfer", "Simulasi data contoh — belum ada perubahan pada GitHub.")
        summary.pack(fill="x", padx=28, pady=(0, 22))
        tk.Label(summary, text="2 item dipilih     •     Mode: Salin     •     Konflik: belum diperiksa",
                 bg=p["panel"], fg=p["muted"], font=("Segoe UI", 9)).pack(anchor="w")

    def _transfer_side(self, parent, title, repo):
        p = self.palette()
        panel = self._panel(parent, title, "Pilih repository dan lokasi.")
        panel.pack(fill="both", expand=True)
        tk.Label(panel, text=repo, bg=p["panel"], fg=p["accent"],
                 font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=5)
        for item in ("☑  docs/", "☑  README.md", "☐  src/"):
            tk.Label(panel, text=item, bg=p["panel"], fg=p["text"],
                     font=("Segoe UI", 10)).pack(anchor="w", pady=5)
        return panel

    def page_branches(self):
        p = self.palette()
        self._page_header("Branch Manager", "Kelola cabang pengembangan dan tinjau status branch.",
                          [("＋ Branch baru", self._not_connected, True)])
        panel = self._panel(self.content, "Daftar branch", "Contoh branch pada repository aktif.")
        panel.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        tree = self._tree(panel, ("branch", "status", "last", "actions"),
                          [("branch", "Nama branch", 280), ("status", "Status", 150),
                           ("last", "Commit terakhir", 300), ("actions", "Keterangan", 180)], 10)
        for row in [("main", "Default", "a1b2c3d · Update dokumentasi", "Aktif"),
                    ("pengembangan", "Lainnya", "d4e5f6a · Perbaikan fitur", "Tidak aktif")]:
            tree.insert("", "end", values=row)
        tree.pack(fill="both", expand=True)

    def page_backup(self):
        p = self.palette()
        self._page_header("Backup Center", "Buat, periksa, dan pulihkan arsip repository.",
                          [("＋ Buat backup", self._not_connected, True), ("Pulihkan", self._confirm_restore, False)])
        cards = tk.Frame(self.content, bg=p["bg"])
        cards.pack(fill="x", padx=28)
        self._card(cards, "Backup tersimpan", "02", "Contoh arsip", p["green"]).pack(side="left", fill="x", expand=True, padx=(0, 10))
        self._card(cards, "Backup terakhir", "Hari ini", "09:30 · mandarin_app", p["accent"]).pack(side="left", fill="x", expand=True, padx=(10, 0))
        panel = self._panel(self.content, "Riwayat backup", "Pemulihan pada prototipe tidak menjalankan operasi nyata.")
        panel.pack(fill="both", expand=True, padx=28, pady=20)
        tree = self._tree(panel, ("file", "repo", "date", "size", "state"),
                          [("file", "Nama arsip", 260), ("repo", "Repository", 210),
                           ("date", "Tanggal", 180), ("size", "Ukuran", 100), ("state", "Status", 120)], 8)
        tree.insert("", "end", values=("mandarin_app_2026-11-29.zip", "mandarin_app", "29 Nov 2026", "6.2 MB", "Tersedia"))
        tree.insert("", "end", values=("budaya_2026-11-28.zip", "budaya", "28 Nov 2026", "2.1 MB", "Tersedia"))
        tree.pack(fill="both", expand=True)

    def page_comparison(self):
        p = self.palette()
        self._page_header("Comparison Center", "Bandingkan isi folder lokal, repository, atau dua versi file.",
                          [("Bandingkan", self._not_connected, True)])
        panel = self._panel(self.content, "Sumber perbandingan", "Pilih dua sumber yang ingin diperiksa.")
        panel.pack(fill="x", padx=28, pady=(0, 12))
        for label, value in [("Sumber A", "Repository / folder lokal"), ("Sumber B", "Repository / folder lokal")]:
            row = tk.Frame(panel, bg=p["panel"])
            row.pack(fill="x", pady=5)
            tk.Label(row, text=label, width=12, anchor="w", bg=p["panel"], fg=p["muted"]).pack(side="left")
            tk.Label(row, text=value, bg=p["input"], fg=p["text"], padx=10, pady=8).pack(side="left", fill="x", expand=True)
            self._button(row, "Pilih", self._not_connected).pack(side="left", padx=8)
        result = self._panel(self.content, "Hasil perbandingan", "Tampilan perbedaan akan ditampilkan setelah sumber dipilih.")
        result.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        tk.Label(result, text="Belum ada perbandingan", bg=p["panel"], fg=p["muted"],
                 font=("Segoe UI", 12)).pack(expand=True)

    def page_search(self):
        p = self.palette()
        self._page_header("Search Center", "Cari lintas repository, branch, file, folder, dan riwayat.")
        panel = self._panel(self.content, "Pencarian global", "Pada versi terhubung, hasil dapat difilter menurut repository dan jenis file.")
        panel.pack(fill="x", padx=28, pady=(0, 12))
        row = tk.Frame(panel, bg=p["panel"])
        row.pack(fill="x")
        entry = tk.Entry(row, bg=p["input"], fg=p["text"], relief="flat", font=("Segoe UI", 10))
        entry.pack(side="left", fill="x", expand=True, ipady=10)
        entry.insert(0, "Masukkan nama file atau kata di dalam file...")
        self._button(row, "Cari", self._not_connected, True).pack(side="left", padx=8)
        results = self._panel(self.content, "Hasil pencarian", "Hasil contoh.")
        results.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        for text in ("README.md   •   mandarin_app/docs/", "engine.py   •   kalkulator_material/src/"):
            tk.Label(results, text="  " + text, bg=p["panel"], fg=p["text"],
                     font=("Segoe UI", 10)).pack(anchor="w", pady=9)

    def page_history(self):
        p = self.palette()
        self._page_header("Activity History", "Jejak operasi untuk membantu penelusuran dan audit.")
        panel = self._panel(self.content, "Log aktivitas", "Data contoh.")
        panel.pack(fill="both", expand=True, padx=28, pady=(0, 22))
        tree = self._tree(panel, ("time", "action", "repo", "result"),
                          [("time", "Waktu", 170), ("action", "Aktivitas", 250),
                           ("repo", "Repository", 220), ("result", "Hasil", 150)], 12)
        for row in [
            ("29 Nov 2026 09:42", "Membuka repository", "mandarin_app", "Berhasil"),
            ("29 Nov 2026 09:18", "Membandingkan folder", "kalkulator_material", "Berhasil"),
            ("28 Nov 2026 16:30", "Membuat backup ZIP", "budaya", "Berhasil"),
        ]:
            tree.insert("", "end", values=row)
        tree.pack(fill="both", expand=True)

    def page_security(self):
        p = self.palette()
        self._page_header("Security Center", "Perlindungan sebelum operasi yang dapat mengubah atau menghapus data.")
        panel = self._panel(self.content, "Pemeriksaan keselamatan", "Pengaturan dan pemeriksaan berikut masih berupa contoh desain.")
        panel.pack(fill="x", padx=28, pady=(0, 12))
        for title, desc, state in [
            ("Dry Run sebelum transfer", "Tinjau daftar perubahan tanpa menulis ke GitHub.", True),
            ("Konfirmasi penghapusan", "Minta persetujuan sebelum menghapus file atau repository.", True),
            ("Backup sebelum operasi berisiko", "Buat titik pemulihan sebelum perubahan besar.", True),
            ("Periksa konflik nama", "Cegah penimpaan file tanpa persetujuan.", True),
        ]:
            row = tk.Frame(panel, bg=p["panel"])
            row.pack(fill="x", pady=8)
            tk.Label(row, text="●" if state else "○", bg=p["panel"], fg=p["green"],
                     font=("Segoe UI", 12)).pack(side="left", padx=(0, 10))
            inner = tk.Frame(row, bg=p["panel"])
            inner.pack(side="left", fill="x", expand=True)
            tk.Label(inner, text=title, bg=p["panel"], fg=p["text"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w")
            tk.Label(inner, text=desc, bg=p["panel"], fg=p["muted"],
                     font=("Segoe UI", 8)).pack(anchor="w")
            tk.Label(row, text="AKTIF", bg=p["panel"], fg=p["green"],
                     font=("Segoe UI", 8, "bold")).pack(side="right")
        note = self._panel(self.content, "Catatan keselamatan", "Operasi berisiko akan memiliki ringkasan dampak dan konfirmasi yang sesuai.")
        note.pack(fill="x", padx=28, pady=(0, 22))
        tk.Label(note, text="Prototipe ini tidak melakukan perubahan data. Status di atas hanya ilustrasi.",
                 bg=p["panel"], fg=p["muted"], font=("Segoe UI", 9)).pack(anchor="w")

    def page_settings(self):
        p = self.palette()
        self._page_header("Settings", "Preferensi tampilan dan perilaku aplikasi.")
        panel = self._panel(self.content, "Tampilan", "Pengaturan yang sudah dipilih untuk rancangan ini.")
        panel.pack(fill="x", padx=28, pady=(0, 12))
        for label, value in [("Tema", "Gelap / Terang"), ("Navigasi", "Sidebar kiri selalu terlihat"),
                             ("Kepadatan", "Seimbang"), ("File Manager", "Satu panel / Dua panel"),
                             ("Konfirmasi", "Tindakan penting dan berisiko")]:
            row = tk.Frame(panel, bg=p["panel"])
            row.pack(fill="x", pady=7)
            tk.Label(row, text=label, bg=p["panel"], fg=p["muted"], width=20, anchor="w").pack(side="left")
            tk.Label(row, text=value, bg=p["panel"], fg=p["text"],
                     font=("Segoe UI", 9, "bold")).pack(side="left")
        panel2 = self._panel(self.content, "Informasi aplikasi", "Prototipe antarmuka terpisah.")
        panel2.pack(fill="x", padx=28)
        tk.Label(panel2, text="GitHub Transfer Tool V9 UI Prototype  •  Tkinter  •  Data contoh",
                 bg=p["panel"], fg=p["muted"], font=("Segoe UI", 9)).pack(anchor="w")

    def _not_connected(self):
        messagebox.showinfo("Mode prototipe",
            "Fungsi ini masih berupa rancangan antarmuka.\nBelum terhubung ke mesin V8 atau GitHub.\n\nTidak ada data yang diubah.")

    def _dry_run(self):
        messagebox.showinfo("Dry Run — Simulasi",
            "SIMULASI SAJA\n\nSumber: mandarin_app\nTujuan: kalkulator_material\nItem contoh: 2\nKonflik: belum diperiksa pada prototipe\n\nTidak ada perubahan yang dikirim ke GitHub.")

    def _confirm_transfer(self):
        if messagebox.askyesno("Konfirmasi transfer (simulasi)",
            "Anda akan melihat simulasi konfirmasi transfer.\n\nPrototipe ini tidak menjalankan transfer sungguhan.\nLanjutkan melihat simulasi?"):
            messagebox.showinfo("Simulasi", "Tahap konfirmasi berhasil ditampilkan. Tidak ada data yang berubah.")

    def _confirm_restore(self):
        if messagebox.askyesno("Konfirmasi pemulihan (simulasi)",
            "Pemulihan dapat mengganti isi repository.\n\nIni hanya demonstrasi. Tidak ada file yang dipulihkan.\nLanjutkan?"):
            messagebox.showinfo("Simulasi", "Dialog pemulihan selesai. Tidak ada data yang berubah.")


def launch_desktop(
    root,
    *,
    shell_factory=TransferToolPrototype,
    application_factory=create_default_v9_application,
    bootstrap_factory=AsyncDesktopBootstrap,
):
    """Compose the existing shell with V9 lifecycle owners around one Tk root."""
    root_adapter = TkinterRootLifecycleAdapter(root)
    # Install a safe exit path before shell construction, path resolution, or
    # composition can fail. Bootstrap later replaces it with coordinated shutdown.
    root_adapter.install_close_handler(root_adapter.destroy)
    try:
        shell = shell_factory(root)
    except Exception:
        root.title(APP_TITLE + " — startup gagal")
        return None, root_adapter, None, None

    shell.set_lifecycle_status("Menyiapkan recovery lokal V9...")

    try:
        application = application_factory(root_adapter)
    except Exception:
        shell.set_lifecycle_status(
            "Persiapan aplikasi gagal. Periksa lokasi data lokal dan izin akses; tutup jendela untuk keluar."
        )
        return shell, root_adapter, None, None

    status_callback = getattr(application, "set_lifecycle_status_callback", None)
    if callable(status_callback):
        status_callback(shell.set_lifecycle_status)

    bootstrap = bootstrap_factory(
        root_adapter,
        application,
        on_ready=lambda: shell.set_lifecycle_status(
            "Siap — recovery lokal V9 selesai. Mode GitHub masih nonaktif."
        ),
        on_blocked=lambda message: shell.set_lifecycle_status(message),
        on_closing=lambda message: shell.set_lifecycle_status(message),
    )
    bootstrap.start()
    return shell, root_adapter, application, bootstrap


def run_desktop(
    *,
    root_factory=tk.Tk,
    shell_factory=TransferToolPrototype,
    application_factory=create_default_v9_application,
    bootstrap_factory=AsyncDesktopBootstrap,
):
    """Create one root, compose once, then enter exactly one mainloop."""
    root = root_factory()
    composition = launch_desktop(
        root,
        shell_factory=shell_factory,
        application_factory=application_factory,
        bootstrap_factory=bootstrap_factory,
    )
    root.mainloop()
    return root, composition


def main():
    run_desktop()


if __name__ == "__main__":
    main()
