# Checkpoint 103 — adversarial canonical JSON dan differential schema v4/v5

## Ringkasan

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Source commit terakhir: `19886227ec6e3d8c85708434b74bf5db3641f538`
- Test commit terakhir: `903b09aa22abdc4aced867152b2d8748900cce84`
- CI: [Run 48703571539](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48703571539) — SUCCESS, Ubuntu + Windows.
- Test suite: 543 tes pada masing-masing OS; Ubuntu 2 skipped, Windows 0 skipped.
- `compileall`: sukses pada kedua OS.
- Source v4 dan golden bytes v4 tidak diubah.

## Matriks audit

| Area | Hasil pemeriksaan | Status |
|---|---|---|
| Batas nesting v5 | Scanner membatasi depth maksimum 16 sebelum `json.loads`; depth tepat 16 diterima, 17 ditolak | Diperkuat |
| String/escape JSON | Escape tidak dikenal, kontrol literal, string/escape tidak selesai ditolak; valid escaped quote/backslash tetap diterima | Diperkuat |
| Delimiter | Penutup tanpa pasangan dan delimiter tidak seimbang ditolak scanner; pasangan jenis delimiter yang salah tetap ditolak parser JSON standar | Diperkuat |
| Integer sequence | `sequence_no` wajib integer tepat dalam rentang 1–4096 | Diperkuat |
| expected_event_count | Wajib integer tepat, positif, dan tidak melampaui batas replay | Diperkuat |
| Unknown fields | Envelope, snapshot, dan resource v5 menggunakan pemeriksaan exact-key set; field ekstra maupun hilang ditolak | Lulus |
| Duplicate keys | v5 memakai `object_pairs_hook` untuk setiap object; duplicate key ditolak | Lulus |
| Nonstandard constants | NaN/Infinity ditolak | Lulus |
| Ukuran envelope | Batas canonical UTF-8 64 KiB dipertahankan | Lulus |
| Golden v4 | Fixture literal canonical v4 masih cocok byte-for-byte | Lulus |
| Golden v5 | Fixture literal canonical v5 masih cocok byte-for-byte | Lulus |
| Parser differential | v4 menolak envelope v5 dan v5 menolak envelope v4 | Lulus |
| Isolasi v4 | `recovery_event_v4.py` tidak diubah | Terjaga |

## Perubahan source

### 1. Batas angka sequence
- Tambah `MAX_SEQUENCE_NO = MAX_REPLAY_EVENTS` (4096).
- `EventEnvelope.sequence_no` sekarang harus `type(value) is int` dan 1 sampai 4096.
- Ini menyelaraskan rentang satu envelope dengan maksimum event yang dapat direplay; angka ekstrem ditolak saat pembentukan envelope, sebelum replay melakukan perbandingan sequence.

### 2. expected_event_count
- Validasi disederhanakan menjadi tipe tepat integer, bukan bool atau subclass int.
- Tetap harus positif dan tidak melebihi `MAX_REPLAY_EVENTS`.

### 3. JSON nesting scanner
- Escape whitelist diperbaiki agar scanner mengenali satu karakter backslash JSON, bukan dua.
- Escape tidak dikenal ditolak.
- Kontrol literal U+0000–U+001F di dalam string ditolak sebelum decoder.
- String/escape yang tidak selesai, penutup delimiter tanpa pasangan, dan nesting tidak seimbang ditolak.
- Decoder JSON tetap menjadi otoritas untuk grammar lengkap, termasuk validitas empat digit setelah escape `\u` dan kecocokan jenis `[]`/ `{}`.

## Differential schema v4/v5

| Kontrak | v4 | v5 |
|---|---|---|
| Envelope version | 4 | 5 |
| Exact required envelope keys | Ya | Ya |
| Exact snapshot/resource keys | Ya | Ya |
| Metadata | JSON values dengan validasi generik | Flat string-only, event-specific keys, bounded |
| Duplicate object keys | Ditolak secara efektif oleh canonical round-trip mismatch | Ditolak langsung oleh object_pairs_hook |
| Nesting / payload bound | Tidak memiliki batas CP103 | Depth 16, envelope 64 KiB |
| Text limits | Validasi dasar | Batas field dan UTF-8 strict |
| Sequence type/range | Integer positif dengan batas lebih longgar | Exact int 1–4096 |
| Parser version isolation | Menolak v5 | Menolak v4 |

Perbedaan tersebut merupakan perubahan kontrak kandidat v5 yang disengaja. Tidak dilakukan upaya membuat parser v4 menerima fitur v5 atau sebaliknya. v4 tetap kompatibilitas historis yang tidak dimodifikasi.

## Tes CP103 yang ditambahkan

1. Batas atas sequence ditolak pada constructor dan parser.
2. `expected_event_count` menolak subclass integer.
3. Escape malformed dan karakter kontrol literal ditolak.
4. Delimiter tidak seimbang ditolak sebelum decode.
5. Nesting tepat pada batas diterima scanner; satu tingkat di atas ditolak.

Tes terdahulu tetap mencakup unknown fields, duplicate keys, NaN/Infinity, oversized integer parsing, malformed JSON, golden bytes, cross-version parser rejection, serta escaped quote/backslash.

## Riwayat CI yang transparan

- Run `48703469352` gagal: scanner awal salah menghitung backslash, dan tes lama untuk sequence ekstrem masih mengharapkan kegagalan saat replay, padahal kontrak baru menolaknya saat envelope dibuat.
- Perbaikan scanner dan penyesuaian tes dilakukan, bukan menyembunyikan run gagal.
- Run final `48703571539` pada commit `903b09a...` SUCCESS:
  - Ubuntu: compileall sukses; 543 tests; 2 skipped; OK.
  - Windows: compileall sukses; 543 tests; 0 skipped; OK.
- Kedua job dan log masing-masing sudah diperiksa.

## Batas dan keputusan

- Tidak mengubah `recovery_event_v4.py`, SQLite journal v3, workflow produksi, `main`, V8, transport GitHub nyata, recovery mutatif, maupun worker force-kill.
- Tidak ada migrasi, adapter durable, signature, hash chain, atau anti-tamper.
- Replay tetap read-only.
- Kandidat v5 tetap terisolasi.

**Keputusan:** pertahankan kontrak v5 sebagai kandidat terisolasi. Audit canonical parser dasar dan differential version selesai untuk ruang lingkup CP103; jangan integrasikan ke SQLite v3/produksi sebelum audit persistence, crash consistency, dan threat model tersendiri.

## Handoff berikutnya — Checkpoint 104

Lanjutkan dengan audit boundary dan semantic differential yang lebih dalam: apakah exact-key checks konsisten untuk semua nested structures; metadata key/value edge cases; integer parser limit lintas versi Python; canonical round-trip untuk semua escape JSON; dan property/fuzz-style deterministic corpus tanpa dependency eksternal. Pertahankan golden v4 bytes dan cross-version rejection. Jangan mengubah source v4 atau batas isolasi lainnya.
