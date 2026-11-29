"""
GitHub Transfer Tool V9 — UI Prototype
Standalone Tkinter prototype. Uses sample data only.
Does NOT import, modify, or connect to the original V8 engine.
Python 3.x; standard library only.
"""

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from datetime import datetime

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
        self.current_page = "Dashboard"
        self.file_mode = "dual"
        self.selected_repo = tk.StringVar(value="mandarin_app")
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Mode prototipe — belum terhubung ke GitHub")
        self._build_style()
        self._build_shell()
        self.show_page("Dashboard")

    def palette(self):
        if self.theme == "dark":
            return {
                "bg": "#111827", "panel": "#182235", "panel2": "#202d42",
                "surface": "#25334a", "text": "#edf2f7", "muted": "#a7b4c8",
                "border": "#34445d", "accent": "#4f8cff", "accent_hover": "#3676ed",
                "green": "#35b779", "red": "#e36b72", "yellow": "#e6b85c",
                "input": "#111c2d", "selected": "#294a78"
            }
        return {
            "bg": "#eef2f7", "panel": "#ffffff", "panel2": "#f7f9fc",
            "surface": "#e9eef5", "text": "#1d2939", "muted": "#66758a",
            "border": "#d5deea", "accent": "#2563eb", "accent_hover": "#1d4ed8",
            "green": "#16845b", "red": "#c43d4b", "yellow": "#a87516",
            "input": "#ffffff", "selected": "#dbeafe"
        }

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
        p = self.palette()
        self.shell = tk.Frame(self.root, bg=p["bg"])
        self.shell.pack(fill="both", expand=True)
        self.header = tk.Frame(self.shell, bg=p["panel"], height=76,
                               highlightbackground=p["border"], highlightthickness=1)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)
        brand = tk.Frame(self.header, bg=p["panel"])
        brand.pack(side="left", padx=22)
        tk.Label(brand, text="◈", font=("Segoe UI", 25, "bold"),
                 bg=p["panel"], fg=p["accent"]).pack(side="left", padx=(0, 11))
        titles = tk.Frame(brand, bg=p["panel"])
        titles.pack(side="left")
        tk.Label(titles, text="GitHub Transfer Tool", font=("Segoe UI", 15, "bold"),
                 bg=p["panel"], fg=p["text"]).pack(anchor="w")
        tk.Label(titles, text="REPOSITORY MANAGEMENT WORKSPACE",
                 font=("Segoe UI", 8, "bold"), bg=p["panel"], fg=p["muted"]).pack(anchor="w")
        self.search_entry = tk.Entry(self.header, textvariable=self.search_var,
                                     font=("Segoe UI", 10), relief="flat",
                                     bg=p["input"], fg=p["text"], insertbackground=p["text"])
        self.search_entry.pack(side="left", fill="x", expand=True, padx=35, ipady=10)
        self.search_entry.insert(0, "  Cari repository, file, folder, atau aktivitas...")
        self.search_entry.bind("<FocusIn>", self._search_focus)
        self.search_entry.bind("<Return>", lambda e: self.show_page("Search Center"))
        self._header_button("☼  Tema", self.toggle_theme).pack(side="right", padx=(5, 18))
        self._header_button("⚙  Pengaturan", lambda: self.show_page("Settings")).pack(side="right", padx=5)
        self.body = tk.Frame(self.shell, bg=p["bg"])
        self.body.pack(fill="both", expand=True)
        self.sidebar = tk.Frame(self.body, bg=p["panel"], width=238,
                                highlightbackground=p["border"], highlightthickness=1)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self.content = tk.Frame(self.body, bg=p["bg"])
        self.content.pack(side="left", fill="both", expand=True)
        self._build_sidebar()
        self.statusbar = tk.Frame(self.shell, bg=p["panel2"], height=30)
        self.statusbar.pack(fill="x")
        self.statusbar.pack_propagate(False)
        tk.Label(self.statusbar, textvariable=self.status_var, bg=p["panel2"],
                 fg=p["muted"], font=("Segoe UI", 8)).pack(side="left", padx=16, pady=6)
        tk.Label(self.statusbar, text=VERSION + "   •   Data contoh",
                 bg=p["panel2"], fg=p["muted"], font=("Segoe UI", 8)).pack(side="right", padx=16)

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


def main():
    root = tk.Tk()
    app = TransferToolPrototype(root)
    root.mainloop()

if __name__ == "__main__":
    main()
