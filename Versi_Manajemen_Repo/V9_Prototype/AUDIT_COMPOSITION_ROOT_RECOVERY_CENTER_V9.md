# AUDIT APPLICATION COMPOSITION ROOT DAN LIFECYCLE TKINTER — V9

Status: Checkpoint 42 — audit selesai, rancangan lifecycle disiapkan; belum ada integrasi GUI  
Tanggal: 1 Desember 2026  
Branch: `v9-engine-foundation`

## 1. Kesimpulan

Fondasi diagnostics service dan UI port sudah tersedia, tetapi shell Tkinter belum mempunyai composition root yang menyatukan lifecycle engine, diagnostics, dan jendela aplikasi. Integrasi halaman Recovery Center **belum boleh dilakukan** sampai urutan lifecycle dan kontrak shutdown diperkuat.

Temuan utama:
1. `GitHub_Transfer_Tool_V9_UI_Prototype.py` masih prototipe mandiri: `main()` hanya membuat `Tk()`, `TransferToolPrototype(root)`, lalu `mainloop()`.
2. Belum ada `WM_DELETE_WINDOW` handler, shutdown controller, `root.after()` polling, atau background UI queue.
3. `TransferToolPrototype` mengelola skin dan membangun ulang shell/halaman, tetapi tidak memiliki lifecycle engine. Ini baik untuk pemisahan, tetapi kelak perlu injection port UI yang sempit.
4. `RecoveryDiagnosticsService` sudah memiliki satu worker, coalescing, queue hasil berkapasitas satu, dan shutdown deadline.
5. `RecoveryDiagnosticsClient` hanya mengekspos tiga method port. `RecoveryCenterShutdownOrchestrator` mengoordinasikan host dan diagnostics, tetapi belum mengoordinasikan timer Tkinter.
6. Ada satu ketidaktepatan deadline yang perlu diperbaiki sebelum integrasi: orchestrator menghitung `deadline.remaining()` lalu mengirim nilai relatif ke `ApplicationHost.shutdown(timeout_seconds=...)`; host membuat `ShutdownDeadline.after(timeout)` baru. Ini memperpanjang deadline sedikit sebesar overhead di antara dua pemanggilan. Batas waktu masih dibatasi secara praktis, tetapi belum benar-benar satu objek deadline absolut end-to-end.

## 2. File yang dibaca

Pada branch `v9-engine-foundation`:
- `STATUS_AUDIT_TERKINI.md`
- `PROMPT_LANJUTAN_PROYEK.md`
- `DESAIN_INTEGRASI_RECOVERY_CENTER_V9.md`
- `GitHub_Transfer_Tool_V9_UI_Prototype.py`
- `engine_v9/recovery_diagnostics_service.py`
- `engine_v9/recovery_diagnostics_adapter.py`
- `engine_v9/application_host.py`
- `tests/test_recovery_diagnostics_service.py`
- `tests/test_recovery_diagnostics_adapter.py`

Audit dilakukan secara statis dari source di GitHub. Tidak menjalankan Tkinter GUI dan tidak mengubah kode pada Checkpoint 42.

## 3. Kondisi shell Tkinter saat ini

- Satu kelas `TransferToolPrototype` memiliki root, skin, tema, navigasi, dan halaman.
- Skin: `modern_dark`, `winamp_classic`, dan `cyber_neon`.
- `toggle_theme()` dan `apply_skin()` membangun ulang shell dan merender halaman aktif.
- Navigasi halaman melalui `show_page(name)`.
- `main()` tidak mendaftarkan `root.protocol("WM_DELETE_WINDOW", ...)`.
- Tidak ditemukan `after()`, `after_cancel()`, thread, queue, atau callback lifecycle pada prototipe.
- Tidak ditemukan injeksi RecoveryDiagnosticsPort atau engine.

Implikasi: UI prototype tidak boleh langsung diubah menjadi composition root. Lifecycle harus dipisahkan dalam objek pemilik aplikasi yang membangun dependensi dan menyuntikkan hanya port ke UI.

## 4. Composition root yang direkomendasikan

Satu objek tingkat aplikasi (misalnya `V9Application`) menjadi satu-satunya pemilik:
- Tkinter root;
- `ApplicationHost`;
- `RecoveryDiagnostics`;
- `RecoveryDiagnosticsService`;
- `RecoveryDiagnosticsClient`;
- `RecoveryCenterShutdownOrchestrator`;
- controller polling UI dan kanal hasil shutdown.

UI shell hanya menerima `RecoveryDiagnosticsPort` (melalui client), bukan host, coordinator, journal, bootstrap, service internal, atau worker executor. Halaman Recovery Center juga hanya menerima port tersebut dan mengonsumsi `RecoveryDiagnosticsResult`/view-model immutable.

Urutan komposisi saat startup:
1. Buat Tk root pada main thread.
2. Buat shell/controller UI pada main thread tanpa memberikan referensi host/journal.
3. Buat dan start `ApplicationHost`; proses startup/recovery dan guard harus selesai sebelum aplikasi dinyatakan siap.
4. Buat `RecoveryDiagnostics(host)` setelah host memiliki journal yang tervalidasi.
5. Buat dan start `RecoveryDiagnosticsService`.
6. Bungkus service dengan `RecoveryDiagnosticsClient`.
7. Suntikkan client/port ke controller Recovery Center.
8. Daftarkan handler `WM_DELETE_WINDOW`.
9. Jalankan `mainloop()`.

Catatan: composition root boleh menyimpan seluruh objek internal. Batas larangan berlaku pada objek yang diteruskan ke UI/page controller.

## 5. Polling Tkinter — kontrak main-thread

Polling wajib hanya berjalan pada Tkinter main thread:
- Pemanggilan `root.after()`, `root.after_cancel()`, `poll_result()`, dan render widget dilakukan oleh callback main thread.
- Diagnostics worker hanya melakukan snapshot dan mengirim immutable result ke bounded queue. Worker tidak boleh menyentuh widget, root, `after()`, atau callback UI.
- Simpan tepat satu `after_id` aktif. Setelah callback berjalan, kosongkan token sebelum memeriksa hasil dan menjadwalkan callback berikutnya.
- Callback harus memeriksa flag `closing/destroyed` sebelum menyentuh widget atau menjadwalkan dirinya kembali.
- Saat meninggalkan halaman atau mengganti skin, batalkan timer halaman yang lama. Service global tetap hidup; jangan membuat worker baru setiap kali halaman/skin berubah.
- Gunakan generation/page token agar hasil yang datang setelah halaman atau skin dibangun ulang tidak merender widget lama.
- Tidak ada polling cepat. Awali dengan refresh saat halaman dibuka dan interval pemeriksaan queue yang ringan; interval refresh data tetap eksplisit, bukan refresh snapshot berulang tanpa batas.

## 6. Shutdown Tkinter — urutan yang diwajibkan

Jangan melakukan join diagnostics worker atau host secara blocking langsung di callback tombol/WM_DELETE_WINDOW pada main thread. Penantian sampai deadline dapat membekukan UI.

Rancangan:
1. Pada main thread, tandai aplikasi `CLOSING` dan tutup admission host melalui lifecycle owner/orchestrator. UI tidak lagi mengirim pekerjaan baru.
2. Batalkan `after_id` diagnostics/page polling dengan `root.after_cancel()` pada main thread. Tangani token yang sudah tidak aktif secara aman.
3. Nonaktifkan tombol refresh/navigasi yang dapat memulai permintaan baru.
4. Jalankan proses `RecoveryCenterShutdownOrchestrator.shutdown(shared_deadline)` di satu shutdown thread khusus. Thread ini tidak boleh menyentuh Tkinter.
5. Worker shutdown menghentikan diagnostics terlebih dahulu. Jika diagnostics timeout, host tidak boleh shutdown/checkpoint/menutup journal atau melepas guard.
6. Jika diagnostics berhenti, lanjutkan shutdown host. Host hanya melepas guard setelah seluruh syarat shutdown/checkpoint/cleanup berhasil.
7. Kirim hasil shutdown melalui queue kecil/terbatas.
8. Main thread memakai callback `root.after()` terpisah untuk membaca hasil shutdown. Jika sukses, baru panggil `root.destroy()` pada main thread.
9. Jika timeout/gagal, jangan destroy root. Tampilkan status aman: penutupan tertunda, journal/guard dipertahankan. Sediakan aksi coba tutup kembali yang membuat deadline baru. Jangan menghidupkan kembali service yang sudah dalam status stopping dan jangan menerima refresh baru.

Pisahkan timer polling diagnostics dari timer pemantau hasil shutdown. Membatalkan timer diagnostics tidak boleh menghilangkan satu-satunya jalur UI untuk mengetahui hasil shutdown.

## 7. State machine lifecycle

State yang disarankan untuk composition root:
- `NEW`: belum start.
- `STARTING`: host/service sedang disiapkan.
- `RUNNING`: host dan diagnostics siap.
- `CLOSING`: admission ditutup, polling UI dibatalkan, shutdown worker berjalan.
- `CLOSE_BLOCKED`: deadline/error; root, host resources, dan guard tetap dipertahankan sesuai komponen yang belum selesai.
- `CLOSED`: host shutdown berhasil; root boleh dihancurkan.

Transisi `CLOSE_BLOCKED → CLOSING` hanya melalui retry shutdown dengan deadline baru. Tidak ada transisi otomatis kembali ke RUNNING.

## 8. Risiko yang harus ditutup sebelum integrasi

### R1 — deadline tidak absolut end-to-end
`RecoveryCenterShutdownOrchestrator` meneruskan sisa waktu sebagai float ke `ApplicationHost.shutdown()`, yang membuat deadline baru. Perbaiki kontrak host/orchestrator agar satu `ShutdownDeadline` absolut yang sama dipakai sampai akhir, atau buktikan batas waktu tidak dapat diperpanjang. Tambahkan tes bahwa host tidak menerima budget baru setelah deadline awal habis.

### R2 — UI thread blocking
Jangan menjalankan `service.shutdown()` atau `host.shutdown()` secara blocking pada callback Tkinter. Jalankan orkestrasi pada shutdown thread dan kirim hasil melalui queue; hanya main thread yang mengubah widget/destroy root.

### R3 — callback tertinggal setelah skin/page rebuild
Timer harus punya owner dan token eksplisit. Callback yang sudah terjadwal harus dibatalkan atau menjadi no-op setelah generation berubah. Tidak boleh ada referensi ke widget lama.

### R4 — retry shutdown
Jika service timeout, service tetap stopping dan tidak menerima refresh baru. Retry harus melanjutkan penantian worker yang sama, bukan membuat service kedua. Jika host shutdown gagal, host harus mempertahankan guard dan retry mengikuti state ApplicationHost.

## 9. Matriks uji lifecycle sebelum GUI

| Skenario | Setup | Hasil wajib |
|---|---|---|
| Shutdown saat idle | Tidak ada refresh aktif | Admission ditutup, polling dibatalkan, service stop, host shutdown, root destroy terakhir |
| Shutdown saat refresh aktif | Provider snapshot diblokir | Shutdown menunggu worker; root tetap hidup; worker tidak menyentuh widget |
| Deadline diagnostics terlewati | Snapshot belum selesai saat deadline | Root tidak dihancurkan; host/journal/guard tetap hidup; UI menunjukkan penutupan tertunda |
| Retry setelah timeout | Lepaskan snapshot, ulang shutdown dengan deadline baru | Worker lama selesai, host shutdown kemudian, root destroy hanya setelah sukses |
| Host checkpoint gagal | Diagnostics sudah berhenti | Guard dipertahankan, root tetap hidup, retry host shutdown dimungkinkan |
| Skin/page berubah saat polling | Timer aktif lalu halaman dibangun ulang | Timer lama dibatalkan/menjadi no-op; tidak ada akses widget yang sudah dihancurkan |
| Hasil stale | Refresh generation lama selesai setelah request/skin baru | Hasil stale tidak merender halaman lama |
| Callback setelah closing | Callback sudah masuk antrean event loop | Callback tidak memanggil widget dan tidak menjadwalkan dirinya lagi |

Tes unit service/adapter yang sudah ada mencakup refresh idle/aktif, coalescing, bounded result, timeout worker, retry, dan host checkpoint failure. Matriks di atas menambahkan bukti yang masih dibutuhkan untuk controller polling/composition Tkinter. Belum ada GUI test pada checkpoint ini.

## 10. Keputusan checkpoint

- Tidak membuat halaman Recovery Center.
- Tidak mengubah `GitHub_Transfer_Tool_V9_UI_Prototype.py`.
- Tidak menambah Tkinter import ke engine/service/adapter.
- Tidak mengubah `ApplicationHost` pada checkpoint audit ini.
- Sebelum integrasi, selesaikan R1 (deadline absolut), lalu implementasikan controller polling/shutdown dengan fake scheduler/queue tests. GUI wiring dilakukan sesudah tes lifecycle lulus.

## 11. Hasil repository dan batas

Saat audit dimulai:
- Branch: `v9-engine-foundation`
- HEAD: `afb3b35ee9a0c2b76be13b40943c09218c015943`
- Perbandingan terhadap `main`: 384 commit ahead, 0 behind, 55 file berbeda.
- CI terbaru sebelum audit: run [46527151619](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46527151619), commit kode [4726ed20d646c8cca9cc49ce40458e10d8140236](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/commit/4726ed20d646c8cca9cc49ce40458e10d8140236), Ubuntu 240 (239 pass, 1 skip), Windows 240 pass, kedua job sukses.

Checkpoint 42 tidak mengubah kode, sehingga tidak memicu CI baru. Audit ini bukan klaim bahwa GUI sudah diuji.

Batas keras:
- V8 tidak diubah.
- Tidak ada GitHub transport/API, HTTP, credentials, atau remote mutation.
- Tidak ada merge ke `main`.
- Tidak ada halaman Recovery Center atau wiring GUI.


## 12. Resolusi temuan pada Checkpoint 43

Temuan R1 (deadline relatif dibuat ulang) sudah ditangani:
- `ApplicationHost.shutdown(..., deadline=...)` menerima deadline absolut.
- Orchestrator meneruskan objek deadline yang sama ke diagnostics dan host.
- Tes identitas objek membuktikan host menerima instance deadline yang persis sama.
- Tes deadline yang telah habis membuktikan guard/journal tetap dipertahankan dan retry dengan deadline baru dapat menyelesaikan shutdown.

Temuan R2–R4 ditangani pada tingkat controller terisolasi:
- Controller lifecycle tidak mengimpor Tkinter; scheduler di-inject.
- Admission ditutup sinkron pada main thread melalui `begin_shutdown()` sebelum polling dibatalkan dan shutdown worker dimulai.
- Polling dan shutdown menggunakan timer terpisah; shutdown worker tidak menyentuh Tk.
- Generation dan timer token mencegah hasil/callback stale merusak widget/timer generasi baru.
- Root destroy hanya dilakukan dari main thread setelah orchestrator berhasil.
- Timeout/error mempertahankan root dan menyediakan retry dengan deadline baru.

Bukti tes final Checkpoint 43:
- Ubuntu 250 tests, 249 pass, 1 skip.
- Windows 250 pass.
- Compileall sukses di kedua OS.
- CI run [46528944403](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46528944403).

Batas yang tetap belum diuji: tidak ada Tk root/display sungguhan, karena controller belum di-wire ke shell. Checkpoint 44 harus menambahkan fake-root composition harness dan mengaudit startup/partial-construction cleanup sebelum integrasi halaman.


## 13. Checkpoint 44 — composition root dan startup cleanup audit

Temuan tambahan: startup cleanup ApplicationHost sebelumnya dapat menelan kegagalan journal checkpoint lalu melepas process guard jika UI/worker sudah berhenti. Ini berisiko karena guard juga melindungi kepemilikan journal.

Perbaikan:
- Startup cleanup kini mengumpulkan error dari semua fase.
- Guard hanya dilepas bila seluruh fase cleanup sukses, komponen berhenti, dan tidak ada worker aktif.
- Checkpoint failure mempertahankan guard dan dapat dipulihkan melalui retry ApplicationHost.shutdown().
- Tes khusus membuktikan guard tetap dipegang setelah checkpoint gagal saat startup cleanup.

Composition root baru `engine_v9/recovery_center_application.py`:
- Memiliki root port, host, diagnostics, service, client, orchestrator, controller.
- Host recovery dan aktivasi selesai sebelum diagnostics service dimulai.
- Partial startup selalu menghentikan diagnostics sebelum host journal checkpoint.
- Bila diagnostics timeout, host/journal/guard/root dipertahankan.
- UI mendapat diagnostics port sempit; tidak menerima object host/coordinator/journal/service/orchestrator.
- Root destroy hanya dilakukan setelah cleanup sukses.
- Tidak ada import Tkinter; root nyata belum disambungkan.

Fake-root harness `tests/test_recovery_center_application.py` menguji urutan lifecycle, polling, timer cancellation, active snapshot timeout, retry, host checkpoint failure, partial startup, dan partial cleanup timeout.

CI run [46530496014](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46530496014):
- Ubuntu 257 tests, 256 pass, 1 skip.
- Windows 257 pass.
- Compileall sukses pada kedua OS.

Status: temuan startup cleanup ditutup pada tingkat composition/host. Integrasi ke desktop shell masih ditunda sampai Checkpoint 45.
