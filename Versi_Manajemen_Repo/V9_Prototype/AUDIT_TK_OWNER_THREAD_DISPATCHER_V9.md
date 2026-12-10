# Audit Tk Owner-Thread Dispatcher pada Desktop Bootstrap V9

## Checkpoint 80 — acquire/release native guard pada Tk owner thread

### Temuan awal
AsyncDesktopBootstrap menjalankan RecoveryCenterApplication.start(defer_ui=True) pada worker thread. Sebelumnya ApplicationHost.start() juga menjalankan native mutex acquire pada worker tersebut, sedangkan Tk shutdown mengirim lifecycle close dari UI thread. Native Windows mutex bersifat thread-affine; release lintas-thread ditolak backend. CP79 telah menambahkan identity checks, tetapi belum menyediakan jalur marshaling produksi.

Temuan integrasi kedua: sesudah startup worker selesai, AsyncDesktopBootstrap berhenti polling. Controller shutdown menjalankan orchestrator pada worker, sehingga dispatcher queue tidak akan terdrain kecuali controller ikut memompa antrean tersebut.

### Perubahan
1. Menambahkan `TkOwnerThreadDispatcher`:
   - Owner thread ditetapkan saat bootstrap dibuat pada Tk thread.
   - Worker menambahkan callback ke antrean bounded (maksimum 16) dan menunggu hasil.
   - Hanya owner thread yang boleh menjalankan `drain()` atau `close()`.
   - Jika callback masih PENDING saat timeout, callback dibatalkan dan tidak dapat dieksekusi terlambat.
   - Jika callback sudah RUNNING, dispatcher menunggu outcome terminal; tidak mengembalikan kontrol dengan status ambigu.
   - Callback exception dikirim kembali sebagai error generik; detail exception tidak dipublikasikan oleh UI.
   - Jika event loop tidak memproses antrean, dispatch timeout secara fail-closed.

2. `ApplicationHost` kini menerima `guard_acquire_dispatcher` selain `guard_release_dispatcher`. Acquire dan release native guard dapat dimarshal ke thread yang sama. `guard_owner_thread_id` menjadi registrasi eksplisit, tidak disimpulkan dari worker yang menunggu dispatcher.

3. `RecoveryCenterApplication.configure_owner_thread_dispatcher()` mengikat dispatcher ke UI thread dan mengonfigurasikan host sebelum startup. Konfigurasi ditolak setelah startup dimulai atau dari thread yang salah.

4. `AsyncDesktopBootstrap` membuat dispatcher pada thread pembuat root dan memompa antrean dari polling Tk selama startup/partial cleanup. Callback Tk tidak dipanggil dari worker.

5. `RecoveryCenterTkController` menerima callback `on_owner_dispatch` dan memompa antrean pada poll normal maupun shutdown. Ini menutup celah saat bootstrap polling sudah berhenti tetapi shutdown worker masih membutuhkan callback owner thread.

6. Root tetap dihancurkan hanya melalui jalur sukses cleanup/shutdown yang sudah ada. Jika event loop berhenti, callback acquire/release yang masih pending timeout/cancel; shutdown tidak mengklaim sukses, dan root/resources tidak dihancurkan melalui jalur gagal.

### Pengujian
- Dispatcher worker-to-owner delivery; callback hanya berjalan saat owner memanggil drain.
- Owner-thread dispatch inline.
- Timeout membatalkan callback pending dan drain terlambat tidak mengeksekusinya.
- Drain/close dari thread salah ditolak.
- Close dispatcher membatalkan request pending.
- Desktop integration asserts guard acquire dan release menggunakan thread ID Tk yang sama.
- Startup-close race tests kini menahan pekerjaan sesudah guard acquire, bukan memblokir callback acquire pada Tk thread.
- Existing tests mencakup startup failure, partial cleanup retry, close berulang, dan root destruction di main thread.

### CI
Run [48615118097](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48615118097) SUCCESS pada commit kode `7621a2db18005f49e96162b329235ccfd9e56a47`:
- Ubuntu: 414 tests, 413 passed, 1 skipped.
- Windows: 414 tests passed.
- `compileall` sukses pada kedua OS.

Selama iterasi awal CI, 9 lalu 6 tes desktop gagal karena dua celah integrasi: identitas owner dispatcher tidak ikut terdaftar ketika callback bound method diteruskan ke host, dan controller shutdown poll tidak memompa queue. Perbaikan menambahkan registrasi owner ID eksplisit serta callback pump pada controller; hasil akhir di atas lulus pada Ubuntu dan Windows.

### Batasan dan risiko tersisa
- Ini adalah dispatcher Tk konkret berbasis polling event loop, diuji dengan FakeRoot headless. Belum ada uji manual aplikasi nyata pada Windows/Tk atau pengujian native kernel mutex pada Windows runner. Mock/portable tests tidak membuktikan perilaku kernel Windows.
- Ketika callback sudah RUNNING, dispatcher menunggu sampai callback terminal tanpa batas tambahan. Ini disengaja agar tidak mengembalikan status ambigu setelah operasi native dimulai. Callback yang dimarshal harus tetap kecil dan tidak menjalankan pekerjaan blocking selain native acquire/release.
- Jika event loop berhenti sebelum callback mulai, timeout membatalkan request dan host tetap fail-closed. Jika event loop mati ketika callback sudah berjalan, callback synchronous harus selesai sebelum worker dapat melanjutkan.
- Jangan memanggil `TkOwnerThreadDispatcher.close()` sebelum host selesai shutdown; bootstrap saat ini mempertahankan dispatcher selama lifetime root.
- Native Windows backend tetap memiliki pemeriksaan owner-thread independen. Dispatcher tidak menggantikan validasi backend.

## Rekomendasi Checkpoint 81
Audit integrasi real Tk lifecycle dan dispatcher disposal: close request berulang, callback queue saat shutdown, event loop teardown, root.after cancellation, worker timeout, dan status host/guard saat event loop tidak lagi memompa. Pertimbangkan mekanisme dispatcher liveness/close yang tidak mematikan jalur release terlalu dini. Tambahkan tes deterministic untuk callback pending saat close, queue saturation, timeout race, dan shutdown retry. Jangan mengklaim validasi native Windows kernel tanpa runner yang benar-benar menguji mutex native. Jangan membuat GUI page, aksi recovery mutatif, atau GitHub transport nyata.
