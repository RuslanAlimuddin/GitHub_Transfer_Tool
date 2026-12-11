# Checkpoint 111 — read-only storage adapter dan typed result contract

Branch: `v9-engine-foundation`  
Jenis pekerjaan: audit sumber + rancangan kontrak; tidak ada implementasi adapter.

## 1. Tujuan dan batas

Mengaudit rancangan storage adapter read-only yang dapat mengikat manifest, event stream, current snapshot, remote evidence, dan fencing authority dalam satu keputusan yang dapat diaudit. Cakupan khusus: snapshot token/revision, provenance manifest, expected operation ID, freshness evidence, fencing authority, serta precedence saat sumber hilang atau bertentangan.

Tidak mengubah SQLite journal v3, replay API v5, coordinator, workflow, transport GitHub, recovery mutatif, atau mekanisme worker. Tidak mengubah main/V8/golden v4-v5/parser v4.

## 2. Sumber yang diperiksa

Pada branch ini diperiksa:
- `engine_v9/recovery_event_v5.py`: `replay_events(initial, events, current=None, expected_event_count=None)`; replay membatasi ukuran/count, memvalidasi satu stream, dan membandingkan current snapshot berdasarkan nilai. API belum menerima `expected_operation_id`.
- `engine_v9/recovery_journal.py`: SQLite schema v3 berisi `journal_meta`, `operations`, `operation_resources`, dan `operation_events`; event memiliki unique (operation_id, sequence_no) dan (operation_id, idempotency_key). Tidak ditemukan revision counter/store generation yang dapat dijadikan snapshot token lintas pembacaan.
- `engine_v9/concurrency.py`: ownership memakai lease_id, operation_id, owner_token, resource tuple, dan pemeriksaan coordinator in-memory. Tidak ditemukan durable fencing epoch/generation lintas restart.
- `engine_v9/coordinated_workflow.py`: orchestrator mock-only; menulis klaim journal dan mengoordinasikan lease, bukan remote proof.
- Dokumen CP110 dan status/prompt pengendali.

Tidak ditemukan storage adapter lintas-sumber yang sudah mengimplementasikan kontrak CP111. Audit ini tidak menganggap ketiadaan hasil pencarian kode sebagai bukti bahwa seluruh bentuk adapter mustahil ada; kesimpulan dibatasi pada file dan simbol yang diperiksa.

## 3. Temuan faktual vs rancangan

### Fakta sumber saat ini
1. Journal v3 dapat memvalidasi struktur/sequence dan menyimpan metadata operasi/event, tetapi tidak menyediakan revision counter yang dapat mengikat satu set pembacaan lintas tabel menjadi token publik yang dapat dibandingkan antar pemanggilan.
2. SQLite read transaction dapat memberi snapshot konsisten untuk pembacaan dalam transaksi yang sama. Itu belum otomatis mengikat hasil pembacaan ke coordinator in-memory atau remote API.
3. Replay v5 mengikat operation_id hanya secara internal sepanjang stream. Caller belum dapat memasok ID yang wajib cocok.
4. `expected_event_count` hanya kuat bila manifest/count yang dipakai caller berasal dari provenance tepercaya dan revision yang sama.
5. Remote outcome `known` dan resource `reconciled` adalah nilai journal; bukan bukti independen bahwa remote postcondition benar.
6. Lease in-memory tidak memberikan fencing authority durable setelah proses restart atau pergantian owner.

### Rancangan yang direkomendasikan
Adapter masa depan harus mengembalikan satu immutable `ReadSnapshot` yang seluruh bagian lokalnya dibaca dari satu transaksi read-only. Adapter tidak boleh menggabungkan manifest dari transaksi A, event dari transaksi B, dan current snapshot dari transaksi C lalu menyebut hasilnya konsisten.

## 4. Kontrak storage adapter read-only

Bentuk konseptual (bukan API yang diimplementasikan):

- `read_operation_snapshot(expected_operation_id) -> ReadSnapshot | ReadFailure`
- Input `expected_operation_id` wajib dari caller yang memiliki konteks operasi; jangan mengambil ID dari event pertama lalu menganggapnya target yang benar.
- `ReadSnapshot` memuat:
  - `store_identity`: identitas stabil database/journal, bukan sekadar path file.
  - `schema_version` dan `schema_fingerprint`.
  - `snapshot_token`: token opaque untuk satu read transaction/snapshot.
  - `revision`: monotonik dan durable jika storage mendukungnya; jika tidak, nilai harus `UNAVAILABLE`, bukan direkayasa dari timestamp.
  - `operation_id` yang sama dengan input.
  - manifest row, event tuple immutable, current operation snapshot, resource rows, dan source metadata.
  - `manifest_provenance`: store identity, schema, snapshot token/revision, operation ID, expected event count, sequence range, manifest digest, serta metode pembentukan.
  - `event_stream_provenance`: operation ID, sequence min/max, count, digest, dan snapshot token/revision yang sama.
  - `read_started_at` dan `read_completed_at` untuk diagnostik; timestamp bukan pengganti revision.
- Semua row dimaterialisasi sebagai immutable values selama transaksi masih terbuka; iterator/generator dari koneksi tidak boleh keluar dari adapter.
- Adapter hanya SELECT/read. Tidak boleh repair, migrate, append, acquire/release lease, clear quarantine, atau memanggil remote.

### Snapshot token dan revision
- Token harus mengikat identitas store + transaksi/snapshot aktual + revision yang diamati.
- Revision harus naik pada setiap perubahan yang memengaruhi hasil pembacaan: operasi, event, resource, manifest, atau fencing metadata.
- Bila revision belum ada, adapter boleh memberi token transaksi lokal untuk mengikat satu hasil pembacaan, tetapi tidak boleh mengklaim revision durable lintas transaksi.
- Hash konten membantu deteksi perubahan, tetapi bukan bukti bahwa dua query diambil dari snapshot yang sama. Timestamp juga bukan revision.
- Snapshot token tidak boleh digunakan ulang untuk menggabungkan remote evidence yang didapat kemudian tanpa mencatat bahwa evidence berasal dari observasi terpisah.

### Manifest provenance
Manifest harus berasal dari sumber tepercaya yang sama dengan event stream dan current snapshot. Minimal ikatan:
- expected operation ID dari caller;
- store identity + schema version/fingerprint;
- snapshot token/revision;
- expected event count dan sequence range;
- digest canonical atas manifest dan stream;
- generation/commit watermark bila storage memilikinya.

Digest mendeteksi perubahan isi, bukan keaslian. Untuk menghadapi modifikasi database oleh pihak yang dapat menulis file, diperlukan trust boundary terpisah (misalnya signature/MAC yang kuncinya tidak tersimpan bersama database); hal tersebut di luar CP111 dan tidak boleh diasumsikan sudah tersedia.

## 5. Expected operation ID binding

Validasi dilakukan sebelum replay:
1. ID input wajib valid dan nonkosong.
2. Manifest.operation_id harus sama persis dengan input.
3. Semua event.operation_id harus sama persis dengan input.
4. Current snapshot/resource rows harus terikat pada operation ID yang sama.
5. Jika satu sumber menyebut ID berbeda, hasil `CONFLICT` atau `INVALID` sesuai penyebab; jangan memilih ID yang paling sering muncul.
6. Panggil replay hanya setelah data dibaca dan dimaterialisasi; replay harus tetap menerima stream yang tidak dapat memodifikasi storage.

Saran jangka lanjut: tambahkan pure caller validation wrapper terpisah sebelum mempertimbangkan perubahan API replay. CP111 tidak mengubah API v5.

## 6. Evidence freshness dan remote verification

Remote evidence harus terpisah dari journal claim. Kontrak evidence minimum:
- target repository identity kanonis (repository ID bila tersedia, bukan hanya nama tampilan);
- target ref/branch dan observed object/head SHA;
- expected precondition/postcondition yang sedang diverifikasi;
- metode dan sumber observasi;
- observed_at dari sumber remote bila tersedia, fetched_at lokal, verifier identity/version;
- request/correlation ID bila tersedia;
- hasil pemeriksaan dan digest payload bukti;
- freshness policy ID, batas umur, dan toleransi clock skew.

Evidence hanya `FRESH` jika identitas target cocok, bukti cukup untuk postcondition yang diminta, timestamp valid, umur tidak melewati kebijakan, dan tidak ada bukti lebih baru yang bertentangan. Timestamp yang baru saja dicatat lokal tidak membuktikan data remote baru saja diobservasi. Bukti yang tidak memiliki timestamp tepercaya, target binding, atau postcondition yang jelas harus `UNKNOWN`, bukan fresh.

Remote evidence yang fresh tetap hanya membuktikan kondisi pada saat observasi; ia tidak membuktikan kondisi tetap sama selamanya. Operasi baru harus melakukan precondition check sesuai kebutuhan.

## 7. Fencing authority

Fencing tidak boleh didasarkan pada lease expiry atau owner_token acak saja. Kontrak masa depan membutuhkan authority durable yang menerbitkan:
- `authority_id` dan `authority_generation` monotonik;
- resource set kanonis;
- operation_id, owner identity, lease ID;
- lease generation/epoch;
- issued_at/expiry untuk diagnostik dan liveness;
- status revocation/supersession.

Setiap mutation boundary harus memvalidasi token fencing terhadap authority durable secara atomik (compare-and-swap atau ekuivalen). Worker lama dengan epoch lebih rendah wajib ditolak, walaupun proses lamanya masih hidup. Remote API yang tidak mendukung fencing token tidak dapat dijamin menolak stale worker hanya oleh aplikasi lokal; karena itu aplikasi tetap perlu serialization/quarantine dan rekonsiliasi. Jangan mengklaim fencing end-to-end pada layanan remote tanpa dukungan remote.

Current coordinator belum memenuhi kontrak durable tersebut. Lease in-memory hanya bukti ownership lokal selama coordinator hidup.

## 8. Typed result contract

Hasil validator sebaiknya berupa immutable tagged result dengan kategori berikut:

| Type | Arti | Kebijakan aman |
|---|---|---|
| `REMOTE_VERIFIED` | Local snapshot konsisten dan semua remote postcondition yang diwajibkan dibuktikan oleh evidence fresh, target-bound | Boleh menjadi input keputusan lanjutan; bukan izin mutasi otomatis |
| `CONSISTENT_LOCAL` | Manifest/events/current/resources konsisten pada satu snapshot, tetapi remote truth belum diverifikasi | Tetap jangan menganggap remote selesai |
| `UNKNOWN` | Bukti belum cukup, stale, sumber opsional tidak tersedia, revision tidak didukung, atau lease/fencing authority tidak dapat dibuktikan | Pertahankan quarantine; jangan retry/resume otomatis |
| `UNAVAILABLE` | Sumber wajib tidak dapat dibaca atau transaksi snapshot gagal | Gagal tertutup; SAFE_MODE sesuai cakupan |
| `CONFLICT` | Dua sumber yang dapat dibaca memberi fakta berbeda, misalnya current vs replay, manifest count vs stream, atau fencing epoch bertentangan | Prioritaskan karantina dan investigasi; jangan memilih salah satu diam-diam |
| `INVALID` | Data malformed, schema tidak dikenal, signature/digest gagal, operation ID mismatch, duplicate/sequence rusak | Tolak snapshot; SAFE_MODE global jika integritas journal/store diragukan |

Setiap result juga membawa `reason_codes`, `source_statuses`, `snapshot_token` (jika tersedia), `operation_id`, `observed_revision`, `evidence_status`, `fencing_status`, dan `safe_actions`. Hindari string bebas sebagai satu-satunya status mesin. Jangan menyimpan secret atau raw credential dalam diagnostic result.

## 9. Precedence saat sumber hilang atau berkonflik

Urutan adjudikasi bukan pemungutan suara:
1. **INVALID** jika struktur, schema, binding, atau integrity check gagal.
2. **CONFLICT** jika dua sumber yang valid dan terbaca saling bertentangan.
3. **UNAVAILABLE** jika sumber wajib tidak dapat dibaca sehingga konsistensi tidak bisa ditentukan.
4. **UNKNOWN** jika sumber terbaca tetapi bukti/freshness/fencing tidak cukup; termasuk sumber remote opsional tidak tersedia.
5. **CONSISTENT_LOCAL** jika seluruh sumber lokal wajib konsisten pada snapshot yang sama, tetapi remote belum verified.
6. **REMOTE_VERIFIED** hanya jika syarat CONSISTENT_LOCAL terpenuhi dan semua evidence remote wajib fresh serta cocok.

Catatan: precedence di atas menentukan label hasil utama. Untuk tindakan keselamatan, setiap status selain REMOTE_VERIFIED tetap tidak mengizinkan mutasi/resume otomatis. Bahkan REMOTE_VERIFIED tidak mengotorisasi mutasi baru tanpa precondition/fencing check pada saat mutasi.

Contoh:
- Manifest hilang: UNAVAILABLE bila manifest wajib; UNKNOWN hanya bila kontrak eksplisit menyatakan manifest tidak diwajibkan untuk jenis operasi tersebut.
- Manifest count berbeda dari stream count: CONFLICT jika manifest valid tetapi tidak cocok; INVALID jika manifest malformed/tampered.
- Event stream terpotong terhadap count: CONFLICT atau INVALID sesuai provenance; jangan klasifikasikan sebagai operasi aman yang belum selesai.
- Current snapshot tidak sama dengan replay: CONFLICT.
- Journal sehat, remote API timeout: CONSISTENT_LOCAL hanya bila remote evidence memang tidak diwajibkan; selain itu UNAVAILABLE untuk sumber wajib, atau UNKNOWN bila observasi remote opsional.
- Evidence stale: UNKNOWN.
- Fencing authority tidak tersedia: UNKNOWN untuk audit status lease; UNAVAILABLE jika authority merupakan dependency wajib bagi operasi.
- Epoch authority lebih rendah/lease owner berbeda: CONFLICT dan quarantine.
- Coordinator memory kosong setelah restart sementara journal unresolved: tidak membuktikan resource bebas; UNKNOWN/CONFLICT dan quarantine sampai rekonsiliasi.

## 10. Matriks acceptance test yang direkomendasikan

| ID | Skenario | Hasil wajib | Efek samping yang dilarang |
|---|---|---|---|
| SA-01 | Semua tabel lokal dibaca dalam satu transaksi | Satu snapshot_token konsisten | Query terpisah lintas transaksi |
| SA-02 | Revision durable tidak tersedia | revision=UNAVAILABLE; hasil tidak naik menjadi verified | Membuat revision dari timestamp |
| SA-03 | Revision berubah di tengah dua pembacaan | Token/revision berbeda; jangan gabungkan | Silent merge |
| SA-04 | Caller operation ID cocok di semua sumber | Lanjut validasi | Mengganti ID input dengan ID event |
| SA-05 | Manifest operation ID berbeda | INVALID/CONFLICT | Replay dianggap valid untuk target |
| SA-06 | Satu event memiliki operation ID berbeda | INVALID | Mengabaikan event asing |
| SA-07 | Manifest count sama dengan stream dan provenance cocok | Count diterima | Menganggap count membuktikan keaslian |
| SA-08 | Manifest count mismatch | CONFLICT/INVALID | Mengabaikan manifest |
| SA-09 | Current snapshot berbeda dari replay | CONFLICT | Memilih current atau replay diam-diam |
| SA-10 | Event iterable melempar exception saat materialisasi | UNAVAILABLE/INVALID sesuai sumber | Memanggil retry/mutasi |
| SA-11 | Adapter mencoba menulis | Tes gagal; read-only boundary dilanggar | INSERT/UPDATE/DELETE/migration |
| SA-12 | Event list dibaca di luar transaction lalu current di dalam transaction | Ditolak sebagai mixed snapshot | Label CONSISTENT_LOCAL |
| SA-13 | Evidence cocok, fresh, target-bound, postcondition cukup | Evidence FRESH | Menganggap bukti berlaku selamanya |
| SA-14 | Evidence melewati TTL atau clock skew limit | UNKNOWN | REMOTE_VERIFIED |
| SA-15 | Evidence target repository/ref salah | CONFLICT/INVALID | Menggunakan evidence lintas target |
| SA-16 | Evidence timestamp lokal baru tetapi remote observation lama | UNKNOWN/stale | Menilai freshness dari fetched_at saja |
| SA-17 | Fencing epoch valid dan terbaru | Fencing VALID pada revision authority yang dibaca | Menganggap valid selamanya |
| SA-18 | Worker dengan epoch lama mencoba boundary | CONFLICT/REJECTED | Mutasi diteruskan |
| SA-19 | Fencing authority tidak tersedia | UNKNOWN/UNAVAILABLE sesuai wajibnya | Menganggap lease expired berarti aman |
| SA-20 | Coordinator kosong setelah restart, journal unresolved | UNKNOWN/CONFLICT; quarantine | Resource otomatis bebas |
| SA-21 | Journal corrupt/schema unknown | INVALID + SAFE_MODE | Fallback ke status default |
| SA-22 | Remote API timeout sementara local snapshot valid | CONSISTENT_LOCAL atau UNAVAILABLE/UNKNOWN sesuai dependency | REMOTE_VERIFIED |
| SA-23 | Sumber wajib hilang | UNAVAILABLE | Mengisi nilai default yang tampak valid |
| SA-24 | Dua sumber valid berkonflik | CONFLICT | Majority vote atau last-write-wins tanpa aturan |
| SA-25 | Result serialized lalu dibaca ulang | Type/reason/source provenance tetap utuh | Hilangnya reason code |
| SA-26 | Audit dijalankan berulang | Hasil identik untuk snapshot dan policy sama | Append event, release lease, clear quarantine |

## 11. Kriteria penerimaan desain

Desain baru dapat dipertimbangkan untuk implementasi terisolasi jika:
- seluruh local rows berasal dari satu read transaction/snapshot;
- operation ID caller menjadi binding eksplisit;
- manifest dan stream terikat ke provenance/revision yang sama;
- adapter menghasilkan immutable materialized data;
- source availability dan conflict menghasilkan typed result, bukan fallback default;
- remote evidence memuat target, postcondition, provenance, dan freshness policy;
- fencing authority durable dan stale epoch ditolak di mutation boundary;
- semua kegagalan fail-closed dan tidak mengubah storage/coordinator;
- acceptance matrix SA-01..SA-26 diotomasi sebelum integrasi.

## 12. Kesimpulan CP111

**Status: rancangan kontrak terdefinisi; implementasi belum layak dimulai.**

Kesenjangan mendasar saat ini adalah belum adanya revision/token durable di journal v3, belum adanya caller expected-operation binding wrapper, belum adanya remote evidence provenance terstruktur, dan belum adanya durable fencing authority. Tidak satu pun boleh disimulasikan dengan timestamp, hash konten saja, journal state, atau in-memory lease.

Tidak ada source/test code yang diubah. Tidak ada tes atau CI dijalankan. Tidak ada perubahan SQLite journal v3, replay API v5, workflow produksi, main, V8, golden v4/v5, parser v4, transport nyata, recovery mutatif, auto-retry, atau force-kill worker.
