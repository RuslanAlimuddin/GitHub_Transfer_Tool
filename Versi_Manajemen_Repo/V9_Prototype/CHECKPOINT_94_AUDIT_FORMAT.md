# Checkpoint 94 — format matriks dan keluaran audit

Dokumen ini adalah format wajib keluaran audit. Isi berdasarkan kode dan tes aktual; jangan mengisi sel dengan asumsi. Gunakan `TIDAK BERLAKU` bila kombinasi tidak relevan dan `BELUM DIVERIFIKASI` bila bukti belum tersedia.

## 1. Matriks transisi event

Satu baris = satu transisi yang diizinkan atau ditolak. Jangan membuat satu tabel Cartesian raksasa; cantumkan hanya kombinasi yang ditemukan dalam kontrak, lalu catat kombinasi yang tidak didukung pada bagian gap.

| ID | Event | Before operation state | After operation state | Before remote outcome | After remote outcome | Before resource state | After resource state | Stage/last_stage | Expected | Bukti (fungsi/baris/tes) | Status audit |
|---|---|---|---|---|---|---|---|---|---|---|
| E-001 | operation_created | — | — | — | — | — | — | — | ACCEPT/REJECT | — | — |
| E-002 | lease_acquired | — | — | — | — | — | — | — | ACCEPT/REJECT | — | — |
| E-003 | mutation_boundary | — | — | — | — | — | — | — | ACCEPT/REJECT | — | — |
| E-004 | workflow_exception | — | — | — | — | — | — | — | ACCEPT/REJECT | — | — |
| E-005 | terminal_result | — | — | — | — | — | — | — | ACCEPT/REJECT | — | — |

Nilai outcome yang dipakai harus mengikuti enum aktual dalam source, jangan membuat enum baru demi mengisi tabel. Untuk setiap event, buat baris untuk seluruh jalur valid yang ditemukan serta contoh invalid penting yang wajib ditolak.

## 2. Matriks lifecycle resource independen

| ID | Resource state sebelum | Resource state sesudah | Operation state sebelum/sesudah | Event pemicu | Expected | Alasan/aturan | Tes |
|---|---|---|---|---|---|---|---|
| R-001 | locked | locked | — | — | ACCEPT/REJECT | — | — |
| R-002 | locked | quarantined | — | — | ACCEPT/REJECT | — | — |
| R-003 | locked | reconciled | — | — | ACCEPT/REJECT | — | — |
| R-004 | quarantined | quarantined | — | — | ACCEPT/REJECT | — | — |
| R-005 | quarantined | reconciled | — | — | ACCEPT/REJECT | — | — |
| R-006 | reconciled | reconciled | — | — | ACCEPT/REJECT | — | — |
| R-007 | quarantined | locked | — | — | ACCEPT/REJECT | — | — |
| R-008 | reconciled | locked/quarantined | — | — | ACCEPT/REJECT | — | — |

Periksa juga perubahan identitas, role, urutan, penambahan, dan penghilangan resource; jangan hanya memeriksa nilai state.

## 3. Matriks reachability operation state

| Operation state | Dapat dicapai? | Event/jalur pembentuk | Dapat ditinggalkan? | Jalur keluar | Dapat direkonsiliasi? | Terminal/buntu? | Tes pembuktian |
|---|---|---|---|---|---|---|---|
| PENDING | — | — | — | — | — | — | — |
| LEASED | — | — | — | — | — | — | — |
| MUTATION_STARTED | — | — | — | — | — | — | — |
| SUCCEEDED | — | — | — | — | — | — | — |
| FAILED | — | — | — | — | — | — | — |
| CANCELLED | — | — | — | — | — | — | — |
| PARTIAL | — | — | — | — | — | — | — |
| UNCERTAIN | — | — | — | — | — | — | — |
| QUARANTINED | — | — | — | — | — | — | — |
| RECONCILED | — | — | — | — | — | — | — |

Daftar di atas adalah seed dari state yang sudah terlihat pada kontrak sebelumnya, bukan pernyataan bahwa semua nama masih valid. Cocokkan ulang dengan enum dan aturan aktual; tambahkan/hapus baris berdasarkan source.

## 4. Matriks idempotency dan duplikasi

| Skenario | operation_id | sequence_no | idempotency_key | Isi envelope | Expected replay | Risiko jika ambigu | Tes |
|---|---|---:|---|---|---|---|---|
| Event identik diulang | sama | sama/berbeda | sama | identik | — | — | — |
| Key sama, payload berubah | sama | baru | sama | berbeda | — | — | — |
| Key sama pada operasi lain | berbeda | — | sama | identik/berbeda | — | — | — |
| Sequence sama, key berbeda | sama | sama | berbeda | berbeda | — | — | — |
| Sequence lompat | sama | lompat | unik | valid | — | — | — |
| Dua event terminal bersaing | sama | berurutan | unik | state konflik | — | — | — |

Bedakan idempotency di dalam satu stream dari jaminan uniqueness lintas proses/penyimpanan. Jangan mengklaim jaminan durable sebelum ada adapter durable dan constraint atomik.

## 5. Keluaran audit wajib

Laporan Checkpoint 94 harus memiliki bagian berikut, dalam urutan ini:

1. **Ringkasan keputusan** — status kontrak: LAYAK DILANJUTKAN / PERLU PERBAIKAN / TIDAK AMAN; alasan maksimal 5 butir.
2. **Cakupan dan batas** — commit yang diaudit, file, fungsi, tests; tegaskan v4 tetap terisolasi.
3. **Matriks transisi event** — tabel pada Bagian 1, diisi dengan bukti source/test.
4. **Matriks lifecycle resource** — tabel pada Bagian 2.
5. **Matriks reachability** — tabel pada Bagian 3.
6. **Matriks idempotency/duplicate** — tabel pada Bagian 4.
7. **Daftar temuan** — format tabel:
   
   | Finding ID | Severity (CRITICAL/HIGH/MEDIUM/LOW/INFO) | Lokasi | Kondisi pemicu | Expected vs actual | Dampak | Rekomendasi | Regression test |
   |---|---|---|---|---|---|---|---|

8. **Daftar state/event tidak reachable atau buntu** — jelaskan jalur yang hilang dan apakah disengaja.
9. **Matriks coverage tes** — setiap aturan penting dipasangkan ke nama tes, hasil, dan platform.
10. **Kontrak versioning** — versi schema/envelope, kebijakan unknown field/event, kompatibilitas minor/major, canonicalization, dan penolakan downgrade; tandai keputusan yang belum terbukti.
11. **CI dan bukti** — link run, commit SHA yang benar-benar diuji, hasil Ubuntu dan Windows; jangan menggabungkan hasil dari commit berbeda.
12. **Keputusan integrasi dan risiko tersisa** — secara default tidak ada integrasi ke SQLite v3/produksi sampai persetujuan eksplisit.
13. **Checkpoint handoff** — file yang berubah, HEAD akhir, dan prompt tahap selanjutnya.

## 6. Kriteria kualitas keluaran
- Setiap ACCEPT/REJECT harus punya rujukan fungsi dan tes; jika belum ada, tandai GAP.
- Pisahkan fakta source, hasil pengujian, interpretasi, dan keputusan desain.
- Jangan menyatakan state tidak reachable hanya karena tidak muncul dalam happy path; buktikan dengan penelusuran transisi.
- Jangan menyimpulkan property-based coverage dari table-driven tests saja. Jika tidak memakai library property-testing, sebut secara jujur sebagai table-driven/deterministic generated cases.
- Catat test count, skip, platform, dan commit SHA secara persis.
- Tidak boleh menambahkan integrasi produksi, migrasi, network transport, recovery mutatif, atau force-kill worker.
