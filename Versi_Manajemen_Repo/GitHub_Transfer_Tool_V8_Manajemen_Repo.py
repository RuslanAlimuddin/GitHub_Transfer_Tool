# -*- coding: utf-8 -*-
"""
GitHub Transfer Tool V7
=======================
Penerus V5 (V5 tetap utuh sebagai cadangan). Tampilan mirip Windows Explorer untuk mengelola
berkas di repository GitHub lewat token. Hanya memakai pustaka bawaan Python (tkinter).

BARU DI V7
  * Sortir: klik judul kolom Nama, Jenis, Ukuran, atau Diubah (klik lagi = balik arah).
    Folder selalu di atas. "Diubah" naik-turun; klik sekali = terbaru dulu.
  * Cari dan saring: kotak cari nama, filter jenis (ekstensi), filter waktu (24 jam, 7 hari, 30 hari),
    dan "Tampilan datar" (semua berkas tanpa folder, cocok untuk melihat yang terbaru).
  * Tanggal berkas dibaca dari 100 commit terakhir (tombol "Muat tanggal lebih lama" menambah 100).
    Berkas yang lebih lama dari itu tampil "lebih lama" dan terurut paling bawah.
  * Tema Terang (bawaan) dan Gelap; pilihan diingat.
  * Konfirmasi sebelum mengunggah: tujuan, daftar berkas, status Baru / Berubah / Sama persis (dilewati),
    peringatan bila berkas bernama sama sudah ada di folder lain (mis. nuance_pairs.json ke akar,
    padahal sudah ada di data), dan pesan commit yang bisa diubah.
  * Aturan abaikan: bawaan (*.bak_*, __pycache__, .env, token, dsb.) ditambah ISI .gitignore di repo.
  * Banyak berkas dikirim sebagai SATU commit (riwayat bersih, jauh lebih cepat).
  * Unggah, hapus, unduh, dan muat berjalan di latar belakang dengan progres dan tombol Batal.
  * Ganti nama / pindahkan memakai popup: nama ditulis terpisah, folder tujuan dipilih dari pohon repository; ada konfirmasi sebelum commit.
  * Hapus folder.
  * Unduhan memakai Git Blob API (V5 menghasilkan berkas kosong untuk berkas di atas 1 MB).
  * Repo baru (tombol di baris Repository): privat atau publik, pemilik akun atau organisasi, README awal,
    templat .gitignore, lisensi. Butuh token KLASIK berizin 'repo'.
  * Kelola branch: branch baru (dari branch yang dibuka), ganti nama, hapus (branch utama tidak boleh dihapus).
  * Bandingkan folder lokal: daftar berkas yang berbeda, baru, dan hanya ada di repo; centang lalu terapkan dalam
    SATU commit. Berkas lokal yang tampak lebih lama daripada versi repo diberi tanda dan perlu konfirmasi.
  * Lihat isi berkas (klik dua kali berkas di pohon) dan lihat perubahan (klik dua kali baris 'Berubah' / 'Berbeda'
    di dialog; beda akhir baris CRLF/LF dikenali).
  * Menu "Lainnya": Urungkan commit terakhir (commit baru yang mengembalikan keadaan sebelumnya, riwayat tidak
    dihapus), Cadangkan repo ke ZIP, Riwayat aplikasi.

Token TIDAK disimpan. Pengaturan (tema, urutan, dsb.) disimpan di GitHub_Transfer_Tool_V7_pengaturan.json
di folder yang sama dengan aplikasi ini.
"""
import base64
import difflib
import gc
import hashlib
import json
import os
import queue
import re
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

API = os.environ.get("GH_TRANSFER_API", "https://api.github.com").rstrip("/")
NAMA = "GitHub Transfer Tool V8 Manajemen Repository"
BASE = Path(__file__).resolve().parent
FILE_PENGATURAN = BASE / "GitHub_Transfer_Tool_V8_Manajemen_Repo_pengaturan.json"
MAKS_FILE = 100 * 1024 * 1024          # batas GitHub per berkas
BESAR = 50 * 1024 * 1024               # peringatan
MIN_TGL = datetime(1970, 1, 1, tzinfo=timezone.utc)

# aturan abaikan bawaan (selalu berlaku, ditambah isi .gitignore repo)
ABAIKAN_BAWAAN = [
    ".git/", "__pycache__/", ".venv/", "venv/", "env/", "node_modules/", "build/", "dist/", "cache/", "tmp/", "temp/",
    "arsip_cadangan_lama/", "backups/",
    "*.pyc", "*.pyo", "*.log", "*.tmp", "*.bak", "*.bak_*", "*.swp",
    ".env", ".env.local", "token.txt", "github_token.txt", "credentials.json", "secrets.json",
]
PENGATURAN_AWAL = {
    "theme": "light", "sort_col": "name", "sort_desc": False, "flat": False, "commit_limit": 100,
    "geometry": "1120x740", "last_repo": "", "last_branch": "",
    "repo_hanya_baca": [],
}

TEMA = {
    "light": dict(bg="#f0f0f0", panel="#ffffff", fg="#000000", field="#ffffff", sel_bg="#0078d7", sel_fg="#ffffff",
                  muted="#666666", warn="#b00020", ok="#1b7f3b", info="#0b5cad", border="#c8c8c8", btn="#e1e1e1",
                  head="#e5e5e5", trough="#e6e6e6", dis="#9a9a9a"),
    "dark": dict(bg="#1e1f22", panel="#2b2d30", fg="#dfe1e5", field="#2b2d30", sel_bg="#2f65ca", sel_fg="#ffffff",
                 muted="#9da0a8", warn="#ff7b7b", ok="#6cc070", info="#6aa9ff", border="#43454a", btn="#3a3d41",
                 head="#33363a", trough="#26282b", dis="#6c6f75"),
}


class Cancelled(Exception):
    pass


class GitHubError(Exception):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


# ----------------------------------------------------------------------------- pengaturan
def muat_pengaturan():
    s = dict(PENGATURAN_AWAL)
    try:
        s.update(json.loads(FILE_PENGATURAN.read_text(encoding="utf-8")))
    except Exception:
        pass
    return s


def simpan_pengaturan(s):
    try:
        FILE_PENGATURAN.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ----------------------------------------------------------------------------- pembantu
def fmt_size(n):
    if n < 1024:
        return "%d B" % n
    if n < 1048576:
        return "%.1f KB" % (n / 1024)
    return "%.1f MB" % (n / 1048576)


def parse_iso(s):
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None


def fmt_tgl(d):
    return d.astimezone().strftime("%Y-%m-%d %H:%M") if d else ""


def ext_berkas(path):
    e = Path(path).suffix.lower()
    return e if e else "(tanpa ekstensi)"


def sha_blob_bytes(data):
    h = hashlib.sha1()
    h.update(b"blob %d\0" % len(data))
    h.update(data)
    return h.hexdigest()


def sha_blob_file(path):
    size = path.stat().st_size
    h = hashlib.sha1()
    h.update(b"blob %d\0" % size)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest(), size


def nama_repo_sah(n):
    return bool(re.fullmatch(r"[A-Za-z0-9._-]{1,100}", n)) and n not in (".", "..") and not n.endswith(".git")


def branch_sah(n):
    if not n or n.startswith(("-", "/")) or n.endswith(("/", ".lock", ".")) or ".." in n or "//" in n or "@{" in n or n == "@":
        return False
    return not re.search(r"[\s~^:?*\[\\\x00-\x1f\x7f]", n)


def teks_biner(data):
    return b"\0" in data[:8192]


MAKS_TAMPIL = 1_000_000


def segmen_isi(path, data):
    """Isi berkas sebagai daftar (teks, tag) untuk DialogTeks."""
    if teks_biner(data):
        return [("%s\nBerkas biner, ukuran %s; isi tidak ditampilkan.\n" % (path, fmt_size(len(data))), "kepala")]
    kepala = "%s  (%s)\n" % (path, fmt_size(len(data)))
    potong = len(data) > MAKS_TAMPIL
    teks = data[:MAKS_TAMPIL].decode("utf-8", "replace")
    out = [(kepala + "-" * 60 + "\n", "kepala"), (teks, None)]
    if potong:
        out.append(("\n… dipotong, hanya 1 MB pertama yang ditampilkan.\n", "redup"))
    return out


def buat_diff(path, lama, baru):
    """Perbandingan repo (lama) dan lokal (baru) sebagai daftar (teks, tag)."""
    if lama is None:
        return [("%s: berkas baru (ukuran %s)\n" % (path, fmt_size(len(baru))), "kepala")]
    if teks_biner(lama) or teks_biner(baru):
        return [("%s: berkas biner. Ukuran repo %s, lokal %s.\n" % (path, fmt_size(len(lama)), fmt_size(len(baru))), "kepala")]
    if len(lama) > MAKS_TAMPIL or len(baru) > MAKS_TAMPIL:
        return [("%s: terlalu besar untuk dibandingkan di sini (repo %s, lokal %s).\n" % (path, fmt_size(len(lama)), fmt_size(len(baru))), "kepala")]
    if lama == baru:
        return [("Isi sama persis.\n", "redup")]
    if lama.replace(b"\r\n", b"\n") == baru.replace(b"\r\n", b"\n"):
        return [("Beda HANYA di akhir baris (CRLF Windows lawan LF); isi teksnya sama.\n", "kepala")]
    a = lama.decode("utf-8", "replace").splitlines()
    b = baru.decode("utf-8", "replace").splitlines()
    diff = list(difflib.unified_diff(a, b, "repo/" + path, "lokal/" + path, lineterm="", n=3))
    tambah = sum(1 for x in diff if x.startswith("+") and not x.startswith("+++"))
    hapus = sum(1 for x in diff if x.startswith("-") and not x.startswith("---"))
    out = [("%s   +%d baris, -%d baris (lokal dibanding repo)\n" % (path, tambah, hapus), "kepala")]
    for x in diff[:5000]:
        tag = "kepala" if x.startswith(("+++", "---")) else "tambah" if x.startswith("+") else "hapus" if x.startswith("-") \
            else "info" if x.startswith("@@") else None
        out.append((x + "\n", tag))
    if len(diff) > 5000:
        out.append(("… dipotong (%d baris perbedaan)\n" % len(diff), "redup"))
    return out


def gabung(*bagian):
    return "/".join(x for x in bagian if x)


def induk(path):
    return path.rsplit("/", 1)[0] if "/" in path else ""


def nama_akhir(path):
    return path.rsplit("/", 1)[-1]


def path_sah(p):
    if not p or p.startswith("/") or p.endswith("/") or "\\" in p:
        return False
    return all(x not in ("", ".", "..") for x in p.split("/"))


# ----------------------------------------------------------------------------- aturan abaikan
class AturanAbaikan:
    """Penerjemah .gitignore sederhana: komentar, !negasi, pola berakhiran /, pola berpath, *, ?, [..], **."""

    def __init__(self, baris=()):
        self.aturan = []
        for b in baris:
            self.tambah(b)

    @staticmethod
    def _regex(g):
        i, out = 0, ""
        while i < len(g):
            c = g[i]
            if c == "*":
                if g[i:i + 3] == "**/":
                    out += "(?:.*/)?"
                    i += 3
                    continue
                if g[i:i + 2] == "**":
                    out += ".*"
                    i += 2
                    continue
                out += "[^/]*"
            elif c == "?":
                out += "[^/]"
            elif c == "[":
                j = g.find("]", i + 1)
                if j == -1:
                    out += re.escape(c)
                else:
                    kelas = g[i + 1:j]
                    if kelas.startswith("!"):
                        kelas = "^" + kelas[1:]
                    out += "[" + kelas + "]"
                    i = j
            else:
                out += re.escape(c)
            i += 1
        return out

    def tambah(self, baris):
        s = baris.strip()
        if not s or s.startswith("#"):
            return
        neg = s.startswith("!")
        if neg:
            s = s[1:]
        hanya_folder = s.endswith("/")
        s = s.rstrip("/")
        if not s:
            return
        berpath = "/" in s
        s = s.lstrip("/")
        rx = self._regex(s)
        pola = "^" + rx + "$" if berpath else "^(?:.*/)?" + rx + "$"
        try:
            self.aturan.append((re.compile(pola), neg, hanya_folder, baris.strip()))
        except re.error:
            pass

    def cocok(self, path, folder=False):
        """Kembalikan teks pola yang membuat path diabaikan, atau None."""
        bagian = path.split("/")
        for i in range(1, len(bagian) + 1):
            sub = "/".join(bagian[:i])
            adalah_folder = i < len(bagian) or folder
            putusan = None
            for rx, neg, hanya_folder, asli in self.aturan:
                if hanya_folder and not adalah_folder:
                    continue
                if rx.match(sub):
                    putusan = None if neg else asli
            if putusan:
                return putusan
        return None


# ----------------------------------------------------------------------------- klien GitHub
class GH:
    def __init__(self, token):
        self.token = token.strip()

    def req(self, method, path, data=None, retries=2):
        body = None if data is None else json.dumps(data).encode()
        for percobaan in range(retries + 1):
            q = urllib.request.Request(API + path, data=body, method=method)
            q.add_header("Authorization", "Bearer " + self.token)
            q.add_header("Accept", "application/vnd.github+json")
            q.add_header("X-GitHub-Api-Version", "2022-11-28")
            q.add_header("User-Agent", "GitHub-Transfer-Tool-V6")
            if body:
                q.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(q, timeout=60) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                try:
                    j = json.loads(e.read())
                    msg = j.get("message", "")
                    rinci = [str(x.get("message") or x.get("code") or "") for x in j.get("errors", []) if isinstance(x, dict)]
                    if any(rinci):
                        msg += " (%s)" % "; ".join(x for x in rinci if x)
                except Exception:
                    msg = str(e)
                if e.code in (502, 503, 504) and percobaan < retries:
                    time.sleep(1.5 * (percobaan + 1))
                    continue
                raise GitHubError(self._pesan(e.code, msg), e.code)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if percobaan < retries:
                    time.sleep(1.5 * (percobaan + 1))
                    continue
                alasan = getattr(e, "reason", e)
                raise GitHubError("Koneksi internet bermasalah: %s" % alasan)

    @staticmethod
    def _pesan(kode, msg):
        if kode == 401:
            return "GitHub API 401 – Bad credentials. Token tidak diterima. Periksa token, masa berlaku, dan izin token."
        if kode == 403:
            return "GitHub API 403 – akses ditolak atau batas API tercapai. " + msg
        if kode == 404:
            return "GitHub API 404 – repository, branch, atau file tidak ditemukan / tidak dapat diakses."
        if kode == 409:
            return "GitHub API 409 – konflik: %s. Tekan Segarkan lalu coba lagi." % msg
        if kode == 422:
            return "GitHub API 422 – ditolak: %s (mungkin branch dilindungi atau sudah berubah di GitHub; tekan Segarkan)." % msg
        return "GitHub API %s: %s" % (kode, msg)

    def halaman(self, p):
        hasil, n = [], 1
        while True:
            x = self.req("GET", p + ("&" if "?" in p else "?") + "per_page=100&page=%d" % n)
            if not isinstance(x, list):
                return x
            hasil += x
            if len(x) < 100:
                return hasil
            n += 1

    def user(self):
        return self.req("GET", "/user")

    def repos(self):
        return self.halaman("/user/repos?sort=updated")

    def branches(self, o, r):
        return self.halaman("/repos/%s/%s/branches" % (o, r))

    def hapus_repo(self, o, r):
        """Menghapus seluruh repository; memerlukan izin delete_repo / administration."""
        return self.req("DELETE", "/repos/%s/%s" % (o, r), retries=0)

    def ganti_nama_repo(self, o, r, nama_baru):
        """Mengganti nama repository melalui GitHub REST API."""
        return self.req("PATCH", "/repos/%s/%s" % (o, r), {"name": nama_baru}, retries=0)

    def pohon_branch(self, o, r, branch):
        """Ambil tree recursive pada branch; kembalikan head dan tree."""
        head, tree_sha = self.head(o, r, branch)
        tree = self.tree(o, r, tree_sha)
        return head, tree
        return self.halaman("/repos/%s/%s/branches" % (o, r))

    def head(self, o, r, b):
        x = self.req("GET", "/repos/%s/%s/branches/%s" % (o, r, urllib.parse.quote(b, safe="")))
        return x["commit"]["sha"], x["commit"]["commit"]["tree"]["sha"]

    def tree(self, o, r, tree_sha):
        return self.req("GET", "/repos/%s/%s/git/trees/%s?recursive=1" % (o, r, tree_sha))

    def blob(self, o, r, sha):
        x = self.req("GET", "/repos/%s/%s/git/blobs/%s" % (o, r, sha))
        if x.get("encoding") == "base64":
            return base64.b64decode(x.get("content", ""))
        return (x.get("content") or "").encode("utf-8")

    def buat_blob(self, o, r, data):
        x = self.req("POST", "/repos/%s/%s/git/blobs" % (o, r),
                     {"content": base64.b64encode(data).decode(), "encoding": "base64"})
        return x["sha"]

    def commits(self, o, r, b, halaman):
        return self.req("GET", "/repos/%s/%s/commits?sha=%s&per_page=100&page=%d" % (o, r, urllib.parse.quote(b, safe=""), halaman))

    def tanggal_berkas(self, o, r, b, path):
        """Tanggal commit terakhir yang menyentuh satu berkas (1 permintaan)."""
        x = self.req("GET", "/repos/%s/%s/commits?sha=%s&path=%s&per_page=1" % (
            o, r, urllib.parse.quote(b, safe=""), urllib.parse.quote(path, safe="/")))
        return parse_iso(x[0]["commit"]["committer"]["date"]) if isinstance(x, list) and x else None

    def commit_detail(self, o, r, sha):
        return self.req("GET", "/repos/%s/%s/commits/%s" % (o, r, sha))

    def orgs(self):
        return self.halaman("/user/orgs")

    def buat_repo(self, pemilik, login, data):
        path = "/user/repos" if pemilik == login else "/orgs/%s/repos" % urllib.parse.quote(pemilik, safe="")
        try:
            return self.req("POST", path, data, retries=0)
        except GitHubError as e:
            if e.code in (403, 404):
                raise GitHubError(str(e) + "\n\nMembuat repository butuh token KLASIK dengan izin 'repo' "
                                  "(token fine-grained umumnya tidak bisa membuat repo di akun pribadi).", e.code)
            raise

    def buat_branch(self, o, r, nama, sha):
        return self.req("POST", "/repos/%s/%s/git/refs" % (o, r), {"ref": "refs/heads/" + nama, "sha": sha}, retries=0)

    def hapus_branch(self, o, r, nama):
        return self.req("DELETE", "/repos/%s/%s/git/refs/heads/%s" % (o, r, urllib.parse.quote(nama, safe="/")))

    def ganti_nama_branch(self, o, r, lama, baru):
        return self.req("POST", "/repos/%s/%s/branches/%s/rename" % (o, r, urllib.parse.quote(lama, safe="")), {"new_name": baru}, retries=0)

    def commit_info(self, o, r, sha):
        return self.req("GET", "/repos/%s/%s/git/commits/%s" % (o, r, sha))

    def commit_pohon(self, o, r, branch, head_sha, tree_sha, pesan):
        """Commit baru yang memakai pohon (tree) yang sudah ada; dipakai untuk 'Urungkan commit terakhir'."""
        commit = self.req("POST", "/repos/%s/%s/git/commits" % (o, r), {"message": pesan, "tree": tree_sha, "parents": [head_sha]})
        self.req("PATCH", "/repos/%s/%s/git/refs/heads/%s" % (o, r, urllib.parse.quote(branch, safe="/")),
                 {"sha": commit["sha"], "force": False})
        tgl = (commit.get("committer") or commit.get("author") or {}).get("date")
        return {"sha": commit["sha"], "date": tgl}

    def zipball(self, o, r, ref, tujuan, progress=None, batal=None):
        """Unduh seluruh isi branch sebagai ZIP. Token TIDAK dikirim ke alamat unduhan (hasil pengalihan)."""
        class TanpaAlih(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        q = urllib.request.Request(API + "/repos/%s/%s/zipball/%s" % (o, r, urllib.parse.quote(ref, safe="")))
        q.add_header("Authorization", "Bearer " + self.token)
        q.add_header("Accept", "application/vnd.github+json")
        q.add_header("User-Agent", "GitHub-Transfer-Tool-V6")
        lokasi, resp = None, None
        try:
            resp = urllib.request.build_opener(TanpaAlih).open(q, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                lokasi = e.headers.get("Location")
            else:
                raise GitHubError(self._pesan(e.code, str(e)), e.code)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise GitHubError("Koneksi internet bermasalah: %s" % getattr(e, "reason", e))
        if lokasi:
            resp = urllib.request.urlopen(urllib.request.Request(lokasi, headers={"User-Agent": "GitHub-Transfer-Tool-V6"}), timeout=120)
        total = int(resp.headers.get("Content-Length") or 0)
        sementara = str(tujuan) + ".part"
        selesai = 0
        try:
            with resp, open(sementara, "wb") as f:
                while True:
                    if batal is not None and batal.is_set():
                        raise Cancelled()
                    potong = resp.read(256 * 1024)
                    if not potong:
                        break
                    f.write(potong)
                    selesai += len(potong)
                    if progress:
                        progress(selesai, total or selesai, "Mengunduh ZIP: %s" % fmt_size(selesai))
            os.replace(sementara, tujuan)
        except BaseException:
            try:
                os.remove(sementara)
            except OSError:
                pass
            raise
        return selesai

    def commit_perubahan(self, o, r, branch, puts, dels, pesan, progress=None, batal=None):
        """Satu commit berisi banyak perubahan.
        puts = daftar {path, data (bytes atau fungsi) ATAU sha, mode}; dels = daftar path yang dihapus."""
        head_sha, tree_sha = self.head(o, r, branch)
        entri, total, selesai = [], len(puts) + 3, 0
        for p in puts:
            if batal is not None and batal.is_set():
                raise Cancelled()
            if p.get("sha"):
                sha = p["sha"]
            else:
                data = p["data"]() if callable(p["data"]) else p["data"]
                sha = self.buat_blob(o, r, data)
            entri.append({"path": p["path"], "mode": p.get("mode", "100644"), "type": "blob", "sha": sha})
            selesai += 1
            if progress:
                progress(selesai, total, "Mengirim %d/%d: %s" % (selesai, len(puts), nama_akhir(p["path"])))
        for path in dels:
            entri.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
        if batal is not None and batal.is_set():
            raise Cancelled()
        if progress:
            progress(selesai, total, "Membuat commit…")
        pohon = self.req("POST", "/repos/%s/%s/git/trees" % (o, r), {"base_tree": tree_sha, "tree": entri})
        commit = self.req("POST", "/repos/%s/%s/git/commits" % (o, r),
                          {"message": pesan, "tree": pohon["sha"], "parents": [head_sha]})
        self.req("PATCH", "/repos/%s/%s/git/refs/heads/%s" % (o, r, urllib.parse.quote(branch, safe="/")),
                 {"sha": commit["sha"], "force": False})
        if progress:
            progress(total, total, "Selesai")
        tgl = (commit.get("committer") or commit.get("author") or {}).get("date")
        return {"sha": commit["sha"], "date": tgl}


# ----------------------------------------------------------------------------- dialog konfirmasi unggah
class DialogUnggah(tk.Toplevel):
    """Menampilkan rencana unggah: status tiap berkas, peringatan, dan pesan commit."""

    def __init__(self, app, rows, dilewati, header):
        super().__init__(app)
        self.app, self.rows, self.hasil = app, rows, None
        pal = app.pal
        self.title("Konfirmasi unggah")
        self.configure(bg=pal["bg"])
        self.transient(app)
        self.minsize(720, 460)
        raya = ttk.Frame(self)
        raya.pack(fill="both", expand=True)
        ttk.Label(raya, text=header, style="Bold.TLabel", wraplength=920, justify="left").pack(anchor="w", padx=10, pady=(10, 4))
        kerangka = ttk.Frame(raya)
        kerangka.pack(fill="both", expand=True, padx=10)
        self.tv = ttk.Treeview(kerangka, columns=("status", "target", "size", "note"), show="headings", selectmode="browse")
        for c, t, w in (("status", "Status", 210), ("target", "Tujuan di repo", 400), ("size", "Ukuran", 80), ("note", "Catatan", 230)):
            self.tv.heading(c, text=t)
            self.tv.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(kerangka, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tv.pack(side="left", fill="both", expand=True)
        for nama, warna in (("ok", pal["ok"]), ("info", pal["info"]), ("redup", pal["muted"]), ("warn", pal["warn"])):
            self.tv.tag_configure(nama, foreground=warna)
        self.iids = [self.tv.insert("", "end") for _ in rows]
        self.tv.bind("<Double-1>", self._ganda)
        if dilewati:
            ttk.Label(raya, style="Muted.TLabel", wraplength=920, justify="left",
                      text="Folder dilewati karena aturan abaikan: " + ", ".join(dilewati[:8]) +
                           (" … (+%d)" % (len(dilewati) - 8) if len(dilewati) > 8 else "")).pack(anchor="w", padx=10, pady=(4, 0))
        self.v_abai = tk.BooleanVar(value=False)
        n_abai = sum(1 for x in rows if x["abai"])
        if n_abai:
            ttk.Checkbutton(raya, variable=self.v_abai, command=self._segarkan,
                            text="Sertakan juga %d berkas yang cocok aturan abaikan (.gitignore atau bawaan)" % n_abai).pack(anchor="w", padx=10, pady=(6, 0))
        ttk.Label(raya, style="Muted.TLabel", text="Klik dua kali baris berstatus 'Berubah' untuk melihat apa yang berubah.").pack(anchor="w", padx=10, pady=(4, 0))
        self.lbl_warn = ttk.Label(raya, style="Warn.TLabel", wraplength=920, justify="left")
        self.lbl_warn.pack(anchor="w", padx=10, pady=(6, 0))
        self.v_yakin = tk.BooleanVar(value=False)
        self.f_yakin = ttk.Frame(raya)
        self.f_yakin.pack(fill="x", padx=10)
        self.cb_yakin = ttk.Checkbutton(self.f_yakin, variable=self.v_yakin, command=self._segarkan,
                                        text="Saya yakin tujuannya sudah benar, tetap unggah")
        baris = ttk.Frame(raya)
        baris.pack(fill="x", padx=10, pady=(8, 0))
        ttk.Label(baris, text="Pesan commit").pack(side="left")
        self.v_pesan = tk.StringVar()
        self.pesan_default = ""
        ttk.Entry(baris, textvariable=self.v_pesan).pack(side="left", fill="x", expand=True, padx=8)
        self.lbl_ringkas = ttk.Label(raya, style="Bold.TLabel")
        self.lbl_ringkas.pack(anchor="w", padx=10, pady=(8, 0))
        tombol = ttk.Frame(raya)
        tombol.pack(fill="x", padx=10, pady=10)
        ttk.Button(tombol, text="Batal", command=self.destroy).pack(side="right")
        self.btn_ok = ttk.Button(tombol, text="Unggah", command=self.ok)
        self.btn_ok.pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        self._segarkan()
        self.update_idletasks()
        lebar, tinggi = 960, 600
        x = max(app.winfo_rootx() + (app.winfo_width() - lebar) // 2, 0)
        y = max(app.winfo_rooty() + (app.winfo_height() - tinggi) // 2, 0)
        self.geometry("%dx%d+%d+%d" % (lebar, tinggi, x, y))
        app._titlebar(self)
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_set()

    def _ganda(self, ev):
        iid = self.tv.identify_row(ev.y)
        if iid in self.iids:
            x = self.rows[self.iids.index(iid)]
            if x["state"] == "berubah":
                self.app.tampil_diff(x["target"], x["local"], self)

    def dipilih(self):
        return [x for x in self.rows if x["state"] in ("baru", "berubah") and (not x["abai"] or self.v_abai.get())]

    def _label(self, x):
        s = x["state"]
        if s == "sama":
            return "Sama persis (dilewati)"
        if s == "besar":
            return "Terlalu besar, lebih dari 100 MB (dilewati)"
        if s == "dupe":
            return "Tujuan ganda (dilewati)"
        if s == "bentrok":
            return "Bentrok dengan folder/berkas (dilewati)"
        dasar = "Baru" if s == "baru" else "Berubah"
        if x["abai"]:
            return dasar + (" – diabaikan, DISERTAKAN" if self.v_abai.get() else " – diabaikan (dilewati)")
        return dasar

    def _segarkan(self):
        pilih = self.dipilih()
        ada = set(id(x) for x in pilih)
        for iid, x in zip(self.iids, self.rows):
            catatan = x["note"]
            if x["abai"]:
                catatan = ("cocok aturan: %s" % x["abai"]) + (" | " + catatan if catatan else "")
            tag = "redup" if x["state"] == "sama" else "warn" if x["state"] in ("besar", "dupe", "bentrok") else \
                  ("warn" if x["abai"] and id(x) not in ada else ("ok" if x["state"] == "baru" else "info"))
            self.tv.item(iid, values=(self._label(x), x["target"], fmt_size(x["size"]), catatan), tags=(tag,))
        peringatan = []
        for x in pilih:
            if x["warn"]:
                peringatan.append("• %s: berkas bernama sama sudah ada di %s, padahal kamu mengunggah ke %s"
                                  % (nama_akhir(x["target"]), ", ".join("/" + w for w in x["warn"][:3]), "/" + x["target"]))
            if x["size"] >= BESAR:
                peringatan.append("• %s berukuran %s (besar)" % (nama_akhir(x["target"]), fmt_size(x["size"])))
        if peringatan:
            self.lbl_warn.configure(text="PERHATIAN:\n" + "\n".join(peringatan[:8]) + ("\n…" if len(peringatan) > 8 else ""))
            if not self.cb_yakin.winfo_ismapped():
                self.cb_yakin.pack(anchor="w", pady=(4, 0))
        else:
            self.lbl_warn.configure(text="")
            self.cb_yakin.pack_forget()
            self.v_yakin.set(False)
        baru = sum(1 for x in pilih if x["state"] == "baru")
        ubah = len(pilih) - baru
        lewat = len(self.rows) - len(pilih)
        self.lbl_ringkas.configure(text="Diunggah: %d berkas (%d baru, %d berubah) dalam 1 commit.  Dilewati: %d." % (len(pilih), baru, ubah, lewat))
        default = ("Upload " + pilih[0]["target"]) if len(pilih) == 1 else "Upload %d berkas" % len(pilih)
        if self.v_pesan.get() in ("", self.pesan_default):
            self.v_pesan.set(default)
        self.pesan_default = default
        butuh_yakin = bool(peringatan) and any(x["warn"] for x in pilih)
        self.btn_ok.configure(state="normal" if pilih and (not butuh_yakin or self.v_yakin.get()) else "disabled")

    def ok(self):
        pilih = self.dipilih()
        if not pilih:
            return
        self.hasil = (pilih, self.v_pesan.get().strip() or self.pesan_default)
        self.destroy()


# ----------------------------------------------------------------------------- dialog teks (lihat isi, perbandingan)
class DialogTeks(tk.Toplevel):
    """Jendela baca-saja untuk isi berkas atau perbedaan. Isi dimuat di latar belakang."""

    def __init__(self, app, judul, muat, induk_modal=None):
        super().__init__(app)
        self.app, self.induk_modal = app, induk_modal
        pal = app.pal
        self.title(judul)
        self.configure(bg=pal["bg"])
        self.transient(induk_modal or app)
        raya = ttk.Frame(self)
        raya.pack(fill="both", expand=True)
        bawah = ttk.Frame(raya)
        bawah.pack(side="bottom", fill="x", padx=8, pady=6)
        self.lbl = ttk.Label(bawah, text="Memuat…", style="Muted.TLabel")
        self.lbl.pack(side="left")
        ttk.Button(bawah, text="Tutup", command=self.destroy).pack(side="right")
        ttk.Button(bawah, text="Salin semua", command=self._salin).pack(side="right", padx=6)
        kerangka = ttk.Frame(raya)
        kerangka.pack(fill="both", expand=True, padx=8, pady=(8, 0))
        from tkinter import font as tkfont
        self.txt = tk.Text(kerangka, wrap="none", font=tkfont.nametofont("TkFixedFont"), bg=pal["panel"], fg=pal["fg"],
                           insertbackground=pal["fg"], selectbackground=pal["sel_bg"], selectforeground=pal["sel_fg"],
                           relief="flat", highlightthickness=1, highlightbackground=pal["border"], undo=False)
        sy = ttk.Scrollbar(kerangka, orient="vertical", command=self.txt.yview)
        sx = ttk.Scrollbar(raya, orient="horizontal", command=self.txt.xview)
        self.txt.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        sy.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="both", expand=True)
        sx.pack(fill="x", padx=8)
        for tag, warna in (("tambah", pal["ok"]), ("hapus", pal["warn"]), ("info", pal["info"]), ("redup", pal["muted"]), ("kepala", pal["fg"])):
            self.txt.tag_configure(tag, foreground=warna)
        self.txt.tag_configure("kepala", font=app._font_tebal)
        self.txt.configure(state="disabled")
        self.bind("<Escape>", lambda e: self.destroy())
        self.q = queue.Queue()
        threading.Thread(target=self._kerja, args=(muat,), daemon=True).start()
        self.after(60, self._poll)
        self.update_idletasks()
        lebar, tinggi = 940, 640
        x = max(app.winfo_rootx() + (app.winfo_width() - lebar) // 2, 0)
        y = max(app.winfo_rooty() + (app.winfo_height() - tinggi) // 2, 0)
        self.geometry("%dx%d+%d+%d" % (lebar, tinggi, x, y))
        app._titlebar(self)
        if induk_modal is not None:
            try:
                self.wait_visibility()
                self.grab_set()
            except tk.TclError:
                pass

    def _kerja(self, muat):
        try:
            self.q.put(("ok", muat()))
        except BaseException as e:  # noqa
            self.q.put(("err", str(e) if isinstance(e, GitHubError) else "%s: %s" % (type(e).__name__, e)))

    def _poll(self):
        try:
            jenis, isi = self.q.get_nowait()
        except queue.Empty:
            if self.winfo_exists():
                self.after(60, self._poll)
            return
        if not self.winfo_exists():
            return
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        if jenis == "ok":
            for teks, tag in isi:
                self.txt.insert("end", teks, tag) if tag else self.txt.insert("end", teks)
            self.lbl.configure(text="%d baris" % int(self.txt.index("end-1c").split(".")[0]))
        else:
            self.txt.insert("end", "Gagal memuat:\n" + isi, "hapus")
            self.lbl.configure(text="Gagal")
        self.txt.configure(state="disabled")

    def _salin(self):
        self.clipboard_clear()
        self.clipboard_append(self.txt.get("1.0", "end-1c"))
        self.lbl.configure(text="Disalin ke papan klip.")

    def isi(self):
        return self.txt.get("1.0", "end-1c")

    def destroy(self):
        induk = self.induk_modal
        super().destroy()
        if induk is not None:
            try:
                induk.grab_set()
            except tk.TclError:
                pass


# ----------------------------------------------------------------------------- dialog repo baru
GITIGNORE_PILIHAN = ["(tanpa)", "Python", "Node", "Java", "C++", "Go", "Rust", "VisualStudio", "Unity", "Android", "Swift"]
LISENSI_PILIHAN = {"(tanpa)": None, "MIT": "mit", "Apache-2.0": "apache-2.0", "GPL-3.0": "gpl-3.0",
                   "BSD-3-Clause": "bsd-3-clause", "Unlicense": "unlicense"}


class DialogRepoBaru(tk.Toplevel):
    def __init__(self, app, login, orgs, sudah_ada):
        super().__init__(app)
        self.hasil, self.sudah_ada = None, sudah_ada
        pal = app.pal
        self.title("Repo baru")
        self.configure(bg=pal["bg"])
        self.transient(app)
        self.resizable(False, False)
        raya = ttk.Frame(self, padding=12)
        raya.pack(fill="both", expand=True)
        baris = 0

        def label(teks):
            ttk.Label(raya, text=teks).grid(row=baris, column=0, sticky="w", pady=4, padx=(0, 10))
        label("Pemilik")
        self.v_pemilik = tk.StringVar(value=login)
        self.cb_pemilik = ttk.Combobox(raya, textvariable=self.v_pemilik, state="readonly", values=[login] + list(orgs), width=34)
        self.cb_pemilik.grid(row=baris, column=1, sticky="w")
        baris += 1
        label("Nama repo")
        self.v_nama = tk.StringVar()
        self.v_nama.trace_add("write", lambda *a: self._cek())
        ttk.Entry(raya, textvariable=self.v_nama, width=37).grid(row=baris, column=1, sticky="w")
        baris += 1
        self.lbl_nama = ttk.Label(raya, text="", style="Warn.TLabel")
        self.lbl_nama.grid(row=baris, column=1, sticky="w")
        baris += 1
        label("Deskripsi (opsional)")
        self.v_desk = tk.StringVar()
        ttk.Entry(raya, textvariable=self.v_desk, width=37).grid(row=baris, column=1, sticky="w")
        baris += 1
        label("Visibilitas")
        self.v_vis = tk.StringVar(value="privat")
        kv = ttk.Frame(raya)
        kv.grid(row=baris, column=1, sticky="w")
        ttk.Radiobutton(kv, text="Privat (hanya kamu)", variable=self.v_vis, value="privat").pack(side="left")
        ttk.Radiobutton(kv, text="Publik (semua orang)", variable=self.v_vis, value="publik").pack(side="left", padx=10)
        baris += 1
        label("Isi awal")
        self.v_readme = tk.BooleanVar(value=True)
        ttk.Checkbutton(raya, text="README awal (wajib, agar branch pertama ada)", variable=self.v_readme, state="disabled").grid(row=baris, column=1, sticky="w")
        baris += 1
        label("Templat .gitignore")
        self.v_gi = tk.StringVar(value="(tanpa)")
        cb1 = ttk.Combobox(raya, textvariable=self.v_gi, state="readonly", values=GITIGNORE_PILIHAN, width=34)
        cb1.grid(row=baris, column=1, sticky="w")
        baris += 1
        label("Lisensi")
        self.v_lis = tk.StringVar(value="(tanpa)")
        cb2 = ttk.Combobox(raya, textvariable=self.v_lis, state="readonly", values=list(LISENSI_PILIHAN), width=34)
        cb2.grid(row=baris, column=1, sticky="w")
        app.combos += [self.cb_pemilik, cb1, cb2]
        baris += 1
        tombol = ttk.Frame(raya)
        tombol.grid(row=baris, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(tombol, text="Batal", command=self.destroy).pack(side="right")
        self.btn_ok = ttk.Button(tombol, text="Buat repo", command=self.ok, state="disabled")
        self.btn_ok.pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        self.cb_pemilik.bind("<<ComboboxSelected>>", lambda e: self._cek())
        self.update_idletasks()
        x = max(app.winfo_rootx() + (app.winfo_width() - self.winfo_reqwidth()) // 2, 0)
        y = max(app.winfo_rooty() + (app.winfo_height() - self.winfo_reqheight()) // 3, 0)
        self.geometry("+%d+%d" % (x, y))
        app._titlebar(self)
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass

    def _cek(self):
        n = self.v_nama.get().strip()
        if not n:
            pesan, ok = "", False
        elif not nama_repo_sah(n):
            pesan, ok = "Hanya huruf, angka, titik, minus, garis bawah (maks 100).", False
        elif (self.v_pemilik.get() + "/" + n).lower() in self.sudah_ada:
            pesan, ok = "Repo '%s/%s' sudah ada." % (self.v_pemilik.get(), n), False
        else:
            pesan, ok = "", True
        self.lbl_nama.configure(text=pesan)
        self.btn_ok.configure(state="normal" if ok else "disabled")

    def ok(self):
        if self.v_vis.get() == "publik" and not messagebox.askyesno(
                "Repo publik", "Repo PUBLIK bisa dilihat dan disalin siapa saja di internet.\n\nTetap buat repo publik?", parent=self):
            return
        gi = self.v_gi.get()
        self.hasil = dict(owner=self.v_pemilik.get(), name=self.v_nama.get().strip(), description=self.v_desk.get().strip(),
                          private=self.v_vis.get() != "publik", gitignore=None if gi == "(tanpa)" else gi,
                          license=LISENSI_PILIHAN.get(self.v_lis.get()))
        self.destroy()


# ----------------------------------------------------------------------------- dialog bandingkan folder lokal
class DialogBandingkan(tk.Toplevel):
    STATUS = {"beda": "Berbeda", "baru": "Baru (belum ada di repo)", "repo": "Hanya ada di repo", "sama": "Sama persis",
              "besar": "Terlalu besar (>100 MB)", "bentrok": "Bentrok"}
    FILTER = ["Perbedaan (berbeda, baru, hanya di repo)", "Hanya yang berbeda", "Hanya yang baru", "Hanya di repo", "Semua, termasuk yang sama"]

    def __init__(self, app, rows, header, info_abai):
        super().__init__(app)
        self.app, self.rows, self.hasil, self.iid_row = app, rows, None, {}
        pal = app.pal
        self.title("Bandingkan folder lokal dengan repo")
        self.configure(bg=pal["bg"])
        self.transient(app)
        self.minsize(820, 480)
        raya = ttk.Frame(self)
        raya.pack(fill="both", expand=True)
        ttk.Label(raya, text=header, style="Bold.TLabel", wraplength=1000, justify="left").pack(anchor="w", padx=10, pady=(10, 2))
        if info_abai:
            ttk.Label(raya, text=info_abai, style="Muted.TLabel", wraplength=1000, justify="left").pack(anchor="w", padx=10)
        bar = ttk.Frame(raya)
        bar.pack(fill="x", padx=10, pady=(8, 4))
        ttk.Label(bar, text="Tampilkan").pack(side="left")
        self.v_filter = tk.StringVar(value=self.FILTER[0])
        cb = ttk.Combobox(bar, textvariable=self.v_filter, state="readonly", values=self.FILTER, width=40)
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._tampil())
        app.combos.append(cb)
        ttk.Button(bar, text="Centang semua yang berbeda dan baru", command=self._centang_unggah).pack(side="left", padx=(10, 4))
        ttk.Button(bar, text="Kosongkan centang", command=self._kosong).pack(side="left")
        kerangka = ttk.Frame(raya)
        kerangka.pack(fill="both", expand=True, padx=10)
        self.tv = ttk.Treeview(kerangka, columns=("pilih", "status", "path", "lokal", "repo", "catatan"), show="headings", selectmode="browse")
        for c, t, w, a in (("pilih", "Pilih", 50, "center"), ("status", "Status", 215, "w"), ("path", "Path di repo", 360, "w"),
                           ("lokal", "Lokal", 80, "e"), ("repo", "Repo", 80, "e"), ("catatan", "Catatan", 230, "w")):
            self.tv.heading(c, text=t)
            self.tv.column(c, width=w, anchor=a, stretch=(c == "path"))
        sb = ttk.Scrollbar(kerangka, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tv.pack(side="left", fill="both", expand=True)
        for nama, warna in (("ok", pal["ok"]), ("info", pal["info"]), ("redup", pal["muted"]), ("warn", pal["warn"])):
            self.tv.tag_configure(nama, foreground=warna)
        self.tv.bind("<Button-1>", self._klik)
        self.tv.bind("<Double-1>", self._ganda)
        ttk.Label(raya, text="Klik kotak di kolom Pilih untuk mencentang. Klik dua kali baris 'Berbeda' untuk melihat perubahannya.",
                  style="Muted.TLabel").pack(anchor="w", padx=10, pady=(4, 0))
        self.lbl_warn = ttk.Label(raya, style="Warn.TLabel", wraplength=1000, justify="left")
        self.lbl_warn.pack(anchor="w", padx=10, pady=(4, 0))
        self.v_timpa = tk.BooleanVar(value=False)
        self.v_hapus = tk.BooleanVar(value=False)
        self.f_yakin = ttk.Frame(raya)
        self.f_yakin.pack(fill="x", padx=10)
        self.cb_timpa = ttk.Checkbutton(self.f_yakin, variable=self.v_timpa, command=self._ringkas,
                                        text="Saya yakin: berkas lokal yang lebih lama tetap menimpa versi repo yang lebih baru")
        self.cb_hapus = ttk.Checkbutton(self.f_yakin, variable=self.v_hapus, command=self._ringkas,
                                        text="Saya yakin: berkas yang dicentang 'Hanya ada di repo' dihapus dari repo")
        baris = ttk.Frame(raya)
        baris.pack(fill="x", padx=10, pady=(6, 0))
        ttk.Label(baris, text="Pesan commit").pack(side="left")
        self.v_pesan = tk.StringVar()
        self.pesan_default = ""
        ttk.Entry(baris, textvariable=self.v_pesan).pack(side="left", fill="x", expand=True, padx=8)
        self.lbl_ringkas = ttk.Label(raya, style="Bold.TLabel")
        self.lbl_ringkas.pack(anchor="w", padx=10, pady=(6, 0))
        tombol = ttk.Frame(raya)
        tombol.pack(fill="x", padx=10, pady=10)
        ttk.Button(tombol, text="Batal", command=self.destroy).pack(side="right")
        self.btn_ok = ttk.Button(tombol, text="Terapkan yang dicentang (1 commit)", command=self.ok)
        self.btn_ok.pack(side="right", padx=8)
        for x in rows:
            x["cek"] = x["kind"] in ("beda", "baru") and not x["lebih_baru_repo"]
        self.bind("<Escape>", lambda e: self.destroy())
        self._tampil()
        self.update_idletasks()
        lebar, tinggi = 1040, 680
        px = max(app.winfo_rootx() + (app.winfo_width() - lebar) // 2, 0)
        py = max(app.winfo_rooty() + (app.winfo_height() - tinggi) // 2, 0)
        self.geometry("%dx%d+%d+%d" % (lebar, tinggi, px, py))
        app._titlebar(self)
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass

    def _boleh(self, x):
        return x["kind"] in ("beda", "baru", "repo")

    def _terlihat(self):
        f = self.v_filter.get()
        kind = {self.FILTER[1]: ("beda",), self.FILTER[2]: ("baru",), self.FILTER[3]: ("repo",)}.get(f)
        if f == self.FILTER[4]:
            return list(self.rows)
        return [x for x in self.rows if x["kind"] in (kind or ("beda", "baru", "repo", "besar", "bentrok"))]

    def _tampil(self):
        self.tv.delete(*self.tv.get_children())
        self.iid_row = {}
        for x in self._terlihat():
            iid = self.tv.insert("", "end")
            self.iid_row[iid] = x
        self._segarkan_baris()

    def _segarkan_baris(self):
        for iid, x in self.iid_row.items():
            kotak = ("☑" if x["cek"] else "☐") if self._boleh(x) else ""
            catatan = x["note"]
            tag = {"beda": "info", "baru": "ok", "repo": "warn", "sama": "redup"}.get(x["kind"], "warn")
            if x["lebih_baru_repo"]:
                tag = "warn"
            self.tv.item(iid, values=(kotak, self.STATUS[x["kind"]], x["target"], fmt_size(x["size_lokal"]) if x["size_lokal"] is not None else "",
                                      fmt_size(x["size_repo"]) if x["size_repo"] is not None else "", catatan), tags=(tag,))
        self._ringkas()

    def _klik(self, ev):
        if self.tv.identify_region(ev.x, ev.y) != "cell" or self.tv.identify_column(ev.x) != "#1":
            return
        iid = self.tv.identify_row(ev.y)
        x = self.iid_row.get(iid)
        if x and self._boleh(x):
            x["cek"] = not x["cek"]
            self._segarkan_baris()
        return "break"

    def _ganda(self, ev):
        iid = self.tv.identify_row(ev.y)
        x = self.iid_row.get(iid)
        if x and x["kind"] == "beda" and self.tv.identify_column(ev.x) != "#1":
            self.app.tampil_diff(x["target"], x["local"], self)

    def _centang_unggah(self):
        for x in self.rows:
            if x["kind"] in ("beda", "baru"):
                x["cek"] = True
        self._segarkan_baris()

    def _kosong(self):
        for x in self.rows:
            x["cek"] = False
        self._segarkan_baris()

    def dipilih(self):
        return [x for x in self.rows if x["cek"] and self._boleh(x)]

    def _ringkas(self):
        pilih = self.dipilih()
        naik = [x for x in pilih if x["kind"] in ("beda", "baru")]
        hapus = [x for x in pilih if x["kind"] == "repo"]
        lebih_baru = [x for x in naik if x["lebih_baru_repo"]]
        peringatan = []
        if lebih_baru:
            peringatan.append("PERHATIAN: %d berkas lokal tampak LEBIH LAMA daripada versi di repo (mungkin diubah di GitHub): %s" % (
                len(lebih_baru), ", ".join(nama_akhir(x["target"]) for x in lebih_baru[:4])))
        if hapus:
            peringatan.append("PERHATIAN: %d berkas akan DIHAPUS dari repo." % len(hapus))
        for x in naik:
            if x["size_lokal"] and x["size_lokal"] >= BESAR:
                peringatan.append("%s berukuran %s (besar)." % (nama_akhir(x["target"]), fmt_size(x["size_lokal"])))
        self.lbl_warn.configure(text="\n".join(peringatan[:6]))
        for cb, perlu in ((self.cb_timpa, bool(lebih_baru)), (self.cb_hapus, bool(hapus))):
            if perlu and not cb.winfo_ismapped():
                cb.pack(anchor="w", pady=(2, 0))
            elif not perlu and cb.winfo_ismapped():
                cb.pack_forget()
        if not lebih_baru:
            self.v_timpa.set(False)
        if not hapus:
            self.v_hapus.set(False)
        baru = sum(1 for x in naik if x["kind"] == "baru")
        self.lbl_ringkas.configure(text="Diunggah: %d berkas (%d baru, %d berubah). Dihapus dari repo: %d." % (len(naik), baru, len(naik) - baru, len(hapus)))
        default = "Sinkronkan %d berkas dari folder lokal" % len(naik) + (" dan hapus %d" % len(hapus) if hapus else "")
        if self.v_pesan.get() in ("", self.pesan_default):
            self.v_pesan.set(default)
        self.pesan_default = default
        sah = bool(pilih) and (not lebih_baru or self.v_timpa.get()) and (not hapus or self.v_hapus.get())
        self.btn_ok.configure(state="normal" if sah else "disabled")

    def ok(self):
        pilih = self.dipilih()
        if not pilih:
            return
        self.hasil = ([x for x in pilih if x["kind"] in ("beda", "baru")], [x["target"] for x in pilih if x["kind"] == "repo"],
                      self.v_pesan.get().strip() or self.pesan_default)
        self.destroy()


# ----------------------------------------------------------------------------- aplikasi utama
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.set = muat_pengaturan()
        self.title(NAMA)
        try:
            self.geometry(self.set["geometry"])
        except tk.TclError:
            self.geometry("1120x740")
        self.minsize(900, 640)
        self.gh = None
        self.login = ""
        self.repo = None
        self.repo_map = {}
        self.entries = {}
        self.by_name = defaultdict(list)
        self.truncated = False
        self.head_sha = None
        self.ignore = AturanAbaikan(ABAIKAN_BAWAAN)
        self.date_state = {}
        self.paths = {}
        self.history = []
        self.q = queue.Queue()
        self.jobs = {"main": None, "dates": None}
        self.opened = set()
        self._built = False
        self.sort_col = self.set["sort_col"]
        self.sort_desc = bool(self.set["sort_desc"])
        self.ext_map = {"Semua jenis": None}
        self._after_cari = None
        self.combos = []
        self.pal = TEMA["light"]
        self.hist_win = None
        self._native = ttk.Style(self).theme_use()
        self._build()
        self.apply_theme(self.set.get("theme", "light"))
        self.after(80, self._pump)
        self.protocol("WM_DELETE_WINDOW", self._tutup)

    # ------------------------------------------------------------------ susunan layar
    def _build(self):
        atas = ttk.Frame(self, padding=(8, 8, 8, 2))
        atas.pack(fill="x")
        ttk.Label(atas, text="GitHub Token").pack(side="left")
        self.token = tk.StringVar()
        e = ttk.Entry(atas, textvariable=self.token, show="*", width=40)
        e.pack(side="left", padx=5)
        e.bind("<Return>", lambda ev: self.connect())
        ttk.Button(atas, text="Hubungkan", command=self.connect).pack(side="left")
        ttk.Button(atas, text="Semua repository…", command=self.repositori_saya).pack(side="left", padx=4)
        ttk.Button(atas, text="Segarkan (F5)", command=self.refresh).pack(side="left", padx=4)
        self.btn_tema = ttk.Button(atas, text="Tema gelap", command=self.ganti_tema)
        self.btn_tema.pack(side="right")

        g = ttk.LabelFrame(self, text="Repository dan branch", padding=6)
        g.pack(fill="x", padx=8, pady=4)
        ttk.Label(g, text="Repository").pack(side="left")
        self.rv = tk.StringVar()
        self.rc = ttk.Combobox(g, textvariable=self.rv, state="readonly", width=38)
        self.rc.pack(side="left", padx=5)
        self.rc.bind("<<ComboboxSelected>>", lambda ev: self.load_repo())
        ttk.Button(g, text="Repo baru…", command=self.repo_baru).pack(side="left", padx=(0, 4))
        ttk.Label(g, text="Branch").pack(side="left", padx=(10, 0))
        self.bv = tk.StringVar()
        self.bc = ttk.Combobox(g, textvariable=self.bv, state="readonly", width=28)
        self.bc.pack(side="left", padx=5)
        self.bc.bind("<<ComboboxSelected>>", lambda ev: self.load_tree())
        self.mb_branch = ttk.Menubutton(g, text="Kelola branch")
        self.menu_branch = tk.Menu(self.mb_branch, tearoff=0)
        for teks, fn in (("Branch baru…", self.branch_baru), ("Ganti nama branch…", self.ganti_nama_branch), ("Hapus branch…", self.hapus_branch)):
            self.menu_branch.add_command(label=teks, command=fn)
        self.mb_branch["menu"] = self.menu_branch
        self.mb_branch.pack(side="left")

        s = ttk.LabelFrame(self, text="Cari dan saring", padding=6)
        s.pack(fill="x", padx=8, pady=4)
        ttk.Label(s, text="Cari nama").pack(side="left")
        self.f_text = tk.StringVar()
        self.f_text.trace_add("write", lambda *a: self._tunda_cari())
        ttk.Entry(s, textvariable=self.f_text, width=22).pack(side="left", padx=(4, 10))
        ttk.Label(s, text="Jenis").pack(side="left")
        self.f_ext = tk.StringVar(value="Semua jenis")
        self.cb_ext = ttk.Combobox(s, textvariable=self.f_ext, state="readonly", width=20, values=["Semua jenis"])
        self.cb_ext.pack(side="left", padx=(4, 10))
        self.cb_ext.bind("<<ComboboxSelected>>", lambda ev: self.rebuild())
        ttk.Label(s, text="Diubah").pack(side="left")
        self.f_time = tk.StringVar(value="Kapan saja")
        self.cb_time = ttk.Combobox(s, textvariable=self.f_time, state="readonly", width=16,
                                    values=["Kapan saja", "24 jam terakhir", "7 hari terakhir", "30 hari terakhir"])
        self.cb_time.pack(side="left", padx=(4, 10))
        self.cb_time.bind("<<ComboboxSelected>>", lambda ev: self.rebuild())
        self.combos = [self.rc, self.bc, self.cb_ext, self.cb_time]
        self.flat = tk.BooleanVar(value=bool(self.set["flat"]))
        ttk.Checkbutton(s, text="Tampilan datar", variable=self.flat, command=self._ganti_datar).pack(side="left", padx=(0, 10))
        ttk.Button(s, text="Bersihkan saringan", command=self.bersihkan_filter).pack(side="left")
        self.jumlah = tk.StringVar(value="")

        bawah = ttk.Frame(self)
        bawah.pack(fill="x", side="bottom")
        self.status = tk.StringVar(value="Masukkan token, lalu klik Hubungkan.")
        self.pb = ttk.Progressbar(bawah, mode="determinate", length=170)
        self.pb.pack(side="left", padx=(8, 6), pady=4)
        self.btn_batal = ttk.Button(bawah, text="Batal", command=self.batalkan, state="disabled", width=7)
        self.btn_batal.pack(side="left")
        self.btn_lama = ttk.Button(bawah, text="Muat tanggal lebih lama", command=lambda: self.start_dates(True))
        self.btn_lama.pack(side="right", padx=(0, 8))
        self.tgl_status = tk.StringVar(value="")
        ttk.Label(bawah, textvariable=self.tgl_status, style="Muted.TLabel").pack(side="right", padx=10)
        ttk.Label(bawah, textvariable=self.status, style="Status.TLabel", relief="sunken", anchor="w", padding=4).pack(
            side="left", fill="x", expand=True, padx=8, pady=4)

        pan = ttk.Panedwindow(self, orient="horizontal")
        pan.pack(fill="both", expand=True, padx=8, pady=4)
        kiri = ttk.Frame(pan)
        kanan = ttk.Frame(pan, padding=8)
        pan.add(kiri, weight=4)
        pan.add(kanan, weight=1)
        self.tr = ttk.Treeview(kiri, columns=("kind", "size", "date"), show="tree headings", selectmode="extended")
        sb = ttk.Scrollbar(kiri, orient="vertical", command=self.tr.yview)
        self.tr.configure(yscrollcommand=sb.set)
        self.tr.column("#0", width=330)
        self.tr.column("kind", width=80)
        self.tr.column("size", width=85, anchor="e")
        self.tr.column("date", width=125)
        sb.pack(side="right", fill="y")
        self.tr.pack(side="left", fill="both", expand=True)
        self._judul_kolom()
        self.tr.bind("<<TreeviewSelect>>", lambda ev: self.update_loc())
        self.tr.bind("<Button-3>", self._menu_klik)
        self.tr.bind("<Double-1>", self._klik_ganda)
        self.tr.bind("<Delete>", lambda ev: self.hapus())
        self.tr.bind("<Control-a>", self.pilih_semua_berkas)
        self.tr.bind("<Control-A>", self.pilih_semua_berkas)
        self.bind("<F5>", lambda ev: self.refresh())

        self.loc = tk.StringVar(value="Lokasi: -")
        ttk.Label(kanan, textvariable=self.loc, wraplength=210, style="Bold.TLabel", justify="left").pack(anchor="w", pady=(0, 2))
        ttk.Label(kanan, textvariable=self.jumlah, style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        for teks, fn in (("Unggah file", self.upload_files), ("Unggah folder", self.upload_folder),
                         ("Unduh file/folder", self.unduh), ("Buat folder", self.buat_folder),
                         ("Ganti nama / pindahkan", self.ganti_nama), ("Pindahkan banyak berkas", self.pindahkan_terpilih),
                         ("Salin / pindahkan antar repository…", self.transfer_antar_repo), ("Hapus terpilih", self.hapus),
                         ("Bandingkan folder lokal…", self.bandingkan_lokal)):
            ttk.Button(kanan, text=teks, command=fn).pack(fill="x", pady=3)
        mb_lain = ttk.Menubutton(kanan, text="Lainnya")
        self.menu_lain = tk.Menu(mb_lain, tearoff=0)
        for teks, fn in (("Daftar semua repository…", self.repositori_saya), ("Salin / pindahkan antar repository…", self.transfer_antar_repo),
                         ("Hapus repository…", lambda: self._hapus_repository(self.repo["full_name"]) if self.repo else None),
                         ("Urungkan commit terakhir…", self.urungkan_commit), ("Cadangkan repo (ZIP)…", self.cadangkan_zip),
                         ("Riwayat aplikasi", self.lihat_riwayat)):
            self.menu_lain.add_command(label=teks, command=fn)
        mb_lain["menu"] = self.menu_lain
        mb_lain.pack(fill="x", pady=3)

        self.menu = tk.Menu(self, tearoff=0)
        for teks, fn in (("Unggah file ke sini…", self.upload_files), ("Unduh…", self.unduh),
                         ("Ganti nama / pindahkan…", self.ganti_nama), ("Pindahkan berkas terpilih…", self.pindahkan_terpilih),
                         ("Salin / pindahkan antar repository…", self.transfer_antar_repo), ("Hapus…", self.hapus),
                         ("Salin path", self.salin_path), ("Salin link GitHub", self.salin_link_item),
                         ("Salin link repository", self.salin_link_repo),
                         ("Salin link branch", self.salin_link_branch), ("Buka di browser", self.buka_browser)):
            self.menu.add_command(label=teks, command=fn)

    # ------------------------------------------------------------------ tema
    def _titlebar(self, jendela):
        """Judul jendela gelap di Windows 10/11 (jika didukung)."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            jendela.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(jendela.winfo_id())
            nilai = ctypes.c_int(1 if self.set.get("theme") == "dark" else 0)
            for atribut in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, atribut, ctypes.byref(nilai), ctypes.sizeof(nilai)) == 0:
                    break
        except Exception:
            pass

    def ganti_tema(self):
        self.apply_theme("light" if self.set.get("theme") == "dark" else "dark")
        simpan_pengaturan(self.set)

    def apply_theme(self, nama):
        from tkinter import font as tkfont
        self.set["theme"] = nama
        pal = self.pal = TEMA[nama]
        st = ttk.Style(self)
        tebal = tkfont.nametofont("TkDefaultFont").copy()
        tebal.configure(weight="bold")
        self._font_tebal = tebal
        if nama == "dark":
            st.theme_use("clam")
            st.configure(".", background=pal["bg"], foreground=pal["fg"], fieldbackground=pal["field"],
                         bordercolor=pal["border"], lightcolor=pal["border"], darkcolor=pal["border"],
                         troughcolor=pal["trough"], focuscolor=pal["sel_bg"], insertcolor=pal["fg"])
            st.configure("TFrame", background=pal["bg"])
            st.configure("TLabel", background=pal["bg"], foreground=pal["fg"])
            st.configure("TLabelframe", background=pal["bg"], bordercolor=pal["border"])
            st.configure("TLabelframe.Label", background=pal["bg"], foreground=pal["fg"])
            st.configure("TButton", background=pal["btn"], foreground=pal["fg"], bordercolor=pal["border"])
            st.map("TButton", background=[("active", pal["sel_bg"]), ("disabled", pal["bg"])],
                   foreground=[("disabled", pal["dis"])])
            st.configure("TEntry", fieldbackground=pal["field"], foreground=pal["fg"], insertcolor=pal["fg"])
            st.configure("TCombobox", fieldbackground=pal["field"], background=pal["btn"], foreground=pal["fg"],
                         arrowcolor=pal["fg"], selectbackground=pal["sel_bg"], selectforeground=pal["sel_fg"])
            st.map("TCombobox", fieldbackground=[("readonly", pal["field"])], foreground=[("readonly", pal["fg"])],
                   background=[("readonly", pal["btn"])], selectbackground=[("readonly", pal["field"])],
                   selectforeground=[("readonly", pal["fg"])])
            st.configure("Treeview", background=pal["panel"], fieldbackground=pal["panel"], foreground=pal["fg"], rowheight=22)
            st.map("Treeview", background=[("selected", pal["sel_bg"])], foreground=[("selected", pal["sel_fg"])])
            st.configure("Treeview.Heading", background=pal["head"], foreground=pal["fg"], relief="flat")
            st.map("Treeview.Heading", background=[("active", pal["btn"])])
            st.configure("TCheckbutton", background=pal["bg"], foreground=pal["fg"])
            st.map("TCheckbutton", background=[("active", pal["bg"])], foreground=[("disabled", pal["dis"])])
            st.configure("TPanedwindow", background=pal["bg"])
            st.configure("Horizontal.TProgressbar", background=pal["sel_bg"], troughcolor=pal["trough"])
            for gaya_sb in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
                st.configure(gaya_sb, background=pal["btn"], troughcolor=pal["trough"], arrowcolor=pal["fg"],
                             bordercolor=pal["border"], lightcolor=pal["btn"], darkcolor=pal["btn"])
                st.map(gaya_sb, background=[("active", pal["sel_bg"])], lightcolor=[("active", pal["sel_bg"])],
                       darkcolor=[("active", pal["sel_bg"])])
            st.configure("Status.TLabel", background=pal["panel"], foreground=pal["fg"])
            st.configure("TMenubutton", background=pal["btn"], foreground=pal["fg"], arrowcolor=pal["fg"], bordercolor=pal["border"])
            st.map("TMenubutton", background=[("active", pal["sel_bg"])], foreground=[("disabled", pal["dis"])])
            st.configure("TRadiobutton", background=pal["bg"], foreground=pal["fg"])
            st.map("TRadiobutton", background=[("active", pal["bg"])])
        else:
            st.theme_use(self._native)
            st.configure("Treeview", rowheight=22)
            st.configure("Status.TLabel")
        for gaya, warna in (("Warn.TLabel", pal["warn"]), ("Info.TLabel", pal["info"]), ("Muted.TLabel", pal["muted"])):
            if nama == "dark":
                st.configure(gaya, background=pal["bg"], foreground=warna)
            else:
                st.configure(gaya, foreground=warna)
        if nama == "dark":
            st.configure("Bold.TLabel", background=pal["bg"], foreground=pal["fg"], font=tebal)
        else:
            st.configure("Bold.TLabel", font=tebal)
        self.configure(bg=pal["bg"])
        self.combos = [c for c in self.combos if c.winfo_exists()]
        for mn in (self.menu, self.menu_branch, self.menu_lain):
            mn.configure(bg=pal["panel"], fg=pal["fg"], activebackground=pal["sel_bg"], activeforeground=pal["sel_fg"])
        self.option_add("*TCombobox*Listbox.background", pal["field"])
        self.option_add("*TCombobox*Listbox.foreground", pal["fg"])
        self.option_add("*TCombobox*Listbox.selectBackground", pal["sel_bg"])
        self.option_add("*TCombobox*Listbox.selectForeground", pal["sel_fg"])
        for cb in self.combos:
            try:
                pop = self.tk.call("ttk::combobox::PopdownWindow", str(cb))
                self.tk.call("%s.f.l" % pop, "configure", "-background", pal["field"], "-foreground", pal["fg"],
                             "-selectbackground", pal["sel_bg"], "-selectforeground", pal["sel_fg"])
            except tk.TclError:
                pass
        self.btn_tema.configure(text="Tema terang" if nama == "dark" else "Tema gelap")
        if self.hist_win is not None and self.hist_win.winfo_exists():
            self._warnai_riwayat()
        self._titlebar(self)

    # ------------------------------------------------------------------ pekerjaan latar belakang
    def post(self, fn, *args):
        self.q.put((fn, args))

    def _pump(self):
        self._tik = getattr(self, "_tik", 0) + 1
        if self._tik % 50 == 0:
            gc.collect()      # pembersihan siklus objek hanya di jalur utama (gc otomatis dimatikan di main())
        try:
            while True:
                fn, args = self.q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    self.log("Galat internal: " + traceback.format_exc().strip().splitlines()[-1])
        except queue.Empty:
            pass
        self.after(80, self._pump)

    def log(self, teks):
        self.history.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " | " + teks)

    def info(self, teks):
        self.status.set(teks)
        self.log(teks)

    def run_job(self, judul, work, done, slot="main", boleh_batal=True):
        if self.jobs[slot]:
            if slot == "main":
                messagebox.showinfo(NAMA, "Masih ada proses yang berjalan. Tunggu sebentar atau klik Batal.")
            return False
        batal = threading.Event()
        self.jobs[slot] = {"batal": batal, "judul": judul}
        if slot == "main":
            self.status.set(judul)
            self.pb.configure(mode="indeterminate")
            self.pb.start(12)
            self.btn_batal.configure(state="normal" if boleh_batal else "disabled")

        def progress(i, total, teks=""):
            self.post(self._progress, slot, i, total, teks)

        def target():
            try:
                hasil = work(progress, batal)
                self.post(self._job_selesai, slot, done, hasil, None)
            except BaseException as e:  # noqa
                self.post(self._job_selesai, slot, done, None, e)

        threading.Thread(target=target, daemon=True).start()
        return True

    def _progress(self, slot, i, total, teks):
        if slot == "main":
            if str(self.pb.cget("mode")) == "indeterminate":
                self.pb.stop()
                self.pb.configure(mode="determinate")
            self.pb.configure(maximum=max(total, 1), value=i)
            if teks:
                self.status.set(teks)
        else:
            self.tgl_status.set("Memuat tanggal %d/%d…" % (i, total))

    def _job_selesai(self, slot, done, hasil, err):
        self.jobs[slot] = None
        if slot == "main":
            self.pb.stop()
            self.pb.configure(mode="determinate", value=0)
            self.btn_batal.configure(state="disabled")
        if err is None:
            done(hasil)
            return
        if isinstance(err, Cancelled):
            self.info("Dibatalkan.")
            return
        pesan = str(err) if isinstance(err, GitHubError) else "%s: %s" % (type(err).__name__, err)
        self.log("Galat: " + pesan)
        if slot == "main":
            self.status.set("Gagal.")
            messagebox.showerror(NAMA, pesan)
        else:
            self.tgl_status.set("Gagal memuat tanggal: " + pesan[:70])

    def batalkan(self):
        j = self.jobs.get("main")
        if j:
            j["batal"].set()
            self.status.set("Membatalkan…")

    # ------------------------------------------------------------------ koneksi
    def connect(self):
        tok = self.token.get().strip()
        if not tok:
            return messagebox.showwarning("Token kosong", "Masukkan token GitHub.")
        self.gh = GH(tok)
        gh = self.gh

        def work(progress, batal):
            return gh.user(), gh.repos()

        def done(res):
            user, repos = res
            self.login = user.get("login", "")
            self.repo_map = {x["full_name"]: x for x in repos}
            self.rc["values"] = list(self.repo_map)
            if self.repo_map:
                awal = self.set.get("last_repo")
                self.rv.set(awal if awal in self.repo_map else next(iter(self.repo_map)))
                self.load_repo()
            self.info("Terhubung sebagai %s; repository: %d" % (user.get("login"), len(repos)))

        self.run_job("Menghubungkan…", work, done)

    def refresh(self):
        if not self.gh:
            return self.connect()
        gh, lama = self.gh, self.rv.get()

        def work(progress, batal):
            return gh.repos()

        def done(repos):
            self.repo_map = {x["full_name"]: x for x in repos}
            self.rc["values"] = list(self.repo_map)
            if lama in self.repo_map:
                self.rv.set(lama)
                if self.repo:
                    self.date_state.pop((self.repo["full_name"], self.bv.get()), None)
                self.load_repo()
            self.info("Repository diperbarui.")
        self.run_job("Menyegarkan…", work, done)

    def load_repo(self):
        if not self.gh or self.rv.get() not in self.repo_map:
            return
        self.repo = self.repo_map[self.rv.get()]
        o, r = self.repo["full_name"].split("/", 1)
        gh = self.gh

        def work(progress, batal):
            for i in range(5):
                nama = [x["name"] for x in gh.branches(o, r)]
                if nama or i == 4:
                    return nama
                time.sleep(1.2)   # repo yang baru dibuat kadang belum langsung punya branch

        def done(nama):
            self.bc["values"] = nama
            default = self.repo.get("default_branch", "main")
            pilih = self.set.get("last_branch") if self.set.get("last_repo") == self.repo["full_name"] and \
                self.set.get("last_branch") in nama else default
            self.bv.set(pilih if pilih in nama else (nama[0] if nama else ""))
            self.load_tree()
        self.run_job("Memuat branch…", work, done)

    def load_tree(self):
        if not self.gh or not self.repo or not self.bv.get():
            return
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh

        def work(progress, batal):
            head, tree_sha = gh.head(o, r, b)
            data = gh.tree(o, r, tree_sha)
            baris = []
            for x in data.get("tree", []):
                if x["path"] == ".gitignore" and x["type"] == "blob":
                    try:
                        baris = gh.blob(o, r, x["sha"]).decode("utf-8", "replace").splitlines()
                    except GitHubError:
                        baris = []
            return head, data, baris
        self.run_job("Memuat struktur dari branch %s…" % b, work, self._terapkan_pohon)

    def _terapkan_pohon(self, res):
        head, data, baris = res
        self.head_sha = head
        self.truncated = bool(data.get("truncated"))
        self.entries = {}
        self.by_name = defaultdict(list)
        for x in data.get("tree", []):
            if x["type"] in ("blob", "tree"):
                self.entries[x["path"]] = {"type": x["type"], "size": x.get("size", 0), "sha": x["sha"], "mode": x.get("mode", "100644")}
                if x["type"] == "blob":
                    self.by_name[nama_akhir(x["path"])].append(x["path"])
        self.ignore = AturanAbaikan(ABAIKAN_BAWAAN)
        for b in baris:
            self.ignore.tambah(b)
        if self.truncated:
            messagebox.showwarning("Pohon besar", "GitHub menandai daftar pohon terpotong; sebagian isi tidak tampil.\n"
                                                  "Operasi pada folder (hapus, pindah, unduh) dinonaktifkan agar tidak setengah-setengah.")
        kunci = (self.repo["full_name"], self.bv.get())
        st = self.date_state.get(kunci)
        if st and st["head"] != head:
            st = None
        if not st:
            st = {"head": head, "dates": {}, "list": [], "idx": 0, "page": 1, "exhausted": False, "akhir": False, "dimuat": False}
            self.date_state[kunci] = st
        self.set["last_repo"], self.set["last_branch"] = kunci
        self._isi_ext()
        self.rebuild()
        self.info("Struktur dimuat dari branch %s (%d berkas)%s." % (
            self.bv.get(), sum(1 for e in self.entries.values() if e["type"] == "blob"),
            "; aturan abaikan: %d pola" % len(self.ignore.aturan)))
        self._label_tanggal()
        if not st["dimuat"]:
            self.start_dates()

    # ------------------------------------------------------------------ tanggal berkas
    def _state(self):
        if not self.repo:
            return None
        return self.date_state.get((self.repo["full_name"], self.bv.get()))

    def _label_tanggal(self):
        st = self._state()
        if not st or not st["dimuat"]:
            return
        self.tgl_status.set("Tanggal dari %d commit terakhir%s" % (st["idx"], " (semua riwayat)" if st["exhausted"] else ""))
        self.btn_lama.configure(state="disabled" if st["exhausted"] else "normal")

    def start_dates(self, tambahan=False):
        st = self._state()
        if st is None or st["exhausted"]:
            return
        if self.jobs["dates"]:
            return
        jumlah = 100 if tambahan else int(self.set.get("commit_limit", 100))
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh
        kunci = (self.repo["full_name"], b)
        salinan = {"list": list(st["list"]), "idx": st["idx"], "page": st["page"], "exhausted": st["exhausted"], "akhir": st["akhir"]}

        def work(progress, batal):
            return self._muat_tanggal(gh, o, r, b, salinan, jumlah, progress, batal)

        def done(res):
            s = self.date_state.get(kunci)
            if s is None:
                return
            for k, v in res["dates"].items():
                s["dates"].setdefault(k, v)
            for k in ("list", "idx", "page", "exhausted", "akhir"):
                s[k] = res[k]
            s["dimuat"] = True
            if self._state() is s:
                self._label_tanggal()
                self.rebuild()
        self.tgl_status.set("Memuat tanggal…")
        self.run_job("Memuat tanggal", work, done, slot="dates")

    @staticmethod
    def _muat_tanggal(gh, o, r, b, s, jumlah, progress, batal):
        baru = {}
        mulai = s["idx"]
        target = mulai + jumlah
        with ThreadPoolExecutor(max_workers=6) as ex:
            while s["idx"] < target and not s["exhausted"]:
                if batal.is_set():
                    break
                if s["idx"] >= len(s["list"]):
                    if s["akhir"]:
                        s["exhausted"] = True
                        break
                    items = gh.commits(o, r, b, s["page"])
                    s["page"] += 1
                    if not items:
                        s["exhausted"] = True
                        break
                    s["list"] += [(c["sha"], c["commit"]["committer"]["date"]) for c in items]
                    if len(items) < 100:
                        s["akhir"] = True
                    continue
                kelompok = s["list"][s["idx"]:min(len(s["list"]), target, s["idx"] + 12)]
                hasil = [ex.submit(gh.commit_detail, o, r, sha) for sha, _ in kelompok]
                for (sha, tgl), f in zip(kelompok, hasil):
                    detail = f.result()
                    d = parse_iso(tgl)
                    for fl in detail.get("files", []):
                        if fl.get("status") != "removed":
                            baru.setdefault(fl["filename"], d)
                    s["idx"] += 1
                progress(s["idx"] - mulai, jumlah, "")
        if s["idx"] >= len(s["list"]) and s["akhir"]:
            s["exhausted"] = True
        out = dict(s)
        out["dates"] = baru
        return out

    def _setelah_commit(self, res, diubah, dihapus, pesan):
        st = self._state()
        if st:
            d = parse_iso(res["date"]) if res.get("date") else None
            d = d or datetime.now(timezone.utc)
            for p in diubah:
                st["dates"][p] = d
            for p in dihapus:
                st["dates"].pop(p, None)
            st["list"].insert(0, (res["sha"], res["date"] or ""))
            st["idx"] += 1
            st["head"] = res["sha"]
        self.log("Commit %s: %s" % (res["sha"][:7], pesan))
        self.load_tree()

    # ------------------------------------------------------------------ pohon, urutan, saringan
    def _judul_kolom(self):
        for kol, kunci, label in (("#0", "name", "Nama"), ("kind", "kind", "Jenis"), ("size", "size", "Ukuran"), ("date", "date", "Diubah")):
            panah = (" ▼" if self.sort_desc else " ▲") if self.sort_col == kunci else ""
            self.tr.heading(kol, text=label + panah, command=lambda k=kunci: self.sort_by(k))

    def sort_by(self, kunci):
        if kunci == self.sort_col:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_col = kunci
            self.sort_desc = kunci in ("size", "date")
        self.set["sort_col"], self.set["sort_desc"] = self.sort_col, self.sort_desc
        self._judul_kolom()
        self.rebuild()

    def _tunda_cari(self):
        if self._after_cari:
            self.after_cancel(self._after_cari)
        self._after_cari = self.after(250, self.rebuild)

    def _ganti_datar(self):
        self.set["flat"] = bool(self.flat.get())
        self.rebuild()

    def bersihkan_filter(self):
        self.f_text.set("")
        self.f_ext.set("Semua jenis")
        self.f_time.set("Kapan saja")
        self.rebuild()

    def _isi_ext(self):
        sebelum = self.ext_map.get(self.f_ext.get())
        hitung = defaultdict(int)
        for p, e in self.entries.items():
            if e["type"] == "blob":
                hitung[ext_berkas(p)] += 1
        self.ext_map = {"Semua jenis": None}
        label_baru = ["Semua jenis"]
        pilih = "Semua jenis"
        for ext, n in sorted(hitung.items(), key=lambda x: (-x[1], x[0])):
            lab = "%s (%d)" % (ext, n)
            self.ext_map[lab] = ext
            label_baru.append(lab)
            if ext == sebelum:
                pilih = lab
        self.cb_ext["values"] = label_baru
        self.f_ext.set(pilih)

    def _saringan(self):
        q = self.f_text.get().strip().lower()
        ext = self.ext_map.get(self.f_ext.get())
        jam = {"Kapan saja": None, "24 jam terakhir": 24, "7 hari terakhir": 168, "30 hari terakhir": 720}.get(self.f_time.get())
        batas = datetime.now(timezone.utc) - timedelta(hours=jam) if jam else None
        return q, ext, batas

    def _semua_node(self):
        hasil, tumpuk = [], list(self.tr.get_children(""))
        while tumpuk:
            i = tumpuk.pop()
            hasil.append(i)
            tumpuk.extend(self.tr.get_children(i))
        return hasil

    def _urut(self, daftar, folder, info_dir, tanggal, datar):
        kol = self.sort_col

        def kunci(p):
            nm = p.lower() if datar else nama_akhir(p).lower()
            if kol == "name":
                return nm
            if kol == "kind":
                return ("" if folder else ext_berkas(p), nm)
            if kol == "size":
                return (info_dir[p][0] if folder else self.entries[p]["size"], nm)
            d = (info_dir[p][1] if folder else tanggal.get(p)) or MIN_TGL
            return (d, nm)
        return sorted(daftar, key=kunci, reverse=self.sort_desc)

    def rebuild(self):
        if not self.repo:
            return
        tr = self.tr
        if self._built:
            self.opened = {self.paths[i] for i in self._semua_node()
                           if i in self.paths and self.paths[i] and tr.item(i, "open") and tr.set(i, "kind") == "folder"}
        terpilih = {self.paths[i] for i in tr.selection() if i in self.paths}
        tr.delete(*tr.get_children())
        self.paths = {}
        q, ext, batas = self._saringan()
        st = self._state()
        tanggal = st["dates"] if st else {}
        dimuat = bool(st and st["dimuat"])
        datar = bool(self.flat.get())
        semua = [p for p, e in self.entries.items() if e["type"] == "blob"]
        tampil = []
        for p in semua:
            if q and q not in p.lower():
                continue
            if ext and ext_berkas(p) != ext:
                continue
            if batas:
                d = tanggal.get(p)
                if not d or d < batas:
                    continue
            tampil.append(p)
        aktif = bool(q or ext or batas)
        self.jumlah.set("%d dari %d berkas" % (len(tampil), len(semua)) if aktif else "%d berkas" % len(semua))
        info_dir = {}
        total, terbaru = 0, None
        for p in tampil:
            ukuran, d = self.entries[p]["size"], tanggal.get(p)
            total += ukuran
            if d and (terbaru is None or d > terbaru):
                terbaru = d
            bagian = p.split("/")
            for i in range(1, len(bagian)):
                x = info_dir.setdefault("/".join(bagian[:i]), [0, None])
                x[0] += ukuran
                if d and (x[1] is None or d > x[1]):
                    x[1] = d

        def teks_tgl(d):
            return fmt_tgl(d) if d else ("lebih lama" if dimuat else "…")
        akar = tr.insert("", "end", text=self.repo["name"], open=True,
                         values=("repository", fmt_size(total), fmt_tgl(terbaru)))
        self.paths[akar] = ""
        if datar:
            for p in self._urut(tampil, False, info_dir, tanggal, True):
                iid = tr.insert(akar, "end", text=p, values=("file", fmt_size(self.entries[p]["size"]), teks_tgl(tanggal.get(p))))
                self.paths[iid] = p
        else:
            anak = defaultdict(lambda: ([], []))
            for dpath in info_dir:
                anak[induk(dpath)][0].append(dpath)
            for p in tampil:
                anak[induk(p)][1].append(p)

            def sisip(induk_iid, dpath):
                folder, berkas = anak.get(dpath, ([], []))
                for d in self._urut(folder, True, info_dir, tanggal, False):
                    iid = tr.insert(induk_iid, "end", text=nama_akhir(d), open=(aktif or d in self.opened),
                                    values=("folder", fmt_size(info_dir[d][0]), fmt_tgl(info_dir[d][1])))
                    self.paths[iid] = d
                    sisip(iid, d)
                for p in self._urut(berkas, False, info_dir, tanggal, False):
                    iid = tr.insert(induk_iid, "end", text=nama_akhir(p),
                                    values=("file", fmt_size(self.entries[p]["size"]), teks_tgl(tanggal.get(p))))
                    self.paths[iid] = p
            sisip(akar, "")
        baru = [i for i, p in self.paths.items() if p in terpilih and p]
        if baru:
            tr.selection_set(baru)
        self._built = True
        self.update_loc()

    # ------------------------------------------------------------------ pilihan
    def selected(self):
        """Daftar (path, jenis) item terpilih; jenis: file, folder, repository."""
        return [(self.paths.get(i, ""), self.tr.set(i, "kind")) for i in self.tr.selection() if i in self.paths]

    def destination(self):
        pil = self.selected()
        if not pil:
            return ""
        p, k = pil[0]
        return induk(p) if k == "file" else p

    def update_loc(self):
        if not self.repo:
            return
        d = self.destination()
        self.loc.set("%s | %s\nTujuan unggah: /%s%s" % (self.repo["full_name"], self.bv.get(), d, "  (AKAR REPO)" if not d else ""))

    def guard(self, tulis=False):
        if not self.gh or not self.repo:
            messagebox.showwarning("Belum terhubung", "Hubungkan GitHub dan pilih repository.")
            return False
        if tulis and self.repo["name"] in self.set.get("repo_hanya_baca", []):
            messagebox.showwarning("Hanya-baca", "Repository ini dilindungi dari perubahan.")
            return False
        if self.jobs["main"]:
            messagebox.showinfo(NAMA, "Masih ada proses yang berjalan. Tunggu sebentar atau klik Batal.")
            return False
        return True

    def blob_dari(self, item):
        """Semua path berkas dari item terpilih (folder diperluas)."""
        hasil, lihat = [], set()
        for p, k in item:
            if k == "file":
                if self.entries.get(p, {}).get("type") == "blob" and p not in lihat:
                    lihat.add(p)
                    hasil.append(p)
            else:
                awalan = p + "/" if p else ""
                for q, e in self.entries.items():
                    if e["type"] == "blob" and q.startswith(awalan) and q not in lihat:
                        lihat.add(q)
                        hasil.append(q)
        return sorted(hasil)

    # ------------------------------------------------------------------ unggah
    def upload_files(self):
        if not self.guard(True):
            return
        fs = filedialog.askopenfilenames(parent=self, title="Pilih berkas yang akan diunggah")
        if not fs:
            return
        dest = self.destination()
        self._mulai_unggah(lambda progress, batal: ([(Path(f), gabung(dest, Path(f).name)) for f in fs], []), dest)

    def upload_folder(self):
        if not self.guard(True):
            return
        folder = filedialog.askdirectory(parent=self, title="Pilih folder yang akan diunggah")
        if not folder:
            return
        dest, akar = self.destination(), Path(folder)

        def pindai(progress, batal):
            item, dilewati = [], []
            for cur, dirs, files in os.walk(akar):
                rel = Path(cur).relative_to(akar).as_posix()
                tujuan_cur = gabung(dest, akar.name, "" if rel == "." else rel)
                simpan = []
                for d in sorted(dirs):
                    tp = gabung(tujuan_cur, d)
                    if self.ignore.cocok(tp, folder=True):
                        dilewati.append(tp)
                    else:
                        simpan.append(d)
                dirs[:] = simpan
                for f in sorted(files):
                    item.append((Path(cur) / f, gabung(tujuan_cur, f)))
                if batal.is_set():
                    raise Cancelled()
            return item, dilewati
        self._mulai_unggah(pindai, dest)

    def _mulai_unggah(self, pindai, dest):
        def work(progress, batal):
            item, dilewati = pindai(progress, batal)
            return self._rencana(item, progress, batal), dilewati

        def done(res):
            rows, dilewati = res
            if not rows:
                messagebox.showinfo(NAMA, "Tidak ada berkas untuk diunggah.")
                return
            header = "Unggah ke %s  |  branch %s  |  folder tujuan: /%s%s" % (
                self.repo["full_name"], self.bv.get(), dest, "  (AKAR REPO)" if not dest else "")
            dlg = DialogUnggah(self, rows, dilewati, header)
            self.wait_window(dlg)
            hasil = dlg.hasil
            del dlg
            gc.collect()
            if hasil:
                self._kirim(*hasil)
        self.run_job("Memeriksa berkas…", work, done)

    def _rencana(self, item, progress, batal):
        rows, terlihat = [], set()
        for i, (p, target) in enumerate(item):
            if batal.is_set():
                raise Cancelled()
            progress(i + 1, len(item), "Memeriksa %d/%d: %s" % (i + 1, len(item), p.name))
            try:
                sha, ukuran = sha_blob_file(p)
            except OSError as e:
                rows.append(dict(local=p, target=target, size=0, state="bentrok", abai=None, warn=[], note="tak terbaca: %s" % e))
                continue
            baris = dict(local=p, target=target, size=ukuran, state="baru", abai=self.ignore.cocok(target), warn=[], note="")
            ada = self.entries.get(target)
            bentrok = ada and ada["type"] == "tree"
            if not bentrok:
                bag = target.split("/")
                bentrok = any(self.entries.get("/".join(bag[:k]), {}).get("type") == "blob" for k in range(1, len(bag)))
            if ukuran > MAKS_FILE:
                baris["state"] = "besar"
            elif target in terlihat:
                baris["state"] = "dupe"
            elif bentrok:
                baris["state"] = "bentrok"
            elif ada and ada["sha"] == sha:
                baris["state"] = "sama"
            elif ada:
                baris["state"] = "berubah"
            else:
                lain = [x for x in self.by_name.get(nama_akhir(target), []) if x != target]
                baris["warn"] = lain
                if lain:
                    baris["note"] = "nama sama ada di /" + lain[0]
            terlihat.add(target)
            rows.append(baris)
        return rows

    def _kirim(self, pilih, pesan):
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh
        puts = [{"path": x["target"], "data": (lambda p=x["local"]: p.read_bytes()),
                 "mode": (self.entries.get(x["target"]) or {}).get("mode", "100644")} for x in pilih]

        def work(progress, batal):
            return gh.commit_perubahan(o, r, b, puts, [], pesan, progress, batal)

        def done(res):
            self._setelah_commit(res, [x["target"] for x in pilih], [], pesan)
            messagebox.showinfo("Unggah selesai", "%d berkas dikirim dalam 1 commit (%s)." % (len(pilih), res["sha"][:7]))
        self.run_job("Mengunggah %d berkas…" % len(pilih), work, done)

    # ------------------------------------------------------------------ buat folder, ganti nama, hapus
    def buat_folder(self):
        if not self.guard(True):
            return
        nama = simpledialog.askstring("Buat folder", "Nama folder (boleh bersarang, mis. a/b):", parent=self)
        if not nama:
            return
        path = gabung(self.destination(), nama.strip().strip("/"))
        if not path_sah(path):
            return messagebox.showerror("Nama salah", "Nama folder tidak sah.")
        if path in self.entries:
            return messagebox.showerror("Sudah ada", "'%s' sudah ada." % path)
        target = path + "/.gitkeep"
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh

        def work(progress, batal):
            return gh.commit_perubahan(o, r, b, [{"path": target, "data": b""}], [], "Create folder " + path, progress, batal)
        self.run_job("Membuat folder…", work, lambda res: self._setelah_commit(res, [target], [], "Create folder " + path))

    def ganti_nama(self):
        if not self.guard(True):
            return
        pil = [x for x in self.selected() if x[1] != "repository"]
        if len(pil) != 1:
            return messagebox.showinfo("Pilih satu item", "Pilih tepat satu berkas atau folder (bukan akar repo).")
        path, jenis = pil[0]
        if jenis == "folder" and self.truncated:
            return messagebox.showwarning("Tidak tersedia", "Daftar pohon terpotong; operasi folder dinonaktifkan.")

        # Dialog sederhana: nama ditulis, lokasi dipilih dari pohon folder repo.
        nama_awal = path.rsplit("/", 1)[-1]
        induk_awal = path.rsplit("/", 1)[0] if "/" in path else ""
        dlg = tk.Toplevel(self)
        dlg.title("Ganti nama / pindahkan")
        dlg.transient(self)
        dlg.resizable(True, True)
        dlg.geometry("560x570")
        dlg.minsize(460, 430)
        dlg.grab_set()
        hasil = {"path": None}

        isi = ttk.Frame(dlg, padding=12)
        isi.pack(fill="both", expand=True)
        ttk.Label(isi, text="Item yang dipilih:", font=("", 9, "bold")).pack(anchor="w")
        ttk.Label(isi, text=path, wraplength=510).pack(anchor="w", pady=(2, 12))

        ttk.Label(isi, text="1. Nama baru (cukup nama file/folder, tanpa alamat):").pack(anchor="w")
        nama_var = tk.StringVar(value=nama_awal)
        ent_nama = ttk.Entry(isi, textvariable=nama_var)
        ent_nama.pack(fill="x", pady=(4, 12))
        ent_nama.focus_set()
        ent_nama.selection_range(0, "end")

        ttk.Label(isi, text="2. Pilih folder tujuan dengan mengklik folder di bawah:").pack(anchor="w")
        area = ttk.Frame(isi)
        area.pack(fill="both", expand=True, pady=(5, 4))
        pohon = ttk.Treeview(area, columns=("path",), show="tree", selectmode="browse")
        scroll = ttk.Scrollbar(area, orient="vertical", command=pohon.yview)
        pohon.configure(yscrollcommand=scroll.set)
        pohon.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        ROOT_ID = "__repo_root__"
        pohon.insert("", "end", iid=ROOT_ID, text="📁 Akar repository (folder paling atas)", open=True, values=("",))
        folders = set()
        for p, e in self.entries.items():
            bagian = p.split("/")
            batas = len(bagian) if e.get("type") == "tree" else len(bagian) - 1
            for n in range(1, batas + 1):
                folders.add("/".join(bagian[:n]))
        dibuat = { "": ROOT_ID }
        for folder in sorted(folders, key=lambda x: (x.count("/"), x.lower())):
            parent_path = folder.rsplit("/", 1)[0] if "/" in folder else ""
            iid_parent = dibuat.get(parent_path, ROOT_ID)
            iid = "dir_" + folder
            pohon.insert(iid_parent, "end", iid=iid, text="📁 " + folder.rsplit("/", 1)[-1], open=False, values=(folder,))
            dibuat[folder] = iid

        seleksi_awal = dibuat.get(induk_awal, ROOT_ID)
        # Buka jalur folder asal agar posisi awal mudah dikenali.
        bagian_awal = induk_awal.split("/") if induk_awal else []
        akumulasi = ""
        for bagian in bagian_awal:
            akumulasi = (akumulasi + "/" + bagian).strip("/")
            if akumulasi in dibuat:
                pohon.item(dibuat[akumulasi], open=True)
        pohon.selection_set(seleksi_awal)
        pohon.focus(seleksi_awal)
        pohon.see(seleksi_awal)

        tujuan_var = tk.StringVar(value=induk_awal or "(Akar repository)")
        def perbarui_tujuan(_event=None):
            dipilih = pohon.selection()
            if dipilih:
                nilai = pohon.item(dipilih[0], "values")
                tujuan_var.set(nilai[0] if nilai and nilai[0] else "(Akar repository)")
        pohon.bind("<<TreeviewSelect>>", perbarui_tujuan)

        ttk.Label(isi, text="Folder tujuan yang dipilih:").pack(anchor="w", pady=(8, 2))
        ttk.Label(isi, textvariable=tujuan_var, wraplength=510).pack(anchor="w")
        ttk.Label(isi, text="Catatan: pilih folder tujuan, bukan mengetik alamat folder.", foreground="#666666").pack(anchor="w", pady=(4, 8))

        tombol = ttk.Frame(isi)
        tombol.pack(fill="x", pady=(4, 0))
        def batal_dialog():
            hasil["path"] = None
            dlg.destroy()
        def terapkan_dialog():
            nama = nama_var.get().strip()
            dipilih = pohon.selection()
            if not nama:
                return messagebox.showerror("Nama kosong", "Masukkan nama file atau folder.", parent=dlg)
            if "/" in nama or "\\" in nama or nama in (".", ".."):
                return messagebox.showerror("Nama tidak sah", "Isi nama saja, tanpa tanda / atau \\ dan tanpa alamat folder.", parent=dlg)
            folder_tujuan = ""
            if dipilih:
                nilai = pohon.item(dipilih[0], "values")
                folder_tujuan = nilai[0] if nilai else ""
            baru = (folder_tujuan + "/" if folder_tujuan else "") + nama
            if not path_sah(baru):
                return messagebox.showerror("Nama tidak sah", "Nama atau lokasi tujuan tidak sah.", parent=dlg)
            if jenis == "folder" and (folder_tujuan == path or folder_tujuan.startswith(path + "/")):
                return messagebox.showerror("Tidak bisa", "Folder tidak boleh dipindahkan ke dalam dirinya sendiri atau folder turunannya.", parent=dlg)
            hasil["path"] = baru
            dlg.destroy()
        ttk.Button(tombol, text="Batal", command=batal_dialog).pack(side="right", padx=(6, 0))
        ttk.Button(tombol, text="Lanjutkan", command=terapkan_dialog).pack(side="right")
        dlg.protocol("WM_DELETE_WINDOW", batal_dialog)
        self.wait_window(dlg)
        baru = hasil["path"]
        if baru is None or baru == path:
            return

        lama = self.blob_dari([(path, jenis)])
        pasangan = [(p, baru + p[len(path):]) for p in lama]
        bentrok = [t for _, t in pasangan if t in self.entries and t not in lama]
        bag = baru.split("/")
        bentrok += ["/".join(bag[:k]) for k in range(1, len(bag))
                    if self.entries.get("/".join(bag[:k]), {}).get("type") == "blob"]
        if bentrok:
            return messagebox.showerror("Sudah ada", "Lokasi tujuan bertabrakan dengan item yang sudah ada:\n" + "\n".join(sorted(set(bentrok))[:8]))
        if not messagebox.askyesno("Konfirmasi pemindahan",
                                   "Periksa perubahan berikut sebelum melanjutkan:\n\n"
                                   "Nama/lokasi lama:\n%s\n\nNama/lokasi baru:\n%s\n\n"
                                   "Jumlah berkas yang dipindahkan: %d\n\n"
                                   "Perubahan dilakukan dalam satu commit. Lanjutkan?" % (path, baru, len(pasangan)),
                                   parent=self, icon="warning"):
            return
        puts = [{"path": t, "sha": self.entries[p]["sha"], "mode": self.entries[p]["mode"]} for p, t in pasangan]
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh
        pesan = "Rename/move %s to %s" % (path, baru)

        def work(progress, batal):
            return gh.commit_perubahan(o, r, b, puts, [p for p, _ in pasangan], pesan, progress, batal)
        self.run_job("Memindahkan…", work, lambda res: self._setelah_commit(res, [t for _, t in pasangan], [p for p, _ in pasangan], pesan))

    def pilih_semua_berkas(self, event=None):
        """Ctrl+A: pilih semua berkas yang sedang terlihat, tanpa memilih folder/akar repo."""
        if not self.repo:
            return "break"
        ids = [iid for iid, path in self.paths.items()
               if path and self.tr.set(iid, "kind") == "file"]
        if ids:
            self.tr.selection_set(ids)
            self.tr.focus(ids[-1])
            self.update_loc()
            self.info("%d berkas dipilih." % len(ids))
        return "break"

    def pindahkan_terpilih(self):
        """Pindahkan beberapa berkas ke satu folder tujuan dalam satu commit."""
        if not self.guard(True):
            return
        pil = [x for x in self.selected() if x[1] != "repository"]
        if not pil:
            return messagebox.showinfo("Pilih berkas", "Pilih satu atau lebih berkas yang akan dipindahkan.")
        if any(jenis != "file" for _, jenis in pil):
            return messagebox.showwarning(
                "Pilih berkas saja",
                "Fitur ini memindahkan banyak BERKAS sekaligus. Jangan sertakan folder atau akar repository.\n"
                "Untuk satu folder, gunakan 'Ganti nama / pindahkan'."
            )

        berkas = sorted(set(p for p, _ in pil if self.entries.get(p, {}).get("type") == "blob"))
        if not berkas:
            return messagebox.showinfo("Kosong", "Tidak ada berkas yang dapat dipindahkan.")
        if self.truncated:
            return messagebox.showwarning(
                "Daftar pohon terpotong",
                "Pemindahan banyak berkas dinonaktifkan karena daftar repository tidak lengkap. Segarkan atau muat ulang."
            )

        # Dialog pemilih folder tujuan, dengan struktur folder repo yang sedang dimuat.
        awal = induk(berkas[0])
        dlg = tk.Toplevel(self)
        dlg.title("Pindahkan beberapa berkas")
        dlg.transient(self)
        dlg.resizable(True, True)
        dlg.geometry("560x520")
        dlg.minsize(440, 380)
        isi = ttk.Frame(dlg, padding=12)
        isi.pack(fill="both", expand=True)
        ttk.Label(
            isi,
            text="%d berkas dipilih. Semua berkas akan dipindahkan ke folder tujuan yang sama; nama berkas tetap." % len(berkas),
            wraplength=510, justify="left"
        ).pack(anchor="w", pady=(0, 8))
        ttk.Label(isi, text="Pilih folder tujuan:").pack(anchor="w")
        area = ttk.Frame(isi)
        area.pack(fill="both", expand=True, pady=(5, 6))
        pohon = ttk.Treeview(area, columns=("path",), show="tree", selectmode="browse")
        scroll = ttk.Scrollbar(area, orient="vertical", command=pohon.yview)
        pohon.configure(yscrollcommand=scroll.set)
        pohon.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        root_id = "__multi_move_root__"
        pohon.insert("", "end", iid=root_id, text="Akar repository", open=True, values=("",))
        folders = set()
        for p, e in self.entries.items():
            bagian = p.split("/")
            batas = len(bagian) if e.get("type") == "tree" else len(bagian) - 1
            for n in range(1, batas + 1):
                folders.add("/".join(bagian[:n]))
        dibuat = {"": root_id}
        for folder in sorted(folders, key=lambda x: (x.count("/"), x.lower())):
            parent_path = induk(folder)
            parent_iid = dibuat.get(parent_path, root_id)
            iid = "multi_dir_" + folder
            pohon.insert(parent_iid, "end", iid=iid, text=nama_akhir(folder), open=False, values=(folder,))
            dibuat[folder] = iid

        pilih_awal = dibuat.get(awal, root_id)
        akumulasi = ""
        for bagian in awal.split("/") if awal else []:
            akumulasi = gabung(akumulasi, bagian)
            if akumulasi in dibuat:
                pohon.item(dibuat[akumulasi], open=True)
        pohon.selection_set(pilih_awal)
        pohon.focus(pilih_awal)
        pohon.see(pilih_awal)

        tujuan_var = tk.StringVar(value=awal or "(Akar repository)")
        def perbarui_tujuan(_event=None):
            dipilih = pohon.selection()
            if dipilih:
                nilai = pohon.item(dipilih[0], "values")
                tujuan_var.set(nilai[0] if nilai and nilai[0] else "(Akar repository)")
        pohon.bind("<<TreeviewSelect>>", perbarui_tujuan)
        ttk.Label(isi, text="Folder tujuan terpilih:").pack(anchor="w")
        ttk.Label(isi, textvariable=tujuan_var, wraplength=510).pack(anchor="w", pady=(2, 8))

        hasil = {"tujuan": None}
        tombol = ttk.Frame(isi)
        tombol.pack(fill="x")
        def batal_dialog():
            dlg.destroy()
        def lanjut_dialog():
            dipilih = pohon.selection()
            if not dipilih:
                return messagebox.showerror("Folder belum dipilih", "Pilih folder tujuan terlebih dahulu.", parent=dlg)
            nilai = pohon.item(dipilih[0], "values")
            hasil["tujuan"] = nilai[0] if nilai else ""
            dlg.destroy()
        ttk.Button(tombol, text="Batal", command=batal_dialog).pack(side="right", padx=(6, 0))
        ttk.Button(tombol, text="Pilih tujuan", command=lanjut_dialog).pack(side="right")
        dlg.protocol("WM_DELETE_WINDOW", batal_dialog)
        self.wait_window(dlg)

        if hasil["tujuan"] is None:
            return
        tujuan = hasil["tujuan"]
        pasangan = [(p, gabung(tujuan, nama_akhir(p))) for p in berkas]
        pasangan = [(p, t) for p, t in pasangan if p != t]
        if not pasangan:
            return messagebox.showinfo("Tidak ada perubahan", "Semua berkas sudah berada di folder tujuan tersebut.")

        sumber = {p for p, _ in pasangan}
        targets = [t for _, t in pasangan]
        duplikat = sorted({t for t in targets if targets.count(t) > 1})
        bentrok = [t for t in targets if t in self.entries and t not in sumber]
        for t in targets:
            bagian = t.split("/")
            bentrok.extend(
                "/".join(bagian[:n]) for n in range(1, len(bagian))
                if self.entries.get("/".join(bagian[:n]), {}).get("type") == "blob"
            )
        if duplikat or bentrok:
            rincian = []
            if duplikat:
                rincian.append("Nama tujuan ganda:\n" + "\n".join(duplikat[:8]))
            if bentrok:
                rincian.append("Lokasi sudah dipakai / bertabrakan:\n" + "\n".join(sorted(set(bentrok))[:8]))
            return messagebox.showerror("Tujuan tidak dapat digunakan", "\n\n".join(rincian))

        daftar = "\n".join("%s\n    → %s" % (p, t) for p, t in pasangan[:10])
        if len(pasangan) > 10:
            daftar += "\n… dan %d berkas lainnya" % (len(pasangan) - 10)
        if not messagebox.askyesno(
            "Konfirmasi pindahkan banyak berkas",
            "Repository: %s\nBranch: %s\nJumlah berkas: %d\nFolder tujuan: /%s%s\n\n"
            "Daftar perubahan:\n%s\n\nSemua pemindahan dilakukan dalam SATU commit. Lanjutkan?" % (
                self.repo["full_name"], self.bv.get(), len(pasangan), tujuan,
                " (akar repository)" if not tujuan else "", daftar
            ),
            parent=self, icon="warning"
        ):
            return

        puts = [{"path": t, "sha": self.entries[p]["sha"], "mode": self.entries[p].get("mode", "100644")}
                for p, t in pasangan]
        dels = [p for p, _ in pasangan]
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh
        pesan = "Move %d files to %s" % (len(pasangan), tujuan or "repository root")

        def work(progress, batal):
            return gh.commit_perubahan(o, r, b, puts, dels, pesan, progress, batal)

        def done(res):
            self._setelah_commit(res, [t for _, t in pasangan], dels, pesan)
            messagebox.showinfo(
                "Pemindahan selesai",
                "%d berkas dipindahkan ke /%s%s dalam satu commit (%s)." % (
                    len(pasangan), tujuan, " (akar repository)" if not tujuan else "", res["sha"][:7]
                )
            )
        self.run_job("Memindahkan %d berkas…" % len(pasangan), work, done)

    def hapus(self):
        if not self.guard(True):
            return
        pil = [x for x in self.selected() if x[1] != "repository"]
        if not pil:
            return messagebox.showinfo("Pilih item", "Pilih berkas atau folder yang akan dihapus.")
        ada_folder = any(k == "folder" for _, k in pil)
        if ada_folder and self.truncated:
            return messagebox.showwarning("Tidak tersedia", "Daftar pohon terpotong; hapus folder dinonaktifkan.")
        berkas = self.blob_dari(pil)
        if not berkas:
            return messagebox.showinfo("Kosong", "Tidak ada berkas yang cocok.")
        pratinjau = "\n".join(berkas[:12]) + ("\n… dan %d lainnya" % (len(berkas) - 12) if len(berkas) > 12 else "")
        if not messagebox.askyesno("Konfirmasi hapus", "Hapus %d berkas dari branch %s?\n\n%s\n\nSemuanya dihapus dalam 1 commit." % (
                len(berkas), self.bv.get(), pratinjau), icon="warning"):
            return
        if len(berkas) > 20 or ada_folder:
            ketik = simpledialog.askstring("Konfirmasi", "Ketik HAPUS untuk menghapus %d berkas:" % len(berkas), parent=self)
            if (ketik or "").strip() != "HAPUS":
                return
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh
        pesan = "Delete %s" % (berkas[0] if len(berkas) == 1 else "%d files" % len(berkas))

        def work(progress, batal):
            return gh.commit_perubahan(o, r, b, [], berkas, pesan, progress, batal)

        def done(res):
            self._setelah_commit(res, [], berkas, pesan)
            messagebox.showinfo("Selesai", "%d berkas dihapus dalam 1 commit (%s)." % (len(berkas), res["sha"][:7]))
        self.run_job("Menghapus %d berkas…" % len(berkas), work, done)

    # ------------------------------------------------------------------ unduh
    def unduh(self):
        if not self.guard():
            return
        pil = self.selected()
        if not pil:
            return messagebox.showinfo("Pilih item", "Pilih berkas atau folder dahulu.")
        if any(k != "file" for _, k in pil) and self.truncated:
            return messagebox.showwarning("Tidak tersedia", "Daftar pohon terpotong; unduh folder dinonaktifkan.")
        berkas = self.blob_dari(pil)
        if not berkas:
            return messagebox.showinfo("Kosong", "Tidak ada berkas yang cocok.")
        tujuan = filedialog.askdirectory(parent=self, title="Simpan ke folder")
        if not tujuan:
            return
        o, r = self.repo["full_name"].split("/", 1)
        gh = self.gh
        entri = {p: self.entries[p]["sha"] for p in berkas}

        def work(progress, batal):
            n = 0
            for i, p in enumerate(berkas):
                if batal.is_set():
                    raise Cancelled()
                progress(i + 1, len(berkas), "Mengunduh %d/%d: %s" % (i + 1, len(berkas), nama_akhir(p)))
                data = gh.blob(o, r, entri[p])
                keluar = Path(tujuan) / r / p
                keluar.parent.mkdir(parents=True, exist_ok=True)
                keluar.write_bytes(data)
                n += 1
            return n

        def done(n):
            self.info("Unduh selesai: %d berkas di %s" % (n, Path(tujuan) / r))
            messagebox.showinfo("Selesai", "%d berkas disimpan di %s" % (n, Path(tujuan) / r))
        self.run_job("Mengunduh %d berkas…" % len(berkas), work, done)

    # ------------------------------------------------------------------ manajemen repository
    def repositori_saya(self):
        """Tampilkan seluruh repository yang dapat diakses token."""
        if not self.gh:
            return messagebox.showwarning("Belum terhubung", "Hubungkan GitHub terlebih dahulu.")
        win = tk.Toplevel(self)
        win.title("Semua repository – %s" % (self.login or "akun GitHub"))
        win.geometry("850x520")
        win.minsize(650, 380)
        win.transient(self)
        area = ttk.Frame(win, padding=10)
        area.pack(fill="both", expand=True)
        ttk.Label(area, text="Repository yang dapat diakses oleh token GitHub ini",
                  style="Bold.TLabel").pack(anchor="w", pady=(0, 3))
        ttk.Label(area, text="Klik kolom Perlindungan untuk mengaktifkan / menonaktifkan pengaman repository.",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 6))
        cari = tk.StringVar()
        ttk.Entry(area, textvariable=cari).pack(fill="x", pady=(0, 6))
        cols = ("visibility", "branch", "updated", "protection")
        tree = ttk.Treeview(area, columns=cols, show="tree headings", selectmode="browse")
        tree.heading("#0", text="Repository")
        tree.heading("visibility", text="Akses")
        tree.heading("branch", text="Branch utama")
        tree.heading("updated", text="Terakhir diperbarui")
        tree.heading("protection", text="Perlindungan")
        tree.column("#0", width=290)
        tree.column("visibility", width=75, anchor="center")
        tree.column("branch", width=110)
        tree.column("updated", width=145)
        tree.column("protection", width=145, anchor="center")
        sb = ttk.Scrollbar(area, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        status = tk.StringVar(value="%d repository" % len(self.repo_map))
        ttk.Label(area, textvariable=status, style="Muted.TLabel").pack(anchor="w", pady=(5, 0))
        tombol = ttk.Frame(area)
        tombol.pack(fill="x", pady=(8, 0))
        refs = {}

        def isi(filter_text=""):
            tree.delete(*tree.get_children())
            refs.clear()
            q = filter_text.casefold().strip()
            for full, repo in sorted(self.repo_map.items(), key=lambda x:x[0].lower()):
                if q and q not in full.casefold() and q not in (repo.get("description") or "").casefold():
                    continue
                iid = "repo_" + str(len(refs))
                refs[iid] = full
                vis = "Privat" if repo.get("private") else "Publik"
                dilindungi = repo.get("name") in self.set.get("repo_hanya_baca", [])
                tanda = "☑ Dilindungi" if dilindungi else "☐ Tidak dilindungi"
                tree.insert("", "end", iid=iid, text=full,
                            values=(vis, repo.get("default_branch") or "-", (repo.get("updated_at") or "")[:16].replace("T"," "), tanda))
            status.set("%d dari %d repository" % (len(refs), len(self.repo_map)))
        cari.trace_add("write", lambda *_: isi(cari.get()))

        def terpilih():
            s = tree.selection()
            return refs.get(s[0]) if s else None

        def ubah_perlindungan(_event=None):
            item = tree.identify_row(_event.y) if _event else ""
            kolom = tree.identify_column(_event.x) if _event else ""
            if not item or kolom != "#4":
                return
            full = refs.get(item)
            if not full:
                return
            repo = self.repo_map.get(full, {})
            nama = repo.get("name") or full.split("/", 1)[-1]
            daftar = list(self.set.get("repo_hanya_baca", []))
            if nama in daftar:
                daftar.remove(nama)
                status_baru = "Tidak dilindungi"
            else:
                daftar.append(nama)
                status_baru = "Dilindungi"
            self.set["repo_hanya_baca"] = daftar
            simpan_pengaturan(self.set)
            isi(cari.get())
            tree.selection_set(item)
            self.info("Perlindungan %s: %s" % (full, status_baru))

        def buka(_event=None):
            full = terpilih()
            if not full:
                return
            self.rv.set(full)
            win.destroy()
            self.load_repo()

        def hapus():
            full = terpilih()
            if not full:
                return messagebox.showinfo("Pilih repository", "Pilih repository yang akan dihapus.", parent=win)
            self._hapus_repository(full, win)

        def ganti_nama():
            full = terpilih()
            if not full:
                return messagebox.showinfo("Pilih repository", "Pilih repository yang akan diganti namanya.", parent=win)
            self._ganti_nama_repository(full, win, lambda: isi(cari.get()))

        def segarkan():
            gh = self.gh
            def work(progress, batal):
                return gh.repos()
            def done(repos):
                self.repo_map = {x["full_name"]:x for x in repos}
                self.rc["values"] = list(self.repo_map)
                isi(cari.get())
                self.info("Daftar repository diperbarui: %d." % len(repos))
            self.run_job("Memuat daftar repository…", work, done)

        ttk.Button(tombol, text="Buka repository", command=buka).pack(side="left")
        ttk.Button(tombol, text="Ganti nama…", command=ganti_nama).pack(side="left", padx=6)
        ttk.Button(tombol, text="Hapus repository…", command=hapus).pack(side="left")
        ttk.Button(tombol, text="Segarkan daftar", command=segarkan).pack(side="left", padx=6)
        ttk.Button(tombol, text="Tutup", command=win.destroy).pack(side="right")
        def buka_dari_double_click(event):
            if tree.identify_column(event.x) != "#4":
                buka(event)

        tree.bind("<Button-1>", ubah_perlindungan, add="+")
        tree.bind("<Double-1>", buka_dari_double_click)
        isi()

    def _ganti_nama_repository(self, full_name, parent=None, setelah=None):
        """Ganti nama repository; isi, branch, dan riwayat commit tetap berada di repository yang sama."""
        if not self.gh:
            return
        repo = self.repo_map.get(full_name, {})
        nama_lama = full_name.split("/", 1)[-1]
        nama_baru = simpledialog.askstring(
            "Ganti nama repository",
            "Nama repository saat ini:\n%s\n\nMasukkan nama baru (tanpa nama pemilik):" % full_name,
            initialvalue=nama_lama, parent=parent or self
        )
        if nama_baru is None:
            return
        nama_baru = nama_baru.strip()
        if not nama_baru:
            return messagebox.showwarning("Nama kosong", "Nama repository baru tidak boleh kosong.", parent=parent or self)
        if nama_baru == nama_lama:
            return messagebox.showinfo("Tidak ada perubahan", "Nama repository sama dengan nama saat ini.", parent=parent or self)
        if not re.fullmatch(r"[A-Za-z0-9._-]+", nama_baru):
            return messagebox.showwarning(
                "Format nama tidak valid",
                "Gunakan hanya huruf, angka, titik, tanda hubung (-), atau garis bawah (_).",
                parent=parent or self
            )
        full_baru = full_name.split("/", 1)[0] + "/" + nama_baru
        if full_baru in self.repo_map:
            return messagebox.showwarning("Nama sudah digunakan", "Repository %s sudah ada dalam daftar." % full_baru, parent=parent or self)
        if not messagebox.askyesno(
            "Konfirmasi ganti nama",
            "Repository berikut akan diganti namanya:\n\n%s\nmenjadi\n%s\n\n"
            "Isi, branch, file, dan riwayat commit tetap dipertahankan. "
            "Namun URL repository berubah dan konfigurasi lokal / tautan manual mungkin perlu diperbarui.\n\nLanjutkan?" % (full_name, full_baru),
            parent=parent or self, icon="warning"
        ):
            return
        gh = self.gh
        def work(progress, batal):
            hasil = gh.ganti_nama_repo(*full_name.split("/", 1), nama_baru)
            return (full_name, hasil)
        def done(data):
            lama, hasil = data
            nama_resmi = hasil.get("full_name") or (lama.split("/", 1)[0] + "/" + nama_baru)
            self.repo_map.pop(lama, None)
            self.repo_map[nama_resmi] = hasil
            self.rc["values"] = list(self.repo_map)
            if self.rv.get() == lama:
                self.rv.set(nama_resmi)
                self.repo = hasil
                self.title(NAMA + " – " + nama_resmi)
            if nama_lama in self.set.get("repo_hanya_baca", []):
                daftar = list(self.set.get("repo_hanya_baca", []))
                daftar.remove(nama_lama)
                daftar.append(nama_baru)
                self.set["repo_hanya_baca"] = daftar
                simpan_pengaturan(self.set)
            self.info("Nama repository diubah: %s → %s" % (lama, nama_resmi))
            if setelah:
                setelah()
            messagebox.showinfo(
                "Nama repository berhasil diubah",
                "Nama baru: %s\n\nGitHub mempertahankan isi dan riwayat repository. "
                "Tautan lama biasanya dialihkan oleh GitHub, tetapi perbarui URL yang tersimpan di konfigurasi, skrip, atau layanan eksternal." % nama_resmi,
                parent=parent or self
            )
        self.run_job("Mengganti nama repository %s…" % full_name, work, done, boleh_batal=False)

    def _hapus_repository(self, full_name, parent=None):
        """Penghapusan repository sengaja memakai konfirmasi berlapis."""
        if not self.gh:
            return
        repo = self.repo_map.get(full_name, {})
        nama = full_name.split("/",1)[-1]
        peringatan_lindung = ""
        if nama in self.set.get("repo_hanya_baca", []):
            peringatan_lindung = "\n\nPERINGATAN TAMBAHAN: repository ini sedang ditandai DILINDUNGI di aplikasi."
        if not messagebox.askyesno(
            "PERINGATAN: hapus repository",
            "Anda akan menghapus SELURUH repository:\n\n%s\n\n"
            "Semua branch, file, riwayat commit, issue, dan pengaturan repository akan ikut hilang.\n"
            "Penghapusan ini tidak dapat dibatalkan dari aplikasi.%s\n\nLanjut ke konfirmasi kedua?" % (full_name, peringatan_lindung),
            parent=parent or self, icon="warning"
        ):
            return
        ketik = simpledialog.askstring(
            "Konfirmasi nama repository",
            "Untuk memastikan tidak salah hapus, ketik nama lengkap berikut persis:\n%s" % full_name,
            parent=parent or self
        )
        if ketik != full_name:
            if ketik is not None:
                messagebox.showinfo("Dibatalkan", "Nama tidak sama persis. Repository tidak dihapus.", parent=parent or self)
            return
        gh = self.gh
        def work(progress, batal):
            gh.hapus_repo(*full_name.split("/",1))
            return full_name
        def done(hasil):
            self.repo_map.pop(hasil, None)
            self.rc["values"] = list(self.repo_map)
            if self.rv.get() == hasil:
                self.repo = None
                self.rv.set("")
                self.bv.set("")
                self.bc["values"] = []
                self.entries.clear()
                self.tr.delete(*self.tr.get_children())
                self.loc.set("Repository aktif telah dihapus.")
                self.jumlah.set("")
            self.info("Repository %s berhasil dihapus." % hasil)
            messagebox.showinfo("Repository dihapus", "%s telah dihapus dari GitHub." % hasil, parent=parent or self)
            if parent and parent.winfo_exists():
                parent.destroy()
        self.run_job("Menghapus repository %s…" % full_name, work, done, boleh_batal=False)

    def transfer_antar_repo(self):
        """Salin/pindahkan item terpilih ke repository lain; copy dulu, baru hapus sumber."""
        if not self.guard(True):
            return
        pilihan = [(p,k) for p,k in self.selected() if k in ("file","folder")]
        if not pilihan:
            return messagebox.showinfo("Pilih item", "Pilih satu atau beberapa file/folder terlebih dahulu.")
        if self.truncated:
            return messagebox.showwarning("Daftar belum lengkap", "Pemindahan antar repository dinonaktifkan karena pohon sumber terpotong.")
        sumber_repo = self.repo["full_name"]
        pilihan_repo = [x for x in self.repo_map if x != sumber_repo]
        if not pilihan_repo:
            return messagebox.showinfo("Belum ada tujuan", "Tidak ada repository lain yang dapat dijadikan tujuan.")
        dlg = tk.Toplevel(self)
        dlg.title("Salin / pindahkan antar repository")
        dlg.transient(self)
        dlg.resizable(False, False)
        dlg.geometry("540x270")
        isi = ttk.Frame(dlg, padding=14)
        isi.pack(fill="both", expand=True)
        ttk.Label(isi, text="Dari: %s  |  branch: %s" % (sumber_repo, self.bv.get()),
                  style="Bold.TLabel", wraplength=500).pack(anchor="w", pady=(0,8))
        ttk.Label(isi, text="%d item dipilih (%d file termasuk isi folder)" % (len(pilihan), len(self.blob_dari(pilihan)))).pack(anchor="w")
        ttk.Label(isi, text="Repository tujuan:").pack(anchor="w", pady=(10,2))
        target_var = tk.StringVar(value=pilihan_repo[0])
        cb = ttk.Combobox(isi, textvariable=target_var, state="readonly", values=pilihan_repo, width=60)
        cb.pack(fill="x")
        ttk.Label(isi, text="Operasi:").pack(anchor="w", pady=(10,2))
        mode_var = tk.StringVar(value="Salin")
        ttk.Radiobutton(isi, text="Salin (sumber tetap ada)", variable=mode_var, value="Salin").pack(anchor="w")
        ttk.Radiobutton(isi, text="Pindahkan (salin ke tujuan, lalu hapus dari sumber)", variable=mode_var, value="Pindahkan").pack(anchor="w")
        ttk.Label(isi, text="Branch tujuan akan menggunakan branch utama repository tujuan.",
                  style="Muted.TLabel").pack(anchor="w", pady=(7,8))
        hasil = {"value":None}
        tombol = ttk.Frame(isi); tombol.pack(fill="x")
        def batal(): dlg.destroy()
        def lanjut():
            if target_var.get() not in pilihan_repo:
                return messagebox.showerror("Tujuan salah","Pilih repository tujuan.",parent=dlg)
            hasil["value"]=(target_var.get(),mode_var.get())
            dlg.destroy()
        ttk.Button(tombol,text="Batal",command=batal).pack(side="right",padx=(6,0))
        ttk.Button(tombol,text="Lanjut pilih folder tujuan",command=lanjut).pack(side="right")
        dlg.protocol("WM_DELETE_WINDOW",batal)
        self.wait_window(dlg)
        if not hasil["value"]:
            return
        target_full, mode = hasil["value"]
        target_repo = self.repo_map[target_full]
        if target_repo.get("name") in self.set.get("repo_hanya_baca", []):
            return messagebox.showwarning("Repository tujuan dilindungi",
                "Repository tujuan masuk daftar perlindungan hanya-baca aplikasi.")
        target_branch = target_repo.get("default_branch") or "main"
        gh = self.gh
        def load_work(progress,batal):
            return gh.pohon_branch(*target_full.split("/",1),target_branch)
        def load_done(data):
            target_head, tree_data = data
            if tree_data.get("truncated"):
                return messagebox.showwarning("Daftar tujuan terpotong",
                    "Pohon repository tujuan terlalu besar untuk dipastikan lengkap. Operasi dibatalkan agar tidak menimpa file.")
            folders = {""}
            for ent in tree_data.get("tree",[]):
                p=ent.get("path","")
                if ent.get("type")=="tree":
                    folders.add(p)
                elif ent.get("type")=="blob" and "/" in p:
                    folders.add(induk(p))
                bits=p.split("/")
                for i in range(1,len(bits)):
                    folders.add("/".join(bits[:i]))
            folder_win=tk.Toplevel(self)
            folder_win.title("Pilih folder tujuan – "+target_full)
            folder_win.transient(self)
            folder_win.geometry("600x520")
            folder_win.minsize(460,360)
            box=ttk.Frame(folder_win,padding=12); box.pack(fill="both",expand=True)
            ttk.Label(box,text="Repository: %s\\nBranch: %s\\nPilih folder tempat item akan ditempatkan."%(target_full,target_branch),
                      style="Bold.TLabel").pack(anchor="w",pady=(0,8))
            tv=ttk.Treeview(box,show="tree",selectmode="browse")
            sy=ttk.Scrollbar(box,orient="vertical",command=tv.yview)
            tv.configure(yscrollcommand=sy.set)
            tv.pack(side="left",fill="both",expand=True); sy.pack(side="right",fill="y")
            root="target_root"; tv.insert("","end",iid=root,text="/ (akar repository)",open=True,values=("",))
            made={"":root}
            for folder in sorted((x for x in folders if x),key=lambda x:(x.count("/"),x.lower())):
                par=made.get(induk(folder),root)
                iid="target_"+str(len(made))
                tv.insert(par,"end",iid=iid,text=nama_akhir(folder),values=(folder,))
                made[folder]=iid
            tv.selection_set(root)
            choice={"path":None}
            bar=ttk.Frame(box);bar.pack(fill="x",pady=(8,0))
            def cancel(): folder_win.destroy()
            def accept():
                sel=tv.selection()
                if not sel:return
                vals=tv.item(sel[0],"values")
                choice["path"]=vals[0] if vals else ""
                folder_win.destroy()
            ttk.Button(bar,text="Batal",command=cancel).pack(side="right",padx=(6,0))
            ttk.Button(bar,text="Pilih folder ini",command=accept).pack(side="right")
            folder_win.protocol("WM_DELETE_WINDOW",cancel)
            self.wait_window(folder_win)
            if choice["path"] is None:return
            tujuan_folder=choice["path"]
            sumber_files=self.blob_dari(pilihan)
            if not sumber_files:
                return messagebox.showinfo("Kosong","Tidak ada file yang ditemukan di pilihan.")
            roots=[]
            for p,k in pilihan:
                if k=="file":
                    roots.append((p,"file"))
                else:
                    roots.append((p,"folder"))
            # Hilangkan pilihan anak yang sudah tercakup oleh folder terpilih.
            roots=sorted(set(roots),key=lambda x:(x[0].count("/"),x[0]))
            filtered=[]
            for p,k in roots:
                if any((k2=="folder" and (p==p2 or p.startswith(p2+"/"))) for p2,k2 in filtered):
                    continue
                filtered.append((p,k))
            pasangan=[]
            for root_path,kind in filtered:
                if kind=="file":
                    srcs=[root_path]
                else:
                    prefix=root_path+"/"
                    srcs=[p for p in sumber_files if p.startswith(prefix)]
                for src_path in srcs:
                    rel=(nama_akhir(root_path) if kind=="folder" else "") 
                    if kind=="folder":
                        rel=gabung(rel,src_path[len(root_path)+1:])
                    else:
                        rel=nama_akhir(src_path)
                    dest_path=gabung(tujuan_folder,rel)
                    pasangan.append((src_path,dest_path))
            # avoid duplicate target mapping
            mapping={}
            for s,d in pasangan:
                if d in mapping and mapping[d]!=s:
                    return messagebox.showerror("Konflik","Dua sumber mengarah ke lokasi tujuan yang sama: "+d)
                mapping[d]=s
            existing={x.get("path"):x for x in tree_data.get("tree",[]) if x.get("type") in ("blob","tree")}
            bentrok=[d for d in mapping if d in existing]
            if bentrok:
                return messagebox.showerror("Nama sudah digunakan",
                    "Tidak ada berkas/folder yang ditimpa. Lokasi berikut sudah ada:\n\n"+"\n".join(bentrok[:15]))
            # folder target cannot be a file
            for d in mapping:
                parts=d.split("/")
                if any(existing.get("/".join(parts[:i]),{}).get("type")=="blob" for i in range(1,len(parts))):
                    return messagebox.showerror("Struktur bertabrakan","Salah satu folder tujuan ternyata merupakan file.")
            daftar="\n".join("%s  →  %s"%(s,d) for s,d in pasangan[:12])
            if len(pasangan)>12: daftar+="\n… dan %d file lainnya"%(len(pasangan)-12)
            if not messagebox.askyesno("Konfirmasi transfer antar repository",
                "Operasi: %s\nSumber: %s / %s\nTujuan: %s / %s\nFolder tujuan: /%s%s\nJumlah file: %d\n\n%s\n\n"
                "Semua file akan dikirim ke tujuan dalam satu commit. %s" % (
                    mode,sumber_repo,self.bv.get(),target_full,target_branch,tujuan_folder,
                    " (akar)" if not tujuan_folder else "",len(pasangan),daftar,
                    "Setelah berhasil disalin, file sumber akan dihapus dalam commit terpisah." if mode=="Pindahkan" else "File sumber tidak diubah."),
                parent=self,icon="warning"):
                return
            src_o,src_r=sumber_repo.split("/",1)
            dst_o,dst_r=target_full.split("/",1)
            src_branch=self.bv.get()
            src_entries={p:self.entries[p] for p,_ in pasangan}
            def transfer_work(progress,batal):
                puts=[]
                for i,(sp,dp) in enumerate(pasangan):
                    if batal.is_set(): raise Cancelled()
                    progress(i+1,len(pasangan)+2,"Membaca sumber %d/%d: %s"%(i+1,len(pasangan),nama_akhir(sp)))
                    raw=gh.blob(src_o,src_r,src_entries[sp]["sha"])
                    puts.append({"path":dp,"data":raw,"mode":src_entries[sp].get("mode","100644")})
                hasil_tujuan=gh.commit_perubahan(dst_o,dst_r,target_branch,puts,[],
                    "%s %d files from %s"%(("Copy" if mode=="Salin" else "Receive"),len(puts),sumber_repo),progress,batal)
                hasil_sumber=None; hapus_error=None
                if mode=="Pindahkan":
                    try:
                        hasil_sumber=gh.commit_perubahan(src_o,src_r,src_branch,[],[p for p,_ in pasangan],
                            "Move %d files to %s"%(len(pasangan),target_full),progress,batal)
                    except Exception as e:
                        hapus_error=str(e)
                return hasil_tujuan,hasil_sumber,hapus_error
            def transfer_done(result):
                tujuan_res,sumber_res,move_error=result
                self.log("Commit tujuan %s: transfer dari %s" % (tujuan_res["sha"][:7], sumber_repo))
                if mode=="Pindahkan" and sumber_res:
                    messagebox.showinfo("Pemindahan selesai",
                        "%d file sudah dipindahkan ke %s.\n\nCommit tujuan: %s\nCommit sumber: %s"%
                        (len(pasangan),target_full,tujuan_res["sha"][:7],sumber_res["sha"][:7]))
                    self.load_tree()
                elif mode=="Pindahkan" and move_error:
                    messagebox.showwarning("Salin berhasil, hapus sumber gagal",
                        "File sudah berhasil disalin ke %s (commit %s), tetapi penghapusan di sumber gagal:\n\n%s\n\n"
                        "Tidak ada file sumber yang sengaja dihapus setelah kegagalan ini. Periksa kedua repository."%
                        (target_full,tujuan_res["sha"][:7],move_error))
                else:
                    messagebox.showinfo("Penyalinan selesai",
                        "%d file berhasil disalin ke %s.\nCommit tujuan: %s"%
                        (len(pasangan),target_full,tujuan_res["sha"][:7]))
            self.run_job("Menyalin/memindahkan %d file antar repository…"%len(pasangan),transfer_work,transfer_done,boleh_batal=False)
        self.run_job("Membaca repository tujuan…",load_work,load_done)

    # ------------------------------------------------------------------ repo baru dan branch
    def repo_baru(self):
        if not self.gh:
            return messagebox.showwarning("Belum terhubung", "Hubungkan dulu dengan token.")
        gh = self.gh

        def work(progress, batal):
            try:
                return [x["login"] for x in gh.orgs()]
            except GitHubError:
                return []

        def done(orgs):
            dlg = DialogRepoBaru(self, self.login, orgs, {k.lower() for k in self.repo_map})
            self.wait_window(dlg)
            hasil = dlg.hasil
            del dlg
            gc.collect()
            if hasil:
                self._buat_repo(hasil)
        self.run_job("Menyiapkan…", work, done)

    def _buat_repo(self, h):
        gh = self.gh
        data = {"name": h["name"], "description": h["description"], "private": h["private"], "auto_init": True}
        if h["gitignore"]:
            data["gitignore_template"] = h["gitignore"]
        if h["license"]:
            data["license_template"] = h["license"]

        def work(progress, batal):
            return gh.buat_repo(h["owner"], self.login, data)

        def done(r):
            self.repo_map = dict([(r["full_name"], r)] + list(self.repo_map.items()))
            self.rc["values"] = list(self.repo_map)
            self.rv.set(r["full_name"])
            self.set["last_repo"], self.set["last_branch"] = r["full_name"], r.get("default_branch", "main")
            self.info("Repo %s dibuat (%s)." % (r["full_name"], "privat" if r.get("private") else "publik"))
            messagebox.showinfo(NAMA, "Repo %s berhasil dibuat (%s).\nIsi awal: README%s%s." % (
                r["full_name"], "privat" if r.get("private") else "publik",
                ", .gitignore " + h["gitignore"] if h["gitignore"] else "", ", lisensi " + h["license"] if h["license"] else ""))
            self.load_repo()
        self.run_job("Membuat repo %s…" % h["name"], work, done, boleh_batal=False)

    def _pilih_branch(self, names, pilih):
        self.bc["values"] = names
        self.bv.set(pilih if pilih in names else (names[0] if names else ""))
        self.load_tree()

    def branch_baru(self):
        if not self.guard(True):
            return
        sumber = self.bv.get()
        nama = simpledialog.askstring("Branch baru", "Nama branch baru (dibuat dari '%s'):" % sumber, parent=self)
        if not nama:
            return
        nama = nama.strip()
        if not branch_sah(nama):
            return messagebox.showerror("Nama salah", "Nama branch tidak sah: tanpa spasi dan karakter ~ ^ : ? * [ \\, "
                                                       "tidak diawali '-' atau '/', tidak diakhiri '/' atau '.'.")
        if nama in list(self.bc["values"]):
            return messagebox.showerror("Sudah ada", "Branch '%s' sudah ada." % nama)
        o, r = self.repo["full_name"].split("/", 1)
        gh = self.gh

        def work(progress, batal):
            head, _ = gh.head(o, r, sumber)
            gh.buat_branch(o, r, nama, head)
            return [x["name"] for x in gh.branches(o, r)]

        def done(names):
            self.info("Branch '%s' dibuat dari '%s'." % (nama, sumber))
            self._pilih_branch(names, nama)
        self.run_job("Membuat branch…", work, done, boleh_batal=False)

    def ganti_nama_branch(self):
        if not self.guard(True):
            return
        lama = self.bv.get()
        baru = simpledialog.askstring("Ganti nama branch", "Nama baru untuk branch '%s':" % lama, initialvalue=lama, parent=self)
        if not baru:
            return
        baru = baru.strip()
        if baru == lama:
            return
        if not branch_sah(baru):
            return messagebox.showerror("Nama salah", "Nama branch tidak sah.")
        if baru in list(self.bc["values"]):
            return messagebox.showerror("Sudah ada", "Branch '%s' sudah ada." % baru)
        utama = lama == self.repo.get("default_branch")
        if utama and not messagebox.askyesno("Branch utama", "'%s' adalah branch UTAMA repo ini.\nGitHub akan memindahkan branch utama ke nama baru; "
                                             "salinan lokal atau tautan yang memakai nama lama perlu disesuaikan.\n\nLanjutkan?" % lama, icon="warning"):
            return
        o, r = self.repo["full_name"].split("/", 1)
        gh = self.gh

        def work(progress, batal):
            gh.ganti_nama_branch(o, r, lama, baru)
            return [x["name"] for x in gh.branches(o, r)]

        def done(names):
            if utama:
                self.repo["default_branch"] = baru
            self.date_state.pop((self.repo["full_name"], lama), None)
            self.info("Branch '%s' diganti menjadi '%s'." % (lama, baru))
            self._pilih_branch(names, baru)
        self.run_job("Mengganti nama branch…", work, done, boleh_batal=False)

    def hapus_branch(self):
        if not self.guard(True):
            return
        nama = self.bv.get()
        if nama == self.repo.get("default_branch"):
            return messagebox.showerror("Tidak bisa", "'%s' adalah branch utama; branch utama tidak boleh dihapus dari sini." % nama)
        if not messagebox.askyesno("Hapus branch", "Hapus branch '%s' dari GitHub?\n\nCommit yang hanya ada di branch ini tidak bisa "
                                   "dikembalikan lewat aplikasi ini." % nama, icon="warning"):
            return
        o, r = self.repo["full_name"].split("/", 1)
        gh = self.gh

        def work(progress, batal):
            gh.hapus_branch(o, r, nama)
            return [x["name"] for x in gh.branches(o, r)]

        def done(names):
            self.date_state.pop((self.repo["full_name"], nama), None)
            self.info("Branch '%s' dihapus." % nama)
            self._pilih_branch(names, self.repo.get("default_branch", "main"))
        self.run_job("Menghapus branch…", work, done, boleh_batal=False)

    # ------------------------------------------------------------------ lihat isi, perbandingan
    def lihat_berkas(self, path):
        e = self.entries.get(path)
        if not self.gh or not self.repo or not e or e["type"] != "blob":
            return None
        o, r = self.repo["full_name"].split("/", 1)
        gh, sha = self.gh, e["sha"]
        return DialogTeks(self, "Isi: " + path, lambda: segmen_isi(path, gh.blob(o, r, sha)))

    def tampil_diff(self, target, lokal, induk=None):
        if not self.gh or not self.repo:
            return None
        o, r = self.repo["full_name"].split("/", 1)
        ada = self.entries.get(target)
        gh, sha = self.gh, (ada["sha"] if ada and ada["type"] == "blob" else None)

        def muat():
            return buat_diff(target, gh.blob(o, r, sha) if sha else None, Path(lokal).read_bytes())
        return DialogTeks(self, "Perubahan: " + target, muat, induk)

    def _klik_ganda(self, ev):
        iid = self.tr.identify_row(ev.y)
        if iid and iid in self.paths and self.tr.set(iid, "kind") == "file" and self.tr.identify_region(ev.x, ev.y) in ("tree", "cell"):
            self.lihat_berkas(self.paths[iid])

    # ------------------------------------------------------------------ bandingkan dengan folder lokal
    def bandingkan_lokal(self):
        if not self.guard(True):
            return
        folder = filedialog.askdirectory(parent=self, title="Pilih folder lokal yang akan dibandingkan")
        if not folder:
            return
        akar, dasar = Path(folder), self.destination()
        st = self._state()
        tanggal = dict(st["dates"]) if st else {}      # dibaca di jalur utama (tkinter tidak boleh dipanggil dari thread lain)
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh

        def work(progress, batal):
            return self._rencana_bandingkan(akar, dasar, tanggal, (gh, o, r, b), progress, batal)

        def done(res):
            rows, info_abai = res
            if not rows:
                return messagebox.showinfo(NAMA, "Tidak ada berkas untuk dibandingkan.")
            header = "Folder lokal %s  ↔  repo %s | branch %s | folder repo: /%s%s" % (
                akar, self.repo["full_name"], self.bv.get(), dasar, "  (AKAR REPO)" if not dasar else "")
            dlg = DialogBandingkan(self, rows, header, info_abai)
            self.wait_window(dlg)
            hasil = dlg.hasil
            del dlg
            gc.collect()
            if hasil:
                self._kirim_sinkron(*hasil)
        self.run_job("Membandingkan folder…", work, done)

    def _rencana_bandingkan(self, akar, dasar, tanggal, sumber, progress, batal):
        pasang, semua_lokal, dilewati, n_abai = [], set(), [], 0
        for cur, dirs, files in os.walk(akar):
            rel = Path(cur).relative_to(akar).as_posix()
            tc = gabung(dasar, "" if rel == "." else rel)
            simpan = []
            for d in sorted(dirs):
                tp = gabung(tc, d)
                if self.ignore.cocok(tp, folder=True):
                    dilewati.append(tp)
                else:
                    simpan.append(d)
            dirs[:] = simpan
            for f in sorted(files):
                tp = gabung(tc, f)
                semua_lokal.add(tp)
                if self.ignore.cocok(tp):
                    n_abai += 1
                else:
                    pasang.append((Path(cur) / f, tp))
            if batal.is_set():
                raise Cancelled()
        rows = []
        for i, (p, tp) in enumerate(pasang):
            if batal.is_set():
                raise Cancelled()
            progress(i + 1, len(pasang), "Memeriksa %d/%d: %s" % (i + 1, len(pasang), p.name))
            try:
                sha, ukuran = sha_blob_file(p)
                mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
            except OSError as e:
                rows.append(dict(kind="bentrok", target=tp, local=p, size_lokal=0, size_repo=None, lebih_baru_repo=False,
                                 note="tak terbaca: %s" % e, cek=False))
                continue
            ada = self.entries.get(tp)
            bag = tp.split("/")
            bentrok = (ada and ada["type"] == "tree") or any(self.entries.get("/".join(bag[:k]), {}).get("type") == "blob" for k in range(1, len(bag)))
            lebih, note = False, ""
            if ukuran > MAKS_FILE:
                kind = "besar"
            elif bentrok:
                kind = "bentrok"
            elif not ada:
                kind = "baru"
            elif ada["sha"] == sha:
                kind = "sama"
            else:
                kind = "beda"
                d = tanggal.get(tp)
                if d and mtime < d - timedelta(minutes=2):
                    lebih, note = True, "repo lebih baru (%s) dari berkas lokal (%s)" % (fmt_tgl(d), fmt_tgl(mtime))
            rows.append(dict(kind=kind, target=tp, local=p, size_lokal=ukuran, mtime=mtime,
                             size_repo=ada["size"] if ada and ada["type"] == "blob" else None,
                             lebih_baru_repo=lebih, note=note, cek=False))
        # berkas 'berbeda' yang tanggalnya belum diketahui: tanya GitHub (maks 60) agar penanda 'repo lebih baru' andal
        gh, o, r, b = sumber
        tanya = [x for x in rows if x["kind"] == "beda" and tanggal.get(x["target"]) is None][:60]
        for i, x in enumerate(tanya):
            if batal.is_set():
                raise Cancelled()
            progress(i + 1, len(tanya), "Memeriksa tanggal di repo %d/%d: %s" % (i + 1, len(tanya), nama_akhir(x["target"])))
            try:
                d = gh.tanggal_berkas(o, r, b, x["target"])
            except GitHubError:
                d = None
            if d and x["mtime"] < d - timedelta(minutes=2):
                x["lebih_baru_repo"] = True
                x["note"] = "repo lebih baru (%s) dari berkas lokal (%s)" % (fmt_tgl(d), fmt_tgl(x["mtime"]))
        awalan = dasar + "/" if dasar else ""
        for p, e in self.entries.items():
            if e["type"] == "blob" and p.startswith(awalan) and p not in semua_lokal:
                rows.append(dict(kind="repo", target=p, local=None, size_lokal=None, size_repo=e["size"], lebih_baru_repo=False,
                                 note="cocok aturan abaikan" if self.ignore.cocok(p) else "", cek=False))
        urutan = {"beda": 0, "baru": 1, "repo": 2, "bentrok": 3, "besar": 4, "sama": 5}
        rows.sort(key=lambda x: (urutan[x["kind"]], x["target"].lower()))
        info = ""
        if n_abai or dilewati:
            info = "Dilewati oleh aturan abaikan: %d berkas dan %d folder%s." % (
                n_abai, len(dilewati), " (mis. " + ", ".join(dilewati[:4]) + ")" if dilewati else "")
        return rows, info

    def _kirim_sinkron(self, naik, hapus, pesan):
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh
        puts = [{"path": x["target"], "data": (lambda p=x["local"]: p.read_bytes()),
                 "mode": (self.entries.get(x["target"]) or {}).get("mode", "100644")} for x in naik]

        def work(progress, batal):
            return gh.commit_perubahan(o, r, b, puts, hapus, pesan, progress, batal)

        def done(res):
            self._setelah_commit(res, [x["target"] for x in naik], hapus, pesan)
            messagebox.showinfo("Selesai", "%d berkas diunggah dan %d dihapus dalam 1 commit (%s)." % (len(naik), len(hapus), res["sha"][:7]))
        self.run_job("Menerapkan %d perubahan…" % (len(naik) + len(hapus)), work, done)

    # ------------------------------------------------------------------ urungkan commit terakhir
    def urungkan_commit(self):
        if not self.guard(True):
            return
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh

        def work(progress, batal):
            head, _ = gh.head(o, r, b)
            info = gh.commit_info(o, r, head)
            detail = gh.commit_detail(o, r, head)
            induk_tree = gh.commit_info(o, r, info["parents"][0]["sha"])["tree"]["sha"] if len(info.get("parents", [])) == 1 else None
            return head, info, detail, induk_tree

        def done(res):
            head, info, detail, induk_tree = res
            if induk_tree is None:
                return messagebox.showinfo("Tidak bisa", "Commit terakhir adalah commit awal atau commit gabungan (merge); "
                                                         "tidak bisa diurungkan dari sini.")
            pesan0 = (info.get("message") or "").splitlines()[0] if info.get("message") else ""
            files = detail.get("files", [])
            label = {"added": "baru", "removed": "dihapus", "modified": "diubah", "renamed": "diganti nama", "changed": "diubah", "copied": "disalin"}
            daftar = "\n".join("  %s: %s" % (label.get(f.get("status"), f.get("status")), f["filename"]) for f in files[:12])
            if len(files) > 12:
                daftar += "\n  … dan %d lainnya" % (len(files) - 12)
            tgl = fmt_tgl(parse_iso((info.get("committer") or {}).get("date", "")))
            if not messagebox.askyesno("Urungkan commit terakhir", "Commit %s (%s)\n\"%s\"\n\nBerkas terdampak (%d):\n%s\n\nBranch '%s' akan dikembalikan ke keadaan "
                                       "SEBELUM commit ini lewat satu commit baru. Riwayat tidak dihapus.\n\nLanjutkan?" % (
                                           head[:7], tgl, pesan0, len(files), daftar, b), icon="warning"):
                return
            pesan = 'Revert "%s"\n\nThis reverts commit %s.' % (pesan0, head)

            def work2(progress, batal):
                return gh.commit_pohon(o, r, b, head, induk_tree, pesan)

            def done2(res2):
                diubah, dihapus = [], []
                for f in files:
                    s = f.get("status")
                    if s in ("added", "copied"):
                        dihapus.append(f["filename"])
                    elif s == "renamed":
                        dihapus.append(f["filename"])
                        if f.get("previous_filename"):
                            diubah.append(f["previous_filename"])
                    else:
                        diubah.append(f["filename"])
                self._setelah_commit(res2, diubah, dihapus, pesan.splitlines()[0])
                messagebox.showinfo("Selesai", "Commit %s diurungkan (commit baru %s)." % (head[:7], res2["sha"][:7]))
            self.run_job("Mengurungkan commit…", work2, done2, boleh_batal=False)
        self.run_job("Membaca commit terakhir…", work, done)

    # ------------------------------------------------------------------ cadangan ZIP
    def cadangkan_zip(self):
        if not self.guard():
            return
        nama = "%s_%s_%s.zip" % (self.repo["name"], self.bv.get().replace("/", "-"), datetime.now().strftime("%Y%m%d_%H%M"))
        tujuan = filedialog.asksaveasfilename(parent=self, title="Simpan cadangan repo sebagai ZIP", defaultextension=".zip",
                                              initialfile=nama, filetypes=[("Berkas ZIP", "*.zip")])
        if not tujuan:
            return
        o, r = self.repo["full_name"].split("/", 1)
        b, gh = self.bv.get(), self.gh

        def work(progress, batal):
            return gh.zipball(o, r, b, tujuan, progress, batal)

        def done(ukuran):
            self.info("Cadangan ZIP disimpan: %s (%s)" % (tujuan, fmt_size(ukuran)))
            messagebox.showinfo("Selesai", "Cadangan disimpan di:\n%s\n(%s)" % (tujuan, fmt_size(ukuran)))
        self.run_job("Mengunduh cadangan ZIP…", work, done)

    # ------------------------------------------------------------------ menu klik kanan, riwayat, penutup
    def _menu_klik(self, ev):
        iid = self.tr.identify_row(ev.y)
        if iid and iid not in self.tr.selection():
            self.tr.selection_set(iid)
        try:
            self.menu.tk_popup(ev.x_root, ev.y_root)
        finally:
            self.menu.grab_release()

    def salin_path(self):
        pil = self.selected()
        if pil:
            self.clipboard_clear()
            self.clipboard_append("\n".join(p for p, _ in pil))
            self.info("Path disalin ke papan klip.")

    def _url_repo(self):
        if not self.repo:
            return ""
        return "https://github.com/" + self.repo["full_name"]

    def _url_branch(self):
        if not self.repo or not self.bv.get():
            return ""
        return self._url_repo() + "/tree/" + urllib.parse.quote(self.bv.get(), safe="/")

    def _url_item(self, path, kind):
        dasar = self._url_branch()
        if not dasar:
            return ""
        if not path:
            return dasar
        jenis = "blob" if kind == "file" else "tree"
        return self._url_repo() + "/" + jenis + "/" + urllib.parse.quote(self.bv.get(), safe="/") + "/" + urllib.parse.quote(path, safe="/")

    def _salin_link(self, url, pesan):
        if not url:
            return messagebox.showwarning(NAMA, "Pilih repository dan branch terlebih dahulu.")
        self.clipboard_clear()
        self.clipboard_append(url)
        self.update()  # memastikan isi papan klip tersedia setelah jendela aplikasi kehilangan fokus
        self.info(pesan)

    def salin_link_repo(self):
        self._salin_link(self._url_repo(), "Link repository disalin ke papan klip.")

    def salin_link_branch(self):
        self._salin_link(self._url_branch(), "Link branch disalin ke papan klip.")

    def salin_link_item(self):
        pil = self.selected()
        if not pil:
            return messagebox.showinfo(NAMA, "Klik kanan pada repository, folder, atau file yang ingin disalin link-nya.")
        links = [self._url_item(p, k) for p, k in pil]
        links = [x for x in links if x]
        if not links:
            return messagebox.showwarning(NAMA, "Link tidak dapat dibuat. Periksa repository dan branch aktif.")
        self.clipboard_clear()
        self.clipboard_append("\\n".join(links))
        self.update()
        self.info("%d link GitHub disalin ke papan klip." % len(links))

    def buka_browser(self):
        pil = self.selected()
        if pil and self.repo:
            p, k = pil[0]
            webbrowser.open(self._url_item(p, k))

    def _warnai_riwayat(self):
        pal = self.pal
        self.hist_win.configure(bg=pal["bg"])
        self.hist_list.configure(bg=pal["panel"], fg=pal["fg"], selectbackground=pal["sel_bg"], selectforeground=pal["sel_fg"], highlightthickness=0)

    def lihat_riwayat(self):
        if self.hist_win is not None and self.hist_win.winfo_exists():
            self.hist_win.lift()
        else:
            w = self.hist_win = tk.Toplevel(self)
            w.title("Riwayat")
            w.geometry("760x400")
            self.hist_list = tk.Listbox(w)
            self.hist_list.pack(fill="both", expand=True, padx=8, pady=8)
            self._warnai_riwayat()
            self._titlebar(w)
        self.hist_list.delete(0, "end")
        for x in self.history:
            self.hist_list.insert("end", x)
        if not self.history:
            self.hist_list.insert("end", "Belum ada aktivitas.")

    def _tutup(self):
        try:
            self.set["geometry"] = self.geometry().split("+")[0]   # ukuran saja (posisi tidak disimpan)
        except Exception:
            pass
        simpan_pengaturan(self.set)
        self.destroy()


def main():
    gc.disable()   # siklus objek dibersihkan manual di jalur utama (lihat App._pump)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    App().mainloop()


if __name__ == "__main__":
    main()
