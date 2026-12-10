# AUDIT FAIL-CLOSED KONSISTENSI JOURNAL–COORDINATOR — CHECKPOINT 59

Tanggal: 10 Desember 2026  
Branch: `v9-engine-foundation`

## Temuan dan perbaikan

### 1. Jangan menghilangkan duplikasi dengan set

Sebelumnya, pasangan dikonversi menjadi set sebelum duplicate detection. Baris ganda dapat hilang sehingga input yang tidak valid terlihat konsisten. Sekarang duplicate detection dilakukan pada urutan asli sebelum perbandingan set.

Journal snapshot ditolak seluruhnya jika:
- unresolved operation ID muncul lebih dari sekali;
- pasangan (operation_id, repository_key, branch_name) muncul lebih dari sekali;
- record/resource malformed atau melampaui batas yang sudah ditetapkan.

### 2. Validasi coordinator pair snapshot

Sebelum comparison, diagnostics memvalidasi:
- collection harus list/tuple dan tidak melebihi batas;
- setiap pair harus tuple/list tiga elemen;
- operation ID harus UUID valid;
- repository key dan branch harus lolos identifier allowlist;
- tidak ada duplicate pair;
- proyeksi resource active/quarantine harus cocok dengan resource yang tersirat dari pair arrays.

Tidak ada truncation atau partial result. Invalid input menyalakan SAFE_MODE diagnostics dan menghasilkan UNKNOWN.

### 3. Semantik overlap active/quarantine

Audit lifecycle coordinator menunjukkan bahwa quarantine adalah overlay pada lease yang masih aktif: `_quarantine_lease()` menambahkan record quarantine tanpa memanggil `_drop()`. Karena itu triple identik pada active dan quarantine adalah kondisi sah, bukan mismatch.

Sebaliknya, resource yang sama dengan operation ID berbeda pada active dan quarantine tidak mungkin menjadi satu ownership yang koheren; ini diklasifikasikan sebagai coordinator structural invalid -> UNKNOWN.

### 4. Prioritas status dan warning

- UNKNOWN: sumber unavailable/invalid, malformed/oversized collection, duplicate pair, projection mismatch, atau conflicting owner.
- MISMATCH: hanya setelah kedua sumber lolos validasi penuh, ditemukan unresolved journal pair tanpa active/quarantine pair atau quarantine pair tanpa journal counterpart.
- CONSISTENT: hanya setelah semua validasi lolos dan tidak ada mismatch.

UNKNOWN tidak pernah diturunkan menjadi CONSISTENT hanya karena sebagian pasangan yang tersisa cocok.

Warning order deterministik:
1. coordinator snapshot unavailable;
2. journal snapshot unavailable;
3. coordinator resource projection invalid;
4. coordinator pair snapshot invalid;
5. journal snapshot invalid;
6. active/quarantine owner conflict;
7. cross-source comparison unavailable;
8. journal resource missing from coordinator;
9. coordinator quarantine missing journal counterpart.

### 5. Regression tests

Tambahan regression tests mencakup:
- duplicate journal pair;
- duplicate journal operation record;
- duplicate coordinator active pair;
- duplicate coordinator quarantine pair;
- malformed coordinator UUID;
- oversized coordinator pair collection;
- valid same-operation active/quarantine overlay;
- conflicting operation IDs for same resource across active/quarantine;
- warning precedence when both sources are invalid;
- UNKNOWN remains UNKNOWN despite partial matching pairs.

### 6. CI

Run [48530565392](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48530565392): Ubuntu SUCCESS, 334 tests (333 passed, 1 skipped); Windows SUCCESS, 334 passed. Compileall sukses pada kedua OS. Final code commit: `c220a5a41557caaabcebd3668ccaf67d53977f72`.

## Batasan

- Snapshot lintas sumber tetap BEST_EFFORT_NON_ATOMIC; hasil CONSISTENT tidak membuktikan dua sumber dibaca pada titik waktu yang sama.
- Status UNKNOWN adalah keputusan konservatif ketika bukti tidak lengkap atau struktural ambigu.
- Tidak ada GUI page, reconciliation action, journal mutation, GitHub transport nyata, credentials, remote side effects, perubahan V8, atau merge ke main.
