# AUDIT HARDENING KONTRAK RECOVERY CENTER — CHECKPOINT 52

Tanggal: 10 Desember 2026  
Branch: `v9-engine-foundation`

## Cakupan

Hardening dilakukan pada kontrak sebelum halaman Recovery Center dibuat. Tidak ada UI page baru, tombol aksi recovery, mutasi journal, transport GitHub, kredensial, atau remote side effect.

## Perubahan

1. **Least privilege**
   - `RecoveryDiagnosticsReadPort` hanya memiliki `request_refresh()` dan `poll_result()`.
   - `RecoveryDiagnosticsClient` hanya mengimplementasikan read port tersebut; tidak lagi mengekspos `shutdown()`.
   - `RecoveryDiagnosticsLifecyclePort` menjadi kontrak internal untuk shutdown.
   - Composition root tetap memiliki service/lifecycle; controller UI menerima read port saja.
   - Shutdown orchestrator menerima lifecycle service, bukan client UI. Deadline absolut bersama tetap dipertahankan.

2. **Identifier dan resource**
   - Operation ID yang ditampilkan harus dapat diparse sebagai UUID.
   - Repository key dan branch dibatasi panjangnya, harus berupa teks aman, dan menolak karakter kontrol serta bentuk yang tidak diizinkan.
   - Nama branch bertingkat seperti `feature/branch-name` tetap didukung.
   - Data invalid dilewati, bukan dipotong atau ditampilkan mentah.

3. **Snapshot dan refresh**
   - Setiap diagnostics report memiliki `snapshot_at_utc` ISO-8601 UTC.
   - Timestamp diteruskan ke read-only presentation view.
   - Controller memiliki state refresh: IDLE, LOADING, LOADED, ERROR, STALE, CLOSING, CLOSED.
   - Jika refresh gagal setelah snapshot valid, snapshot terakhir dipertahankan dan dikirim sebagai STALE; request ID mencerminkan permintaan gagal. Tidak diganti dengan tampilan kosong.

4. **Safety states**
   - READY dan SAFE_MODE tetap dua fakta terpisah. READY tidak mengizinkan pekerjaan bila SAFE_MODE aktif.
   - Journal unavailable tetap tidak boleh tampak sebagai daftar operasi kosong.
   - Remote outcome unknown tetap menampilkan larangan mengulang operasi secara otomatis.
   - CLOSE_BLOCKED tetap bagian lifecycle aplikasi/controller, bukan status journal.

## Regression tests

- Client UI tidak memiliki metode shutdown dan hanya memenuhi read port.
- Orchestrator menerima lifecycle service, bukan client.
- READY + SAFE_MODE.
- Snapshot UTC dan timestamp di presentation view.
- UUID operation ID, panjang resource, karakter kontrol, serta branch bertingkat.
- Journal unavailable tidak menampilkan empty-state.
- Refresh gagal mempertahankan last-good snapshot dan mengubah state menjadi STALE.
- Redaksi diagnostics yang sudah ada tetap dipertahankan.

## Batasan

- Belum ada GUI display test atau halaman Recovery Center.
- Timestamp menunjukkan waktu snapshot lokal diagnostics, bukan waktu sinkronisasi remote.
- Identifier invalid dikeluarkan dari daftar display; hal ini bukan bukti bahwa operasi terkait tidak ada di journal. Jika ditemukan data invalid, penanganan diagnostik lanjutan harus tetap fail-closed.
- Tidak ada aksi retry, reconcile, release, restore, atau perubahan journal.
- Tidak ada GitHub transport nyata, credentials, atau remote side effects.
- V8 tidak diubah; tidak ada merge ke main.

## CI

CI untuk commit kode dan commit final harus diperiksa melalui log Ubuntu dan Windows; jumlah tes dan hasil compileall dicatat di status audit setelah kedua job selesai.
