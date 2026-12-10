# Audit Proyeksi Quarantine dan View Presentation — Checkpoint 64

Tanggal: 10 Desember 2026  
Branch: `v9-engine-foundation`

## Ruang lingkup
Audit read-only pada batas diagnostics → Recovery Center view model. Fokus pada deduplikasi quarantine projection, konflik state, owner conflict, status UNKNOWN, serta redaksi warning.

## Temuan dan hardening
1. Diagnostics telah memvalidasi resource projection dan ownership active/quarantine; resource quarantine pada report normal sudah unik.
2. Lapisan presentation sebelumnya langsung menyalin quarantine rows dan warning codes. Batas ini kini melakukan defensive normalization: duplicate identity (repository key + branch) diringkas menjadi satu baris.
3. Bila identitas quarantine yang sama datang dengan state berbeda, view dipaksa UNKNOWN dan hanya warning generik `COORDINATOR_RESOURCE_SNAPSHOT_INVALID` yang ditambahkan.
4. Status lintas sumber hanya menerima CONSISTENT, MISMATCH, atau UNKNOWN. Nilai tak dikenal dinormalisasi ke UNKNOWN, disertai `CROSS_SOURCE_COMPARISON_UNAVAILABLE`.
5. Warning view difilter melalui allowlist dan dideduplikasi dengan mempertahankan urutan masukan. UUID, repository key, branch, dan teks arbitrary tidak dapat masuk melalui warning payload.
6. Owner conflict dan UNKNOWN dari diagnostics tetap diteruskan; banner view tetap memperingatkan bahwa perbandingan tidak dapat dipastikan. View tetap read-only dan `available_actions` kosong.

## Regression tests
- Duplicate quarantine identity dengan state sama menjadi satu baris tanpa mengubah status.
- Duplicate identity dengan state berbeda memaksa UNKNOWN.
- Owner conflict + UNKNOWN tetap ada pada view.
- Warning berisi identifier/kode arbitrary dibuang; status tak dikenal menjadi UNKNOWN.

## Kesimpulan
Hardening dibatasi pada presentation boundary dan tesnya. Tidak ada GUI page, aksi recovery mutatif, transport GitHub nyata, perubahan V8, atau merge ke `main`.
