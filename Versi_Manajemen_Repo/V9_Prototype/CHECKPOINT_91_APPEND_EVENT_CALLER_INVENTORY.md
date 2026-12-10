# Checkpoint 91 — inventaris pemanggil append_event dan peta event produksi

Branch: `v9-engine-foundation`

Starting point: Checkpoint 90.

## Status

Inventaris dilakukan terhadap tree branch pada commit Checkpoint 90. Semua modul Python di `engine_v9/` dan semua file tes Python di `tests/` diperiksa untuk pemanggilan langsung `append_event(`. Hasil audit dicatat di dokumen ini. Tidak ada kode produksi, schema, atau database yang diubah.

## Dasar pemeriksaan

- Branch ref `v9-engine-foundation` diverifikasi pada commit `e4733292a1d3759fcb3e598e7a18a1a3bd02d824`.
- Git tree recursive berhasil dibaca dan tidak terpotong (`truncated=false`).
- Seluruh 31 modul Python di `engine_v9/` diperiksa.
- Seluruh 34 file tes Python di `tests/` diperiksa.
- Pemindaian dilakukan pada isi file branch melalui URL raw yang menunjuk branch tersebut; tidak mengandalkan GitHub code search default branch.

## Temuan pemanggil produksi

Hanya satu pemanggil langsung ditemukan di kode produksi:

`engine_v9/coordinated_workflow.py`, fungsi lokal `persist()`, yang memanggil `self.journal.append_event(...)`.

Pemanggil ini mengabstraksikan beberapa jenis event:

| Tahap | event_type | idempotency key | stage | operation state | remote outcome | resource state |
|---|---|---|---|---|---|---|
| Operasi dibuat | dibuat oleh `create_operation()` | `operation-created` | kosong | PENDING | not_started | locked pada semua resource |
| Lease didapat | `lease_acquired` | `lease-acquired` | `lease` | LEASED | not_started | locked pada semua resource |
| Batas mutasi | `mutation_boundary` | `mutation-boundary:<stage>` | stage adapter, default `copy` | MUTATION_STARTED | unknown | quarantined pada semua resource |
| Hasil terminal pasti | `terminal_result` | `terminal:<status-lowercase>` | job.current_step atau `complete` | SUCCEEDED / FAILED / CANCELLED / PARTIAL / QUARANTINED sesuai hasil dan ketidakpastian | known atau unknown | reconciled atau quarantined |
| Exception pasca-mutasi | `workflow_exception` | `exception:post-mutation` | job.current_step atau `unknown` | QUARANTINED | unknown | quarantined |
| Exception pra-mutasi | `workflow_exception` | `exception:pre-mutation` | job.current_step atau `preflight` | FAILED | not_started | reconciled |

Catatan penting:
- `create_operation()` membuat event pertama `operation_created` dengan details hanya `{"state":"PENDING"}`; state awal resource diinisialisasi ke `locked`.
- `persist()` menerima state dan outcome sebagai argumen opsional, tetapi semua event produksi di atas memasok nilai eksplisit.
- Tahap mutasi dapat terjadi lebih dari sekali untuk stage berbeda (misalnya copy/delete). Saat ini event tersebut mengubah state operasi ke MUTATION_STARTED lagi dan mengubah recovery_state semua resource menjadi quarantined.
- API v3 tidak menargetkan satu resource; seluruh resource pada operasi diperbarui bersama.
- Untuk hasil tidak pasti, kode menyimpan state QUARANTINED dan remote outcome unknown. Untuk hasil yang dianggap pasti, resource ditandai reconciled dan outcome known.

## Temuan pemakaian di tes

Pemanggilan tes tersebar pada:
- `test_application_host.py`
- `test_journal_fault_injection.py`
- `test_recovery_bootstrap.py`
- `test_recovery_journal.py`
- `test_recovery_snapshot.py`
- `test_recovery_diagnostics.py`
- `test_recovery_diagnostics_adapter.py`
- `test_storage_maintenance.py`

File tes lain yang diperiksa tidak memiliki pemanggilan langsung.

Tes menggunakan event produksi seperti `lease_acquired`, `mutation_boundary`, `terminal_result`, dan `workflow_exception`, tetapi juga menggunakan event generik seperti `one`, `two`, `stage`, `lease`, `finished`, dan `late`. Tipe generik tersebut adalah kebutuhan fixture/tes API v3 dan **bukan** bukti bahwa event itu sah sebagai event produksi v4.

Beberapa tes sengaja memanggil API dengan field perubahan state yang tidak lengkap untuk menguji validasi struktur, idempotensi, migrasi, retensi, bootstrap, dan crash recovery. Kontrak v4 tidak boleh menghapus kebutuhan pengujian tersebut; tes harus dipisahkan antara kompatibilitas v3 dan validasi envelope v4.

## Implikasi bagi kontrak v4

1. Katalog produksi awal dapat dimulai dari `operation_created`, `lease_acquired`, `mutation_boundary`, `terminal_result`, dan `workflow_exception`. Ini adalah katalog berdasarkan satu jalur produksi yang ditemukan, bukan izin untuk menolak tipe event lain sebelum seluruh integrasi/ekstensi diputuskan.
2. `workflow_exception` memiliki dua transisi semantik yang berbeda (pra-mutasi dan pasca-mutasi). Kontrak sebaiknya membedakannya melalui metadata discriminator atau tipe event yang lebih spesifik; jangan hanya mengandalkan nama event yang sama.
3. `terminal_result` juga memiliki beberapa hasil dan cabang uncertainty. Metadata wajib harus mengikat status hasil ke state, remote outcome, dan resource state yang diizinkan.
4. Event `mutation_boundary` harus mengizinkan stage dinamis yang tervalidasi, tetapi stage tidak boleh menentukan state secara bebas.
5. Model resource v4 harus menyimpan before/after per resource dengan identitas stabil. Jangan mengasumsikan semua resource selalu berubah serentak hanya karena API v3 melakukannya.
6. Perubahan idempotensi v3 tetap harus ditangani terpisah; jangan mengubah signature atau semantik API produksi sebagai bagian dari inventaris ini.

## Risiko / batas audit

- Pemeriksaan mencakup semua file Python yang berada pada tree V9 di branch saat commit diperiksa. Ini tidak mencakup kemungkinan pemanggil dinamis yang dibentuk melalui `getattr`, alias/import tidak langsung, plugin eksternal, atau file lokal yang tidak disimpan di repository.
- Tidak ditemukan pemanggil langsung kedua. Ini bukan jaminan bahwa tidak ada penggunaan melalui wrapper tidak langsung di masa depan.
- `create_operation()` menulis event pertama melalui helper internal `_insert_event()`, bukan melalui `append_event()`; karena itu event penciptaan tetap wajib menjadi bagian envelope/replay v4.
- Tidak ada event historis v3 yang diubah atau direkonstruksi.

## Keputusan

- Inventaris langsung untuk tree branch saat ini cukup untuk memetakan caller produksi utama.
- Belum mengubah kode produksi atau schema v3.
- Belum membuat allowlist enforcement v4.
- Tidak mengaktifkan GitHub transport nyata, tidak menambah aksi recovery, UI, atau force-kill thread.
- `main` tidak disentuh.

## Langkah berikutnya — Checkpoint 92

Rancang dan implementasikan modul kontrak v4 yang terisolasi dari journal v3:
- typed immutable envelope dan snapshot operation/resource;
- katalog dan validator event berdasarkan alur produksi yang ditemukan;
- replay deterministik murni;
- canonical serialization dan kesetaraan envelope untuk idempotensi;
- fixture transisi valid/tidak valid;
- tes mismatch current-state tanpa menulis database.

Sebelum modul v4 diintegrasikan, uji kontrak harus memastikan perbedaan semantik pre-mutation exception, post-mutation exception, terminal known, terminal uncertain, dan multi-stage mutation tidak tercampur.
