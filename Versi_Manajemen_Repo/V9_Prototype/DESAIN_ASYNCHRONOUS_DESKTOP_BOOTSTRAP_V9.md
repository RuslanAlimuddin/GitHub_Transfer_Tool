# DESAIN ASYNCHRONOUS DESKTOP BOOTSTRAP V9

Status: Checkpoint 46 — bootstrap asynchronous dan path data per-user dibuat; belum dipasang ke entrypoint UI prototype.

## 1. Keputusan arsitektur

Shell Tkinter tetap dibuat pada main thread dan hanya satu kali. Startup engine yang dapat melakukan operasi disk/journal dijalankan pada worker khusus setelah event loop dimulai.

Urutan bootstrap yang direncanakan:
1. Entry point membuat satu `tk.Tk()`.
2. Entry point membuat satu `TransferToolPrototype(root)`; shell/skin tidak dibuat ulang.
3. Bungkus root dengan `TkinterRootLifecycleAdapter`.
4. Buat composition melalui `create_default_v9_application(adapter, ...)`.
5. Buat `AsyncDesktopBootstrap(adapter, application, ...)`.
6. `bootstrap.start()` memasang `WM_DELETE_WINDOW` lebih dahulu, kemudian menjadwalkan `root.after(0, launch_startup)`.
7. Entry point memanggil satu `root.mainloop()`.
8. Callback after meluncurkan worker startup; event loop tetap responsif selama recovery/journal startup.
9. Worker mengirim satu hasil melalui `Queue(maxsize=1)`.
10. Main thread memproses hasil, memasang controller UI, atau menampilkan status blocked/destroy root setelah cleanup aman.

Tidak ada Tk() kedua atau mainloop kedua.

## 2. Thread boundary

Worker startup boleh:
- menjalankan `ApplicationHost.start()`;
- membuka/migrasi/memvalidasi SQLite journal;
- memulihkan quarantine;
- memulai diagnostics service;
- menjalankan ordered partial-startup cleanup.

Worker startup tidak boleh:
- membuat/mengubah widget;
- memanggil root.after/after_cancel/destroy;
- menampilkan messagebox;
- memanggil callback UI.

Setelah worker startup berhasil, main thread menjalankan `RecoveryCenterApplication.attach_ui_controller()`. Dengan demikian controller menyimpan identitas main thread yang benar.

Catatan: callback `ApplicationHost.ui_start/worker_start/ui_stop/worker_stop` yang dipasang pada desktop kelak wajib berupa callback service/non-Tk. Semua operasi widget tetap main-thread-only dan harus dipanggil melalui root event queue. Shell prototipe saat ini dibangun terpisah sebelum bootstrap; host callbacks default no-op.

## 3. Close request menurut state

- NEW: belum ada aksi.
- START_SCHEDULED: batalkan callback startup bila masih bisa dibatalkan; root aman dihancurkan karena host belum dijalankan.
- STARTING: catat `close_requested`; jangan menghentikan worker secara paksa. Setelah startup result diterima, jika berhasil attach controller lalu jalankan shutdown teratur. Jika startup gagal, tunggu partial cleanup.
- STARTUP_BLOCKED: close berikutnya memulai retry cleanup di worker.
- RUNNING: controller menutup admission, menghentikan diagnostics, lalu host/journal/guard; root dihancurkan hanya setelah sukses.
- CLOSING: abaikan close duplikat.
- CLOSE_BLOCKED: close berikutnya mencoba shutdown baru dengan deadline baru.
- CLOSED: no-op.

Jika partial cleanup gagal, root, journal, dan guard tetap hidup. Tidak ada penghentian paksa worker.

## 4. Partial startup

`RecoveryCenterApplication.start(defer_ui=True)` menjalankan core startup dan cleanup tanpa memanggil UI/root. Pada keberhasilan, `attach_ui_controller()` dipanggil oleh main thread. Pada kegagalan, worker menghentikan diagnostics dahulu lalu host. Jika cleanup selesai, hasil worker memberi tahu main thread agar root dihancurkan. Jika cleanup gagal, state menjadi STARTUP_BLOCKED; close berikutnya menjalankan `retry_partial_startup_cleanup()` pada worker.

Jika pemasangan controller UI gagal, aplikasi ditandai startup-blocked lalu ordered cleanup dijalankan di worker.

## 5. Lokasi data journal

File:
- `engine_v9/data_paths.py`
- `engine_v9/desktop_application_factory.py`

Lokasi canonical:
- Windows: `%LOCALAPPDATA%/GitHubTransferTool/V9/recovery.sqlite3`
- Linux: `$XDG_DATA_HOME/GitHubTransferTool/V9/recovery.sqlite3`, atau `~/.local/share/GitHubTransferTool/V9/recovery.sqlite3` bila XDG tidak ditentukan.
- macOS: `~/Library/Application Support/GitHubTransferTool/V9/recovery.sqlite3`.

Windows tanpa LOCALAPPDATA gagal tertutup; tidak fallback ke direktori sementara atau current working directory. Path resolver tidak membuat folder/database. Factory hanya membuat ApplicationHost dan composition. SQLite journal membuat parent directory saat startup worker benar-benar membuka journal.

Database dimiliki satu ApplicationHost per process; SingleInstanceGuard tetap menjadi pagar single-instance yang sudah ada. Jangan membuka journal secara terpisah dari composition.

## 6. Fake-root tests

File: `tests/test_desktop_bootstrap.py`.

Tes:
1. WM_DELETE_WINDOW dipasang sebelum root.after(0).
2. Close sebelum callback startup membatalkan startup dan menghancurkan root tanpa membuat host.
3. Close saat startup berlangsung dicatat; setelah core startup selesai, shutdown normal dilakukan.
4. Startup sukses memasang controller pada main thread.
5. Startup exception melakukan cleanup di worker tetapi root.destroy di main thread.
6. Partial cleanup failure mempertahankan root dan guard; close berikutnya retry berhasil.
7. Seluruh operasi root/destroy berada di main thread.
8. Factory menggunakan path canonical dan belum membuka database saat konstruksi.
9. Windows LOCALAPPDATA, fail-closed jika hilang, XDG Linux, dan default Linux diuji.

Semua tes headless; belum ada klaim GUI/display test.

## 7. Batas checkpoint

- Belum memasang bootstrap ke `GitHub_Transfer_Tool_V9_UI_Prototype.py`.
- Tidak menambah halaman Recovery Center.
- Tidak mengubah skin/theme atau shell.
- Tidak menambah real GitHub transport/API/credentials/remote side effects.
- Tidak mengubah V8 dan tidak merge ke main.

## 8. Langkah berikutnya — Checkpoint 47

Audit kesiapan entrypoint wiring:
1. Tambahkan bootstrap lifecycle ke entrypoint tanpa menggandakan Tk/root/mainloop.
2. Tentukan shell startup state/progress dan blocked feedback yang tidak membocorkan detail internal.
3. Pastikan host callbacks non-Tk; semua widget tetap di main thread.
4. Tambahkan smoke harness untuk urutan root → shell → close handler → after(0) → mainloop.
5. Uji skin/page rebuild ketika bootstrap RUNNING.
6. Tetap tanpa halaman Recovery Center dan tanpa GitHub transport nyata sampai wiring lifecycle terbukti aman.
