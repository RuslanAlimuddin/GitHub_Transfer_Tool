# Checkpoint 104 — Boundary & Semantic Differential Audit

Tanggal: 2026-12-11  
Branch: `v9-engine-foundation`  
Status: **SELESAI — CI Ubuntu dan Windows terverifikasi**

## Ringkasan keputusan

1. Parser integer JSON v5 sekarang memakai `parse_int` khusus dengan batas maksimum 10 digit sebelum konversi. Ini menghilangkan ketergantungan pada konfigurasi digit integer bawaan Python. Validasi schema tetap membatasi `sequence_no` ke integer tepat 1–4096 dan `envelope_version` tepat 5.
2. Metadata tetap event-specific, flat, exact-key, dan string-only. Field identitas metadata (selain `summary`) menolak string kosong/whitespace, karakter kontrol Unicode kategori Cc, dan surrogate yang tidak dapat di-encode sebagai UTF-8. `summary` boleh kosong dan boleh memuat karakter kontrol karena serializer JSON meng-escape-nya secara kanonis.
3. Exact-key schema diverifikasi pada envelope, snapshot, dan setiap resource. Metadata exact-key diverifikasi melalui registry event-specific dan uji key tidak dikenal/field tertukar yang telah ada.
4. Canonical round-trip mencakup seluruh kontrol ASCII U+0000–U+001F, quote, backslash, combining mark, non-BMP, dan literal Unicode. Escape non-ASCII alternatif tetap ditolak karena kebijakan canonical v5 memakai literal Unicode.
5. Corpus mutasi deterministik 80 kasus memakai `random.Random(104)`, tanpa dependency eksternal. Ini merupakan regression corpus terbatas, bukan fuzzing tak terbatas atau bukti ketahanan terhadap seluruh input adversarial.

## Matriks audit

| Area | ACCEPT | REJECT | Bukti |
|---|---|---|---|
| Envelope object | exact required keys | key hilang/tambahan | `envelope_from_dict`, parser tests |
| Snapshot object | state, remote_outcome, last_stage, resources | key hilang/tambahan | `snapshot_from_dict`, CP104 nested-key test |
| Resource object | repository_key, branch_name, resource_role, recovery_state | key hilang/tambahan | `snapshot_from_dict`, CP104 nested-key test |
| Metadata object | key persis sesuai event registry | unknown/missing/wrong-event key | `_validate_metadata`, schema tests |
| Metadata identifier values | nonempty, non-whitespace, UTF-8, no Cc | empty, whitespace-only, Cc, surrogate | `_validate_metadata`, CP104 edge test |
| Metadata summary | empty and JSON control chars | invalid UTF-8 surrogate, >4096 chars / >4096 canonical bytes | CP104 round-trip + existing size tests |
| JSON integer | <=10 digits parsed then schema-validated | >10 digits rejected before int conversion | `_parse_bounded_json_integer`, CP104 integer test |
| Sequence | exact int 1–4096 | bool, float, string, out-of-range | existing CP102/103 tests |
| JSON escaping | canonical escaping for U+0000–U+001F, quote, slash/backslash, literal Unicode | noncanonical escaped Unicode, malformed escape, literal control | CP101/102/103 + CP104 tests |
| Mutation corpus | deterministic parser outcome; any accepted result must round-trip byte-identically | malformed/noncanonical variants | CP104 80-case seeded corpus |

## Temuan dan severity

| ID | Severity | Temuan | Keputusan |
|---|---|---|---|
| CP104-F01 | Medium | Konversi integer JSON sebelumnya mengikuti batas digit interpreter Python yang dapat dikonfigurasi/berbeda antarversi. | Ditutup: custom `parse_int`, maksimum 10 digit. |
| CP104-F02 | Low | Metadata identifier dapat menerima whitespace-only/control/surrogate pada tahap schema walau sebagian baru tertolak pada semantic replay. | Ditutup: validasi metadata diperketat saat konstruksi envelope. |
| CP104-F03 | Low | Nested exact-key schema sudah ada, tetapi bukti regresi untuk setiap tingkat belum lengkap. | Ditutup: tes tambahan untuk before/after snapshot dan resource; envelope/metadata tests dipertahankan. |
| CP104-F04 | Informational | Fuzz/property test penuh belum dilakukan. | Diterima sebagai batas cakupan; corpus deterministik 80 mutasi bukan pengganti fuzzing berjangka panjang. |

## Canonical JSON & Python integer portability

- Parser memasang `parse_int=_parse_bounded_json_integer`; nilai integer dengan lebih dari 10 digit ditolak secara eksplisit sebelum pemanggilan `int()`.
- Nilai 10 digit masih melewati parser integer tetapi akan ditolak oleh validasi field jika berada di luar batas sequence/version.
- Batas payload 64 KiB tetap berlaku sebelum decode; batas digit eksplisit mencegah perilaku berbeda akibat `sys.set_int_max_str_digits` atau default interpreter.
- Kebijakan ini tidak mengubah golden bytes v4/v5.
- `json.dumps(ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)` tetap menjadi serializer kanonis. Kontrol ASCII di-escape; Unicode valid non-ASCII ditulis literal.
- Metadata `summary` sengaja mendukung multiline/control untuk deskripsi, sementara identifier metadata tidak.

## Tes dan CI

Source commit: `757954736672b185bda3ff356abaecaec7f914c0`  
Test commit awal: `ebece743dffa183a601bfbd8e09f4c5fa2c48499`  
Test fixture correction / final tested commit: `66a1ed2d1ba9c465dd2a13011b13d4e2d7665b97`

Run awal `48704077469` gagal pada kedua OS karena fixture kontrol dan surrogate ditulis sebagai teks backslash literal, bukan code point yang dimaksud. Fixture diperbaiki; kegagalan awal dipertahankan dalam riwayat dan tidak disamarkan.

Run final [48704116502](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48704116502) **SUCCESS** pada commit `66a1ed2d1ba9c465dd2a13011b13d4e2d7665b97`:

| Job | compileall | Tests | Skipped | Result |
|---|---:|---:|---:|---|
| Ubuntu | SUCCESS | 548 | 2 | SUCCESS |
| Windows | SUCCESS | 548 | 0 | SUCCESS |

Kedua job selesai dengan conclusion SUCCESS dan log compileall serta jumlah tes diperiksa. Suite meningkat dari 543 menjadi 548 tests.

## Kontrak dan isolasi yang dipertahankan

- Golden canonical bytes v4/v5 tidak diubah.
- Parser v4 dan v5 tetap menolak envelope versi lawan.
- Source v4 tidak diubah.
- Tidak ada perubahan SQLite journal v3, workflow produksi, branch `main`, V8, transport GitHub nyata, recovery mutatif, atau force-kill worker.
- Replay tetap bounded, fail-closed, dan read-only.
- Tidak ada dependency eksternal baru.

## Risiko tersisa / yang tidak diklaim

- Corpus 80 mutasi deterministik bukan fuzzing coverage menyeluruh.
- Tidak dilakukan pengukuran memori/CPU formal untuk seluruh input adversarial.
- Belum dilakukan pengujian silang terhadap setiap versi Python yang didukung; custom digit limit mengurangi satu sumber variasi, tetapi bukan bukti kompatibilitas runtime penuh.
- Tidak ada perubahan durable storage atau integrasi produksi.

## Keputusan integrasi

**Tidak ada integrasi.** V5 tetap kandidat kontrak terisolasi. Hasil CP104 cukup untuk menutup audit parser/boundary tahap ini, bukan persetujuan untuk mengaktifkan v5 pada SQLite atau workflow produksi.

## Checkpoint handoff

Lanjutkan Checkpoint 105 dengan audit canonical timestamp dan semantic invariants lintas parser/replay: validasi datetime boundary (tahun kabisat, batas tahun, offset/Z, leap-second), monotonic timestamp equality, semantic event no-op/field drift, serta differential round-trip seluruh event types. Pertahankan golden v4/v5 dan replay read-only. Jangan ubah source v4, SQLite journal v3, workflow produksi, main, V8, transport GitHub nyata, recovery mutatif, atau force-kill worker.
