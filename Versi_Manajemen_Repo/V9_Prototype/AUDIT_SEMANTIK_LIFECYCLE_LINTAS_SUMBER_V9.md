# Audit semantik lifecycle lintas sumber V9 — Checkpoint 60

Tanggal: 10 Desember 2026
Branch: `v9-engine-foundation`

## Temuan

Operasi journal dan resource coordinator/journal memiliki lifecycle berbeda. `recovery_state=reconciled` adalah fakta tingkat resource; ia bukan bukti bahwa kolom `operations.state` sudah menjadi terminal. Sebaliknya, daftar unresolved tidak mencakup operasi terminal sehingga pembandingan satu arah saja dapat luput dari resource coordinator yang masih aktif untuk operasi terminal.

## Perubahan

1. Tambah `list_terminal_operation_resource_snapshot(operation_ids)` pada SQLite journal. Metode hanya membaca operasi terminal untuk ID coordinator yang telah diamati, memakai satu transaksi SQLite read-only, dan menerapkan batas jumlah ID serta resource rows.
2. Diagnostics memvalidasi terminal record, UUID, state, resource identifiers, duplicate operation IDs, serta batas resource. Kegagalan lookup tidak ditafsirkan sebagai tidak adanya operasi terminal.
3. Unresolved operation dengan resource `reconciled` menghasilkan UNKNOWN dan warning `UNRESOLVED_OPERATION_HAS_RECONCILED_RESOURCE`.
4. Coordinator pair yang cocok dengan operasi terminal menghasilkan UNKNOWN dan warning `COORDINATOR_RESOURCE_RETAINED_FOR_TERMINAL_OPERATION`. Tidak disebut MISMATCH karena kedua sumber tidak dibaca atomik.
5. Terminal lookup invalid menghasilkan UNKNOWN dan warning `TERMINAL_OPERATION_SNAPSHOT_INVALID`.

## Regression tests

- unresolved operation + resource reconciled -> UNKNOWN.
- terminal journal operation + coordinator active lease -> UNKNOWN.

## Batasan

- Tidak ada perubahan journal/coordinator, lease release, reconcile, retry, atau remote operation.
- Tidak ada GUI page atau GitHub transport nyata.
- Snapshot lintas sumber tetap `BEST_EFFORT_NON_ATOMIC`; UNKNOWN adalah hasil konservatif, bukan klaim bahwa salah satu sumber benar.
- CI untuk commit kode: Run [48532128442](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48532128442), masih berjalan saat dokumen dibuat.
