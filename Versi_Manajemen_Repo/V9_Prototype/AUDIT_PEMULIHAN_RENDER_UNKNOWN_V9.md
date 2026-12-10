# Audit Pemulihan Render State UNKNOWN V9

## Checkpoint 70 — full replacement sebagai satu-satunya pemulihan

### Temuan
- Ketika adapter sudah `state_unknown=True`, kegagalan commit berikutnya yang diikuti rollback sukses sebelumnya mengatur `current_view=last_good_view`.
- Ini tidak aman: rollback hanya mengembalikan keadaan sebelum percobaan baru, sedangkan keadaan sebelum percobaan sudah UNKNOWN. Last-good adalah snapshot data tepercaya, bukan bukti bahwa snapshot itu sedang terlihat.
- Stale rendering setelah rollback failure adalah jalur pemulihan yang valid hanya jika stale view dikirim sebagai full replacement dan adapter benar-benar berhasil COMMITTED. Jika gagal, controller tidak boleh menjadi STALE.

### Perubahan
- `RecoveryCenterRenderAdapter.present()` sekarang mengingat apakah state sebelum percobaan sudah UNKNOWN.
- Jika commit gagal dan rollback sukses saat state sebelumnya UNKNOWN, adapter tetap `STATE_UNKNOWN`, `current_view=None`, dan `last_good_view` tidak berubah. Error generik: `PRESENTATION_STATE_REMAINS_UNKNOWN`.
- Prepare failure mempertahankan UNKNOWN dan last-good.
- Hanya jalur commit sukses yang menetapkan current/last-good view baru dan menghapus UNKNOWN.
- Jika stale view (snapshot last-good dengan banner stale) berhasil di-commit sebagai full replacement, adapter pulih ke known state dan controller boleh menjadi STALE.
- Jika stale full replacement gagal commit, controller ERROR dan adapter tetap UNKNOWN.

### Regression tests
- Adapter: commit gagal + rollback sukses setelah UNKNOWN tetap UNKNOWN.
- Adapter: prepare gagal setelah UNKNOWN tidak mengubah current/last-good.
- Integrasi controller: stale full replacement sukses memulihkan UNKNOWN dan menampilkan banner stale.
- Integrasi controller: stale full replacement gagal tidak menghasilkan STALE; ERROR/UNKNOWN dipertahankan.

### Batasan
- Belum ada widget Tkinter konkret. Port tetap wajib memenuhi kontrak prepare detached dan commit full replacement sebagai satu logical swap.
- Tidak ada GUI page, aksi recovery mutatif, GitHub transport nyata, perubahan V8, atau merge ke main.

### Verifikasi CI
- GitHub Actions Run [48574453478](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48574453478): SUCCESS.
- Ubuntu: 379 tests, 378 passed, 1 skipped (tes mutex native Windows).
- Windows: 379 tests passed.
- `python -m compileall -q engine_v9 tests`: sukses pada kedua OS.
- Implementasi: `61b7886bfe0389cc75ecc4d5ae2cd1f3de7a25da`.
