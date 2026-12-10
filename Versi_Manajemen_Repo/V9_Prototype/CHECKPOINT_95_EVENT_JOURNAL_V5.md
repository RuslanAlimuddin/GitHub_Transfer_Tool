# Checkpoint 95 — kandidat kontrak event journal v5

## Keputusan ringkas

**Kandidat v5 dibuat secara terisolasi; belum layak diintegrasikan ke storage atau workflow produksi.**

Perubahan semantik tidak ditulis ke kontrak v4. v4 tetap menjadi artefak historis yang tidak diubah. Kandidat v5 menetapkan:
- `PARTIAL` adalah hasil terminal dengan outcome diketahui dan seluruh resource telah direkonsiliasi.
- `UNCERTAIN` adalah state nonterminal dengan remote outcome `unknown` dan resource `quarantined`; dapat berlanjut ke `RECONCILED`.
- `QUARANTINED` juga nonterminal dan hanya dapat berlanjut ke `RECONCILED`.
- Pra-mutation terminal result dan workflow exception sama-sama mempertahankan `remote_outcome=not_started`.
- `LEASED → QUARANTINED` tidak diizinkan.
- `MUTATION_STARTED → RECONCILED` langsung tidak diizinkan; harus melalui state antara `UNCERTAIN` atau `QUARANTINED`, agar jejak ketidakpastian/quarantine tidak terlewati.
- `PARTIAL` masuk `TERMINAL_STATES`; `UNCERTAIN` dan `QUARANTINED` tidak.

## 1. Koreksi audit Checkpoint 94

Pemeriksaan ulang source branch menemukan beberapa klaim laporan lama tidak akurat. Source v4 pada commit awal Checkpoint 95 menyatakan:
- `TERMINAL_STATES = {SUCCEEDED, FAILED, CANCELLED, RECONCILED}`; QUARANTINED memang tidak ada di dalamnya.
- `ALLOWED_TRANSITIONS` mengizinkan PARTIAL→RECONCILED/QUARANTINED dan UNCERTAIN→RECONCILED/QUARANTINED.
- Event semantics `terminal_result` menerima before-state MUTATION_STARTED/LEASED/PENDING/QUARANTINED, bukan UNCERTAIN.
- Pra-mutasi `terminal_result` hanya membatasi after state FAILED/CANCELLED, tetapi cabang known-result mewajibkan outcome known; `workflow_exception` pra-mutasi mewajibkan not_started.
- Source v4 tidak mengizinkan MUTATION_STARTED→RECONCILED dalam tabel transisi, walaupun semantik terminal_result menerima after RECONCILED.

Karena itu, narasi sebelumnya yang menyatakan QUARANTINED termasuk TERMINAL_STATES atau yang menyatakan UNCERTAIN tidak memiliki transisi keluar tidak tepat. Dokumen ini menggunakan source aktual, bukan klaim laporan lama. Matriks audit Checkpoint 94 harus dibaca dengan koreksi ini.

## 2. Scope dan batas

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Source v4 dipertahankan tanpa perubahan.
- Kandidat baru: `engine_v9/recovery_event_v5.py`
- Tes baru: `tests/test_recovery_event_v5.py`
- Tidak ada adapter SQLite, database, migration, network transport, recovery mutatif, V8, atau main yang disentuh.
- Kandidat v5 mewarisi bentuk serialisasi ketat v4 tetapi menggunakan `ENVELOPE_VERSION=5`. Reader v4 menolak envelope v5; reader v5 menolak envelope v4.

## 3. Matriks lifecycle operation state v5

| State | Dapat dicapai | Event/jalur pembentuk | Dapat keluar | Tujuan sah | Terminal | Resource/outcome |
|---|---|---|---|---|---|---|
| PENDING | Ya | operation_created | Ya | LEASED / FAILED / CANCELLED | Tidak | locked / not_started |
| LEASED | Ya | lease_acquired | Ya | MUTATION_STARTED / FAILED / CANCELLED | Tidak | locked / not_started |
| MUTATION_STARTED | Ya | mutation_boundary | Ya | MUTATION_STARTED / SUCCEEDED / FAILED / CANCELLED / PARTIAL / UNCERTAIN / QUARANTINED | Tidak | quarantined / unknown |
| SUCCEEDED | Ya | terminal_result dari MUTATION_STARTED | Tidak | — | Ya | reconciled / known |
| FAILED | Ya | terminal_result pasca-mutation atau workflow_exception pra-mutation | Tidak | — | Ya | reconciled; outcome known pasca-mutasi atau not_started pra-mutasi |
| CANCELLED | Ya | terminal_result dari PENDING/LEASED/MUTATION_STARTED | Tidak | — | Ya | reconciled; not_started pra-mutasi, known pasca-mutasi |
| PARTIAL | Ya | terminal_result dari MUTATION_STARTED | Tidak | — | Ya | reconciled / known |
| UNCERTAIN | Ya | terminal_result dari MUTATION_STARTED | Ya | RECONCILED | Tidak | quarantined / unknown |
| QUARANTINED | Ya | workflow_exception pasca-mutation atau terminal_result dari MUTATION_STARTED | Ya | RECONCILED | Tidak | quarantined / unknown |
| RECONCILED | Ya | terminal_result dari UNCERTAIN/QUARANTINED | Tidak | — | Ya | reconciled / known |

Catatan: `FAILED` dan `CANCELLED` dapat mewakili hasil pra-mutasi atau hasil pasca-mutasi yang sudah diketahui; remote outcome membedakan keduanya. Keduanya terminal setelah resource dilepas/reconciled.

## 4. Matriks transisi event

| Event | Before | After | Remote outcome | Resource | Hasil |
|---|---|---|---|---|---|
| operation_created | — | PENDING | not_started | locked | ACCEPT |
| lease_acquired | PENDING | LEASED | not_started | locked | ACCEPT |
| mutation_boundary | LEASED/MUTATION_STARTED | MUTATION_STARTED | unknown | quarantined | ACCEPT |
| terminal_result pra-mutasi | PENDING/LEASED | FAILED/CANCELLED | tetap not_started | reconciled | ACCEPT |
| workflow_exception pra-mutasi | PENDING/LEASED | FAILED | tetap not_started | reconciled | ACCEPT |
| terminal_result hasil pasti | MUTATION_STARTED | SUCCEEDED/FAILED/CANCELLED/PARTIAL | known | reconciled | ACCEPT |
| terminal_result hasil tidak pasti | MUTATION_STARTED | UNCERTAIN/QUARANTINED | unknown | quarantined | ACCEPT |
| workflow_exception pasca-mutasi | MUTATION_STARTED | QUARANTINED | unknown | quarantined | ACCEPT |
| terminal_result rekonsiliasi | UNCERTAIN/QUARANTINED | RECONCILED | known | reconciled | ACCEPT |
| terminal_result langsung | MUTATION_STARTED | RECONCILED | known | reconciled | REJECT |
| terminal_result pra-mutasi | PENDING/LEASED | SUCCEEDED/PARTIAL/UNCERTAIN/QUARANTINED | apa pun | apa pun | REJECT |
| terminal_result | LEASED | QUARANTINED | unknown | quarantined | REJECT |
| event apa pun | PARTIAL | state lain | apa pun | apa pun | REJECT (PARTIAL terminal) |

## 5. Matriks resource lifecycle

| Before | After | Expected | Bukti |
|---|---|---|---|
| locked | locked | ACCEPT | validator resource |
| locked | quarantined | ACCEPT | mutation_boundary |
| locked | reconciled | ACCEPT | pre-mutation failure |
| quarantined | quarantined | ACCEPT | multi-stage mutation / unresolved |
| quarantined | reconciled | ACCEPT | explicit terminal_result reconciliation |
| reconciled | reconciled | ACCEPT | monotonic terminal state |
| quarantined | locked | REJECT | regression guard |
| reconciled | locked/quarantined | REJECT | regression guard |
| resource identity/role/order changed | changed | REJECT | stable identity tuple |

## 6. Matriks idempotency

| Scenario | Expected | Boundary |
|---|---|---|
| Sequence duplicate | REJECT | Replay stream |
| Sequence gap | REJECT | Replay stream |
| Same idempotency key, changed envelope | REJECT | Replay stream |
| Same idempotency key, identical envelope repeated | REJECT | Replay stream; duplicates are not silently ignored |
| Same key in independent streams | ACCEPT | Independent replay contexts; no global uniqueness |
| Same key across process/restart/database | NOT GUARANTEED | Requires future atomic durable uniqueness constraint |

Tidak ada klaim exactly-once. v5 hanya mendeteksi duplicate dalam satu replay stream.

## 7. Temuan dan mitigasi

| ID | Severity | Keputusan/mitigasi |
|---|---|---|
| V5-01 | HIGH | PARTIAL diputuskan terminal; tidak ada jalur keluar |
| V5-02 | HIGH | UNCERTAIN menjadi state nonterminal yang dapat direkonsiliasi |
| V5-03 | HIGH | QUARANTINED menjadi state nonterminal yang dapat direkonsiliasi |
| V5-04 | MEDIUM | Direct MUTATION_STARTED→RECONCILED ditolak; perlu state antara untuk audit trail |
| V5-05 | MEDIUM | LEASED→QUARANTINED dihapus dari allowed transitions |
| V5-06 | MEDIUM | Pra-mutasi terminal_result disamakan dengan workflow_exception: not_started |
| V5-07 | HIGH sebelum durable | Idempotency tetap stream-local; durable uniqueness belum ada |
| V5-08 | INFO | Perubahan semantik dilakukan dalam envelope v5, bukan reinterpretasi v4 |

## 8. Tes kandidat

Tes baru di `test_recovery_event_v5.py` mencakup salinan baseline v4 ditambah tes v5 untuk:
- Versi envelope harus tepat v5 dan menolak v4.
- PARTIAL terminal setelah hasil known + resource reconciled.
- UNCERTAIN dapat direkonsiliasi ke RECONCILED.
- UNCERTAIN dan QUARANTINED bukan terminal.
- Pra-mutasi terminal_result wajib tetap not_started.
- MUTATION_STARTED→RECONCILED langsung ditolak.
- LEASED→QUARANTINED ditolak.

Tes bersifat deterministic/table-driven dan unit-level. Belum ada adapter durable, multi-process concurrency test, fuzzing, property-based framework, golden fixtures lintas versi, atau migrator.

## 9. Versioning

- v4 tetap dibekukan sebagai kontrak historis.
- v5 menggunakan envelope_version=5 dan module terpisah.
- Tidak ada silent upgrade/downgrade.
- Belum ada migrator v4→v5. Migrasi historis harus menjadi pekerjaan terpisah dengan audit trail dan golden fixtures.
- Perubahan accepted/rejected event semantics setelah v5 dibekukan memerlukan versi kontrak baru.

## 10. CI

- Run [48657385500](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48657385500) SUCCESS untuk engine v5 awal pada commit `a0160399305b6266cceba5e9092ab18c66eb9de5`.
- Run [48657393135](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48657393135) SUCCESS untuk tes v5 pada commit `36393b6463c3b79532123073c3f62a157f4748ca`.
- Run [48657523645](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48657523645) SUCCESS pada commit `6666c63a919f60869d07b0730c5704c0244dff6f`: Ubuntu 496 tests (494 passed, 2 skipped); Windows 496/496 passed. Tes v5 baru tampak lulus di kedua job.
- Run [48657788493](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48657788493) SUCCESS pada commit `bf6f41ebebb8350d49b89fe6614fc084c78cb721` setelah pembetulan docstring: Ubuntu 496 tests (494 passed, 2 skipped); Windows 496/496 passed. Ini CI terbaru untuk source v5 saat laporan diperbarui.
- Tes lokal/native desktop tidak dilakukan.

## 11. Integrasi dan risiko tersisa

- v5 belum dihubungkan ke SQLite v3 atau workflow produksi.
- Belum ada durable storage, unique constraint atomik, concurrency control, append atomicity, hash chain, signature, authenticity, atau tamper evidence.
- `status` di metadata terminal_result masih berupa string bebas; validasi konsistensi status metadata dengan `after.state` perlu dipertimbangkan sebelum kontrak v5 dibekukan.
- `TERMINAL_STATES` saat ini adalah konstanta deskriptif; belum dipakai sebagai satu-satunya validator terminality.
- Status remote known adalah pernyataan hasil yang diketahui, bukan bukti kriptografis bahwa remote state benar.
- Source v4 tidak berubah; pengguna workflow existing tetap memakai v4 sampai ada keputusan migrasi eksplisit.

## 12. Checkpoint handoff

- Branch: `v9-engine-foundation`.
- Kandidat source: `engine_v9/recovery_event_v5.py`.
- Kandidat test: `tests/test_recovery_event_v5.py`.
- Laporan: `CHECKPOINT_95_EVENT_JOURNAL_V5.md`.
- v4 dipertahankan tanpa perubahan.
- Integrasi SQLite v3/produksi tidak dilakukan.
- Berikutnya: verifikasi CI akhir untuk commit tes terakhir, audit semantik metadata status, tambahkan golden fixtures v4/v5, lalu putuskan apakah v5 cukup stabil untuk rancangan adapter durable (tanpa mengimplementasikan adapter dulu).
