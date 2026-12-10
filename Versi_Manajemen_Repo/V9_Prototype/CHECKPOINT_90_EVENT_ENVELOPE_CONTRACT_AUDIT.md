# Checkpoint 90 — kontrak event envelope v4 dan audit kompatibilitas

Branch: `v9-engine-foundation`

Starting point: Checkpoint 89.

## Status

Audit kontrak API v3 dan rancangan envelope v4 selesai. Checkpoint ini hanya menambahkan dokumen audit/desain; tidak mengubah kode produksi, schema SQLite, atau data journal.

## Bukti kode yang diperiksa

File:
- `Versi_Manajemen_Repo/V9_Prototype/engine_v9/recovery_journal.py`
- `Versi_Manajemen_Repo/V9_Prototype/engine_v9/recovery_bootstrap.py`
- `Versi_Manajemen_Repo/V9_Prototype/tests/test_recovery_journal.py`
- `Versi_Manajemen_Repo/V9_Prototype/tests/test_recovery_bootstrap.py`

Temuan API `append_event()`:
1. Input perubahan state bersifat opsional dan terpisah: `new_state`, `remote_outcome`, `resource_state`.
2. Event yang disimpan hanya memiliki `event_type`, `stage`, `details_json`, urutan, idempotency key, dan timestamp. Tidak ada snapshot before/after yang wajib.
3. Perubahan `resource_state` saat ini memperbarui semua baris resource untuk operation tersebut; API belum menerima identitas resource yang berubah.
4. Pemeriksaan idempotency key membaca `event_type`, `stage`, dan `details_json`, tetapi tidak membandingkan `new_state`, `remote_outcome`, atau `resource_state`. Karena itu, pemanggilan ulang dengan key sama dan metadata event sama tetapi parameter state berbeda berpotensi dikembalikan sebagai duplicate. Ini adalah celah kontrak yang harus ditutup pada desain berikutnya.
5. `event_type` belum dibatasi ke katalog tipe event eksplisit pada API v3. Tes saat ini juga menggunakan tipe generik seperti `one`, `two`, dan `stage`; itu menunjukkan API lama belum mempunyai allowlist semantik.

## Audit pemanggil

- Pemanggilan langsung pada tes journal dan bootstrap ditemukan dan ditinjau sebagai penggunaan API v3.
- `recovery_bootstrap.py` tidak memanggil `append_event()`.
- Definisi `append_event()` berada di `recovery_journal.py`.
- Inventaris seluruh pemanggil produksi belum dapat dinyatakan lengkap hanya dari pencarian kode connector: indeks pencarian tidak memberikan hasil untuk branch pengembangan ini. Hasil kosong bukan bukti bahwa tidak ada pemanggil lain.
- Karena itu, tidak boleh mengganti signature API atau menerapkan allowlist event v4 ke API produksi sebelum inventaris pemanggil dilakukan langsung terhadap seluruh tree branch.

## Kontrak target v4

### A. Envelope umum

Setiap event v4 wajib memiliki:
- `envelope_version`: integer tetap `4`;
- `operation_id`, `sequence_no`, `idempotency_key`;
- `event_type` dari katalog eksplisit;
- `stage`, `created_at_utc`;
- `before`: snapshot lengkap state operasi dan resource yang relevan;
- `after`: snapshot lengkap setelah transisi;
- `metadata`: payload khusus tipe event dengan schema tertutup.

Tidak boleh ada field wajib yang dihilangkan atau field tak dikenal yang diam-diam diabaikan. Canonical serialization harus deterministik: UTF-8, key terurut, separator konsisten, larangan NaN/Infinity, dan representasi timestamp/enum baku.

### B. Snapshot state

Snapshot operasi sekurang-kurangnya mencakup:
- `state`;
- `remote_outcome`;
- `last_stage`.

Snapshot resource adalah daftar terurut stabil yang memuat:
- `repository_key`;
- `branch_name`;
- `resource_role`;
- `recovery_state`.

Identitas resource harus unik dalam satu operasi. Event yang hanya mengubah satu resource tetap menyimpan keseluruhan daftar resource pada before/after, sehingga penambahan, penghilangan, pengubahan identitas, dan perubahan state yang tidak tercatat dapat dideteksi.

### C. Aturan replay

Validator murni/read-only:
1. Memvalidasi bentuk dan tipe envelope.
2. Memastikan sequence berurutan tanpa celah.
3. Memastikan `before` event pertama sama dengan initial state yang disepakati.
4. Untuk event berikutnya, memastikan `before` sama persis dengan hasil `after` event sebelumnya.
5. Memvalidasi transisi operation state dan remote outcome melalui tabel transisi eksplisit.
6. Memvalidasi perubahan resource berdasarkan identitas resource; tidak menganggap perubahan state global jika hanya satu resource berubah.
7. Memastikan `after` sesuai aturan event type dan metadata.
8. Membandingkan hasil replay terakhir dengan tabel current-state SQLite.
9. Menolak mismatch; tidak memperbaiki atau menulis ulang database.

### D. Idempotensi

Identitas duplikat harus membandingkan seluruh envelope kanonis, termasuk:
- before/after;
- event type dan stage;
- metadata;
- semua state resource;
- version dan sequence semantics.

Key sama dengan envelope berbeda harus menghasilkan conflict. Jangan mengembalikan duplicate hanya karena beberapa kolom event cocok.

### E. Event type

Katalog tipe harus ditentukan dari alur operasi aktual setelah seluruh pemanggil produksi ditemukan. Jangan menyimpulkan daftar event produksi hanya dari nama tipe yang muncul di unit test. Setiap tipe harus menentukan:
- state transition yang diizinkan;
- metadata wajib/opsional;
- apakah perubahan remote outcome diperbolehkan;
- resource mana yang boleh berubah;
- apakah event boleh tidak mengubah state.

## Pengujian terisolasi yang wajib sebelum integrasi

- Envelope valid minimal dan transisi berurutan.
- Field hilang, field ekstra, tipe salah, enum tidak dikenal, timestamp tidak kanonis.
- Before snapshot tidak cocok dengan replay sebelumnya.
- Operation state, remote outcome, dan resource state current-row dimodifikasi langsung.
- Resource hilang, bertambah, identitas berubah, urutan tidak kanonis, dan satu resource berubah tanpa resource lain.
- Idempotency key sama dengan perubahan state berbeda.
- Event no-op dengan before=after.
- Transisi terlarang, event terminal lanjutan, dan sequence duplikat/berlubang.
- Uji replay tidak pernah melakukan write ke database.

## Keputusan keamanan dan kompatibilitas

- Schema v3 tetap tidak berubah.
- Jangan mengubah signature `append_event()` produksi sebelum semua caller diaudit.
- Jangan menganggap tes dengan event type generik sebagai katalog event yang sah.
- Jangan membuat snapshot historis palsu untuk event v3.
- Hash chain internal saja tidak membuktikan keaslian database jika seluruh database dapat diganti dan hash dihitung ulang.
- Tidak ada recovery mutation, UI baru, transport GitHub nyata, atau force-kill thread.

## Langkah berikutnya — Checkpoint 91

1. Dapatkan inventaris lengkap tree branch dan cari semua pemanggil `append_event()` di kode produksi, tes, fixture, serta skrip.
2. Petakan event type aktual beserta state/resource mutation yang dipakai masing-masing caller.
3. Baru setelah peta caller lengkap, buat modul kontrak v4 terisolasi dan pure replay validator beserta fixture.
4. Uji celah idempotensi v3 secara terpisah; jangan mengubah perilaku produksi tanpa tes kompatibilitas dan keputusan migrasi.
5. Pertahankan schema v3 dan jalur bootstrap yang ada sampai v4 lolos audit.

## Catatan CI

Tidak ada perubahan kode pada checkpoint ini. CI yang terakhir diverifikasi di Checkpoint 89 menguji kode Checkpoint 88, bukan dokumen ini. Jangan menyatakan CI baru telah dijalankan untuk Checkpoint 90.
