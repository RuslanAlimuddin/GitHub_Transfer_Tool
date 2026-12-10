# Checkpoint 98 — batas envelope dan ketahanan parser JSON v5

## 1. Keputusan dan batas ruang lingkup

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Kandidat yang diaudit: `engine_v9/recovery_event_v5.py`
- Tes: `tests/test_recovery_event_v5.py`
- Source/kontrak v4 tidak diubah.
- Tidak ada perubahan SQLite journal v3, database, workflow produksi, V8, branch `main`, transport GitHub nyata, recovery mutatif, atau force-kill worker.

Checkpoint 97 membatasi metadata. Checkpoint 98 melengkapi batas pada field envelope lain dan input parser.

## 2. Batas field envelope v5

Semua batas panjang teks berikut dihitung dalam karakter Unicode. Field teks juga wajib dapat dienkode sebagai UTF-8 ketat; lone surrogate ditolak.

| Field | Batas |
|---|---:|
| `operation_id` | 256 karakter |
| `idempotency_key` | 256 karakter |
| `stage` | 128 karakter |
| `last_stage` | 128 karakter |
| `repository_key` | 256 karakter |
| `branch_name` | 256 karakter |
| `resource_role` | 16 karakter dan harus salah satu role yang dikenal |
| `created_at_utc` | format kanonis tetap, 27 karakter: `YYYY-MM-DDTHH:MM:SS.ffffffZ` |
| Resource per snapshot/operasi | maksimum 32 |
| Metadata canonical UTF-8 | 4096 bytes (aturan Checkpoint 97) |
| Seluruh canonical envelope UTF-8 | 65536 bytes |

Ukuran canonical envelope mencakup kedua snapshot, semua resource, metadata, nama key JSON, tanda kutip, escaping, dan encoding UTF-8. Batas diterapkan pada konstruksi `EventEnvelope`, sehingga envelope in-memory juga tidak dapat melampaui batas.

## 3. Ketahanan parser

`parse_canonical_envelope()` sekarang melakukan pemeriksaan berurutan:

1. Pastikan input berupa string.
2. Encode secara strict UTF-8 dan tolak lone surrogate.
3. Tolak payload yang melebihi 65536 bytes sebelum memanggil `json.loads`.
4. Scan kedalaman struktur JSON dengan state string/escape, sehingga tanda kurung kurawal atau siku di dalam string tidak dihitung sebagai nesting.
5. Tolak nesting lebih dari 16.
6. Jalankan `json.loads`, konversi error parser/recursion menjadi `EventContractError`.
7. Jalankan validasi schema envelope dan batas field.
8. Bandingkan ulang canonical serialization dengan input; format nonkanonis tetap ditolak.

Batas nesting 16 merupakan guard defensif parser, bukan target bentuk envelope normal. Envelope valid v5 jauh lebih dangkal.

## 4. Tes deterministik

Enam tes baru ditambahkan; baseline 506 menjadi 512:

1. Batas karakter dan UTF-8 untuk ID, stage, last_stage, repository key, dan branch name.
2. Jumlah resource di atas 32 ditolak.
3. Envelope yang canonical UTF-8 bytes-nya melebihi 65536 ditolak.
4. Payload lebih besar dari batas ditolak sebelum JSON decode.
5. Nesting berlebih ditolak; tanda kutip, backslash, kurung siku, dan kurung kurawal di dalam string tetap diparse benar.
6. Lone surrogate hasil decoding JSON ditolak dan JSON malformed tetap menghasilkan error kontrak.

Golden canonical v4/v5, tes round-trip, dan tes reader silang tetap ada. Source v4 tidak disentuh.

## 5. Bukti CI

GitHub Actions Run [48661459490](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48661459490) **SUCCESS** untuk source/test commit `6aa99295ccaf19c7ab039f8a8d2fa750c4292995`.

- Ubuntu: 512 tests, `OK (skipped=2)`; compileall sukses.
- Windows: 512 tests, `OK` (0 skipped); compileall sukses.
- Kedua job dan keseluruhan workflow berstatus completed/success.
- Run ini menguji kode dan tes pada commit di atas. Commit dokumentasi checkpoint setelahnya tidak mengubah source atau tes.

Satu run pengembangan sebelumnya gagal karena beberapa test case baru memiliki asumsi yang salah tentang urutan resource, teks surrogate, dan pesan validasi stage. Kasus-kasus itu diperbaiki; bukti kelulusan yang dipakai untuk keputusan checkpoint ini adalah Run 48661459490, bukan run gagal tersebut.

## 6. Temuan dan batas yang tersisa

**Ditutup pada checkpoint ini**
- Field non-metadata memiliki batas eksplisit.
- Envelope individual memiliki batas ukuran canonical.
- Parser menolak payload besar dan nesting berlebih sebelum deserialisasi penuh.
- Encoding UTF-8 ketat ditegakkan untuk field teks dan payload parser.
- Kompatibilitas golden v4/v5 tetap diuji.

**Belum ditutup**
- Belum ada batas agregat untuk jumlah event atau total bytes seluruh stream yang diberikan ke `replay_events()`. Adapter masa depan harus melakukan paging/chunking dan menetapkan batas stream sebelum replay.
- Belum ada penyimpanan durable, uniqueness lintas proses, atomic append, hash chain, signature, atau autentikasi.
- Batas ini adalah kontrak v5 yang dipilih untuk aplikasi, bukan hasil pengukuran terhadap semua kemungkinan nama branch/repository eksternal. Jika kebutuhan nyata lebih besar, perubahan harus eksplisit dan disertai tes serta kebijakan versioning.
- Belum ada pengujian manual desktop/native Windows; Windows CI hanya memverifikasi tes otomatis.

## 7. Keputusan integrasi

**Tetap isolasi.** Event journal v5 belum boleh dihubungkan ke SQLite journal v3 atau workflow produksi. Tidak ada migrator/adapter pada checkpoint ini. Kontrak v4, V8, dan `main` tetap tidak berubah.

## 8. Checkpoint berikutnya

Lanjutkan audit replay stream-level resource bounds dan biaya komputasi:
- tentukan batas maksimum event per replay dan total canonical bytes per stream;
- pastikan validasi sequence/idempotency/timestamp tidak tumbuh kuadratik;
- tetapkan perilaku fail-closed untuk generator/iterable yang menghasilkan event berlebihan;
- tambahkan tes deterministik untuk batas tepat, satu di atas batas, dan stream terpotong;
- pertahankan replay read-only, kompatibilitas golden v4/v5, dan larangan integrasi produksi.

Jangan mengubah v4, SQLite v3, V8, `main`, transport GitHub nyata, recovery mutatif, atau force-kill worker.
