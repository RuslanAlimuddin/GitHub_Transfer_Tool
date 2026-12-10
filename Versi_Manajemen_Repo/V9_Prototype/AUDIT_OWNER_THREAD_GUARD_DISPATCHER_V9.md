# Audit Owner-Thread Guard Release Dispatcher — V9 Checkpoint 78

## Tujuan
Menutup celah CP77: shutdown dapat dimulai dari background thread, tetapi native Windows mutex hanya boleh dilepas oleh thread yang memperoleh ownership. Perubahan menyediakan kontrak injeksi dispatcher pada ApplicationHost; tidak membuat event loop/Tkinter page dan tidak mengklaim sudah ada dispatcher UI produksi.

## Kontrak yang diterapkan
ApplicationHost menerima optional `guard_release_dispatcher(callback, timeout_seconds)`.
- Dispatcher wajib mengantarkan callback ke thread pemilik mutex.
- Dispatcher wajib sinkron: hanya boleh kembali setelah callback selesai, atau setelah callback yang masih pending berhasil dibatalkan.
- Host membungkus `guard.close()` dan memverifikasi callback benar-benar selesai. Return tanpa callback bukan bukti release.
- Timeout/callback exception/dispatcher exception membuat shutdown tetap STOPPING; host mempertahankan objek guard dan journal.
- Retry memakai guard yang sama. Guard.close() sendiri idempotent dan backend Windows CP77 mencegah ReleaseMutex lintas-thread.
- Timeout yang terjadi sebelum callback dieksekusi harus membatalkan pending dispatch sehingga callback tidak dapat muncul terlambat setelah retry. Jika callback sudah mulai berjalan, dispatcher harus menunggu outcome terminalnya; jangan mengembalikan timeout ambigu sementara callback masih mungkin berjalan.

## Batas waktu dan owner thread tidak responsif
Host mengirim sisa waktu dari absolute ShutdownDeadline. Jika waktu habis sebelum callback dijalankan, dispatcher mengembalikan/menimbulkan TimeoutError dan menjamin request pending dibatalkan. Host tidak melepas guard/journal dan tetap STOPPING. Retry hanya dilakukan setelah dispatcher menjamin tidak ada callback lama yang masih pending/berjalan.
Owner thread yang tidak memompa event loop tidak dapat dipaksa menjalankan callback dengan aman. Tidak boleh memanggil ReleaseMutex dari worker sebagai fallback. Aplikasi nantinya harus menjaga event loop owner thread tetap hidup sampai fase release selesai, atau meminta shutdown ditunda.

## Callback gagal dan idempotensi
Jika callback memanggil guard.close() dan close gagal, exception diteruskan; guard mempertahankan backend sesuai CP76/77. Retry dapat mengirim callback yang sama secara logis pada guard yang sama. Jika close sebenarnya sukses tetapi dispatcher gagal melaporkan completion, guard.close() berikutnya harus aman/idempotent; dispatcher tetap wajib menghindari callback tertunda yang dieksekusi setelah retry. Host tidak menghapus referensi guard sampai dispatcher mengonfirmasi callback selesai.

## Regression tests
Empat tes baru:
1. Shutdown dari background thread menggunakan dispatcher dan hanya menandai STOPPED setelah callback selesai.
2. Dispatch timeout mempertahankan guard dan journal; retry berhasil.
3. Callback failure mempertahankan guard/journal dan retry sukses.
4. Dispatcher yang kembali tanpa menjalankan callback tidak dianggap sukses dan guard tetap dipertahankan.

## Batas yang belum diselesaikan
- Belum ada Tkinter/GUI owner-thread dispatcher konkret. Dispatcher injeksi diuji dengan fake sinkron; test ini memverifikasi kontrak host, bukan integrasi event loop nyata atau pemanggilan Windows kernel.
- Aplikasi wajib menyediakan dispatcher yang benar-benar memanggil callback pada thread acquire. Tanpa dispatcher, native backend akan menolak shutdown lintas-thread secara fail-closed.
- Startup failure membersihkan guard pada thread yang sama dengan start; tidak memerlukan dispatcher pada alur sekarang.
- Tidak ada WAIT_ABANDONED karena backend tidak memakai WaitForSingleObject.

## Verifikasi
- CI Run [48602268315](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48602268315) SUCCESS pada commit tes `8e214310fbce3667a68e51a8b9a7b4ccca644f5b`.
- Ubuntu: 402 tests, 401 pass + 1 skip; Windows: 402 tests pass; compileall sukses pada kedua OS.
- Setelah run tersebut, file test dirapikan untuk menghapus duplikasi blok `__main__`; empat test dispatcher yang relevan sudah berada di dalam `ApplicationHostTests` dan semuanya termasuk dalam hitungan 402. Perubahan tersebut hanya menghapus duplikasi tak terpakai, bukan mengubah isi test yang dieksekusi.
