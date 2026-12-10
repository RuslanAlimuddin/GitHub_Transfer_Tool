# Audit Overlay Active/Quarantine dan UNKNOWN — Checkpoint 63

Tanggal: 10 Desember 2026  
Branch: `v9-engine-foundation`

## Ruang lingkup
Memeriksa pasangan active/quarantine yang overlap sah karena quarantine adalah overlay lease, ketika sebagian operation ID coordinator tidak ditemukan pada unresolved maupun terminal journal. Fokus pada identitas pasangan, deduplikasi lookup, proyeksi quarantine, warning, dan prioritas UNKNOWN.

## Temuan
1. Active dan quarantine divalidasi sebagai proyeksi terpisah. Triple identik pada keduanya sah bila operation ID pemilik sama.
2. Pembentukan himpunan operation ID untuk terminal lookup menggabungkan pasangan identik; overlay tidak menambah ID kedua.
3. Operation ID coordinator yang tidak ditemukan pada unresolved maupun terminal journal tetap menghasilkan UNKNOWN dan warning generik `COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL`.
4. Jika bukti tidak lengkap, cross-source pair comparison dihentikan dan `CROSS_SOURCE_COMPARISON_UNAVAILABLE` ditambahkan. Tidak ada mismatch parsial.
5. Warning memakai allowlist dengan urutan deterministik dan tidak memuat UUID, repository key, branch, atau exception text.

## Regression tests
- Overlay valid + satu operation ID missing: UNKNOWN, tanpa mismatch parsial, terminal lookup menerima ID unik, resource overlay tampil sekali dalam quarantine diagnostics.
- Urutan pasangan dibalik: status dan warning tetap identik; overlay tidak memicu owner conflict.
- Tes existing untuk overlay sah, owner conflict, redaksi, dedup warning, dan UNKNOWN precedence tetap dipertahankan.

## Kesimpulan
Tidak ditemukan defect algoritme produksi pada skenario yang diaudit. Perubahan checkpoint terbatas pada regression tests dan dokumentasi.

Tidak ada GUI Recovery Center, aksi recovery/mutasi, GitHub transport nyata, perubahan V8, atau merge ke `main`.
