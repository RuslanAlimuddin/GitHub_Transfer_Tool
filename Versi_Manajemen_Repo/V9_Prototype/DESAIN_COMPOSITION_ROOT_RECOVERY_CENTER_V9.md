# DESAIN COMPOSITION ROOT DAN FAKE-ROOT LIFECYCLE V9

Status: Checkpoint 44 — composition root dan integration harness selesai; belum di-wire ke desktop shell.

## 1. Tujuan dan batas

Mengikat ApplicationHost, diagnostics reader, diagnostics service, UI port, shutdown orchestrator, polling controller, dan root Tkinter di satu pemilik aplikasi tanpa menambahkan Tkinter dependency ke engine.

Tidak ada halaman Recovery Center, kontrol recovery, GitHub transport/API, credentials, atau remote mutation pada checkpoint ini.

## 2. Composition root

File: `engine_v9/recovery_center_application.py`

`RecoveryCenterApplication` menjadi pemilik internal:
- root scheduler/destroy port;
- ApplicationHost;
- RecoveryDiagnostics;
- RecoveryDiagnosticsService;
- RecoveryDiagnosticsClient;
- RecoveryCenterShutdownOrchestrator;
- RecoveryCenterTkController.

Urutan startup:
1. ApplicationHost.start(): acquire process guard → open/migrate journal → validate/recover quarantine → retention → activate UI/worker callbacks.
2. Buat RecoveryDiagnostics dari host yang sudah memiliki journal tervalidasi.
3. Buat dan start dedicated RecoveryDiagnosticsService.
4. Buat RecoveryDiagnosticsClient dan shutdown orchestrator.
5. Buat controller dengan scheduler root.
6. Status composition menjadi RUNNING; caller baru boleh menjalankan mainloop.

UI-facing surface:
- `diagnostics_port`: hanya request_refresh(), poll_result(), shutdown(deadline).
- `controller`: request refresh, start/cancel polling, invalidasi view, begin shutdown.
- UI tidak diberi host, coordinator, journal, RecoveryDiagnostics, service, atau orchestrator.

Composition root tidak mengimpor Tkinter. Root nyata disuntikkan melalui port after/after_cancel/destroy; tes menggunakan FakeRoot.

## 3. Shutdown

1. Controller menerima close dari UI/WM_DELETE_WINDOW.
2. Orchestrator.begin_shutdown() menutup admission coordinator secara sinkron pada main thread.
3. Controller membatalkan timer diagnostics polling.
4. Shutdown thread menjalankan orchestrator dengan satu ShutdownDeadline absolut.
5. Orchestrator menghentikan diagnostics service terlebih dahulu.
6. Jika service timeout, ApplicationHost tidak melakukan checkpoint/close journal atau guard release.
7. Jika diagnostics berhenti, ApplicationHost menghentikan komponen/worker, quarantine unresolved, checkpoint journal, lalu release guard hanya jika semua syarat berhasil.
8. Hasil worker dikirim lewat Queue(maxsize=1).
9. Main thread memeriksa queue melalui timer shutdown terpisah.
10. Root.destroy hanya setelah hasil sukses. Jika gagal/timeout, root tetap hidup dan retry memakai deadline baru.

Worker tidak pernah memanggil after/after_cancel, widget, atau root.destroy.

## 4. Partial-startup cleanup

Jika komposisi gagal setelah host/service mulai:
- Diagnostics service yang sempat dibuat selalu dihentikan terlebih dahulu.
- ApplicationHost hanya boleh shutdown setelah diagnostics berhenti.
- Jika diagnostics stop gagal/timeout, host/journal/guard dipertahankan.
- Jika host checkpoint/cleanup gagal, guard dipertahankan.
- Root hanya dihancurkan setelah cleanup berhasil.
- `RecoveryCenterApplication.begin_shutdown()` dapat mengulang cleanup parsial ketika controller belum sempat dibuat.

Perbaikan pendamping di `application_host.py`:
- Startup cleanup mengumpulkan error dari queue close, worker stop, component stop, journal checkpoint, dan guard release.
- Guard hanya dilepas jika semua fase cleanup berhasil, komponen berhenti, dan worker tidak hidup.
- Kegagalan checkpoint startup tidak lagi tertelan sehingga guard tidak terlepas secara keliru.
- Kode kelas error cleanup disimpan sebagai `startup_cleanup_errors`, bukan raw exception text untuk UI.

## 5. Fake-root integration harness

File: `tests/test_recovery_center_application.py`

FakeRoot mencatat:
- callback after;
- cancellation token;
- root destroy dan thread ID.

Tes menguji:
1. Urutan startup host lebih dahulu, diagnostics service setelah recovery host.
2. UI port tidak mengekspos journal/coordinator.
3. Refresh dan polling result berjalan melalui fake root.
4. Urutan shutdown admission close → cancel polling → diagnostics stop → worker/UI stop → journal checkpoint → guard release → root destroy.
5. Snapshot aktif menahan diagnostics shutdown; root/journal/guard tetap hidup sampai retry.
6. Host checkpoint failure menahan root/guard dan retry menyelesaikan shutdown.
7. Kegagalan setelah diagnostics worker start menghentikan service sebelum host shutdown dan root destroy.
8. Diagnostics stop gagal selama partial-startup cleanup: host/guard/root tetap hidup; retry membersihkan dengan urutan yang benar.

Tes tambahan `test_application_host.py` membuktikan kegagalan checkpoint saat startup cleanup mempertahankan guard dan retry `host.shutdown()` menyelesaikan cleanup.

## 6. Hasil CI

Run [46530496014](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46530496014), commit `91286faf377d58b2bad0d71a5f26d1df9308a0fc`:
- Ubuntu: 257 tests, 256 passed, 1 skipped.
- Windows: 257 tests, 257 passed.
- `python -m compileall -q engine_v9 tests` sukses di kedua OS.
- Kedua job SUCCESS.

Satu skip Ubuntu adalah pengujian native Windows mutex; pengujian berjalan di Windows.

## 7. Belum dilakukan

- Tidak ada import Tkinter ke engine.
- Tidak ada koneksi ke `GitHub_Transfer_Tool_V9_UI_Prototype.py`.
- Tidak ada halaman Recovery Center atau visual/manual GUI test.
- Tidak ada V8 change, main merge, GitHub transport/API, credentials, atau remote side effects.

## 8. Tugas berikutnya — Checkpoint 45

Audit integrasi composition root ke desktop shell tanpa langsung membuka akses mutasi:
1. Petakan startup entrypoint dan shell ownership; pastikan root dibuat sekali dan mainloop tetap satu.
2. Buat adapter Tkinter tipis untuk scheduler port, protocol WM_DELETE_WINDOW, dan state close-blocked.
3. Rancang wiring hanya ke shell, jangan buat Recovery Center page dahulu.
4. Uji close window, retry setelah timeout, callback after yang sudah antre, skin/page rebuild, dan shutdown saat aplikasi sedang startup.
5. Pastikan tidak ada event loop kedua atau worker callback yang menyentuh Tk.
6. Jangan mengubah tampilan/skin atau menambahkan aksi recovery.
