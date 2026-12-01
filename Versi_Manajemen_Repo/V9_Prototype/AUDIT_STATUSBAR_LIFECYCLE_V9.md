# AUDIT KONSISTENSI STATUS BAR V9 — CHECKPOINT 49

Tanggal: 1 Desember 2026  
Branch: `v9-engine-foundation`  
Cakupan: pesan lifecycle pada status bar desktop, transisi startup/shutdown, dan retry. Tidak menambah Recovery Center page atau GitHub transport nyata.

## Temuan utama

Status startup sudah memiliki callback `on_ready` dan `on_blocked`, tetapi callback kegagalan shutdown controller berasal dari `RecoveryCenterApplication._on_shutdown_blocked`. Default callback aplikasi sebelumnya no-op, sehingga status bar tidak selalu menerima keadaan CLOSE_BLOCKED. Pesan juga tidak berubah ketika pengguna meminta retry dari STARTUP_BLOCKED atau CLOSE_BLOCKED; status lama dapat terlihat selama cleanup sedang berlangsung.

## Perbaikan

### 1. Satu jalur status untuk seluruh lifecycle
- `RecoveryCenterApplication.set_lifecycle_status_callback()` menghubungkan callback UI status bar sebelum startup.
- Setter hanya boleh dipanggil dari thread UI pembuat aplikasi, sebelum state meninggalkan NEW.
- Callback dipakai untuk menyampaikan CLOSE_BLOCKED dari controller, tanpa membeberkan exception, SQL, path database, atau kredensial.
- Entrypoint menghubungkan callback tersebut ke `shell.set_lifecycle_status`.

### 2. Status transisi penutupan dan retry
- `AsyncDesktopBootstrap` memiliki callback `on_closing`.
- Sebelum shutdown normal, status menjelaskan bahwa aplikasi sedang menutup dan resources lokal sedang diperiksa.
- Sebelum retry partial cleanup startup, status menjelaskan bahwa cleanup sedang dicoba kembali.
- Ketika startup sukses setelah close diminta saat STARTING, status transisi penutupan ditampilkan sebelum shutdown teratur.
- Jika shutdown/cleanup tetap gagal, callback blocked menyampaikan status generik; root, journal, dan guard tetap dipertahankan.
- Jika retry berhasil, root dihancurkan hanya setelah cleanup berhasil. Status tidak tertinggal pada jendela yang masih berjalan.

### 3. Konsistensi dan keamanan
- Status bar hanya diubah melalui callback UI pada main thread.
- Pesan yang ditampilkan merupakan string generik yang ditentukan aplikasi; tidak memakai exception text.
- Status "Siap — recovery lokal V9 selesai. Mode GitHub masih nonaktif." hanya dipanggil setelah core startup dan attach UI controller berhasil.
- Status blocked bukan indikator bahwa aplikasi boleh melanjutkan operasi; ia menandakan proses harus tetap tertahan.

## File kode dan tes

Diubah:
- `engine_v9/recovery_center_application.py`
- `engine_v9/desktop_bootstrap.py`
- `GitHub_Transfer_Tool_V9_UI_Prototype.py`

Regression tests:
- `tests/test_recovery_center_application.py`: callback status dapat dikonfigurasi hanya sebelum startup, status CLOSE_BLOCKED diteruskan, tidak membocorkan detail privat.
- `tests/test_desktop_bootstrap.py`: status "menutup" dan "retry cleanup" muncul pada transisi yang sesuai.
- `tests/test_desktop_entrypoint.py`: callback aplikasi benar-benar terhubung ke status bar shell.

## Hasil CI

Run: [46554533860](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46554533860)  
Commit kode diuji: `6b45d6e2f1185f609995e3449ae3270b03cbf134`
- Ubuntu: **291 tests, 290 passed, 1 skipped**; hasil `OK (skipped=1)`.
- Windows: **291 tests, 291 passed**; hasil `OK`.
- `python -m compileall -q engine_v9 tests` sukses pada kedua platform.
- Kedua job SUCCESS.

## Batas pengujian dan keselamatan

- Semua pengujian UI menggunakan fake-root/headless harness; belum merupakan GUI display test Windows.
- Tidak ada Recovery Center page.
- Tidak ada GitHub HTTP/API, credentials, atau remote side effect.
- Tidak ada perubahan implementasi V8 dan tidak ada merge ke main.

## Tahap berikutnya

Audit final integrasi lifecycle desktop: pastikan status, handler close, startup blocked, retry, dan destroy tidak memiliki race saat event loop berjalan. Setelah itu baru rencanakan integrasi Recovery Center UI secara terpisah, tetap read-only.
