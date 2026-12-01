# Audit Final Lifecycle Race Desktop V9 — Checkpoint 50

Tanggal: 1 Desember 2026  
Branch: `v9-engine-foundation`

## Tujuan

Memeriksa ketahanan lifecycle desktop terhadap close berulang, callback event loop yang terlambat, status UI setelah root dihancurkan, retry cleanup, timeout, dan worker shutdown yang masih hidup. Audit ini memakai pembacaan kode dan regression tests headless/fake-root; bukan pengujian tampilan Tk pada Windows.

## Hasil audit

### 1. Close berulang pada setiap fase

- `START_SCHEDULED`: close membatalkan callback startup bila masih terjadwal, lalu menghancurkan root satu kali. Callback startup yang sempat masuk antrean tetap memeriksa state sebelum memulai worker.
- `STARTING`: permintaan close hanya mengaktifkan flag deferred-close; startup/recovery tidak dipotong. Permintaan berulang digabung menjadi satu flag.
- `RUNNING`: close memulai coordinated shutdown dan mengubah state ke `CLOSING`.
- `STARTUP_BLOCKED`: close memulai satu retry cleanup pada worker.
- `CLOSING`: permintaan close tambahan diabaikan; tidak memulai worker kedua.
- `CLOSE_BLOCKED`: close berikutnya menjadi permintaan retry shutdown melalui controller.

### 2. Callback after terlambat dan destroy

- `TkinterRootLifecycleAdapter.after()` membungkus callback dan tidak menjalankannya setelah root dihancurkan.
- `destroy()` idempotent; pemanggilan berulang hanya meneruskan satu destroy ke root Tk.
- Polling controller menggunakan token timer dan generation. Callback timer lama tidak boleh menghapus token timer baru atau mengirim hasil untuk tampilan/skin yang sudah tidak aktif.
- Callback bootstrap memeriksa state sebelum menjalankan startup. Setelah root ditutup, state terminal mencegah startup ulang atau penjadwalan polling baru.
- Status callback dan root destroy tetap dijalankan dari main thread. Worker hanya mengembalikan hasil melalui queue.

### 3. Retry, timeout, dan worker hidup

- Retry startup cleanup berjalan hanya setelah worker sebelumnya mengembalikan hasil dan status aplikasi masih blocked.
- Retry shutdown dari `CLOSE_BLOCKED` menggunakan pemanggilan shutdown baru dan deadline baru.
- Selama controller masih `CLOSING`, close tambahan tidak memulai retry kedua.
- Jika worker shutdown belum mengembalikan hasil (misalnya operasi internal masih tertahan), controller tetap `CLOSING`; root, journal, dan guard tidak dilepas. Thread tidak pernah dipaksa dihentikan.
- Timeout pada orchestrator harus menghasilkan kegagalan shutdown yang dikembalikan worker. Jika worker benar-benar macet dan tidak pernah kembali, UI akan tetap menunggu di `CLOSING` dan mempertahankan resources; ini aman terhadap pelepasan dini tetapi belum menyediakan watchdog status terpisah.

## Regression tests Checkpoint 50

Ditambahkan:
- `tests/test_desktop_bootstrap.py`: close berulang selama `STARTING` dikoaleskan menjadi satu penutupan; close berulang selama `CLOSING` tidak memunculkan callback status atau destroy tambahan.
- `tests/test_recovery_center_tk_controller.py`: close berulang saat shutdown worker masih hidup tidak membuat worker/deadline kedua; root baru dihancurkan setelah worker menyelesaikan shutdown.

Tes yang sudah ada dan tetap relevan:
- `tests/test_tkinter_root_adapter.py`: callback after yang sudah antre menjadi no-op setelah destroy; destroy idempotent; operasi Tk dibatasi main thread.
- `tests/test_recovery_center_tk_controller.py`: stale timer token, generation invalidation, close blocked, retry deadline baru, dan timer polling dibatalkan saat shutdown.
- `tests/test_recovery_center_application.py` dan `tests/test_desktop_bootstrap.py`: retry cleanup dan root/guard dipertahankan saat cleanup gagal.

## Batas dan risiko tersisa

- Semua regression tests menggunakan fake root/headless harness. GUI display test nyata pada Windows belum dilakukan.
- Tidak ada watchdog terpisah untuk worker yang macet tanpa pernah mengembalikan hasil; desain sengaja mempertahankan root/guard dan tidak membunuh thread secara paksa.
- Tidak ada perubahan implementasi engine/host/controller pada checkpoint ini; perubahan berupa penguatan cakupan regression tests dan dokumentasi.
- Tidak ada Recovery Center page, GitHub HTTP/API transport, credential, atau remote side effect.
- V8 tidak diubah dan tidak ada merge ke `main`.

## Verifikasi

## CI final

Dua commit tes Checkpoint 50 diuji pada GitHub Actions:

- Run [46556076062](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46556076062), commit `53556273883780f1b2975c4ee99503c411b0af51`: Ubuntu 293 tests (292 passed, 1 skipped), Windows 293/293 passed. Compileall sukses pada keduanya.
- Run [46556101426](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46556101426), commit `b12b2ec1510faf378d0a422704039f86988be2f0`: Ubuntu 294 tests (293 passed, 1 skipped), Windows 294/294 passed. Compileall sukses pada keduanya.
- Semua job Ubuntu dan Windows berstatus SUCCESS.

Commit kedua menjalankan keseluruhan suite setelah kedua regression tests ditambahkan. Checkpoint 50 dinyatakan lulus CI.
