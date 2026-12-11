# Checkpoint 101 — audit parser canonical v5

## Status

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Scope: canonical JSON parser v5 dan konsistensi replay read-only.
- Source commit awal: `2f04873bb496b63eb30a87908ed52e9c552bdc5c`.
- Test commit: `86e0bc2fb38e3b798d3848fdbbb475d4636645a8`.
- Koreksi source: `82cb89c868ca8fa3e0bb05ec8d8eb4bd8e25b0b1`.

## Matriks audit

| Area | Risiko/temuan | Perubahan/hasil |
|---|---|---|
| Duplicate top-level JSON keys | json.loads default last-value-wins | Ditolak oleh object_pairs_hook |
| Duplicate nested JSON keys | Key ganda dapat tersembunyi di object nested | Hook yang sama berlaku pada seluruh object |
| NaN / Infinity / -Infinity | Python json.loads menerima konstanta non-standard | parse_constant menolak eksplisit |
| Oversized integer | Konversi integer sangat panjang dapat melempar ValueError | Dipetakan ke EventContractError tanpa bocor exception |
| Unicode valid | Unicode multibyte dan escape harus round-trip stabil | Tes canonical round-trip ditambahkan |
| Unpaired surrogate | ensure_ascii=False + UTF-8 encode dapat melempar UnicodeEncodeError | _json_safe memvalidasi strict UTF-8; ditolak sebagai EventContractError |
| Replay iterable | list, tuple, generator harus memberi hasil identik | Tes membandingkan ReplayResult ketiganya |

## Perubahan source

Pada `engine_v9/recovery_event_v5.py`:
- `_reject_duplicate_json_keys()` menolak key duplikat pada semua tingkat object.
- `_reject_nonstandard_json_constant()` menolak NaN dan Infinity.
- `parse_canonical_envelope()` mempertahankan EventContractError dari hook; sebelumnya exception tersebut ikut tertangkap sebagai ValueError dan dibungkus menjadi pesan umum.
- `_json_safe()` menolak string/key yang tidak dapat dienkode sebagai UTF-8 strict.

Tidak ada perubahan source v4. Golden v4/v5 fixtures tidak diubah.

## Tes tambahan

Tujuh tes:
1. Duplicate key tingkat teratas.
2. Duplicate key nested.
3. NaN, Infinity, -Infinity.
4. Integer JSON 5000 digit.
5. Escaped unpaired surrogate.
6. Round-trip Unicode multibahasa dan emoji.
7. Hasil replay identik dari list, tuple, generator.

Hasil suite: Ubuntu 531 tests (2 skipped), Windows 531 tests (0 skipped); kedua platform lulus.

## Riwayat CI

Run awal [48699578684](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48699578684) pada test commit gagal di lima assertion karena penanganan exception parser yang terlalu umum. Compileall berhasil; kegagalan ini dicatat, tidak disembunyikan.

Run koreksi [48699644016](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48699644016) pada source commit koreksi:
- Ubuntu: compileall sukses; 531 tests; 2 skipped; SUCCESS.
- Windows: compileall sukses; 531 tests; 0 skipped; SUCCESS.
- Kedua job CI selesai dengan conclusion SUCCESS. Commit source/test koreksi yang diverifikasi: `82cb89c868ca8fa3e0bb05ec8d8eb4bd8e25b0b1`.

## Batas dan risiko tersisa

- JSON parser masih menerima hanya canonical serialization hasil kontrak v5; tidak ada permissive import mode.
- Parser menolak duplicate keys sebelum schema validation.
- Tidak ada benchmark memori/CPU baru; batas byte/depth dari Checkpoint 98 tetap berlaku.
- Tidak ada durable storage, migrator, authentication, signature, hash-chain, atau anti-tamper.
- Replay tetap read-only. Generator adalah kode pemanggil dan harus tepercaya.
- Tidak ada integrasi SQLite journal v3/produksi, tidak menyentuh main/V8, dan tidak ada GitHub transport nyata, recovery mutatif, atau force-kill worker.

## Keputusan

**Tetap isolasi.** Parser v5 diperketat sebagai kandidat kontrak. Jangan integrasikan ke SQLite v3 atau workflow produksi hanya berdasarkan tes unit ini.

## Checkpoint berikutnya

Setelah CI kedua OS selesai:
- audit strict canonical JSON number policy dan batas integer/float;
- uji round-trip karakter kontrol, combining marks, non-BMP, serta escaped vs literal Unicode;
- evaluasi parser differential dan schema drift v4/v5 tanpa mengubah golden bytes;
- pertahankan replay list/tuple/generator parity.
