# SPESIFIKASI KONTRAK ENGINE V9
Tanggal: 30 November 2026
Status: rancangan teknis awal — belum diimplementasikan

## 1. Tujuan dan batas

Dokumen ini menetapkan kontrak antarbagian mesin V9 berdasarkan audit statis V8 pada Checkpoint 06–07. Ini menjadi acuan sebelum operasi GitHub nyata dibuat.

Aturan mutlak:
- V8 adalah referensi perilaku, bukan modul yang akan diimpor atau dimodifikasi.
- Seluruh implementasi mesin berada di modul/folder V9 tersendiri.
- UI, termasuk ketiga skin, hanya memanggil layanan aplikasi bersama. Skin tidak boleh memiliki aturan bisnis atau akses API sendiri.
- Semua operasi tulis harus melewati Protection Service, validasi, pemeriksaan snapshot, dan konfirmasi yang sesuai.
- Belum ada operasi nyata yang boleh diaktifkan hanya berdasarkan dokumen ini. Implementasi baru dimulai setelah kontrak ditinjau dan tes keselamatan minimum tersedia.

## 2. Arsitektur logis

Lapisan yang diusulkan:

1. **Presentation / Skin UI** — Tkinter, Skin Manager, halaman, dialog, status/progress. Tidak berisi permintaan HTTP atau logika mutasi.
2. **Application Services** — mengorkestrasi use case (unggah, pindah, hapus, transfer, backup, undo), meminta konfirmasi, dan menyusun hasil yang mudah dipahami.
3. **Domain / Contracts** — model data, status job, error, aturan validasi, precondition, dan hasil operasi.
4. **Safety Services** — Protection Service, Snapshot Validator, Confirmation Policy, dan Operation Coordinator.
5. **Infrastructure** — GitHub REST Client, Configuration Store, Download Manager, Job Manager, serta penyimpanan log lokal.

Aliran mutasi wajib: UI → Application Service → validasi → Protection Service → snapshot/precondition → konfirmasi → GitHub Client → rekonsiliasi hasil → refresh snapshot → hasil ke UI.

Dilarang memanggil GitHub Client langsung dari callback tombol atau skin.

## 3. Model data inti

Semua model harus eksplisit dan dapat diuji. Nama field berikut adalah kontrak konseptual; implementasi boleh memakai dataclass Python dengan validasi.

### 3.1 RepositoryIdentity
- `repository_id: int | None` — identitas utama bila GitHub memberikannya.
- `owner_login: str`
- `repo_name: str`
- `full_name: str` — owner/name kanonis.
- `default_branch: str | None`
- `is_private: bool | None`

Aturan: kunci perlindungan memakai repository_id jika tersedia. Jika tidak, gunakan full_name yang dinormalisasi. Nama repo tanpa owner tidak boleh menjadi identitas.

### 3.2 BranchSnapshot
- `repository: RepositoryIdentity`
- `branch_name: str`
- `head_sha: str` — SHA commit yang menjadi dasar snapshot.
- `captured_at: datetime` — UTC.
- `tree_sha: str | None`
- `entries: Mapping[str, TreeEntry]`
- `tree_complete: bool`
- `truncation_reason: str | None`

### 3.3 TreeEntry
- `path: str` — path relatif POSIX dengan slash.
- `entry_type: file | dir | symlink | submodule | unknown`
- `mode: str | None`
- `sha: str | None` — blob SHA untuk file atau tree SHA bila tersedia.
- `size_bytes: int | None`
- `last_commit_at: datetime | None`
- `date_state: known | unknown | not_requested`

Aturan: snapshot bersifat immutable setelah dibuat. Jangan memperbarui entries di tempat; ambil snapshot baru.

### 3.4 MutationPlan
- `operation_id: UUID`
- `operation_type: str`
- `repository: RepositoryIdentity`
- `branch_name: str`
- `expected_head_sha: str`
- `path_preconditions: list[PathPrecondition]`
- `destination_preconditions: list[PathPrecondition]`
- `payload_fingerprint: str` — identitas konten/aksi yang ditinjau.
- `created_at: datetime`
- `requires_complete_tree: bool`
- `confirmation_level: none | normal | high | destructive`

PathPrecondition memuat `path`, `expected_state: absent | present`, dan `expected_sha: str | None`. Jika expected_state present, expected_sha wajib terisi untuk file yang akan diubah/dihapus.

### 3.5 OperationResult
Setiap use case mengembalikan satu hasil terstruktur:
- `status: success | failed | cancelled | partial | uncertain | conflict`
- `operation_id`
- `summary` (bahasa pengguna)
- `completed_steps: list[str]`
- `remaining_steps: list[str]`
- `remote_commit_sha: str | None`
- `refreshed_head_sha: str | None`
- `error: AppError | None`
- `recovery_guidance: str | None`

Jangan menyederhanakan partial/uncertain menjadi failed atau cancelled. Khusus transfer move: bila copy tujuan berhasil tetapi penghapusan sumber gagal, hasil wajib partial dan sumber tidak boleh dihapus ulang otomatis.

## 4. Snapshot dan perlindungan perubahan kolaborator

Semua operasi tulis harus terikat pada snapshot yang ditampilkan saat pengguna menyusun/menyetujui rencana.

Prosedur sebelum mutasi:
1. Ambil HEAD branch terkini.
2. Bandingkan dengan expected_head_sha pada rencana.
3. Jika berbeda, hentikan sebelum menulis; tandai conflict/stale_snapshot dan minta refresh serta preview ulang.
4. Verifikasi setiap path yang akan diubah/dihapus terhadap expected_state dan expected_sha.
5. Verifikasi path tujuan masih absent atau cocok dengan kebijakan eksplisit.
6. Periksa kelengkapan tree jika operasi membutuhkan daftar lengkap.
7. Jalankan mutasi dengan update ref non-force dan expected SHA (lease/optimistic concurrency).
8. Setelah hasil remote ambigu, baca ulang ref dan objek terkait sebelum memutuskan retry.

Aturan penting: pemeriksaan HEAD saja tidak menggantikan pemeriksaan path. Path SHA saja juga tidak menggantikan pemeriksaan HEAD untuk rencana yang bergantung pada keseluruhan tree.

Jika branch bergerak setelah commit dibuat tetapi sebelum ref diperbarui, update ref harus ditolak secara aman. Jangan pernah menggunakan force update sebagai jalan pintas.

## 5. Aturan tree truncated

- Snapshot yang truncated harus menandai `tree_complete=false` dan menyimpan alasan.
- Operasi rename folder, move folder, delete folder, transfer folder, serta operasi yang harus memastikan tidak ada collision pada keseluruhan direktori wajib ditolak pada snapshot tidak lengkap.
- Operasi file tunggal hanya boleh dilanjutkan bila keberadaan path sumber dan tujuan dapat diverifikasi secara langsung melalui API yang otoritatif; jika tidak, tolak dengan alasan yang jelas.
- Upload banyak file tidak boleh menyimpulkan tujuan belum ada hanya dari cache truncated.
- UI harus menampilkan bahwa daftar belum lengkap, bukan menyamarkan item yang tidak termuat.

## 6. GitHubClient

Kontrak minimum:
- Satu pintu untuk seluruh HTTP GitHub; tidak ada urllib tersebar di UI.
- Token hanya di memori sesi secara default; jangan pernah menulis token ke konfigurasi, log, error, atau URL.
- Timeout connect/read harus eksplisit dan dapat dikonfigurasi dalam batas aman.
- Pagination harus melaporkan apakah semua halaman berhasil dibaca.
- Error dinormalisasi menjadi AppError dengan `category`, `http_status`, `operation`, `message`, `retryable`, `request_id`, `rate_limit_reset`, dan `diagnostic` yang sudah disanitasi.
- Bedakan authentication, permission, not_found, validation, conflict, rate_limit, network_timeout, server_error, cancelled, dan unknown.

### Kebijakan retry
- GET/HEAD: retry terbatas untuk timeout/koneksi dan 5xx; hormati Retry-After/reset rate limit.
- PUT/PATCH/DELETE: tidak otomatis retry kecuali operasi dan precondition membuktikan aman serta hasil dapat direkonsiliasi.
- POST mutasi: tidak boleh retry buta setelah timeout/putus koneksi. Lakukan rekonsiliasi dengan membaca ref/head atau resource hasil. Bila tidak dapat dipastikan, status uncertain dan minta pemeriksaan, bukan mengulang.
- 401: minta token diperiksa/dimasukkan ulang; jangan retry berulang.
- 403: bedakan izin dan rate limit memakai response/header; jangan menyuruh pengguna mengulang tanpa informasi.
- 409/422: perlakukan sebagai conflict/validation sesuai payload; jangan retry otomatis.

## 7. ConfigurationStore dan kredensial

- File konfigurasi V9 terpisah dari konfigurasi V8.
- Validasi schema, tipe, rentang, enum, serta versi schema saat load.
- Key tak dikenal boleh diabaikan dengan peringatan; nilai invalid kembali ke default per-key dan dicatat.
- Simpan dengan urutan: tulis file sementara di direktori yang sama → flush/fsync bila tersedia → validasi hasil → os.replace.
- Jika penyimpanan gagal, pertahankan file lama dan laporkan kegagalan. Jangan diam-diam mengklaim tersimpan.
- Jangan menyimpan token ke JSON. Token dihapus dari memori saat logout/penutupan sesi sejauh memungkinkan.
- Bila kelak pengguna meminta penyimpanan token, gunakan credential manager sistem operasi dengan persetujuan eksplisit; bukan bagian implementasi awal.

## 8. ProtectionService

- API konseptual: `is_protected(repository)`, `assert_allowed(repository, action)`, `set_protection(repository, enabled)`.
- Semua use case mutasi memanggil layanan ini; menyembunyikan tombol bukan kontrol keamanan.
- Kunci: repository_id, fallback owner/name kanonis.
- Migrasi daftar lama berbasis nama tidak boleh menebak pemilik. Entri ambigu harus ditandai untuk diselesaikan pengguna; jangan otomatis melindungi repo yang salah atau melepas perlindungan.
- Keputusan kebijakan V9: read-only melarang perubahan isi dan branch (upload, rename/move file, delete file/folder, transfer sebagai sumber/tujuan, perubahan ref), tetapi **tidak otomatis melarang rename/delete repository**. Aksi admin tersebut tetap memerlukan peringatan eksplisit terpisah dan konfirmasi destruktif. UI wajib menjelaskan perbedaan ini.
- Semua operasi administratif harus melewati AdminPolicy terpisah dan pemeriksaan izin GitHub.

## 9. JobManager dan shutdown

Status job: queued → running → (cancelling) → success | failed | cancelled | partial | uncertain | conflict.

Setiap Job:
- `job_id`, `operation_id`, `kind`, `status`, `stage`, `progress_current`, `progress_total`, `message`, `cancellable`, `cancel_requested`, `started_at`, `finished_at`, `result`.
- Worker tidak boleh mengakses widget Tkinter. Worker mengirim event immutable ke queue.
- Hanya thread UI yang mengonsumsi queue dan memperbarui widget.
- Pembatalan kooperatif hanya pada safe points yang dideklarasikan use case.
- Setelah mutasi remote dimulai, tombol batal berubah menjadi “minta berhenti setelah tahap aman” atau dinonaktifkan sesuai kontrak; tidak boleh mengklaim rollback.
- Job yang menyentuh branch/repository sama harus diserialisasi atau memakai mekanisme konflik yang eksplisit. Job baca dapat berjalan paralel dengan batas concurrency.
- Shutdown: blokir job baru → minta pembatalan untuk job yang cancellable → tunggu operasi non-cancellable sampai batas aman → rekonsiliasi status mutasi yang tidak pasti → simpan konfigurasi/log → hentikan polling queue → tutup UI.
- Jangan memakai daemon worker sebagai satu-satunya strategi shutdown.

## 10. DownloadManager

- Sebelum unduh, periksa tujuan lokal dan minta kebijakan jika file sudah ada: skip, replace setelah konfirmasi, atau nama alternatif.
- Unduh ke file sementara unik `.part` di direktori tujuan.
- Validasi status HTTP, ukuran jika tersedia, dan penyelesaian stream.
- Flush dan atomic replace setelah validasi.
- Jika gagal/batal, hapus file sementara dan jangan mengubah file tujuan lama.
- Hindari path traversal; nama/path remote harus dipastikan berada di dalam direktori tujuan yang dipilih.
- Untuk folder, laporkan jumlah berhasil/gagal dan jangan menyebut keseluruhan sukses bila ada kegagalan.

## 11. Transfer lintas repository

Transfer copy/move bukan transaksi atomik lintas dua repository.
- Ambil snapshot sumber dan tujuan secara terpisah.
- Validasi semua sumber, target path, protection, ukuran, dan collision sebelum copy.
- Copy tujuan dalam satu commit bila batas API/ukuran mengizinkan.
- Verifikasi commit tujuan dan refresh snapshot tujuan.
- Untuk move, sebelum delete sumber ambil HEAD/snapshot sumber terbaru dan cocokkan setiap source SHA dengan yang disalin.
- Jika source berubah, jangan hapus sumber; hasil partial/conflict dengan tujuan tetap ada.
- Jika delete sumber gagal, jangan otomatis menghapus salinan tujuan. Beri petunjuk pemulihan manual.
- Catat kedua repository, branch, commit SHA, serta langkah yang berhasil.

## 12. Validasi path dan branch

Path repository:
- Simpan bentuk kanonis POSIX dengan slash.
- Tolak path absolut, slash awal/akhir, backslash, segmen kosong, `.`, `..`, karakter kontrol, null byte, dan bentuk yang tidak portabel menurut kebijakan V9.
- Tolak nama segmen Windows reserved (CON, PRN, AUX, NUL, COM1–COM9, LPT1–LPT9), trailing dot/space, serta separator alternatif.
- Validasi setiap segmen, bukan hanya keseluruhan string.
- Normalisasi tidak boleh diam-diam mengubah nama sehingga tujuan berbeda; tampilkan hasil normalisasi untuk konfirmasi bila perlu.

Branch:
- Terapkan aturan setara `git check-ref-format`: tidak kosong, tidak diawali/diakhiri slash, tidak ada segmen kosong, `..`, `@{`, backslash, spasi, karakter kontrol, `~ ^ : ? * [`, atau komponen yang diakhiri `.lock`; tidak boleh diakhiri titik.
- Tetapkan tes batas dan gunakan validasi server sebagai pemeriksaan akhir. Jangan menganggap regex sederhana sudah cukup.

## 13. Kontrak use case mutasi

| Use case | Wajib precondition | Perilaku konflik |
|---|---|---|
| Upload multi-file | expected HEAD; tujuan absent/present SHA; fingerprint preview; ukuran/duplikat | Stop seluruh commit, refresh dan preview ulang |
| Create folder | expected HEAD; cek path dan tree completeness | Stop bila tree tidak lengkap dan konflik tak dapat diverifikasi |
| Rename/move file | source SHA + destination absent + expected HEAD | Jangan hapus sumber bila salinan/tujuan belum terverifikasi |
| Rename/move folder | tree lengkap; seluruh source path/SHA; destination bebas; larangan move ke descendant | Stop seluruh operasi bila ada satu konflik |
| Delete file/folder | source SHA; tree lengkap untuk folder; expected HEAD | Tidak ada penghapusan parsial tanpa rencana eksplisit |
| Undo/revert | expected current HEAD; commit target dan parent tervalidasi | Stop jika HEAD berubah; buat commit baru, jangan hapus sejarah |
| Transfer copy/move | snapshot dua repo; seluruh source SHA; tujuan bebas; protection kedua sisi | Move hanya hapus sumber setelah verifikasi tujuan dan sumber terbaru |
| Rename/delete repository | identity dan izin admin; konfirmasi eksplisit | Tidak retry buta; baca ulang metadata untuk hasil uncertain |

## 14. Pengujian keselamatan minimum sebelum mengaktifkan API nyata

Pengujian harus memakai unit test dan mock HTTP terlebih dahulu. Operasi destructive live dilarang pada tahap ini.

1. HEAD berubah antara preview dan commit → tidak ada request mutasi.
2. SHA sumber berubah sebelum delete → tidak ada penghapusan.
3. Destination path muncul setelah preview → tidak ada overwrite.
4. Tree truncated → operasi folder yang memerlukan tree lengkap ditolak.
5. Timeout setelah POST commit → tidak ada POST ulang otomatis; hasil uncertain direkonsiliasi.
6. Ref berubah sebelum update → update non-force/expected SHA ditolak; tidak force.
7. Token tidak muncul di file konfigurasi, log, exception, maupun URL.
8. Config rusak/tipe salah/gagal tulis → default aman dan file lama tetap utuh.
9. Job dibatalkan sebelum mutasi → status cancelled; setelah mutasi dimulai → status sesuai hasil/uncertain, bukan rollback palsu.
10. Shutdown saat job berjalan → tidak ada callback ke widget yang sudah dihancurkan dan tidak ada penulisan yang dibiarkan tanpa status.
11. Dua repo bernama sama dari owner berbeda → perlindungan tidak tertukar.
12. Download collision dan stream gagal → file lokal lama tetap utuh.
13. Transfer copy sukses, delete sumber gagal → partial; tujuan dipertahankan.
14. Semua mutasi melalui ProtectionService dan AdminPolicy.
15. Ketiga skin memanggil service yang sama dan memiliki akses ke semua fitur.

## 15. Urutan implementasi setelah kontrak disetujui

Tahap A — kontrak & test harness: model, error, mock transport, test precondition.  
Tahap B — fondasi aman: ConfigurationStore, GitHubClient read-only, ProtectionService, JobManager.  
Tahap C — snapshot read-only: repo/branch/tree, pencarian, isi file, pagination/truncation.  
Tahap D — download & backup.  
Tahap E — mutasi satu repository: upload multi-file, create folder, rename/move/delete dengan precondition.  
Tahap F — branch/repository administration dan perlindungan.  
Tahap G — transfer lintas repo, comparison/sync, undo, history.  
Tahap H — regresi fitur F01–F60 di ketiga skin.

Setiap tahap harus memiliki unit test, mock integration test, bukti uji manual yang diperlukan, dan pembaruan matriks F01–F60. Jangan lompat ke tahap berikutnya bila tes keselamatan tahap berjalan belum lulus.

## 16. Keputusan yang perlu dikonfirmasi sebelum implementasi

Rancangan default yang direkomendasikan:
1. Repository read-only melindungi perubahan isi/branch, tetapi bukan rename/delete repository; admin action memakai pengamanan tersendiri.
2. Jika snapshot basi, batalkan dan minta refresh/preview ulang; jangan melakukan auto-merge atau overwrite otomatis.
3. Transfer move yang gagal menghapus sumber meninggalkan salinan tujuan dan melaporkan partial; jangan rollback otomatis.
4. Token tidak disimpan antar sesi pada versi awal.
5. File yang sudah ada saat download tidak ditimpa tanpa pilihan eksplisit.

Sampai keputusan ini disetujui dan tes keselamatan tersedia, seluruh operasi nyata tetap nonaktif.
