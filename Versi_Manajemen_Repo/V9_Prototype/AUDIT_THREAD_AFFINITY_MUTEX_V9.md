# Audit Thread-Affinity Native Windows Mutex — V9 Checkpoint 77

## Ruang lingkup
Audit kepemilikan thread pada Windows named mutex, pemanggilan shutdown lintas-thread, hasil ReleaseMutex/CloseHandle, serta klasifikasi abandoned mutex. Perubahan hanya pada guard dan tes mock deterministik. Tidak ada GUI baru, aksi recovery mutatif, atau GitHub transport nyata.

## Temuan utama
- Windows mutex memiliki ownership pada thread yang berhasil memperolehnya. `CreateMutexW(..., bInitialOwner=True, ...)` menjadikan thread pemanggil sebagai owner hanya ketika objek mutex baru dibuat.
- Jika nama mutex sudah ada, CreateMutexW mengembalikan handle dan ERROR_ALREADY_EXISTS; pemanggil tidak memperoleh ownership. Jalur ini hanya menutup handle tambahan dan tidak boleh memanggil ReleaseMutex.
- Sebelum CP77, backend tidak menyimpan identitas thread acquire. ApplicationHost.shutdown() dapat dipanggil oleh thread berbeda; test suite bahkan memiliki shutdown thread terpisah. Dengan backend native, ReleaseMutex dari thread tersebut berisiko gagal.
- Backend kini merekam `threading.get_ident()` pada saat native mutex berhasil dibuat/diakuisisi dan menolak ReleaseMutex dari thread lain sebelum pemanggilan API native. Handle tetap dipertahankan untuk retry pada owner thread.
- Jika ReleaseMutex sudah berhasil tetapi CloseHandle gagal, retry CloseHandle boleh dilakukan dari thread lain karena mutex ownership sudah dilepas. Flag `_mutex_released` memastikan ReleaseMutex tidak diulang.
- Kegagalan CloseHandle pada jalur ERROR_ALREADY_EXISTS kini dilaporkan sebagai OSError, bukan diabaikan. Tidak ada ReleaseMutex pada jalur tersebut karena thread ini bukan owner.

## Shutdown lintas-thread
Host belum menyediakan mekanisme marshal otomatis untuk memindahkan pelepasan native mutex kembali ke thread pemilik. Karena itu, pemanggilan shutdown lintas-thread dengan native guard akan gagal secara fail-closed: host tidak boleh mengklaim STOPPED, dan guard/journal tetap dipertahankan. Pemilik aplikasi harus menjadwalkan fase akhir shutdown/guard.close() kembali ke thread yang melakukan acquire. Fake backend yang tidak memiliki aturan native thread ownership tetap dapat dipakai untuk menguji orkestrasi lintas-thread, tetapi tidak membuktikan kompatibilitas backend Windows.

## Abandoned mutex
Backend saat ini tidak memanggil WaitForSingleObject dan tidak menunggu mutex. Ia menggunakan CreateMutexW dengan initial owner dan menolak jika ERROR_ALREADY_EXISTS. Dengan demikian tidak ada jalur WAIT_ABANDONED pada implementasi sekarang; abandoned mutex tidak boleh diklaim telah dideteksi atau dipulihkan.
Jika desain kelak berubah menjadi wait/acquire, WAIT_ABANDONED berarti thread pemanggil memperoleh ownership setelah owner sebelumnya berakhir tanpa melepas mutex. Status ini harus diperlakukan sebagai sinyal integritas state yang mungkin tidak konsisten: pertahankan safe mode, lakukan pemeriksaan journal/bootstrap fail-closed, dan jangan langsung menganggap data valid.

## Regression tests
Tes mock tanpa Windows nyata mencakup:
1. Release dari thread non-owner ditolak sebelum ReleaseMutex/CloseHandle; handle tetap utuh.
2. Setelah ReleaseMutex sukses dan CloseHandle gagal, retry CloseHandle dari thread lain berhasil tanpa mengulang ReleaseMutex.
3. ReleaseMutex gagal: handle dipertahankan, flag release tidak disetel, dan CloseHandle tidak dipanggil.

## Batas yang masih terbuka
- Belum ada dispatcher untuk marshal native guard release ke thread owner. Ini perlu diselesaikan saat integrasi GUI/lifecycle nyata diputuskan; jangan menjalankan native guard close pada worker shutdown thread.
- Tidak ada simulasi WAIT_ABANDONED karena API tersebut memang belum dipakai.
- Pengujian saat ini mem-mock kontrak native call dan identitas thread; bukan pengujian Windows kernel sebenarnya.

## Verifikasi
- CI Run [48600383497](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48600383497) SUCCESS pada commit tes `5294d70a9a015d9777924ede22913cd100716067`.
- Ubuntu: 398 tests, 397 pass + 1 skip; Windows: 398 tests pass; compileall sukses pada kedua OS.
- CI awal Run 48600106695 gagal pada Linux karena mock memanggil `ctypes.get_last_error()` yang tidak tersedia di platform non-Windows. Test diperbaiki dengan mock eksplisit untuk last-error API; produksi code tidak diubah untuk mengatasi keterbatasan test platform.
