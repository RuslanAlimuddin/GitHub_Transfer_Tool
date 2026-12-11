# Checkpoint 105 — Canonical Timestamp & Semantic Event Audit

Tanggal: 2026-12-11  
Branch: `v9-engine-foundation`  
Status: **SELESAI — CI Ubuntu dan Windows terverifikasi**

## Ringkasan

CP105 mengaudit timestamp kanonis, urutan waktu, semantic event constraints, dan round-trip semua jenis event v5.

Perubahan source hanya pada canonical timestamp formatter:
- Sebelumnya `_canonical_timestamp` membandingkan input dengan `datetime.strftime("%Y-%m-%dT%H:%M:%S.%fZ")`.
- `strftime("%Y")` tidak menjamin zero-padding tahun di bawah 1000 secara identik di semua platform.
- Sekarang parser membandingkan dengan `datetime.isoformat(timespec="microseconds").replace("+00:00", "Z")`, yang menghasilkan representasi tahun empat digit secara konsisten.
- Timestamp tetap harus UTC dengan akhiran `Z`, tepat enam digit mikrodetik, dan bentuk canonical.

Tidak ada perubahan pada source parser v4.

## Matriks audit

| Area | ACCEPT | REJECT | Hasil |
|---|---|---|---|
| Tahun minimum | `0001` | `0000` | Lulus |
| Tahun maksimum | `9999` | di luar rentang datetime | Lulus |
| Tahun kabisat | 2000-02-29 | 1900-02-29 | Lulus |
| Tanggal kalender | tanggal valid | 2024-02-30 | Lulus |
| Leap-second | — | detik `60` | Ditolak eksplisit |
| Zona waktu | UTC `Z` | offset `+00:00` / `+01:00` | Lulus |
| Presisi fraksi | tepat 6 digit mikrodetik | tanpa fraksi, 3 atau 7 digit | Lulus |
| Urutan timestamp | sama atau meningkat | mundur | Lulus |
| Round-trip | lima event types | perubahan byte/noncanonical | Lulus |
| Semantic replay | operation-created, lease, mutation, terminal, workflow-exception | stage/state/resource drift | Lulus |

## Timestamp policy

Format canonical yang diterima adalah `YYYY-MM-DDTHH:MM:SS.ffffffZ`.

Contoh batas valid:
- `0001-01-01T00:00:00.000000Z`
- `2000-02-29T23:59:59.999999Z`
- `9999-12-31T23:59:59.999999Z`

Contoh yang ditolak:
- tahun 0000;
- tanggal kabisat tidak valid;
- tanggal 30 Februari;
- leap-second `23:59:60`;
- offset eksplisit walaupun setara UTC;
- format tanpa enam digit mikrodetik.

Leap-second ditolak karena representasi menggunakan `datetime` standar Python, yang tidak mendukung detik 60. Ini adalah keputusan kontrak eksplisit, bukan konversi diam-diam.

Replay membandingkan timestamp sebagai datetime dan menolak hanya jika waktu event lebih kecil dari event sebelumnya. Timestamp sama diperbolehkan; urutan event tetap ditentukan oleh `sequence_no`, bukan timestamp.

## Semantic event audit

Kelima jenis event diperiksa:
1. `operation_created` — sequence pertama, snapshot awal PENDING, before/after sama.
2. `lease_acquired` — transisi PENDING ke LEASED, remote tetap not_started, resource tidak berubah, last_stage mengikuti event stage.
3. `mutation_boundary` — state MUTATION_STARTED, remote unknown, semua resource quarantine, last_stage mengikuti stage.
4. `terminal_result` — metadata status harus konsisten dengan after.state; terminal known harus merekonsiliasi resource, hasil unknown/quarantine tetap dikarantina.
5. `workflow_exception` — pre-mutation harus gagal tanpa remote mutation dan melepas resource; post-mutation harus quarantine.

Round-trip canonical parse diuji pada seluruh lima jenis event. Replay semantic juga dijalankan untuk happy path, workflow exception pra-mutasi, dan workflow exception pasca-mutasi.

Uji field drift memastikan replay menolak remote outcome yang tidak sesuai lease dan last_stage yang tidak sesuai mutation event. Salah satu fixture awal CP105 ternyata menggambarkan transisi mutation yang valid, sehingga tidak tepat dijadikan kasus penolakan. Fixture diperbaiki untuk mengubah last_stage secara sengaja; kegagalan awal tercatat dan tidak disamarkan.

## CI dan riwayat

Source commit: `d29fc8c19512419020513c457f1bbc05b0d8e3bb`  
Test commit awal: `389328ae6c2863fef2d96711738daf8df1afa4b0`  
Test commit final setelah koreksi fixture: `0594dd17ac336c2272d3a35b636459cd440a61ed`

Run final [48705049188](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48705049188) **SUCCESS** pada commit final:

| Job | compileall | Tests | Skipped | Conclusion |
|---|---:|---:|---:|---|
| Ubuntu | SUCCESS | 552 | 2 | SUCCESS |
| Windows | SUCCESS | 552 | 0 | SUCCESS |

Kedua job berstatus completed/success. Log compileall dan jumlah tes diperiksa.

Run CP105 sebelumnya:
- Run `48704913309` pada source commit: SUCCESS, tetapi belum memuat seluruh test tambahan.
- Run `48704919979` dan `48704946329` pada test commit awal: gagal pada fixture semantic drift yang ternyata valid.
- Fixture diperbaiki di commit final `0594dd17ac336c2272d3a35b636459cd440a61ed`; run final kedua OS sukses.

## Batas dan keputusan

- Tidak ada perubahan source v4 atau golden fixtures.
- Cross-version parser rejection tetap diuji.
- Tidak ada perubahan SQLite journal v3, workflow produksi, main, V8, transport GitHub nyata, recovery mutatif, atau force-kill worker.
- Replay tetap read-only.
- Timestamp tidak menyediakan dukungan leap-second; jika kelak dibutuhkan, kontrak dan representasi waktunya perlu dirancang terpisah.
- Belum dilakukan pengujian terhadap setiap versi Python atau benchmark formal.

**Keputusan:** CP105 ditutup. Tidak ada integrasi ke produksi atau SQLite journal v3.

## Checkpoint berikutnya

CP106: audit semantic invariants lintas event stream yang lebih dalam: lease identity continuity, idempotency scope per operation, duplicate sequence/idempotency interactions, terminal immutability, serta apakah stream dapat melanjutkan setelah terminal state. Pertahankan golden v4/v5, parser v4 tidak diubah, dan replay read-only. Jangan ubah SQLite journal v3, workflow produksi, main, V8, transport nyata, recovery mutatif, atau force-kill worker.
