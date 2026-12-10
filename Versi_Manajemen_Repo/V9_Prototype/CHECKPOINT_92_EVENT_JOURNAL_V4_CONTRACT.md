# Checkpoint 92 — kontrak event journal v4 terisolasi dan replay deterministik

Branch: `v9-engine-foundation`

Starting point: Checkpoint 91 (inventaris pemanggil produksi dan pemetaan semantik event).

## Perubahan

Ditambahkan:
- `engine_v9/recovery_event_v4.py`
- `tests/test_recovery_event_v4.py`

Modul baru menyediakan:
1. `ResourceSnapshot` dan `OperationSnapshot` sebagai dataclass frozen.
2. `EventEnvelope` frozen dengan versi tetap 4, sequence, idempotency key, timestamp UTC kanonis, snapshot before/after, dan metadata.
3. Canonical JSON dengan key terurut, separator tetap, UTF-8 Unicode dipertahankan, serta penolakan NaN/Infinity dan objek non-JSON.
4. Katalog awal event produksi: `operation_created`, `lease_acquired`, `mutation_boundary`, `terminal_result`, dan `workflow_exception`.
5. Pembedaan eksplisit exception `pre_mutation` dan `post_mutation`.
6. Validasi stage terhadap `last_stage`, urutan resource stabil, identitas resource unik, aturan state, remote outcome, dan resource quarantine/reconciliation.
7. `replay_events()` yang pure/read-only: menolak sequence gap, stream tanpa event penciptaan, before snapshot mismatch, idempotency-key reuse, transisi tidak sah, serta perbedaan snapshot current-state.

## Batas kompatibilitas

- Tidak mengubah `recovery_journal.py`, signature API `append_event()`, schema SQLite v3, migrasi, atau database.
- Tidak mengintegrasikan envelope v4 ke workflow produksi.
- Tidak merekonstruksi snapshot historis v3; replay v4 memerlukan initial snapshot yang eksplisit.
- Metadata event v4 saat ini dibatasi pada string scalar sesuai katalog awal.
- Replay hanya membandingkan current snapshot; tidak memperbaiki atau menulis database.
- Belum ada klaim hash chain sebagai bukti autentisitas.

## Pengujian yang ditambahkan

Fixture mencakup happy path, dataclass frozen, urutan resource, sequence gap, before mismatch, current-state mismatch, idempotency-key reuse, mutation quarantine, exception pre/post mutation, terminal reconciliation, event type/timestamp tidak sah, dan metadata non-JSON.

**Status eksekusi:** tes belum dijalankan pada runner lokal maupun CI dalam checkpoint ini. File test telah ditambahkan, tetapi hasil lulus/gagal belum dapat diklaim. Perlu jalankan:
```bash
python -m unittest tests.test_recovery_event_v4 -v
python -m unittest discover -s tests -v
python -m compileall -q engine_v9 tests
```

## Risiko dan pekerjaan tersisa

- Kontrak ini masih berupa fondasi terisolasi; belum menjadi format penyimpanan durable.
- Perlu uji eksekusi dan koreksi semua kegagalan sebelum integrasi.
- Perlu perluas transisi/resource mutation per event setelah validasi test terhadap workflow aktual.
- Belum ada adapter serialisasi/deserialisasi envelope dari SQLite.
- Jangan mengubah journal v3 atau menyalakan recovery mutatif sebelum kontrak v4 lolos CI lintas OS.

## Keputusan

Checkpoint 92 menyelesaikan implementasi awal kontrak immutable dan pure replay v4 secara terisolasi. Status kualitas masih **belum terverifikasi oleh eksekusi test**.

## Langkah berikutnya — Checkpoint 93

Jalankan test khusus, seluruh suite, dan compileall pada CI Ubuntu + Windows. Perbaiki temuan secara terarah. Tambahkan tes untuk replay yang harus diawali `operation_created`, stage mismatch, transisi state/resource yang tidak sah, serta serialization round-trip bila belum tercakup. Tetap jangan integrasikan ke SQLite v3 atau workflow produksi.
