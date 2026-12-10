# Audit Integrasi Controller → Render Adapter V9

## Checkpoint 69 — kontrak commit presentasi

### Temuan
Controller sebelumnya hanya mengetahui apakah callback consumer melempar exception. Render adapter mengembalikan result object untuk seluruh hasil, termasuk `FAILED_ROLLED_BACK` dan `STATE_UNKNOWN`. Jika adapter dipasang langsung sebagai callback, callback tetap kembali normal dan controller dapat salah menetapkan `LOADED` atau `STALE`.

### Perubahan
- Ditambahkan `engine_v9/recovery_center_render_consumer.py` sebagai callback boundary.
- Hasil diagnostics `ok` dan `stale` hanya diterima bila render adapter mengembalikan `COMMITTED`. Hasil lain diubah menjadi exception generik agar controller menetapkan `ERROR`.
- Result stale diberi banner read-only `RECOVERY_CENTER_SNAPSHOT_STALE` sebelum render. Snapshot lama tidak ditampilkan seolah-olah current.
- Error diagnostics tanpa view diterima sebagai notifikasi error; controller tetap menetapkan `ERROR`, bukan `LOADED`.
- Jika commit gagal dan rollback berhasil, adapter mempertahankan current/last-good sebelumnya dan controller menjadi `ERROR`.
- Jika rollback gagal, adapter menandai `state_unknown=True`, `current_view=None`, mempertahankan last-good; controller menjadi `ERROR`. UNKNOWN adalah status render adapter, bukan status sukses controller.
- Exception detail port tidak diteruskan ke consumer/controller.

### Regression tests
Lima integration tests deterministik mencakup:
1. LOADED hanya setelah COMMITTED.
2. STALE hanya setelah stale view yang diberi banner berhasil di-commit.
3. Commit gagal + rollback sukses -> ERROR dan last-good tetap.
4. Commit + rollback gagal -> ERROR, render state UNKNOWN, last-good tetap.
5. Stale commit gagal -> ERROR, bukan STALE.

### Batasan
Belum ada widget Tkinter konkret. Jaminan tampilan aktual tetap bergantung pada implementasi render port yang memenuhi kontrak detached prepare, logical commit, dan rollback. Tidak ada GUI page, aksi recovery mutatif, atau GitHub transport nyata.

## Verifikasi CI
- GitHub Actions Run [48573980177](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48573980177): SUCCESS.
- Ubuntu: 375 tests, 374 passed, 1 skipped (tes mutex native Windows).
- Windows: 375 tests passed.
- `python -m compileall -q engine_v9 tests`: sukses pada kedua OS.
- Implementasi: `7e8b4a41e67577544e93bd16ca0ee482b9fe5344`.
