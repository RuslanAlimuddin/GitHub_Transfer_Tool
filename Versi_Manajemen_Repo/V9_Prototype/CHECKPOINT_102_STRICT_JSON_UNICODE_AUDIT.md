# Checkpoint 102 — strict JSON number policy, Unicode, dan parser differential

## Status audit

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Fokus: kontrak canonical JSON v5, tipe numerik, teks identifier, Unicode, serta isolasi parser v4/v5.
- Source commit: `0677c2f6f10523731a4ffdbe02edfdfb919212a9`.
- Test commit: `3bb95ba08b946e4c5f26245be3cba29f28e7a5bb`.
- CI Run `48701282300` berjalan pada source commit sebelum test commit masuk; hasil run ini bukan bukti untuk tujuh tes Checkpoint 102. Run lanjutan pada commit yang memuat source + tests wajib diverifikasi terpisah.

## Matriks audit

| Area | Fakta source sebelum CP102 | Perubahan CP102 | Interpretasi/keputusan |
|---|---|---|---|
| `sequence_no` integer | Boolean telah ditolak, tetapi pemeriksaan memakai `isinstance(int)` | Diubah menjadi `type(value) is int` | Hanya integer Python tepat; bool, float, dan subclass int tidak diterima |
| `envelope_version` | Perbandingan `!= 5` memungkinkan `5.0 == 5` | Wajib `type(value) is int` dan nilai tepat 5 | Menghapus celah float versi |
| JSON number parser | JSON float/bool untuk sequence pada akhirnya gagal schema; NaN/Infinity sudah ditolak CP101 | Tes eksplisit float dan boolean sequence pada parser | Parser fail-closed terhadap tipe bukan integer |
| Identifier/stage/resource text | Strict UTF-8 dan batas panjang telah ada | Karakter Unicode kategori Cc ditolak | Menghindari kontrol C0/C1/DEL dalam identifier, stage, dan nama resource |
| Metadata summary | Schema metadata v5 mewajibkan string; kontrol bukan bagian dari identifier | Baris baru dalam summary tetap didukung dan diuji canonical escaping | Teks deskriptif multiline tetap sah |
| Combining marks | Tidak ada normalisasi Unicode otomatis | Tes decomposed `e + U+0301` dipertahankan apa adanya | NFC/NFD tidak disamakan; identitas byte/code point tetap eksplisit |
| Non-BMP | Unicode valid sebelumnya didukung | Tes emoji/simbol non-BMP round-trip | Tidak ada pemotongan UTF-16/karakter |
| Escaped vs literal Unicode | Canonical JSON memakai `ensure_ascii=False` | Tes menolak escaped non-ASCII bila literal Unicode adalah bentuk canonical | Parser hanya menerima satu representasi kanonis |
| Duplicate keys/constants/surrogate | Ditangani CP101 | Dipertahankan | Tidak mengubah kebijakan CP101 |
| Parser v4/v5 | Reader memiliki versi kontrak masing-masing | Tidak mengubah v4; uji kompatibilitas yang ada dipertahankan | v4 dan v5 tidak saling menerima envelope versi lawan |

## Temuan

### F-102-01 — versi envelope menerima float yang bernilai sama dengan integer
- Severity: **Medium**.
- Fakta: pemeriksaan awal `self.envelope_version != ENVELOPE_VERSION` menganggap `5.0` setara dengan `5`.
- Perbaikan: versi sekarang harus bertipe tepat `int` dan bernilai 5.
- Tes: nilai `5.0`, `True`, dan string `"5"` ditolak.

### F-102-02 — pemeriksaan sequence menerima subclass integer
- Severity: **Low**.
- Fakta: `isinstance(value, int)` menerima subclass int; boolean sudah punya pengecualian eksplisit, tetapi tipe numeric lain dapat menjadi sumber perilaku tak terduga pada objek Python langsung.
- Perbaikan: `type(sequence_no) is int`.
- Tes: float dan boolean ditolak pada constructor serta parser.

### F-102-03 — karakter kontrol pada field identitas
- Severity: **Low**.
- Perbaikan: field yang melewati `_validate_text` menolak kategori Unicode `Cc`, mencakup C0, DEL, dan C1.
- Batas: aturan ini tidak diterapkan ke semua teks metadata. Summary multiline tetap boleh karena merupakan deskripsi, bukan identifier.

## Unicode dan canonicalization

- Tidak dilakukan normalisasi NFC/NFD. Dua string yang tampak serupa tetapi memiliki code-point berbeda tetap merupakan nilai berbeda.
- Canonical serializer tetap memakai literal Unicode (`ensure_ascii=False`); escape Unicode non-ASCII alternatif ditolak oleh perbandingan canonical round-trip.
- Karakter kontrol yang diperlukan dalam summary dikodekan oleh JSON sebagai escape canonical; parser memulihkan string yang sama.
- Surrogate tidak berpasangan tetap ditolak melalui validasi UTF-8 strict dari CP101.

## Parser differential dan schema drift v4/v5

- Source `recovery_event_v4.py` tidak diubah.
- Parser v4 dan v5 tetap terpisah dan menolak envelope versi lawan.
- Golden canonical fixtures v4/v5 tidak diubah.
- V5 lebih ketat pada metadata, ukuran, nesting, duplicate keys, konstanta nonstandard, serta UTF-8; hal ini adalah evolusi kontrak eksplisit, bukan kompatibilitas input dua arah.
- Tidak ada migrasi otomatis atau permissive parser.

## Tes Checkpoint 102

Tujuh tes ditambahkan:
1. `envelope_version` wajib integer tepat.
2. `sequence_no` menolak float dan boolean.
3. Parser menolak float dan boolean sequence.
4. Field identitas/stage/resource menolak karakter kontrol.
5. Combining marks dan non-BMP round-trip tanpa normalisasi.
6. Escape non-ASCII alternatif ditolak sebagai noncanonical.
7. Summary multiline tetap round-trip dengan JSON escaping.

## CI dan status verifikasi

- Run `48701282300` dipicu oleh source commit `0677c2f...` sebelum test commit `3bb95ba...`; Ubuntu menjalankan 531 tes dan Windows log menunjukkan 531 tes. Run ini **tidak** mencakup tujuh tes tambahan dan tidak boleh dipakai sebagai bukti kelulusan CP102.
- Verifikasi final harus memakai run push yang checkout commit setelah `3bb95ba...` (atau commit dokumentasi sesudahnya yang masih memuat source/test tersebut), lalu periksa compileall dan kedua job serta jumlah tesnya.
- Status CP102: **implementasi dan tes tersimpan; CI untuk test commit menunggu verifikasi**.

## Batas integrasi

Tetap tidak ada perubahan pada source v4, SQLite journal v3, workflow produksi, `main`, V8, transport GitHub nyata, recovery mutatif, atau force-kill worker. Replay tetap read-only. Tidak ada durable adapter, migrator, signature, hash chain, atau anti-tamper.

## Keputusan

**Pertahankan v5 sebagai kontrak kandidat terisolasi.** Kebijakan angka dan Unicode kini lebih tegas; integrasi durable tetap ditunda sampai review kontrak dan bukti CI lengkap.

## Handoff

Setelah CI run yang mencakup commit tes Checkpoint 102 selesai, verifikasi kedua job dan jumlah tes. Jika hijau, lanjutkan audit differential schema v4/v5 dan uji adversarial terhadap canonical JSON parser (depth scanner, malformed escapes, integer range, unknown fields) tanpa mengubah golden v4 bytes atau mengintegrasikan v5 ke SQLite v3/produksi.
