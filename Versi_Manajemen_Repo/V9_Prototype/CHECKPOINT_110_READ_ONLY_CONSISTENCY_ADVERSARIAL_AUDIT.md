# Checkpoint 110 — Read-only Consistency Validator dan Adversarial Test Matrix

## Ringkasan

Audit read-only pada branch `v9-engine-foundation`. Fokus: batas validasi caller untuk manifest, event stream v5, current snapshot, remote evidence provenance, stale lease/fencing, serta jaminan tidak ada mutasi selama validasi.

**Keputusan: BELUM SIAP DIINTEGRASIKAN.** Source saat ini menyediakan replay validator murni untuk konsistensi internal satu event stream, bukan caller wrapper lintas-sumber. Tidak ditemukan modul caller wrapper/consistency validator yang mengikat expected operation ID, manifest, event stream, current snapshot, remote evidence, dan lease/fencing menjadi satu kontrak.

## Cakupan source

- `engine_v9/recovery_event_v5.py` — parser, envelope, semantic validation, replay.
- `tests/test_recovery_event_v5.py` — tes replay dan adversarial yang sudah ada.
- `engine_v9/recovery_journal.py` — snapshot SQLite dan event idempotency sebagai pembanding; tidak diubah.
- `engine_v9/concurrency.py` — lease in-memory; tidak diubah.
- `engine_v9/coordinated_workflow.py` — workflow mock dan mutation boundary; tidak diubah.
- Branch yang diminta: `v9-engine-foundation`.

Tidak ada source/test code diubah pada CP110. Tidak ada tes atau CI baru dijalankan. Hasil tes historis CP107/CP108 bukan bukti kelulusan CP110.

## Temuan utama

### 1. Replay v5 hanya validator internal stream

`replay_events(initial, events, current=None, expected_event_count=None)` memeriksa:
- satu operation_id konsisten dalam satu stream;
- sequence mulai 1 dan berurutan;
- idempotency key unik dalam pemanggilan replay;
- canonical timestamp tidak mundur;
- before snapshot cocok dengan hasil event sebelumnya;
- semantic transition dan resource lifecycle;
- expected_event_count jika caller memberikannya;
- current snapshot sama dengan hasil replay jika caller memberikannya.

API tidak menerima `expected_operation_id`. Maka stream valid milik operasi lain tetap dapat diterima bila caller salah memilih stream. Caller wajib mengikat operation ID dari request/record otoritatif sebelum hasil replay dipercaya.

### 2. Manifest count tidak membuktikan dirinya sendiri

Expected count hanya mendeteksi mismatch dengan nilai yang diberikan. Jika manifest salah, basi, berasal dari operasi lain, atau dibaca dari versi berbeda, replay tidak dapat mendeteksinya.

Manifest minimal harus memuat operation_id, manifest revision/generation, expected_event_count, stream identity/range, serta provenance sumber. Semua field itu harus dibaca konsisten dengan event stream dan current snapshot. Hash/checksum saja tidak membuktikan otoritas manifest apabila hash dan payload dapat diganti bersama-sama.

### 3. Current snapshot equality bukan consistency boundary

Replay membandingkan nilai snapshot, tetapi tidak mengetahui kapan atau dalam transaksi apa current snapshot dibaca. Event stream dapat dibaca pada versi A dan current snapshot pada versi B. Kesamaan nilai tidak membuktikan keduanya berasal dari satu commit boundary; mismatch hanya membuktikan ketidaksamaan.

Adapter masa depan harus menyediakan satu read transaction/snapshot token yang mencakup manifest, events, current projection, dan resource records. Jika sumbernya tidak mendukung atomic read lintas seluruh objek, hasil harus menyertakan revision/watermark yang dapat dibandingkan dan menolak campuran revision.

### 4. Remote evidence belum menjadi bagian dari trust chain

Envelope v5 hanya memiliki metadata event-specific berbentuk string. State `remote_outcome=known` dan resource `reconciled` adalah klaim event/journal; bukan bukti remote. Belum ada evidence object terstruktur yang diikat ke operation ID, repository/branch, mutation stage, expected postcondition, observed ref/head atau path state, timestamp, verifier, dan integrity reference.

Tanpa bukti independen tersebut, caller tidak boleh mengklasifikasikan remote state sebagai verified atau melepas quarantine.

### 5. Lease/fencing hanya in-memory

`ConcurrencyCoordinator` memiliki lease_id dan owner_token yang diperiksa terhadap registry coordinator lokal. Lease menggunakan `monotonic()` dan tidak memiliki TTL durable, epoch/fencing generation, atau otoritas lintas restart. Setelah restart, lease lama tidak dapat dianggap valid; tetapi expiry/restart juga tidak membuktikan remote mutation tidak terjadi.

Stale owner harus ditolak di setiap boundary oleh fencing generation monoton dari otoritas durable. Jika generation belum tersedia atau tidak dapat diverifikasi, status operasi tetap UNKNOWN; resource pasca-mutation tetap quarantined.

### 6. Read-only guarantee memiliki batas

Replay tidak menulis journal atau coordinator dan model dataclass bersifat frozen. Namun iterable/generator adalah kode pemanggil: iterasi dapat menjalankan side effect di luar replay. Karena itu wrapper produksi harus membaca dari adapter read-only yang tepercaya dan memberikan immutable/materialized records atau iterator yang kontraknya eksplisit read-only. Klaim “replay tidak menulis” tidak sama dengan “seluruh jalur pemanggilan bebas side effect”.

### 7. Idempotency duplicate lintas persistence

Replay v5 memeriksa uniqueness key di satu stream. Itu tidak menyediakan uniqueness global. Di SQLite journal v3, jalur duplicate `append_event()` membandingkan event_type, stage, dan details, tetapi tidak membandingkan ulang parameter `new_state`, `remote_outcome`, dan `resource_state` dengan efek transaksi pertama sebelum mengembalikan duplicate. Ini adalah celah kontrak idempotency lintas lapisan yang harus ditangani sebelum caller menganggap duplicate sebagai efek transaksi identik. CP110 tidak mengubah journal.

## Matriks adversarial dan acceptance criteria

| ID | Input/skenario adversarial | Perilaku wajib | Status source saat ini |
|---|---|---|---|
| AV-01 | Stream valid tetapi operation_id bukan target caller | Tolak sebelum hasil dipakai | BELUM ADA expected_operation_id pada replay/caller |
| AV-02 | Manifest count salah atau milik operasi lain | Tolak provenance/binding | BELUM TERBUKTI |
| AV-03 | Stream 3 event, manifest mengharapkan 4 | Fail-closed truncation | ADA di replay jika count dipercaya |
| AV-04 | Prefix valid tanpa manifest | Klasifikasikan prefix saja, bukan complete | ADA; replay menerima prefix |
| AV-05 | Event stream revision A, current snapshot revision B | Tolak mixed revision | BELUM ADA adapter boundary |
| AV-06 | Current snapshot berbeda dari replay | Tolak tanpa menulis | ADA |
| AV-07 | Snapshot cocok tetapi manifest/event berasal dari operasi lain | Tolak berdasarkan binding | BELUM ADA |
| AV-08 | Duplicate key dengan payload berbeda dalam stream | Tolak | ADA |
| AV-09 | Duplicate request dengan efek state berbeda di journal | Tolak collision atau buktikan efek identik | CELAH append_event duplicate |
| AV-10 | `reconciled/known` tanpa remote evidence | Tidak boleh disebut remote verified | BELUM ADA evidence contract |
| AV-11 | Evidence untuk repository/branch/operation lain | Tolak | BELUM ADA evidence binding |
| AV-12 | Evidence basi atau verifier tidak diketahui | Tolak/UNKNOWN | BELUM ADA validity policy |
| AV-13 | Lease owner token salah | Tolak | ADA dalam satu coordinator |
| AV-14 | Lease lama setelah coordinator restart | Tolak owner lama; jangan simpulkan remote gagal | BELUM ADA durable fencing |
| AV-15 | Fencing epoch lebih rendah dari current epoch | Tolak mutasi | BELUM ADA epoch |
| AV-16 | Lease expired setelah mutation boundary | Pertahankan UNKNOWN/quarantine | Kebijakan desain CP108; belum ada TTL/fencing |
| AV-17 | Generator melempar sebelum EOF | Fail-closed | ADA |
| AV-18 | Generator menjalankan side effect saat iterasi | Caller/adapter harus melarang | Tidak dapat dijamin oleh replay |
| AV-19 | Validasi dijalankan berulang | Hasil sama, sumber tidak berubah | Replay murni; adapter belum ada |
| AV-20 | Resource/event limit terlampaui | Tolak tanpa partial success | ADA pada replay/snapshot yang diperiksa |

## Tes yang sudah tersedia dan relevan

Di `tests/test_recovery_event_v5.py` sudah tersedia antara lain:
- `test_current_state_mismatch_is_read_only_error`
- `test_replay_expected_event_count_detects_truncated_stream`
- `test_replay_generator_failure_is_fail_closed`
- `test_replay_accepts_non_repeatable_single_pass_iterable`
- `test_replay_result_is_identical_for_list_tuple_and_generator`
- `test_operation_id_cannot_change_inside_one_stream`
- `test_idempotency_key_uniqueness_is_stream_local_only`
- `test_same_idempotency_key_is_allowed_in_distinct_operation_streams`
- `test_terminal_operation_outcomes_require_all_resources_reconciled`
- `test_reconciliation_terminal_requires_every_resource_reconciled`
- `test_replay_current_mismatch_does_not_mutate_snapshots`

Tes tersebut membuktikan kontrak replay lokal, bukan consistency boundary lintas sumber. Belum ada tes caller wrapper karena modul wrapper/adapter tersebut belum ditemukan pada cakupan branch yang diperiksa.

## Rancangan wrapper read-only yang direkomendasikan

1. Terima expected_operation_id dari pemanggil otoritatif; jangan ambil dari event pertama.
2. Buka satu read transaction/snapshot dari storage adapter.
3. Ambil manifest, event stream, current snapshot, resource projection, dan revision/watermark dari snapshot yang sama.
4. Validasi manifest operation_id, stream identity, count, revision, dan provenance.
5. Replay stream dengan expected count; bandingkan hasil operation_id dengan expected_operation_id secara eksplisit.
6. Bandingkan replay result dengan current snapshot dan resource projection dari revision sama.
7. Ambil remote evidence dari sumber terpisah yang dapat diverifikasi; cocokkan operation/resource/postcondition dan freshness.
8. Ambil lease/fencing observation dari otoritas durable; generation harus current dan owner harus cocok untuk tindakan yang memerlukan ownership.
9. Keluarkan typed result: `CONSISTENT_LOCAL`, `REMOTE_VERIFIED`, `UNKNOWN`, atau `INVALID`. Jangan gabungkan `CONSISTENT_LOCAL` dengan `REMOTE_VERIFIED`.
10. Wrapper hanya mengembalikan report immutable. Tidak ada repair, append event, lease release, quarantine removal, retry, atau transport.

## Decision table

| Kondisi | Keluaran aman |
|---|---|
| Semua local binding valid, remote evidence belum ada | CONSISTENT_LOCAL; remote UNKNOWN |
| Manifest provenance tidak terbukti | INVALID/SAFE_MODE |
| Mixed snapshot revision | INVALID/SAFE_MODE |
| Current mismatch | INVALID/SAFE_MODE |
| Remote evidence lengkap dan cocok | REMOTE_VERIFIED untuk postcondition yang dibuktikan saja |
| Lease stale/fencing tidak diketahui | UNKNOWN; tolak mutasi |
| Mutation boundary ada dan remote outcome tidak terbukti | UNKNOWN + quarantine |
| Generator/adapter read error | INVALID/UNKNOWN; tidak ada partial approval |

## Kesimpulan dan batas

**CP110: audit selesai secara desain, belum ada implementasi caller wrapper.** Existing replay v5 memberi fondasi validasi lokal yang cukup kuat, tetapi tidak membuktikan provenance manifest, consistency lintas sumber, remote truth, atau fencing lintas restart.

Tidak ada perubahan source, test, SQLite journal v3, workflow produksi, `main`, V8, golden v4/v5, parser v4, transport nyata, recovery mutatif, atau force-kill worker. Tidak ada CI baru atau hasil tes baru yang diklaim.

## Checkpoint 111 — agenda berikutnya

Audit desain storage adapter read-only dan typed result contract tanpa implementasi: definisikan snapshot token/revision, manifest provenance, binding operation ID, evidence freshness, fencing authority, dan precedence saat satu sumber tidak tersedia/berkonflik. Siapkan acceptance test specification yang dapat dijalankan ketika adapter terisolasi tersedia.

Kalimat pemanggil berikutnya:

**“Lanjutkan proyek GitHub Transfer Tool V9 dari Checkpoint 110 pada branch v9-engine-foundation. Audit desain storage adapter read-only dan typed result contract: snapshot token/revision, manifest provenance, expected operation ID binding, evidence freshness, fencing authority, serta precedence saat sumber tidak tersedia atau berkonflik. Sertakan matriks acceptance test. Jangan implementasikan SQLite journal v3 atau transport nyata.”**
