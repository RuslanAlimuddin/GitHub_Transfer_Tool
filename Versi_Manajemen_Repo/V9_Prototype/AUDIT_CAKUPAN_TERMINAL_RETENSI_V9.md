# Audit Cakupan Terminal dan Retensi Journal V9 — Checkpoint 61

Tanggal: 10 Desember 2026  
Branch: `v9-engine-foundation`  
Baseline: `f1b4a055cb7b956fc1f126519fdf973b5596f27a`

## Ruang lingkup

Audit read-only atas batas pencarian terminal, retention journal, terminal record tanpa resource, dan race antara snapshot coordinator dengan snapshot SQLite. Tidak ada GUI page, aksi recovery/reconciliation mutatif, atau GitHub transport nyata.

## Temuan dan keputusan

1. Coordinator diagnostics membatasi active resources dan quarantined resources masing-masing sampai 2.000. Karena operation ID dapat muncul dari kedua proyeksi, batas konservatif union adalah 4.000 ID unik.
2. Terminal lookup sebelumnya hanya menerima 1.000 ID dan membangun satu SQL `IN (...)`. Ini lebih sempit daripada kontrak coordinator dan dapat menandai snapshot valid sebagai invalid.
3. Terminal lookup sekarang menerima paling banyak 4.000 ID, memvalidasi UUID, dan memecah query menjadi batch 500 ID dalam satu SQLite read transaction. Batas total hasil resource tetap 2.000; overflow tetap gagal seluruhnya.
4. `prune_terminal_history()` menghapus terminal operation, event, dan resource yang lebih tua dari kebijakan retention. Maka terminal lookup kosong bukan bukti operasi tidak pernah terminal.
5. Bila coordinator mengandung operation ID yang tidak ditemukan pada snapshot unresolved atau terminal, diagnostics menghasilkan `UNKNOWN` dengan warning generik `COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL`. Ini mencakup kemungkinan retention dan race; keduanya tidak dibedakan karena bukti tidak cukup. Karena itu orphan quarantine tanpa record journal kini UNKNOWN, bukan MISMATCH. MISMATCH hanya boleh dipakai bila kedua sumber tersedia dan bukti pasangan yang dibandingkan cukup.
6. Terminal operation tanpa resource row tetap terdeteksi sebagai terminal berdasarkan operation ID. Kondisi coordinator masih memegang resource tetap `UNKNOWN`.
7. Semua sumber tetap `BEST_EFFORT_NON_ATOMIC`. Tidak ada lock lintas coordinator/SQLite dan tidak ada klaim snapshot atomik. Missing record tidak diturunkan menjadi mismatch atau consistent.

## Regression coverage

- Coordinator operation ID yang hilang setelah terminal retention -> UNKNOWN.
- Missing record akibat waktu pembacaan berbeda -> UNKNOWN.
- Terminal lookup >1.000 ID -> diterima melalui chunking.
- Coordinator diagnostics dengan >1.000 operation IDs -> tidak gagal hanya karena batas lama.
- Input ID melampaui 4.000 -> ditolak.
- Terminal tanpa resource row tetap diuji.
- Hasil terminal/resource tetap dibatasi; tidak ada truncation atau partial-success.

## Batas yang dipertahankan

Read-only saja. Tidak ada penghapusan/restore journal, pelepasan lease, retry, reconcile, GUI, atau transport GitHub nyata.


## Koreksi setelah CI pertama

CI pertama mengungkap dua regression test lama yang masih mengharapkan MISMATCH untuk operation ID coordinator tanpa record journal. Ekspektasi tersebut tidak aman setelah audit membuktikan terminal retention dapat menghapus record. Klasifikasi diubah menjadi UNKNOWN; MISMATCH hanya boleh dipakai bila kedua sisi bukti lifecycle tersedia. Tes batas ID juga diperketat agar overflow memakai ID unik, bukan duplikasi yang memang dideduplikasi.


## Verifikasi akhir CI

- CI Run [48537416398](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48537416398): SUCCESS.
- Ubuntu: 341 tests, 340 passed, 1 skipped; compileall sukses.
- Windows: 341 tests passed; compileall sukses.
- Kode CP61: `a0878f2d7ba67081df610f34624a656fc698df90` (berisi koreksi regression tests setelah run awal).
