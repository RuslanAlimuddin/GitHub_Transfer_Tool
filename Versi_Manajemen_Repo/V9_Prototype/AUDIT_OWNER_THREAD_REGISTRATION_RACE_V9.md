# Audit Owner-Thread Registration dan Callback Race V9

## Checkpoint 79 — registrasi owner thread dan dispatcher delivery

### Ruang lingkup
Audit mencakup native Windows mutex backend, `SingleInstanceGuard`, `ApplicationHost`, startup failure cleanup, context-manager cleanup, serta kontrak dispatcher. Tidak ada GUI page, aksi recovery mutatif, atau GitHub transport nyata.

### Temuan dan perubahan
1. `SingleInstanceGuard` kini menyimpan `owner_thread_id` hanya setelah backend acquire sukses dan mengosongkannya setelah close sukses. Jika close gagal, backend dan identitas owner tetap dipertahankan untuk retry.
2. `ApplicationHost.start()` mencatat thread yang melakukan acquire dan memeriksa registrasi owner dari guard bila tersedia. Jika registrasi tidak cocok, startup masuk jalur failure cleanup; status acquired tetap tercatat agar cleanup tidak meninggalkan handle tanpa upaya pelepasan.
3. Dispatcher release menggunakan callback one-shot dengan state `PENDING → RUNNING → COMPLETED/FAILED` atau `PENDING → CANCELLED`. Callback memeriksa thread ID aktual sebelum `guard.close()`. Callback salah thread ditolak sebelum close, pemanggilan ganda/terlambat ditolak, dan return dispatcher tanpa callback tidak dianggap sukses.
4. Jika callback telah selesai sebelum dispatcher melaporkan timeout/exception, penyelesaian callback menjadi bukti final dan host tidak melakukan close kedua. Jika callback belum berjalan saat dispatcher gagal/timeout, pending callback dibatalkan. Kegagalan callback mempertahankan guard dan journal untuk retry.
5. Startup failure dan context-manager cleanup diuji agar close berjalan pada thread yang sama dengan acquire pada pola penggunaan sinkron. Native backend tetap menjadi otoritas akhir: `ReleaseMutex` lintas-thread ditolak, sementara retry `CloseHandle` setelah mutex berhasil dilepas dapat berlangsung lintas-thread sesuai state backend.

### Temuan integrasi penting — belum selesai
`AsyncDesktopBootstrap` menjalankan `RecoveryCenterApplication.start(defer_ui=True)` pada worker thread. Pada factory desktop saat ini belum ada dispatcher Tk/event-loop konkret yang didaftarkan ke host. Karena itu, native mutex dapat diperoleh oleh bootstrap worker, sedangkan jalur shutdown desktop berjalan melalui lifecycle asynchronous yang berbeda. Native backend akan menolak pelepasan bila thread berbeda; ini fail-closed dan mempertahankan guard/journal, tetapi dapat membuat penutupan aplikasi tertahan.

Kontrak host dan fake dispatcher kini diuji, tetapi ini **belum membuktikan integrasi produksi Windows/Tk**. Checkpoint berikutnya harus menghubungkan owner-thread dispatcher ke event loop Tk, memastikan acquire dan release native terjadi pada thread UI yang sama, menangani timeout/cancel tanpa callback terlambat, serta menjaga event loop hidup sampai release terminal. Alternatifnya, seluruh lifecycle native guard perlu dipindahkan ke dedicated owner thread yang tetap hidup sampai cleanup selesai. Jangan menyelesaikan masalah dengan menghapus pemeriksaan native thread-affinity.

### Batas native backend
- Windows mutex dimiliki oleh thread, bukan sekadar process. Handle proses yang masih hidup tidak membuat ReleaseMutex lintas-thread sah.
- Backend belum menggunakan `WaitForSingleObject`; kondisi `WAIT_ABANDONED` belum dideteksi. Jangan mengklaim deteksi abandoned mutex.
- Owner thread yang sudah berhenti/tidak memproses event loop membuat dispatcher tidak dapat menyelesaikan release. Host harus tetap STOPPING dan mempertahankan journal/guard; jangan melakukan fallback release dari thread yang salah.
- Context manager aman untuk pola enter/exit pada thread yang sama. Memindahkan exit ke thread lain tanpa dispatcher akan gagal secara konservatif.

### Regression tests
- Dispatcher salah thread ditolak sebelum guard.close.
- Callback timeout yang dibatalkan tidak dapat berjalan terlambat.
- Callback duplikat hanya dapat menutup guard satu kali.
- Callback completion yang mendahului laporan timeout dianggap selesai; tidak ada close kedua.
- Startup failure dan context-manager cleanup memverifikasi thread pemilik.
- Registrasi owner thread hanya muncul setelah acquire berhasil dan hilang setelah close berhasil.

### CI
Run [48608632256](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48608632256) SUCCESS pada commit kode `2e67da25e3ae5b21adf5cfc0b57baccc860bffba`:
- Ubuntu: 409 tests, 408 passed, 1 skipped.
- Windows: 409 tests passed.
- `compileall` sukses pada kedua OS.

Beberapa CI antara sempat gagal ketika pemeriksaan owner thread diterapkan terlalu luas ke guard mock yang memang portable/thread-safe. Perbaikan akhir mengembalikan backend sebagai otoritas untuk direct close tanpa dispatcher, sementara callback yang melewati dispatcher tetap wajib lolos pemeriksaan identitas. Tes desktop mock kembali lolos; integrasi native Tk tetap menjadi pekerjaan terbuka.

## Rekomendasi Checkpoint 80
Implementasikan owner-thread dispatcher konkret pada bootstrap desktop: daftarkan thread UI sebagai owner native guard, marshal acquire/release melalui antrean bounded yang dipompa oleh root.after, validasi timeout/cancel/late callback, dan jangan menghancurkan root sebelum callback release terminal. Tambahkan tes race saat startup, startup failure, normal shutdown, close berulang, timeout, serta event loop berhenti. Jalankan pengujian Windows nyata hanya jika runner mendukung native mutex; pertahankan mock tests lintas OS.
