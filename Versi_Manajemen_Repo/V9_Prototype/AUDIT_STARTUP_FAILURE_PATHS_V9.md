# AUDIT STARTUP UX DAN FAILURE PATH V9 — CHECKPOINT 48

Tanggal: 1 Desember 2026  
Branch: `v9-engine-foundation`  
Ruang lingkup: startup UX dan failure path lokal. Tidak menambah halaman Recovery Center, tidak mengaktifkan GitHub transport/API, dan tidak mengubah V8.

## 1. Temuan dan perbaikan

### A. Handler tutup belum tersedia sebelum composition factory
Sebelumnya urutan entrypoint membangun shell dan composition lebih dahulu, sedangkan WM_DELETE_WINDOW baru dipasang oleh bootstrap setelah factory selesai. Kegagalan resolusi `LOCALAPPDATA` atau konstruksi composition dapat terjadi sebelum handler dipasang.

Perbaikan:
- `TkinterRootLifecycleAdapter` sekarang mendukung penggantian callback close tanpa mendaftarkan WM_DELETE_WINDOW kedua kali.
- Entrypoint membungkus root dan memasang fallback close yang hanya menghancurkan root sebelum shell atau composition dibuat.
- Setelah composition siap, bootstrap mengganti fallback tersebut dengan coordinated shutdown.
- Jika shell construction gagal, root tetap bisa ditutup; jika application factory gagal, status bar menampilkan pesan umum tanpa exception/path mentah dan root tetap bisa ditutup.
- Tidak ada retry palsu untuk kegagalan factory yang bersifat deterministik; pengguna dapat menutup lalu memperbaiki lingkungan dan menjalankan ulang.

### B. Konflik single-instance
Host sebelumnya memanggil `close()` pada objek guard walaupun `acquire()` gagal. Implementasi guard native memang no-op saat belum memiliki backend, tetapi kontrak host sebaiknya tidak menutup resource yang tidak pernah dimiliki.

Perbaikan:
- `ApplicationHost` mencatat `_guard_acquired` hanya setelah acquire berhasil.
- Release hanya memanggil close jika guard benar-benar berhasil diakuisisi.
- Jika proses lain telah memiliki mutex, proses kedua tidak membuka/migrasi journal, tidak menjalankan UI/worker, tidak melepas mutex milik proses pertama, dan masuk jalur startup failure yang aman.

### C. Journal corrupt
Audit jalur yang ada:
- File database yang sudah ada harus memiliki header SQLite valid; file rusak/tidak dikenal tidak dianggap database kosong.
- `RecoveryBootstrap` mengaktifkan SAFE_MODE dan gagal startup jika journal tidak dapat dibuka/divalidasi atau recovery tidak konsisten.
- UI/worker tidak diaktifkan sebelum recovery berhasil.
- Cleanup yang gagal mempertahankan root/guard untuk retry; tidak boleh mengganti journal rusak dengan database kosong.

### D. Diagnostics failure dan cleanup
Audit jalur yang ada:
- Diagnostics factory atau service startup gagal setelah host aktif: application mencoba menghentikan service parsial lebih dahulu, lalu host.
- Jika service stop, host cleanup, checkpoint, atau guard release gagal, status tetap STARTUP_BLOCKED/CLOSE_BLOCKED dan root/guard dipertahankan.
- Retry cleanup dilakukan melalui worker bootstrap; tidak menghentikan thread secara paksa.
- Pesan status UI bersifat generik dan tidak menampilkan exception, SQL, path lokal, maupun kredensial.

## 2. File yang diubah pada checkpoint ini

- `engine_v9/tkinter_root_adapter.py`
- `engine_v9/desktop_bootstrap.py`
- `engine_v9/application_host.py`
- `GitHub_Transfer_Tool_V9_UI_Prototype.py`
- `tests/test_tkinter_root_adapter.py`
- `tests/test_application_host.py`
- `tests/test_desktop_entrypoint.py`

Dokumen:
- `AUDIT_STARTUP_FAILURE_PATHS_V9.md`
- `STATUS_AUDIT_TERKINI.md`
- `PROMPT_LANJUTAN_PROYEK.md`

## 3. Regresi yang ditambahkan

- Close handler sudah terpasang sebelum shell factory berjalan.
- Shell factory gagal: root tetap dapat ditutup melalui fallback.
- Application factory gagal (contoh: LOCALAPPDATA tidak tersedia): status aman ditampilkan, bootstrap tidak dijalankan, root tetap dapat ditutup.
- Bootstrap mengganti callback fallback tanpa memasang WM_DELETE_WINDOW kedua kali.
- Konflik mutex: proses kedua tidak memanggil release terhadap guard yang tidak berhasil diperoleh.

## 4. Batas pengujian

- Pengujian fake-root/headless memverifikasi urutan dan lifecycle, bukan rendering GUI Windows sesungguhnya.
- LOCALAPPDATA tidak tersedia diuji melalui factory injection/path unit tests; belum diuji pada mesin Windows pengguna dengan environment yang benar-benar dihapus.
- Konflik single-instance diuji dengan backend mutex simulasi; tidak menjalankan dua proses desktop Windows sungguhan.
- Journal corrupt diuji melalui test harness database; belum mensimulasikan kerusakan media fisik.
- Tidak ada koneksi HTTP/GitHub, kredensial, atau remote side effect.
- Tidak ada Recovery Center page.
- Tidak ada file V8 yang diubah dan tidak ada merge ke main.

## 5. Kriteria kelulusan checkpoint

Checkpoint hanya dinyatakan lulus setelah CI Ubuntu dan Windows untuk commit akhir berhasil, jumlah tes/log diverifikasi, serta compileall kedua platform lulus. GUI display test tetap dicatat terpisah.
