# Audit Partial Failure SingleInstanceGuard — V9 Checkpoint 76

## Ruang lingkup
Lifecycle SingleInstanceGuard, backend mutex Windows, ApplicationHost shutdown, dan fault injection. Tidak ada perubahan V8, merge ke main, GUI baru, aksi recovery mutatif, atau GitHub transport nyata.

## Temuan
Sebelum perbaikan, SingleInstanceGuard.close() mengosongkan self._backend sebelum backend.close() berhasil. Jika backend.close() melempar, host masih menyimpan objek guard tetapi objek guard kehilangan referensi backend/handle untuk retry. is_held juga menjadi False sehingga keadaan belum pasti tampak seperti sudah dilepas.

Backend Windows mengabaikan hasil ReleaseMutex dan CloseHandle serta mengosongkan handle tanpa memeriksa keberhasilan keduanya. Kedua operasi adalah efek native terpisah.

## Perubahan
- SingleInstanceGuard mempertahankan backend yang sama hingga backend.close() selesai tanpa exception.
- Kegagalan close menandai ownership_state UNKNOWN dan mempertahankan backend; is_held konservatif True selama backend belum ditutup.
- Retry memanggil close() pada backend lama yang sama. Backend injected wajib menyediakan close() idempotent dan mampu melanjutkan cleanup parsial.
- Backend Windows memeriksa hasil ReleaseMutex dan CloseHandle. Flag _mutex_released mencegah ReleaseMutex dipanggil ulang setelah berhasil jika CloseHandle gagal.
- Handle hanya dikosongkan setelah CloseHandle sukses.
- ApplicationHost tetap STOPPING serta mempertahankan guard dan journal ketika guard.close() gagal.

## Fault injection
Tes mensimulasikan backend melepas mutex lalu melempar exception. Host tetap STOPPING, ownership UNKNOWN, dan journal reference dipertahankan. Proses kompetitor kemudian memperoleh mutex. Retry host lama harus menyelesaikan cleanup backend lama tanpa melepas mutex kompetitor.

## Batas
UNKNOWN bukan bukti mutex masih dimiliki; itu berarti cleanup backend belum berhasil dipastikan. Jika ReleaseMutex sudah berhasil tetapi CloseHandle gagal, mutex dapat tersedia untuk proses lain. Host lama tidak boleh melanjutkan operasi journal dan harus mempertahankan handle sampai retry cleanup berhasil.

## Verifikasi
CI Run [48596455760](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48596455760) SUCCESS pada commit kode 9691174abb62ee4bf82cb5488c29548a34dfbefd: Ubuntu 395 tests (394 passed, 1 skipped), Windows 395/395 passed; compileall sukses pada kedua OS.
