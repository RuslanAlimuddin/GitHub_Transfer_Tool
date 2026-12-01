# AUDIT DESKTOP SHELL DAN ADAPTER TKINTER LIFECYCLE V9

Status: Checkpoint 45 — audit selesai; adapter root/WM_DELETE_WINDOW dibuat dan diuji tanpa display. Belum dipasang ke entrypoint desktop.

## 1. Sumber yang diaudit

File: `GitHub_Transfer_Tool_V9_UI_Prototype.py` pada branch `v9-engine-foundation`.

Temuan struktur:
- `main()` (baris 671–674) membuat tepat satu `tk.Tk()`, membuat satu `TransferToolPrototype(root)`, lalu menjalankan tepat satu `root.mainloop()`.
- `TransferToolPrototype.__init__(root)` menerima root dari luar; class tidak membuat root kedua.
- Pencarian statis menemukan tidak ada `after()`, `after_cancel()`, `WM_DELETE_WINDOW`, atau worker/thread di shell sekarang.
- Satu-satunya `mainloop()` berada di entrypoint.
- `_clear(widget)` menghancurkan child widget pada container.
- `_build_shell()` menghancurkan `self.shell` lama, bukan root.
- `toggle_theme()` dan `apply_skin()` membangun ulang shell lalu memanggil `show_page()`.
- `show_page()` membersihkan isi container `self.content`, bukan root.
- Karena root tetap hidup pada pergantian halaman/skin, scheduler root dapat dimiliki oleh composition root tanpa dibuat ulang.

## 2. Kontrak adapter

File baru: `engine_v9/tkinter_root_adapter.py`.

`TkinterRootLifecycleAdapter`:
- Membungkus root yang sudah dibuat oleh entrypoint.
- Meneruskan `after`, `after_cancel`, dan `destroy`.
- Mendaftarkan tepat satu handler `WM_DELETE_WINDOW`.
- Tidak membuat `Tk()`, tidak memanggil `mainloop()`, dan tidak membuat event loop kedua.
- Semua panggilan Tk divalidasi berada pada thread pembuat adapter (main thread).
- Close event berulang diteruskan ke lifecycle controller; controller mengabaikan permintaan selama CLOSING dan mengizinkan retry ketika CLOSE_BLOCKED.
- Pemanggilan destroy idempoten.
- Callback `after` yang sudah terjadwal dibungkus agar menjadi no-op setelah root dihancurkan.
- Adapter tidak mengimpor Tkinter sehingga dapat diuji tanpa display.

Pemakaian yang direncanakan pada bootstrap (belum dipasang):
1. Entry point membuat satu `tk.Tk()`.
2. Bungkus root dengan `TkinterRootLifecycleAdapter(root)`.
3. Berikan adapter sebagai root port kepada `RecoveryCenterApplication`.
4. Setelah composition siap, daftarkan `adapter.install_close_handler(application.begin_shutdown)`.
5. Panggil satu kali `root.mainloop()` pada entrypoint.
6. Bila shutdown gagal/timeout, callback memberi pesan aman; jendela tetap hidup. Pengguna menekan close lagi untuk retry.
7. Root hanya dihancurkan oleh controller setelah diagnostics dan ApplicationHost sukses berhenti.

## 3. Skin/page rebuild dan callback

- Skin/theme rebuild hanya menghancurkan frame shell lama.
- Page navigation hanya membersihkan isi content.
- Timer lifecycle harus dijadwalkan pada root adapter, bukan pada shell/page widget.
- Callback diagnostics tetap difilter dengan generation/request ID oleh `RecoveryCenterTkController`.
- Callback root yang telanjur antre setelah destroy menjadi no-op pada adapter.
- Pada skin/page rebuild tidak perlu membuat ulang adapter, root, composition root, atau mainloop.

## 4. Close-blocked retry

- `WM_DELETE_WINDOW` tidak memanggil `root.destroy()` secara langsung.
- Close event memanggil `RecoveryCenterApplication.begin_shutdown()`.
- Ketika state CLOSING, close event tambahan diabaikan oleh controller.
- Jika state CLOSE_BLOCKED, close event selanjutnya membuat shutdown attempt baru dengan deadline baru.
- Selama shutdown belum berhasil, root, journal, dan process guard dipertahankan.
- Tidak ada teks exception mentah, path, SQL, atau credential ditampilkan.

## 5. Startup dan batasan integrasi

Startup composition saat ini sinkron. Selama `RecoveryCenterApplication.start()` berjalan di main thread sebelum `mainloop()`, event WM close tidak dapat diproses oleh Tk event loop. Karena itu:
- Handler WM_DELETE_WINDOW harus dipasang sebelum pekerjaan startup yang berpotensi lama, atau startup harus dijadwalkan melalui `root.after(0, ...)` setelah mainloop dimulai.
- Bila startup dipindah ke callback after, error/partial cleanup wajib mengembalikan state ke main thread dengan aman; jangan pernah memanggil Tk dari worker.
- Ini belum diimplementasikan pada checkpoint ini. Startup progress/asynchronous bootstrap adalah pekerjaan integrasi berikutnya.
- Shell prototipe saat ini belum memiliki database path, ApplicationHost, atau worker composition yang terpasang. Jangan membuat database produksi atau mengaktifkan transport GitHub hanya untuk memasang lifecycle.
- Tidak ada halaman Recovery Center pada checkpoint ini.

## 6. Pengujian

File: `tests/test_tkinter_root_adapter.py`:
1. Delegasi scheduler.
2. WM_DELETE_WINDOW dispatch.
3. Close berulang diteruskan untuk kebijakan retry controller.
4. Handler hanya dapat dipasang sekali.
5. Destroy idempoten.
6. Callback after yang telah antre tidak berjalan setelah destroy.
7. after_cancel setelah destroy aman.
8. Pemanggilan dari non-main-thread ditolak.
9. Adapter tidak membuat Tk atau mainloop.

Seluruh pengujian headless; belum mengklaim GUI/display test.

## 7. Batas keselamatan

- Tidak mengubah shell `GitHub_Transfer_Tool_V9_UI_Prototype.py`.
- Tidak mengubah V8.
- Tidak membuat halaman Recovery Center.
- Tidak mengaktifkan GitHub HTTP/API, credentials, transport, atau remote mutation.
- Tidak merge ke `main`.

## 8. Checkpoint berikutnya — 46

Rancang bootstrap desktop yang aman:
1. Tetapkan pemilik database path dan lokasi konfigurasi/journal lokal.
2. Buat startup terjadwal melalui root.after agar WM_DELETE_WINDOW sudah terpasang sebelum startup berjalan.
3. Pastikan close request selama STARTING dicatat dan diproses setelah startup callback selesai tanpa memanggil Tk dari worker.
4. Rancang host UI/worker callbacks agar shell hanya dibuat sekali dan tidak membuat event loop tambahan.
5. Rancang close-blocked message UI tanpa membuka akses ke internal engine.
6. Tambahkan fake-root tests untuk startup close request, startup exception, dan retry.
7. Jangan menambahkan Recovery Center page atau GitHub transport nyata.


## Checkpoint 47 — entrypoint lifecycle wired

Entry point sekarang memanggil satu runner `run_desktop()` yang membuat satu Tk root, satu shell, mengintegrasikan `TkinterRootLifecycleAdapter` + `AsyncDesktopBootstrap`, dan memanggil satu mainloop. Startup core/recovery diluncurkan dari `root.after(0)` ke worker. Status startup/sukses/blocked ditampilkan melalui status bar yang sudah ada. Skin/theme rebuild tetap mempertahankan root dan halaman aktif.

Smoke tests headless berada di `tests/test_desktop_entrypoint.py`. CI run 46547381710: Ubuntu 283 tests (282 pass/1 skip), Windows 283/283, compileall kedua OS lulus. GUI/display test belum dilakukan. Tidak ada Recovery Center page, GitHub transport nyata, V8 change, atau main merge.

Lihat `DESAIN_INTEGRASI_ENTRYPOINT_DESKTOP_V9.md`. Berikutnya audit failure paths startup dan retry pada Checkpoint 48.
