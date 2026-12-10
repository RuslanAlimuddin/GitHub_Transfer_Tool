# Audit Shutdown Diagnostics Service dan Controller V9

## Checkpoint 73 — refresh-vs-close, stop admission, dan retry deadline

### Temuan
- Controller mengubah state ke CLOSING sebelum memanggil orchestrator, lalu membatalkan polling Tk. Callback poll yang terlambat tidak mengonsumsi hasil ketika controller bukan RUNNING.
- Sebelum perbaikan, `RecoveryCenterShutdownOrchestrator.begin_shutdown()` hanya menutup admission `ApplicationHost`. Service diagnostics masih menerima refresh hingga worker shutdown menjalankan `service.shutdown()`. Ini menciptakan jendela race antara close dimulai dan service stop.
- Service sudah memiliki mekanisme stop yang membuang pending request dan queued result, serta menahan publikasi hasil snapshot aktif jika `_stopping` true. Tetapi mekanisme tersebut sebelumnya baru dijalankan pada worker shutdown, bukan sinkron pada awal close.
- Perbaikan: `RecoveryDiagnosticsService.begin_shutdown()` kini menutup admission, membuang pending request dan queued result, serta memberi sinyal worker tanpa melakukan join. `stop(deadline)` memanggilnya lalu hanya melakukan join dengan sisa deadline.
- Orchestrator `begin_shutdown()` kini menutup admission host dan diagnostics secara sinkron. Protokol lifecycle internal mensyaratkan `begin_shutdown()` dan `shutdown(deadline)`.
- Snapshot aktif yang selesai setelah close dimulai tidak dapat dipublikasikan karena worker memeriksa `_stopping` di bawah condition lock. Queue tetap kosong dan request baru ditolak.
- Shutdown timeout tetap mempertahankan journal/guard: orchestrator tidak memanggil host shutdown sebelum diagnostics worker benar-benar berhenti. Retry menggunakan deadline baru dan service stop bersifat idempotent.

### Pengujian baru
1. Service begin_shutdown saat snapshot pertama aktif dan request kedua pending: pending dibuang, admission ditutup, active completion tidak dipublikasikan, worker dapat di-join setelah release.
2. Orchestrator begin_shutdown menutup admission service secara sinkron sebelum shutdown worker dijalankan; refresh baru ditolak dan queue tidak mengeluarkan hasil.
3. Existing timeout/retry integration memastikan timeout diagnostics tidak menutup host/journal/guard, lalu retry dengan deadline baru menyelesaikan shutdown.
4. Existing controller tests memastikan timer diagnostics dibatalkan, tidak ada polling ulang setelah close, dan root hanya dihancurkan setelah shutdown sukses.

### Batasan
- Snapshot provider adalah operasi sinkron dan tidak dapat dipaksa berhenti. Deadline membatasi waktu tunggu; worker aktif dapat tetap hidup sampai provider kembali. Dalam keadaan itu aplikasi mempertahankan guard/journal dan close diblokir, bukan memaksakan resource dilepas.
- Tidak ada GUI page, aksi recovery mutatif, GitHub transport nyata, perubahan V8, atau merge ke main.

### Verifikasi CI
- GitHub Actions Run [48576999771](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48576999771): SUCCESS.
- Ubuntu: 390 tests, 389 passed, 1 skipped (native Windows mutex test).
- Windows: 390 tests passed.
- `python -m compileall -q engine_v9 tests`: sukses pada kedua OS.
- Implementation commit: `caa4a5ec8986ca2e8d5acc8ae393bf1281db978f`.
