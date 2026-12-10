# Checkpoint 99 — batas stream replay dan fail-closed

## 1. Ringkasan keputusan

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Kandidat: event journal v5, tetap terisolasi.
- Replay dibatasi maksimum **4096 event** dan **16 MiB (16 × 1024 × 1024) canonical UTF-8 bytes** per pemanggilan.
- Pemeriksaan idempotency stream-local memakai `set[str]`, bukan menyimpan canonical envelope untuk setiap key.
- Parameter opsional `expected_event_count` memungkinkan pemanggil memverifikasi kelengkapan stream berdasarkan manifest/snapshot sumber.
- Iterator yang melempar exception sebelum EOF ditolak sebagai stream terpotong.
- Replay tetap murni/read-only. Tidak ada penulisan, repair, I/O, atau side effect pemulihan.

## 2. Batas dan perilaku

| Batas | Nilai | Perilaku |
|---|---:|---|
| Event per replay | 4096 | Event ke-4097 ditolak |
| Total canonical UTF-8 bytes | 16 MiB | Event yang membuat total melampaui batas ditolak |
| Event tunggal | 64 KiB | Tetap mengikuti batas envelope Checkpoint 98 |
| Resource per snapshot | 32 | Tetap mengikuti Checkpoint 98 |
| Kedalaman JSON parser | 16 | Tetap mengikuti Checkpoint 98 |

Batas byte dijumlahkan dari representasi canonical setiap envelope. Akumulasi menggunakan pemeriksaan sisa kapasitas sebelum menambah total, sehingga tidak perlu menampung salinan seluruh stream.

Untuk mendeteksi event berlebih, iterator perlu dibaca satu elemen setelah batas maksimum untuk membuktikan bahwa stream benar-benar berakhir tepat pada batas. Elemen look-ahead tersebut tidak diproses dan replay langsung gagal. Karena iterable Python bisa memiliki efek samping saat diiterasi, pemanggil tetap harus memberikan iterable yang aman dibaca dan sebaiknya menyediakan manifest jumlah event.

## 3. Truncation dan fail-closed

Terdapat tiga bentuk deteksi:

1. **Sequence gap / salah urut:** nomor urut harus persis `1..N`; gap, duplikasi nomor, atau urutan salah ditolak.
2. **Iterator gagal:** exception selain `StopIteration` yang keluar sebelum EOF dibungkus menjadi `EventContractError` dengan penanda stream terpotong.
3. **Manifest jumlah event:** jika `expected_event_count` diberikan, jumlah aktual harus sama persis. Jumlah kurang atau lebih ditolak. Nilai manifest harus integer positif dan tidak boleh melampaui batas 4096.

Penting: EOF normal setelah prefix yang valid **tidak dapat dengan sendirinya membuktikan truncation**, sebab prefix itu bisa merupakan stream operasi yang memang masih berlangsung. Karena itu, jika sumber memiliki jumlah event yang diketahui, pemanggil harus mengirim `expected_event_count`. Jika jumlah tidak tersedia, replay hanya dapat menjamin konsistensi prefix yang diterima, bukan kelengkapan historisnya.

Parameter `current` tetap membandingkan snapshot hasil replay dengan snapshot eksternal secara read-only; ia tidak memperbaiki atau mengubah sumber.

## 4. Kompleksitas dan memori

Untuk N event, B total canonical bytes, dan paling banyak R=32 resource per snapshot:

- Sequence check: O(1) per event.
- Timestamp parse/monotonicity: O(1) operasi per event (ukuran timestamp dibatasi format tetap).
- Idempotency uniqueness: expected O(1) lookup/insert per event dengan set; total expected O(N).
- Canonical serialization dan byte counting: O(B) total, dengan envelope individual dibatasi 64 KiB.
- Resource identity/transition checks: O(R) per event, dengan R dibatasi 32.
- Total expected time: O(N + B), dengan faktor resource kecil dan tetap.
- Auxiliary memory: O(N) untuk set idempotency keys dan O(1) untuk accumulator/snapshot berjalan; event input tetap dimiliki iterable pemanggil.

Hash set memberikan kompleksitas expected, bukan worst-case matematis absolut. Tidak ada sorting seluruh stream atau pencarian linear per idempotency key.

## 5. Tes deterministik

Enam tes baru ditambahkan:
1. Tepat pada batas event count diterima; satu event di atas batas ditolak.
2. Tepat pada batas total canonical bytes diterima; satu byte di atas batas ditolak.
3. `expected_event_count` yang cocok diterima dan jumlah aktual kurang ditolak sebagai truncation.
4. Generator yang melempar exception sebelum EOF ditolak fail-closed.
5. Manifest event count di atas batas ditolak sebelum replay.
6. Manifest noninteger, boolean, nol, atau negatif ditolak.

Batas tepat diuji dengan `unittest.mock.patch` pada konstanta supaya fixture kecil dan deterministik; pengujian tidak perlu membuat ribuan event atau mengalokasikan 16 MiB.

## 6. Bukti CI

GitHub Actions Run [48664293043](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48664293043) **SUCCESS** untuk source/test commit `05d06072d26fd23d32bfe4a8665d796c0c5d9fc7`.

- Ubuntu: 518 tests, `OK (skipped=2)`; compileall sukses.
- Windows: 518 tests, `OK` (0 skipped); compileall sukses.
- Kedua job dan workflow selesai dengan conclusion `success`.

Run awal untuk perubahan replay gagal di tahap compileall karena typo sintaks pada anotasi tipe iterable. Typo diperbaiki pada commit source yang diuji oleh Run 48664293043. Run berikutnya ini menjadi bukti CI yang dipakai untuk checkpoint.

## 7. Batas dan risiko tersisa

- Deteksi truncation yang definitif memerlukan `expected_event_count` dari manifest/sumber tepercaya; tanpa itu EOF normal hanya menandakan akhir iterable yang diberikan.
- Pemeriksaan batas event count menggunakan satu elemen look-ahead ketika iterable tepat mencapai batas; jangan gunakan iterable yang menjalankan operasi mutatif saat diiterasi.
- Set idempotency menyimpan key hingga 4096 item; ini bounded tetapi tetap memakai memori proporsional terhadap jumlah event.
- Belum ada batas total bytes lintas beberapa panggilan replay, atau mekanisme paging adapter; adapter masa depan harus membagi stream dengan manifest dan batas yang eksplisit.
- Belum ada durable append, uniqueness lintas proses, transaksi atomik, autentikasi, atau bukti anti-tamper.
- Replay belum terintegrasi ke SQLite journal v3 atau workflow produksi.

## 8. Keputusan integrasi dan keselamatan

**Tetap isolasi.** v5 masih kandidat kontrak in-memory/read-only. Source v4 tidak diubah. Tidak ada perubahan SQLite v3, V8, `main`, transport GitHub nyata, recovery mutatif, atau force-kill worker.

## 9. Checkpoint berikutnya

Lanjutkan audit adversarial pada validasi envelope dan replay:
- uji iterable non-repeatable, iterator yang berhenti normal, generator yang error, serta current snapshot mismatch;
- pastikan exception dari equality/iterasi objek tak tepercaya tidak membuat replay melakukan side effect;
- audit validasi canonical timestamp dan nilai sequence ekstrem;
- evaluasi batas memori aktual untuk 4096 idempotency keys dan 16 MiB stream;
- pertahankan golden compatibility v4/v5, replay read-only, dan seluruh larangan integrasi.
