# Checkpoint 93 — audit deterministic replay dan snapshot v4

## Ruang lingkup
Audit dilakukan pada branch `v9-engine-foundation`, khusus kontrak in-memory `engine_v9/recovery_event_v4.py`. SQLite journal v3, database, workflow produksi, V8, dan `main` tidak diubah. Replay tetap pure/read-only; tidak ada I/O, transport GitHub, migrasi, perbaikan database, recovery mutatif, atau penghentian paksa worker.

## Perubahan
- Tambah parser ketat `snapshot_from_dict()`, `envelope_from_dict()`, dan `parse_canonical_envelope()`. Field tak dikenal, schema salah, JSON nonkanonis, metadata non-object, dan bentuk resource yang salah ditolak.
- Replay menolak stream kosong, stream tanpa `operation_created` pertama, sequence gap/urutan salah, operation_id berubah, idempotency key berulang, timestamp mundur, before snapshot mismatch, serta current snapshot mismatch.
- Validasi stage mengikat setiap event non-creation ke `after.last_stage`; stage non-creation wajib nonkosong.
- Validasi resource dilakukan independen dari operation state: urutan dan identitas (repository, branch, role) tidak boleh berubah; resource hanya boleh bergerak locked → quarantined/reconciled dan quarantined → reconciled, tidak boleh kembali ke state sebelumnya.
- Remote outcome bersifat monoton: not_started tidak boleh kembali dari unknown/known; unknown tidak boleh kembali dari known.
- Perketat terminal_result: tanpa mutation_boundary, PENDING/LEASED hanya boleh berakhir FAILED/CANCELLED; quarantine hanya boleh berakhir RECONCILED.
- Lengkapi transisi MUTATION_STARTED → FAILED dan QUARANTINED → RECONCILED untuk hasil yang sesuai.
- Tambah skenario multi-stage mutation → post-mutation exception/quarantine → reconciliation.

## Catatan audit
- `operation_id`, sequence, timestamp, idempotency key, operation snapshot, resource identity/state, stage, dan remote outcome kini diperiksa sepanjang stream.
- Timestamp yang sama antar-event masih diizinkan; hanya timestamp yang bergerak mundur ditolak. Ini tidak menyatakan bahwa jam sistem tepercaya atau event autentik.
- Idempotency key hanya diuji unik dalam satu stream replay; belum ada durable uniqueness index.
- Canonical JSON bukan hash chain, signature, atau bukti keaslian. Metadata katalog saat ini berupa scalar string.
- Parser menerima format v4 saja; tidak ada kompatibilitas/migrasi untuk event historis v3.
- Model masih in-memory; durable storage adapter belum dibuat.

## Regression tests
Tambahan mencakup round-trip serialisasi/deserialisasi, field tambahan/nonkanonis, operation_id drift, timestamp mundur, perubahan identitas/role resource, resource-state regression, multi-stage replay, empty stream, klaim sukses sebelum mutation boundary, remote outcome regression, stage kosong, dan anggota resource yang salah tipe.

## Verifikasi
- Workflow GitHub Actions: [Run 48652379593](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48652379593).
- Ubuntu: compile sukses; complete suite **459 tests, OK (2 skipped)**.
- Windows: compile sukses; complete suite **459 tests, OK**.
- Kedua job CI pada Run 48652379593 berstatus **SUCCESS**. Ubuntu: 459 tests, OK (2 skipped); Windows: 459 tests, OK.
- Kegagalan awal saat implementasi ditemukan dari CI (helper replay belum terpasang dan satu assertion mengharapkan pesan yang terlalu spesifik); diperbaiki sebelum run final di atas.
- Run menguji kode/tes pada commit `f4f21b711690f1ec412f90406d8bacb198962baa`; commit dokumentasi setelahnya tidak mengubah kode/tes.
- Tes manual lokal dan uji desktop/native Windows belum dilakukan.

## Keputusan
Checkpoint 93 memperkuat kontrak dan coverage, tetapi **belum mengizinkan integrasi** ke SQLite v3 atau workflow produksi. Tetap perlakukan v4 sebagai kontrak eksperimental terisolasi sampai review arsitektur durable format, versioning, authenticity, dan recovery semantics selesai.
