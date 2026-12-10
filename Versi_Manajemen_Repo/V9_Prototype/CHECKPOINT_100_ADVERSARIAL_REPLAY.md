# Checkpoint 100 — audit adversarial replay v5

## 1. Ringkasan keputusan

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Fokus: replay in-memory v5, read-only.
- Model event/snapshot v5 sekarang harus berupa instance konkret dari kelas kontrak v5; subclass yang dapat mengganti equality ditolak sebelum dipakai dalam perbandingan.
- Iterable one-shot/non-repeatable tetap didukung dan hanya diminta satu kali melalui `iter()`.
- Mismatch current snapshot tetap menghasilkan `EventContractError` tanpa mutasi.
- Tidak ada perubahan source v4, SQLite v3, workflow produksi, V8, atau main.

## 2. Matriks audit

| Area | Risiko yang diuji | Perlakuan |
|---|---|---|
| Iterable non-repeatable | Pemanggilan iter berulang dapat gagal/berubah | Satu kali `iter()`; stream one-shot diterima |
| Iterator normal | EOF normal pada prefix valid | Diterima; bukan bukti truncation tanpa manifest |
| Generator exception | Sumber berhenti karena exception | Fail-closed sebagai stream terpotong |
| Current snapshot | Snapshot eksternal tidak sama | Ditolak read-only; tidak diperbaiki |
| Equality subclass | Override equality dapat menjalankan kode tak terduga | Subclass model v5 ditolak |
| Sequence integer ekstrem | Integer jauh di luar rentang normal | Ditolak melalui sequence mismatch; tidak dikonversi ke string |
| Timestamp | Bentuk bukan UTC kanonis | Ditolak saat envelope dibentuk |
| Resource subclass | Override perilaku model resource | Ditolak; resource harus kelas konkret v5 |

## 3. Perubahan implementasi

Pada `engine_v9/recovery_event_v5.py`:
- Pemeriksaan `OperationSnapshot.resources` mensyaratkan `ResourceSnapshot` konkret, bukan subclass.
- Field `before` dan `after` pada envelope mensyaratkan `OperationSnapshot` konkret.
- `replay_events()` mensyaratkan initial/current snapshot dan event sebagai tipe konkret v5.
- Pemeriksaan ini mencegah equality override subclass dijalankan di dalam replay.

Ini adalah hardening batas tipe kontrak, bukan sandbox untuk Python iterable. Pemanggilan `iter()` dan `next()` tetap mengeksekusi kode iterable yang diberikan pemanggil. Karena itu sumber iterable harus dipercaya dan bebas side effect berbahaya; replay tidak dapat menghilangkan efek samping milik generator eksternal.

## 4. Tes deterministik

Enam tes baru:
1. Iterable one-shot yang menolak pemanggilan `iter()` kedua tetap dapat direplay.
2. Current snapshot subclass dengan equality berbahaya ditolak sebelum equality dipanggil.
3. Event subclass dengan equality berbahaya ditolak.
4. Initial snapshot subclass ditolak.
5. Sequence integer sangat besar ditolak sebagai sequence mismatch.
6. Current mismatch memastikan snapshot awal dan event tidak berubah.

Jumlah suite yang diharapkan: 524 (518 baseline + 6). Angka ini baru menjadi hasil terverifikasi setelah CI selesai.

## 5. Matriks status CI

| Platform | Compileall | Tes | Status |
|---|---|---:|---|
| Ubuntu | Menunggu workflow | Menunggu | Pending |
| Windows | Menunggu workflow | Menunggu | Pending |

CI harus dijalankan pada commit source+test final. Jangan menganggap lulus sebelum run dan log kedua job diperiksa.

## 6. Kompleksitas dan batas memori

Checkpoint 99 tetap berlaku:
- Maksimum 4096 event.
- Maksimum 16 MiB canonical UTF-8 bytes.
- Maksimum 64 KiB per envelope.
- Set idempotency menyimpan paling banyak 4096 key; ukuran memori O(N), bukan O(N²).
- Sequence dan timestamp diproses satu kali per event; expected total O(N+B), ditambah paling banyak 32 resource per event.

Belum dilakukan pengukuran RSS lintas platform yang dapat dianggap benchmark produksi. Batas event/byte merupakan pagar input, bukan klaim angka konsumsi memori absolut; overhead objek Python, set, allocator, dan iterable sumber bervariasi menurut runtime.

## 7. Batas dan risiko tersisa

- Generator Python tetap kode pemanggil dan dapat melakukan side effect saat diiterasi; kontrak hanya menjamin replay tidak menulis atau memperbaiki sumber.
- Tanpa `expected_event_count` tepercaya, EOF normal tidak membuktikan kelengkapan historis.
- Batas agregat berlaku per pemanggilan replay, bukan lintas banyak pemanggilan.
- Belum ada durable adapter, transaksi atomik, uniqueness lintas proses, autentikasi, atau anti-tamper.
- Golden v4/v5 tetap menjadi regression gate; source v4 tidak disentuh.

## 8. Keputusan

**Tetap isolasi.** Replay v5 tetap pure/read-only pada model data v5 konkret. Tidak ada integrasi ke SQLite journal v3 atau workflow produksi. Tidak ada transport GitHub nyata, recovery mutatif, atau force-kill worker.

## 9. Checkpoint berikutnya

Setelah CI hijau, lanjut audit canonical parser dan replay interoperability:
- duplicate JSON keys dan perilaku parser terhadap key duplikat;
- batas integer/angka JSON dan penolakan konstanta non-standard;
- canonical round-trip untuk Unicode, surrogate, dan escape;
- perbandingan replay hasil stream yang sama dari list, tuple, dan generator;
- tetap menjaga v4 golden bytes tidak berubah dan v5 read-only.
