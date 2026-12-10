# Checkpoint 94 — audit matriks transisi, reachability, dan idempotency

## 1. Ringkasan keputusan

**PERLU PERBAIKAN sebelum kontrak v4 dipakai sebagai dasar durable storage atau integrasi workflow.**

Alasan utama:
1. Katalog transisi operasi dan validasi event tidak sepenuhnya konsisten: `MUTATION_STARTED → RECONCILED` diterima oleh aturan semantik `terminal_result`, tetapi ditolak oleh `ALLOWED_TRANSITIONS`.
2. `PARTIAL` dapat dibentuk oleh `terminal_result`, tetapi tidak ada event yang dapat melanjutkan atau merekonsiliasinya, walaupun `ALLOWED_TRANSITIONS` menyatakan ada jalur keluar.
3. `UNCERTAIN` ada dalam `OPERATION_STATES` dan mempunyai transisi keluar, tetapi tidak ada event v4 yang dapat membentuknya.
4. `LEASED → QUARANTINED` tercantum dalam `ALLOWED_TRANSITIONS`, tetapi aturan event tidak menyediakan jalur sah untuk membentuknya dari pra-mutasi.
5. `terminal_result` pra-mutasi mewajibkan `remote_outcome=known`, sedangkan `workflow_exception` pra-mutasi mewajibkan `not_started`. Kedua jalur menyatakan belum ada mutation boundary, sehingga makna outcome perlu diseragamkan.
6. Idempotency key hanya unik dalam satu pemanggilan replay/stream; tidak ada jaminan uniqueness lintas operasi, proses, atau penyimpanan durable.

Tidak ada perubahan pada algoritme produksi atau semantik state pada tahap ini. Saya sengaja tidak memilih arti bisnis baru untuk PARTIAL/UNCERTAIN atau status remote pra-mutasi tanpa keputusan desain yang eksplisit.

## 2. Cakupan dan batas

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Commit kode yang diaudit: `f4f21b711690f1ec412f90406d8bacb198962baa`
- Commit saat tes matriks ditambahkan: `b2dc72c5ff8528c572136d2b2f2837a338effd95`
- Source utama: `engine_v9/recovery_event_v4.py`
- Test utama: `tests/test_recovery_event_v4.py`
- Fungsi ditinjau: `OperationSnapshot.__post_init__`, `EventEnvelope.__post_init__`, `validate_event_semantics`, `_validate_remote_transition`, `_validate_resource_transition`, `replay_events`.
- Kontrak tetap in-memory dan terisolasi. Tidak ada SQLite v3, database, adapter durable, workflow produksi, GitHub transport, atau aksi recovery mutatif yang disentuh.

## 3. Matriks transisi event

Notation: `NS` = not_started; `U` = unknown; `K` = known; resource state berlaku untuk semua resource di snapshot; `stage=last_stage` berarti nilai sesudah harus sama dengan `event.stage`. Semua event selain `operation_created` memerlukan stage nonkosong.

| ID | Event | Before operation state | After operation state | Before remote | After remote | Before resource | After resource | Stage/last_stage | Expected | Bukti source dan tes | Status audit |
|---|---|---|---|---|---|---|---|---|---|---|---|
| E-01 | operation_created | — | PENDING | — | NS | — | locked | stage kosong; snapshot before=after | ACCEPT | `validate_event_semantics` 276-280; `test_happy_path_replays_deterministically` | ACCEPT |
| E-02 | lease_acquired | PENDING | LEASED | NS | NS | locked | locked | stage=last_stage | ACCEPT | 282-290; happy path | ACCEPT |
| E-03 | mutation_boundary pertama | LEASED | MUTATION_STARTED | NS | U | locked | quarantined | stage=last_stage; metadata stage sama | ACCEPT | 292-305; happy path | ACCEPT |
| E-04 | mutation_boundary lanjutan | MUTATION_STARTED | MUTATION_STARTED | U | U | quarantined | quarantined | stage baru=last_stage | ACCEPT | 297-305; `test_multi_stage_mutation_and_reconciliation_replay` | ACCEPT |
| E-05 | workflow_exception pra-mutasi | PENDING/LEASED | FAILED | NS | NS | locked | reconciled | stage=last_stage | ACCEPT | 327-336; `test_pre_mutation_exception_is_distinct_from_post_mutation` | ACCEPT |
| E-06 | workflow_exception pasca-mutasi | MUTATION_STARTED | QUARANTINED | U | U | quarantined | quarantined | stage=last_stage | ACCEPT | 337-341; pre/post exception test | ACCEPT |
| E-07 | terminal_result pra-mutasi | PENDING/LEASED | FAILED/CANCELLED | NS | K | locked | reconciled | stage=last_stage | REJECT secara desain yang konsisten; saat ini ACCEPT secara semantik | 312-325 dibanding 332-336; belum ada tes khusus | GAP-01 |
| E-08 | terminal_result pasca-mutasi — sukses/gagal/batal/partial | MUTATION_STARTED | SUCCEEDED/FAILED/CANCELLED/PARTIAL | U | K | quarantined | reconciled | stage=last_stage | ACCEPT menurut semantik dan daftar transisi (kecuali RECONCILED) | 312-325; happy path membuktikan SUCCEEDED; coverage lain belum lengkap | PARTIAL/GAP |
| E-09 | terminal_result pasca-mutasi — hasil belum diketahui | MUTATION_STARTED | QUARANTINED | U | U | quarantined | quarantined | stage=last_stage | ACCEPT | 319-320; exception post mutation test membuktikan jalur melalui workflow_exception, belum terminal_result | GAP-02 |
| E-10 | terminal_result langsung rekonsiliasi | MUTATION_STARTED | RECONCILED | U | K | quarantined | reconciled | stage=last_stage | Semantik ACCEPT, replay REJECT | 321-323 menerima; `ALLOWED_TRANSITIONS` tidak mencantumkan RECONCILED untuk MUTATION_STARTED; belum ada tes | GAP-03 |
| E-11 | terminal_result rekonsiliasi quarantine | QUARANTINED | RECONCILED | U | K | quarantined | reconciled | stage=last_stage | ACCEPT | 316-323; `test_multi_stage_mutation_and_reconciliation_replay` | ACCEPT |
| E-12 | terminal_result melanjutkan PARTIAL | PARTIAL | RECONCILED | K | K | reconciled | reconciled | stage=last_stage | REJECT oleh validasi event; ALLOWED_TRANSITIONS justru mengizinkan | daftar before-state 312-313 tidak memuat PARTIAL; ALLOWED_TRANSITIONS 20-21 mengizinkan keluar | GAP-04 |
| E-13 | lease langsung quarantine | LEASED | QUARANTINED | NS | U | locked | quarantined | stage=last_stage | REJECT oleh aturan terminal pra-mutasi; ALLOWED_TRANSITIONS mengizinkan | 14-16 dan 312-320; belum ada tes eksplisit | GAP-05 |

Catatan: `terminal_result` dengan `after.state=QUARANTINED` hanya boleh memiliki outcome U dan seluruh resource quarantined. `terminal_result` dengan state known mensyaratkan outcome K dan seluruh resource reconciled. Validasi `before.state` dan transisi global tetap berlaku setelah validasi semantik.

## 4. Matriks lifecycle resource independen

| ID | Resource sebelum | Resource sesudah | Operation state before/after | Event pemicu | Expected | Aturan | Tes |
|---|---|---|---|---|---|---|---|
| R-01 | locked | locked | tidak berubah | snapshot awal/lease | ACCEPT | locked tetap locked | `test_resource_lifecycle_matrix_is_deterministic` |
| R-02 | locked | quarantined | LEASED→MUTATION_STARTED | mutation_boundary | ACCEPT | masuk batas mutasi | `test_mutation_boundary_requires_quarantine`, happy path |
| R-03 | locked | reconciled | PENDING/LEASED→FAILED | workflow_exception pra-mutasi | ACCEPT | gagal sebelum remote mutation; resource dilepas | `test_pre_mutation_exception_is_distinct_from_post_mutation` |
| R-04 | quarantined | quarantined | MUTATION_STARTED→MUTATION_STARTED/QUARANTINED | mutation lanjutan/exception | ACCEPT | quarantine dipertahankan | multi-stage test |
| R-05 | quarantined | reconciled | QUARANTINED→RECONCILED | terminal_result | ACCEPT | rekonsiliasi selesai | `test_multi_stage_mutation_and_reconciliation_replay` |
| R-06 | reconciled | reconciled | state tetap | terminal/final | ACCEPT | state resource monotonik | `test_resource_lifecycle_matrix_is_deterministic` |
| R-07 | quarantined | locked | state apa pun | apa pun | REJECT | tidak boleh regress | lifecycle matrix; `test_resource_state_cannot_regress_after_quarantine` |
| R-08 | reconciled | locked | state apa pun | apa pun | REJECT | tidak boleh regress | lifecycle matrix |
| R-09 | reconciled | quarantined | state apa pun | apa pun | REJECT | tidak boleh kembali ke quarantine | lifecycle matrix |
| R-10 | identitas/role/order berubah | berubah | state apa pun | apa pun | REJECT | tuple (repository_key, branch_name, resource_role) harus identik | `test_resource_identity_and_role_cannot_change` |
| R-11 | resource ditambah/dihapus | jumlah berubah | state apa pun | apa pun | REJECT | before_ids harus sama persis dengan after_ids | pemeriksaan source `_validate_resource_transition`; belum ada tes tambah/hapus terpisah |

Sumber aturan: `_validate_resource_transition` baris 256-270. State transition resource independen dari operation state: validator resource hanya memeriksa identitas/role/order dan urutan recovery state, bukan event pemicunya.

## 5. Matriks reachability operation state

| Operation state | Dapat dicapai? | Event/jalur pembentuk | Dapat ditinggalkan? | Jalur keluar | Dapat direkonsiliasi? | Terminal/buntu? | Bukti |
|---|---|---|---|---|---|---|---|
| PENDING | YA | operation_created | YA | lease_acquired, workflow_exception, terminal_result | N/A | state awal | happy path; pre-mutation exception |
| LEASED | YA | lease_acquired | YA | mutation_boundary, workflow_exception, terminal_result | N/A | state kerja | happy path |
| MUTATION_STARTED | YA | mutation_boundary | YA | mutation_boundary berulang, terminal_result, workflow_exception | YA melalui quarantine/reconciliation | state kerja | multi-stage test |
| SUCCEEDED | YA | terminal_result pasca-mutasi | TIDAK | tidak ada event sah | terminal | terminal | happy path |
| FAILED | YA | workflow_exception pra-mutasi atau terminal_result | TIDAK | tidak ada event sah | terminal | terminal | pre-mutation exception |
| CANCELLED | YA menurut aturan | terminal_result dari PENDING/LEASED atau MUTATION_STARTED | TIDAK | tidak ada event sah | terminal | terminal | transisi di source; belum ada test jalur khusus |
| PARTIAL | YA | terminal_result dari MUTATION_STARTED | TIDAK secara event | ALLOWED_TRANSITIONS menyebut RECONCILED/QUARANTINED, tetapi tidak ada event semantik yang menerima before=PARTIAL | tidak | buntu karena kontradiksi | 14-21, 312-325 |
| UNCERTAIN | TIDAK | tidak ada event yang menetapkan after.state=UNCERTAIN | tidak dapat diuji dari stream sah | ALLOWED_TRANSITIONS menyebut RECONCILED/QUARANTINED, tetapi tak ada event pembentuk | belum dapat | state katalog yatim | pencarian seluruh `validate_event_semantics` dan event types |
| QUARANTINED | YA | workflow_exception pasca-mutasi atau terminal_result dari MUTATION_STARTED | YA | terminal_result→RECONCILED | YA | bukan terminal meskipun tercantum dalam `TERMINAL_STATES` | post mutation + multi-stage tests |
| RECONCILED | YA | terminal_result dari QUARANTINED | TIDAK | tidak ada event sah | terminal | terminal | multi-stage test |

**Catatan terminologi penting:** `TERMINAL_STATES` pada source mencantumkan QUARANTINED, tetapi QUARANTINED memiliki jalur keluar ke RECONCILED. Sebaliknya PARTIAL tidak tercantum sebagai terminal, tetapi tidak memiliki event keluar. Konstanta tersebut tidak dipakai oleh `replay_events` untuk memvalidasi terminalitas. Ini memperbesar risiko pembaca mengartikan semantik yang salah.

## 6. Matriks idempotency dan duplicate

| Skenario | operation_id | sequence_no | idempotency_key | Isi envelope | Expected replay | Risiko | Bukti/tes |
|---|---|---:|---|---|---|---|---|
| Event identik diulang dengan sequence yang sama | sama | sama | sama | sama | REJECT pada pemeriksaan sequence sebelum idempotency | pesan error tidak mengidentifikasi duplicate key | `test_duplicate_event_and_sequence_collision_are_rejected` |
| Key sama, payload berbeda dalam stream | sama | sequence baru | sama | berbeda | REJECT | aman dalam satu replay; alasan error idempotency | `test_idempotency_key_reuse_with_changed_envelope_is_rejected` |
| Key sama pada operasi berbeda dalam satu stream | berbeda | berikutnya | sama | apa pun | REJECT pada operation_id drift lebih dahulu | tidak mencapai pemeriksaan key | `test_operation_id_cannot_change_mid_stream` |
| Key sama pada stream/operasi berbeda | berbeda | 1 di masing-masing stream | sama | event berbeda/terpisah | ACCEPT di kedua replay | uniqueness tidak global/durable | `test_idempotency_key_uniqueness_is_stream_local_only` |
| Sequence sama, key berbeda | sama | sama | berbeda | envelope lain | REJECT | ditolak oleh sequence | duplicate matrix test |
| Sequence lompat | sama | lompat | unik | valid | REJECT | menolak stream tidak lengkap | `test_sequence_gap_is_rejected` |
| Dua event terminal berurutan | sama | berurutan | unik | snapshot before kedua harus cocok | REJECT jika terminal pertama tidak menyediakan state before yang sah untuk event kedua | tidak ada append-only terminal event yang dapat mengubah terminal state | source replay + state tests; belum ada test spesifik |
| Timestamp mundur | sama | berurutan | unik | valid | REJECT | menjaga urutan temporal non-regression | `test_timestamp_cannot_move_backwards` |

Implementasi `seen_keys` dibuat lokal di dalam `replay_events`; tidak ada unique index, database constraint, atomic claim, atau lock lintas proses. Maka klaim yang benar hanya **duplicate-key detection per stream replay**, bukan exactly-once atau durable idempotency.

## 7. Daftar temuan

| Finding ID | Severity | Lokasi | Kondisi pemicu | Expected vs actual | Dampak | Rekomendasi | Regression test |
|---|---|---|---|---|---|---|---|
| F-01 | HIGH | `validate_event_semantics` 312-325; workflow_exception 332-336 | pra-mutasi berakhir melalui terminal_result | terminal_result meminta K; exception meminta NS | dua representasi kegagalan pra-mutasi memberi makna remote berbeda | tetapkan satu semantik: bila tidak ada mutation boundary, gunakan NS atau definisikan eksplisit arti K; konsistenkan kedua event | tambahkan dua tes pra-mutasi dengan event berbeda |
| F-02 | HIGH | OPERATION_STATES, ALLOWED_TRANSITIONS 14-21, validate_event_semantics | PARTIAL dibuat setelah mutation | daftar transisi menyatakan PARTIAL dapat keluar; katalog event tidak menerima before=PARTIAL | operasi parsial menjadi dead-end dan tidak bisa direkonsiliasi | putuskan PARTIAL terminal atau intermediate; implementasikan jalur event sesuai keputusan | replay PARTIAL→RECONCILED dan PARTIAL→QUARANTINED sesuai keputusan |
| F-03 | HIGH | OPERATION_STATES dan validate_event_semantics 273-343 | state UNCERTAIN dibutuhkan | state diterima snapshot tetapi tidak pernah dibentuk event | kontrak mengiklankan state yang tidak dapat direplay | definisikan event/semantik pembentuk atau hapus state sebelum schema dibekukan | generated reachability test semua state |
| F-04 | MEDIUM | ALLOWED_TRANSITIONS MUTATION_STARTED; terminal_result 321-323 | terminal_result menyatakan RECONCILED langsung dari MUTATION_STARTED | semantik menerima; replay menolak pada tabel transisi | jalur valid ditolak secara tidak konsisten | selaraskan semantik dan transition table; jangan sekadar menghapus salah satunya tanpa keputusan | tes MUTATION_STARTED→RECONCILED |
| F-05 | MEDIUM | ALLOWED_TRANSITIONS LEASED; terminal_result 314-320 | lease belum melewati mutation boundary | transition table menyebut QUARANTINED; semantik terminal pra-mutasi melarangnya | dead transition mengaburkan kontrak dan audit | hapus transisi atau jelaskan jalur/trigger yang sah | tes seluruh pasangan event-state |
| F-06 | MEDIUM | TERMINAL_STATES 24 dan state transitions | audit terminalitas | QUARANTINED disebut terminal tapi dapat direkonsiliasi; PARTIAL bukan terminal tapi tidak dapat keluar | tooling yang menggunakan konstanta dapat salah menampilkan status | definisikan satu sumber kebenaran terminalitas dan uji konsistensinya | tes invariant terminal states |
| F-07 | HIGH (sebelum durable) | replay_events seen_keys | key dipakai di dua operasi/proses | dua stream terpisah menerima key sama | retry lintas proses dapat menghasilkan operasi duplikat bila adapter tidak menegakkan uniqueness | durable adapter wajib atomic unique constraint pada scope idempotency yang ditetapkan; replay sendiri tidak cukup | integration test adapter kelak |
| F-08 | LOW | replay_events duplicate order | event identik diulang pada sequence sama | ditolak oleh sequence check sebelum duplicate check | diagnosa kurang spesifik, bukan kelemahan acceptance | pertimbangkan klasifikasi error duplicate sequence terpisah | assert error class/code spesifik |
| F-09 | LOW | snapshot_from_dict/envelope_from_dict | schema menerima unknown fields | field tambahan ditolak | strict-forward incompatibility; aman fail-closed tetapi perlu kebijakan versioning | perubahan schema/semantik wajib menaikkan envelope version | version compatibility tests |

## 8. State/event tidak reachable atau buntu

- **UNCERTAIN:** tidak reachable dari event apa pun. Tidak boleh dianggap state operasional yang didukung hanya karena constructor snapshot menerimanya.
- **PARTIAL:** reachable dari terminal_result pasca-mutasi, tetapi tidak ada event yang menerima PARTIAL sebagai before-state. Ini dead-end nyata.
- **MUTATION_STARTED→RECONCILED:** aturan semantik tampak mengizinkan, tetapi global transition table menolak.
- **LEASED→QUARANTINED:** terdaftar global tetapi tidak ada jalur event semantik yang dapat membentuknya secara konsisten.
- **QUARANTINED:** dapat direkonsiliasi; karena itu bukan terminal operasional meskipun `TERMINAL_STATES` menyatakannya terminal.
- **CANCELLED:** aturan memungkinkan state ini, tetapi tes belum membuktikan jalur dari pra-mutasi maupun pasca-mutasi secara end-to-end.

## 9. Matriks coverage tes

Tes baru ditambahkan pada commit `b2dc72c5ff8528c572136d2b2f2837a338effd95`:
- `test_resource_lifecycle_matrix_is_deterministic`: 6 transisi resource diterima dan 3 ditolak.
- `test_duplicate_event_and_sequence_collision_are_rejected`: pengulangan sequence dan collision sequence ditolak.
- `test_idempotency_key_uniqueness_is_stream_local_only`: menunjukkan scope key hanya per stream.

| Aturan | Tes yang ada/ditambahkan | Coverage saat audit | Platform |
|---|---|---|---|
| Happy path PENDING→LEASED→MUTATION_STARTED→SUCCEEDED | `test_happy_path_replays_deterministically` | Ada | CI menunggu commit terbaru |
| Sequence gap / duplicate sequence | `test_sequence_gap_is_rejected`, duplicate matrix test | Ada | CI menunggu |
| Before/current mismatch | `test_before_snapshot_mismatch_is_rejected`, `test_current_state_mismatch_is_read_only_error` | Ada | CI menunggu |
| Key reuse dengan payload berubah | `test_idempotency_key_reuse_with_changed_envelope_is_rejected` | Ada | CI menunggu |
| Key sama lintas stream | `test_idempotency_key_uniqueness_is_stream_local_only` | Ada; membuktikan batas scope | CI menunggu |
| Resource lifecycle monotonic | lifecycle matrix + `test_resource_state_cannot_regress_after_quarantine` | Table-driven deterministic | CI menunggu |
| Resource identity/role/order | `test_resource_identity_and_role_cannot_change`, canonical order test | Ada; add/remove belum test terpisah | CI menunggu |
| Pre/post mutation exception | `test_pre_mutation_exception_is_distinct_from_post_mutation` | Ada | CI menunggu |
| Direct RECONCILED, PARTIAL, UNCERTAIN, CANCELLED | Belum ada tes positif end-to-end | GAP | Belum diverifikasi |
| Version compatibility / unknown fields | serialization round-trip + extra field rejection | Ada untuk schema ketat; belum ada versi masa depan | CI menunggu |

Tes tambahan adalah **table-driven/deterministic generated cases**, bukan property-based testing dengan library khusus.

## 10. Kontrak versioning — keputusan rekomendasi

**Fakta implementasi sekarang**
- `ENVELOPE_VERSION = 4`; `EventEnvelope` menolak versi selain 4.
- Deserializer mengharuskan exact field set; unknown fields ditolak.
- Unknown event type ditolak.
- Canonical JSON: key terurut, separator kompak, `ensure_ascii=False`, `allow_nan=False`; metadata harus JSON-safe.
- Timestamp harus ISO-8601 UTC dengan mikrodetik dan suffix `Z`.
- Canonical parser membandingkan hasil serialisasi ulang dengan string asli.

**Kebijakan yang direkomendasikan sebelum durable storage**
1. Perubahan semantik state/event, penghapusan/penambahan field wajib, atau perubahan aturan canonicalization = envelope major version baru (v5, v6, ...).
2. v4 reader hanya menerima v4. Tidak ada silent downgrade atau reinterpretasi event v5 sebagai v4.
3. Karena exact schema menolak field tambahan, jangan mengklaim forward-compatible minor schema. Bila kelak perlu minor extension, desain extension namespace eksplisit dan aturan ignorable/non-ignorable terlebih dahulu.
4. Patch release boleh memperbaiki bug implementasi tanpa mengubah wire contract. Perubahan yang mengubah accepted/rejected event semantics diperlakukan sebagai perubahan kontrak, bukan patch biasa.
5. Simpan golden canonical fixtures lintas versi dan uji parse/re-serialize byte-for-byte.
6. Sebelum durable adapter: tetapkan scope idempotency key (global, per tenant, atau per operation), unique constraint atomik, retention, replay conflict policy, dan migrasi eksplisit.
7. Jangan menerima downgrade envelope version; migrasi hanya melalui migrator terpisah yang eksplisit, menghasilkan bukti/audit trail, dan tidak menulis ulang sumber historis secara diam-diam.

**Belum terbukti/ belum diimplementasikan:** golden fixture lintas rilis, migrator, durable uniqueness, hash chain, signature/authentication, tamper evidence, key rotation, dan atomic append.

## 11. CI dan bukti

- CI terakhir yang terbukti sebelum tes matriks baru: [Run 48652379593](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48652379593), SUCCESS pada Ubuntu dan Windows.
- Run tersebut menguji kode/tes commit `f4f21b711690f1ec412f90406d8bacb198962baa`: 459 tests; Ubuntu 2 skipped, Windows 0 skipped.
- Commit `93dfd8a88c1f2807df814e6d8f9407d11027027c` menambahkan tiga tes baru.
- CI [Run 48655601132](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48655601132) **SUCCESS** untuk commit tes tersebut: Ubuntu 462 tests (460 passed, 2 skipped); Windows 462/462 passed. Compileall berhasil di kedua OS.
- Ketiga tes baru terlihat dieksekusi dan lulus pada log Ubuntu serta Windows.
- Tes lokal/native desktop tidak dilakukan.

## 12. Keputusan integrasi dan risiko tersisa

- **Tidak diintegrasikan** ke SQLite journal v3 atau workflow produksi.
- Tidak ada migrasi, durable storage, GitHub transport nyata, recovery mutatif, perubahan V8, atau perubahan main.
- Kontrak v4 belum layak dijadikan sumber kebenaran durable sampai F-01 s.d. F-07 diputuskan dan tes positif/negatifnya lengkap.
- Risiko utama bukan hanya replay malformed; state yang sah menurut satu tabel bisa ditolak oleh tabel lain, dan state parsial/uncertain tidak memiliki lifecycle event yang lengkap.

## 13. Checkpoint handoff

- File kode yang berubah: tidak ada.
- File tes yang berubah: `tests/test_recovery_event_v4.py`.
- File laporan: `CHECKPOINT_94_TRANSITION_REACHABILITY_AUDIT.md`.
- Format matriks: `CHECKPOINT_94_AUDIT_FORMAT.md`.
- Branch: `v9-engine-foundation`.
- Commit tes matriks: `93dfd8a88c1f2807df814e6d8f9407d11027027c`.
- CI commit tersebut: belum diverifikasi.
- Next: tetapkan semantik PARTIAL/UNCERTAIN, pra-mutasi terminal outcome, serta direct reconciliation; implementasikan perbaikan secara terpisah dan jalankan Ubuntu/Windows CI sebelum integrasi apa pun.
