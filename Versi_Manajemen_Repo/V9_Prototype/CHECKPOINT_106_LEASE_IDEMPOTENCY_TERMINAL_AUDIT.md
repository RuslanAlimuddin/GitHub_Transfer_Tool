# Checkpoint 106 — Lease Identity, Idempotency, Sequence, dan Terminal Immutability

## Ringkasan keputusan

Checkpoint 106 selesai pada branch `v9-engine-foundation`.

Audit menemukan bahwa v5 sebelumnya memvalidasi keberadaan `lease_id` pada `lease_acquired` dan `mutation_boundary`, tetapi tidak mengikat keduanya. Akibatnya, mutation boundary dapat menyebut lease berbeda dari lease yang diperoleh. Replay kini menyimpan identitas lease yang diperoleh selama satu pemanggilan dan menolak mutation boundary yang tidak cocok.

Replay juga kini menandai stream terminal secara eksplisit. Setelah snapshot event mencapai state terminal, event berikutnya ditolak. Pemeriksaan sequence tetap dilakukan lebih dahulu agar diagnostik sequence gap/duplikat tidak tertutup oleh terminal guard.

Idempotency key tetap unik dalam satu stream replay. Karena kontrak replay mewajibkan satu `operation_id` untuk seluruh stream, uniqueness ini secara efektif berlaku per operasi. Ini bukan uniqueness durable lintas proses, lintas file, atau lintas replay terpisah.

## Cakupan dan perubahan

- Branch: `v9-engine-foundation`.
- Source: `engine_v9/recovery_event_v5.py`.
- Tests: `tests/test_recovery_event_v5.py`.
- Source commit CP106 final: `f936ff053fa5ba3a36a20562ed9f4190ee405f94`.
- Test commit: `681889281096c3e1059085597f51798127e9f8ff`.
- Final CI Run: [48705849582](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48705849582).
- Final verified branch HEAD saat audit: `f936ff053fa5ba3a36a20562ed9f4190ee405f94`.

## Matriks temuan

| Area | Sebelum CP106 | Perubahan/aturan final | Bukti tes | Keputusan |
|---|---|---|---|---|
| Lease acquisition | `lease_acquired` wajib memiliki metadata `lease_id`, tetapi nilainya tidak disimpan untuk dibandingkan dengan event selanjutnya. | Replay menyimpan `lease_id` dari lease acquisition yang valid. | `test_mutation_boundary_must_reuse_acquired_lease_identity` | FIXED |
| Lease continuity | Mutation boundary hanya memeriksa bahwa lease_id ada dan nonempty. | Mutation boundary harus memakai nilai lease_id yang sama; tidak ada mutation boundary yang boleh lolos tanpa lease acquisition sebelumnya. | Tes mismatch lease; existing happy path tetap lulus. | FIXED |
| Idempotency scope | Set uniqueness berlaku untuk seluruh replay stream. | Karena stream hanya menerima satu operation_id, scope-nya adalah per operation dalam stream tersebut. | `test_idempotency_key_is_unique_within_operation_stream` | ACCEPTED, terbatas pada stream |
| Duplicate idempotency | Key berulang ditolak. | Tetap ditolak walaupun event sequence berikutnya benar dan payload semantik valid. | Tes key sama pada sequence 2 dan 3. | REJECT |
| Duplicate sequence | Sequence wajib sama dengan count + 1. | Sequence collision ditolak sebelum pemeriksaan duplicate key dan terminal guard. | `test_duplicate_sequence_is_rejected_even_when_idempotency_key_differs`; tes lama collision | REJECT |
| Terminal states | State transition map biasanya membuat kelanjutan setelah terminal gagal, tetapi bukan guard eksplisit. | `TERMINAL_STATES` menjadi batas immutability stream: SUCCEEDED, FAILED, CANCELLED, PARTIAL, RECONCILED. | Tes kelanjutan setelah SUCCEEDED dan setelah RECONCILED. | FIXED |
| UNCERTAIN / QUARANTINED | Nonterminal; dapat dilanjutkan ke reconciliation. | Tetap nonterminal. Terminal guard baru aktif setelah state mencapai RECONCILED atau terminal result lainnya. | Existing quarantine → reconciliation path tetap lulus. | ACCEPTED |
| Operation identity | Replay menolak perubahan operation_id di tengah stream. | Tidak berubah; key uniqueness tidak melebar menjadi global/durable. | Existing replay identity checks dan idempotency tests. | ACCEPTED |

## Matriks lifecycle stream

| State setelah event | Terminal? | Event lanjutan | Hasil |
|---|---:|---|---|
| PENDING | Tidak | lease_acquired | Diterima jika semantic transition valid |
| LEASED | Tidak | mutation_boundary dengan lease yang sama | Diterima |
| LEASED | Tidak | mutation_boundary dengan lease berbeda | Ditolak |
| MUTATION_STARTED | Tidak | mutation_boundary tahap berikutnya dengan lease yang sama | Dapat diterima sesuai semantic rules |
| QUARANTINED | Tidak | terminal_result menuju RECONCILED | Diterima jika outcome/resource direkonsiliasi |
| UNCERTAIN | Tidak | terminal_result menuju RECONCILED | Diterima jika outcome/resource direkonsiliasi |
| SUCCEEDED / FAILED / CANCELLED / PARTIAL | Ya | Event apa pun berikutnya | Ditolak |
| RECONCILED | Ya | Event apa pun berikutnya | Ditolak |

## Urutan validasi replay yang relevan

1. Tipe event harus EventEnvelope v5 konkret.
2. Ukuran canonical dan batas stream diperiksa.
3. Sequence harus tepat `count + 1`; duplicate/gap dilaporkan sebagai sequence error.
4. Jika terminal telah tercapai pada event sebelumnya, event baru ditolak.
5. Operation identity, timestamp monotonicity, idempotency uniqueness, before snapshot, resource/remote transition, dan semantic event diperiksa.
6. Setelah event lolos validasi, replay memperbarui lease identity jika event adalah `lease_acquired`; mutation boundary wajib cocok dengan lease tersebut.
7. State terminal menutup stream.

Urutan ini sengaja mempertahankan diagnosis sequence collision meskipun stream sebelumnya sudah terminal. Event dengan sequence berikutnya setelah terminal akan ditolak oleh terminal guard.

## Test dan CI

Lima tes baru CP106 menutup:
- lease identity mismatch;
- idempotency key reuse dalam satu operation stream;
- duplicate sequence dengan idempotency key berbeda;
- continuation setelah SUCCEEDED;
- continuation setelah RECONCILED.

Final CI Run [48705849582](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48705849582) pada commit `f936ff053fa5ba3a36a20562ed9f4190ee405f94` **SUCCESS**:
- Ubuntu: compileall sukses; 557 tests; 2 skipped; log menunjukkan OK.
- Windows: compileall sukses; 557 tests; 0 skipped; job SUCCESS dan log menunjukkan 557 tests selesai.
- Kedua job dan log diverifikasi.

### Riwayat kegagalan yang dipertahankan

- Run CP106 awal pada source commit `d8556dceab83183526bb0e93e355d0a0e4f0e8b8` gagal karena terminal guard dieksekusi sebelum sequence validation; tes lama mengharapkan sequence collision didiagnosis sebagai sequence error.
- Run pada test commit `681889281096c3e1059085597f51798127e9f8ff` mengulang kegagalan yang sama.
- Source diperbaiki pada `f936ff053fa5ba3a36a20562ed9f4190ee405f94` dengan memindahkan terminal guard setelah sequence check. Final run sukses pada kedua OS.
- Kegagalan tersebut adalah masalah urutan diagnostik, bukan kegagalan lease continuity atau terminal invariant yang baru ditambahkan.

## Batas dan risiko tersisa

- Lease identity hanya diikat selama satu replay stream. Tidak ada lease renewal/replacement event dalam katalog saat ini.
- Idempotency uniqueness hanya berlaku dalam satu replay stream. Belum ada durable uniqueness index, atomic insert, retention policy, atau perlindungan replay lintas proses.
- Tidak ada hash chain, signature, atau autentikasi event; canonical JSON bukan bukti asal-usul.
- Terminal immutability hanya aturan replay v5; belum diintegrasikan ke SQLite journal v3 atau workflow produksi.
- Replay tetap read-only; tidak memperbaiki journal, melepaskan resource, atau memanggil transport.

## Keputusan integrasi

**Belum disetujui untuk integrasi.** CP106 hanya memperkuat kandidat kontrak event v5 dan tesnya. Golden v4/v5, parser v4, SQLite journal v3, workflow produksi, main, V8, transport GitHub nyata, recovery mutatif, dan worker force-kill tidak diubah.

## Checkpoint berikutnya — CP107

Audit hubungan lintas operasi dan batas replay:
1. Pastikan operation_id isolation jika caller mencoba menggabungkan stream dari dua operasi.
2. Audit apakah idempotency key boleh sama pada dua operation_id berbeda dan tegaskan bahwa uniqueness global membutuhkan adapter durable, bukan replay lokal.
3. Periksa urutan lease acquisition, mutation boundary multi-stage, dan apakah lease identity tetap konsisten di seluruh tahapan.
4. Uji prefix stream nonterminal, manifest expected_event_count, dan pemisahan antara stream valid yang belum terminal dengan stream yang terpotong.
5. Audit terminal state dan resource lifecycle bersama-sama untuk menemukan kombinasi state terminal/resource yang mungkin lolos.
6. Pertahankan replay read-only, golden v4/v5, dan seluruh batas isolasi.

Kalimat pemanggil berikutnya:

**“Lanjutkan proyek GitHub Transfer Tool V9 dari Checkpoint 106 pada branch v9-engine-foundation. Audit operation_id isolation lintas stream, scope idempotency antar-operation, lease continuity pada multi-stage mutation, prefix nonterminal vs truncation dengan expected_event_count, dan konsistensi terminal state dengan resource lifecycle. Pertahankan replay read-only, golden v4/v5, parser v4 tidak diubah. Jangan ubah SQLite journal v3, workflow produksi, main, V8, transport GitHub nyata, recovery mutatif, atau force-kill worker.”**
