# AUDIT KONSISTENSI JOURNAL DAN COORDINATOR — CHECKPOINT 58

Tanggal: 10 Desember 2026  
Branch: v9-engine-foundation

## Tujuan

Memastikan diagnostics dapat mengenali perbedaan status antara durable recovery journal (SQLite) dan in-memory ConcurrencyCoordinator tanpa menganggap salah satu sumber selalu benar. Kedua sumber diambil pada waktu berbeda; keduanya tidak membentuk satu transaksi atomik.

## Hasil audit

Dua bentuk kontradiksi memang dapat terjadi:

1. Journal menyatakan operasi masih unresolved, tetapi resource-nya tidak ditemukan sebagai active maupun quarantined pada snapshot coordinator.
2. Coordinator memiliki resource quarantine yang tidak memiliki pasangan operasi/resource unresolved pada snapshot journal.

Pencocokan hanya berdasarkan repository_key + branch_name tidak cukup. Operasi lain dapat memakai resource yang sama dan secara keliru menutupi mismatch. Karena itu pasangan yang dibandingkan menggunakan operation_id + repository_key + branch_name.

## Kontrak klasifikasi

| Status | Kondisi | Makna |
|---|---|---|
| CONSISTENT | Kedua sumber berhasil divalidasi dan seluruh pasangan saling cocok | Konsisten pada dua snapshot best-effort, bukan bukti atomisitas |
| MISMATCH | Journal unresolved tidak memiliki active/quarantine pair, atau quarantine coordinator tidak memiliki unresolved journal pair | Ada ketidaksesuaian yang perlu ditinjau |
| UNKNOWN | Salah satu sumber gagal/tidak valid atau pasangan tidak dapat divalidasi | Tidak cukup bukti untuk menyatakan cocok atau bertentangan |

Kode peringatan:
- JOURNAL_RESOURCE_NOT_ACTIVE_OR_QUARANTINED
- COORDINATOR_QUARANTINE_WITHOUT_UNRESOLVED_JOURNAL_PAIR
- CROSS_SOURCE_COMPARISON_UNAVAILABLE
- COORDINATOR_RESOURCE_SNAPSHOT_INVALID

Jika sumber tidak tersedia, status tidak boleh menjadi CONSISTENT. Peringatan tidak mengandung identifier privat selain kode allowlisted.

## Implementasi

- ConcurrencyCoordinator.snapshot_for_diagnostics() tetap membuat snapshot immutable di bawah condition lock dan kini menyertakan pasangan aktif/karantina yang mengikat resource ke operation ID.
- Snapshot coordinator selesai dan lock dilepas sebelum SQLite dibaca; tidak ada nested lock atau shared transaction.
- RecoveryDiagnostics.snapshot() membandingkan set pasangan setelah kedua sumber selesai dibaca.
- RecoveryDiagnosticReport menambahkan cross_source_status dan consistency_warnings.
- RecoveryCenterView meneruskan kedua field tersebut dan menambahkan banner warning read-only untuk MISMATCH/UNKNOWN. Ini hanya view-model contract, bukan GUI page.
- Tidak ada perubahan state coordinator/journal selama pemeriksaan.

## Regression tests

- Journal unresolved tanpa active/quarantine pair -> MISMATCH.
- Coordinator quarantine tanpa pasangan journal -> MISMATCH.
- Resource yang sama tetapi operation ID berbeda -> MISMATCH, tidak boleh menjadi false match.
- Pasangan active yang cocok -> CONSISTENT.
- Pasangan quarantine yang cocok -> CONSISTENT.
- Kegagalan salah satu sumber -> UNKNOWN.
- Snapshot diagnostics tidak mengubah state coordinator.
- Presentation banner untuk mismatch/unknown dan tidak menyediakan actions.

## CI

Run [48528717309](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48528717309): Ubuntu SUCCESS, 324 tests (323 pass, 1 skip), Windows SUCCESS, 324/324; compileall sukses pada kedua OS. Commit kode final: 249e7c0fd76acca125a4edb164b7b2df368236a4.

## Batasan

- Timestamp dan skew tetap menggambarkan dua pembacaan best-effort, bukan bukti tidak ada perubahan di sela pembacaan.
- MISMATCH adalah indikasi ketidaksesuaian observasi, bukan bukti bahwa journal atau coordinator salah.
- UNKNOWN tidak boleh diperlakukan sebagai keadaan kosong atau konsisten.
- Tidak ada GUI page, aksi reconcile/release/restore, mutasi journal, GitHub transport nyata, credentials, remote side effects, perubahan V8, atau merge ke main.
