# Audit Konsistensi Retry Controller dan Render Adapter V9

## Checkpoint 71 — sinkronisasi last-good, stale, dan error

### Temuan audit
- Controller memperbarui `last_good_result` hanya setelah callback consumer selesai tanpa exception. Karena consumer hanya kembali normal setelah render adapter `COMMITTED`, snapshot controller tidak berubah saat prepare/commit/rollback gagal.
- Jalur stale menggunakan `dataclasses.replace` atas `last_good_result`; request ID/status/error berubah, tetapi view tepercaya asal tetap sama. Controller tidak meng-assign stale result ke `last_good_result`.
- Render adapter menyimpan `last_good_view` sebagai tampilan terakhir yang berhasil di-commit. Karena stale view adalah representasi presentasi dari snapshot lama dengan banner stale, adapter boleh menyimpan objek view stale setelah commit; ini tidak mengganti sumber data tepercaya controller. Ringkasan dan isi snapshot tetap berasal dari view asal.
- Payload diagnostics malformed tidak diteruskan ke consumer sebagai payload asli. Controller membentuk error generik `DIAGNOSTICS_RESULT_INVALID`; bila snapshot tepercaya tersedia, ia mencoba menampilkan stale snapshot. Controller menjadi STALE hanya jika stale render COMMITTED; jika tidak, ERROR. Data rahasia pada payload invalid tidak masuk ke view atau last-good result.
- Saat render state UNKNOWN, controller tetap mempertahankan last-good diagnostics result. Retry sukses baru mengganti last-good result setelah full replacement COMMITTED. Retry gagal tidak mengubah last-good controller data.

### Perubahan
- Tidak ditemukan kebutuhan perubahan produksi tambahan setelah audit CP70; kontrak existing sudah konsisten untuk jalur yang diuji.
- Ditambahkan tiga integration tests:
  1. Sukses → UNKNOWN → retry sukses → stale; memastikan last-good controller berubah hanya pada retry sukses, lalu tetap menunjuk data tepercaya yang sama ketika stale ditampilkan.
  2. Payload diagnostics invalid setelah sukses; memastikan fallback stale tidak mempromosikan payload invalid dan tidak membocorkan private fields.
  3. Stale commit failure; memastikan controller ERROR dan kedua last-good records tetap menunjuk tampilan/data tepercaya sebelum percobaan.

### Batasan dan catatan semantik
- `controller.last_good_result` adalah sumber data diagnostics tepercaya terakhir.
- `adapter.last_good_view` berarti view terakhir yang berhasil di-commit, termasuk varian stale dengan banner. Keduanya tidak harus identik sebagai objek; untuk varian stale, isi data snapshot tetap sama, sementara metadata presentasi berbeda.
- Belum ada widget Tkinter konkret; logical atomicity tetap bergantung pada implementasi port. Tidak ada GUI page, aksi recovery mutatif, GitHub transport nyata, perubahan V8, atau merge ke main.

### Verifikasi CI
- GitHub Actions Run [48575091777](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48575091777): SUCCESS.
- Ubuntu: 382 tests, 381 passed, 1 skipped (native Windows mutex test).
- Windows: 382 tests passed.
- `python -m compileall -q engine_v9 tests`: sukses pada kedua OS.
- Test commit: `8775208109772a4b98db1e2be9214acf5ce65bb2`.
