# MATRIKS KESETARAAN FITUR V8 → V9

Tanggal audit: 30 November 2026

## 1. Tujuan dan aturan audit

Dokumen ini menjadi daftar kendali agar semua kemampuan GitHub Transfer Tool V8 dipertahankan saat dibangun ulang di V9.

Sumber audit:
- `Versi_Manajemen_Repo/GitHub_Transfer_Tool_V8_Manajemen_Repo.py`
- `Versi_Manajemen_Repo/PETUNJUK_PENGGUNAAN.md`

Versi sumber V8 yang diperiksa:
- Git blob SHA: `7f4af44e9fc8a0638573046165679449dffa5c6b`
- Panjang: 157.486 karakter
- Jumlah baris: 3.263
- Kelas utama: `AturanAbaikan`, `GH`, beberapa dialog, dan `App`.
- Audit struktur menemukan 138 metode di dalam kelas-kelas tersebut.

**PENTING:** audit ini adalah inventaris statis dari source dan petunjuk V8, bukan bukti semua fungsi sudah diuji runtime. Status awal semua fitur untuk V9 adalah BELUM DIIMPLEMENTASIKAN / BELUM DIVERIFIKASI, kecuali UI prototipe yang memang hanya simulasi.

## 2. Status implementasi

Arti status:
- **Ada di prototipe UI**: halaman/tombol visual tersedia, tetapi operasi belum terhubung.
- **Belum diimplementasikan**: belum ada fungsi kerja V9.
- **Belum diuji**: kode/fungsi mungkin sudah ada, tetapi belum diverifikasi.
- **Lulus** hanya boleh diberikan setelah pengujian yang sesuai benar-benar dilakukan.

## 3. Matriks fitur

| ID | Kelompok | Fitur V8 yang wajib dipertahankan | Bukti/area V8 | Status V9 saat audit |
|---|---|---|---|---|
| F01 | Koneksi | Memasukkan token GitHub dan menghubungkan akun | `App.connect`, `GH.req` | Belum diimplementasikan |
| F02 | Koneksi | Menampilkan pengguna dan repository yang dapat diakses token | `GH.user`, `GH.repos`, `App.refresh` | Belum diimplementasikan |
| F03 | Repository | Daftar semua repository, pencarian, buka repository | `App.repositori_saya`, `App.load_repo` | Ada halaman simulasi; operasi belum diimplementasikan |
| F04 | Repository | Menampilkan visibilitas, branch utama, waktu pembaruan, dan status perlindungan | Dialog daftar repository | Ada halaman simulasi; operasi belum diimplementasikan |
| F05 | Repository | Membuat repository privat/publik, pemilik akun/organisasi, README, .gitignore, lisensi | `DialogRepoBaru`, `GH.orgs`, `GH.buat_repo`, `App.repo_baru` | Ada halaman simulasi; operasi belum diimplementasikan |
| F06 | Repository | Mengganti nama repository | `GH.ganti_nama_repo`, `App._ganti_nama_repository` | Ada halaman simulasi; operasi belum diimplementasikan |
| F07 | Repository | Menghapus repository dengan konfirmasi berlapis dan ketik nama lengkap | `GH.hapus_repo`, `App._hapus_repository` | Ada halaman simulasi; operasi belum diimplementasikan |
| F08 | Perlindungan | Mengaktifkan/menonaktifkan perlindungan repository dan menyimpan pengaturan | Dialog repository, `guard`, pengaturan JSON | Ada halaman simulasi; operasi belum diimplementasikan |
| F09 | Branch | Memuat daftar branch dan membuka branch | `GH.branches`, `App._pilih_branch` | Ada halaman simulasi; operasi belum diimplementasikan |
| F10 | Branch | Membuat branch dari branch aktif | `GH.buat_branch`, `App.branch_baru` | Ada halaman simulasi; operasi belum diimplementasikan |
| F11 | Branch | Mengganti nama branch | `GH.ganti_nama_branch`, `App.ganti_nama_branch` | Ada halaman simulasi; operasi belum diimplementasikan |
| F12 | Branch | Menghapus branch dengan perlindungan branch utama | `GH.hapus_branch`, `App.hapus_branch` | Ada halaman simulasi; operasi belum diimplementasikan |
| F13 | File Manager | Menampilkan pohon folder dan file dari branch aktif | `GH.tree`, `App.load_tree`, `App._terapkan_pohon` | Ada halaman simulasi; operasi belum diimplementasikan |
| F14 | File Manager | Multi-select file/folder dan pemilihan isi folder | `App.selected`, dialog transfer | Ada halaman simulasi; operasi belum diimplementasikan |
| F15 | File Manager | Membuat folder | `App.buat_folder` | Ada halaman simulasi; operasi belum diimplementasikan |
| F16 | File Manager | Mengunggah satu atau banyak file | `App.upload_files`, `App._mulai_unggah` | Ada halaman simulasi; operasi belum diimplementasikan |
| F17 | File Manager | Mengunggah seluruh folder dengan struktur subfolder | `App.upload_folder`, `App._rencana` | Ada halaman simulasi; operasi belum diimplementasikan |
| F18 | File Manager | Konfirmasi unggah: tujuan, file baru/berubah/sama, konflik, pesan commit | `DialogUnggah` | Ada halaman simulasi; operasi belum diimplementasikan |
| F19 | File Manager | Aturan abaikan bawaan dan isi .gitignore | `AturanAbaikan` | Belum diimplementasikan |
| F20 | File Manager | Banyak perubahan dikirim dalam satu commit | `GH.commit_perubahan`, `App._kirim` | Belum diimplementasikan |
| F21 | File Manager | Mengunduh file melalui Git Blob API, termasuk file besar | `GH.blob`, `App.unduh` | Belum diimplementasikan |
| F22 | File Manager | Menghapus file dan folder | `App.hapus`, `GH.commit_perubahan` | Ada halaman simulasi; operasi belum diimplementasikan |
| F23 | File Manager | Mengganti nama file/folder | Dialog nama baru, `App.ganti_nama` | Ada halaman simulasi; operasi belum diimplementasikan |
| F24 | File Manager | Memindahkan file/folder di dalam repository | `App.pindahkan_terpilih` | Ada halaman simulasi; operasi belum diimplementasikan |
| F25 | File Manager | Memilih folder tujuan melalui pohon repository | Dialog pemilihan folder tujuan | Ada halaman simulasi; operasi belum diimplementasikan |
| F26 | File Manager | Melihat isi file teks | `GH.blob`, `DialogTeks`, `App.lihat_berkas` | Ada halaman simulasi; operasi belum diimplementasikan |
| F27 | File Manager | Melihat perbedaan isi file dan normalisasi akhir baris CRLF/LF | `buat_diff`, `App.tampil_diff` | Belum diimplementasikan |
| F28 | Transfer | Menyalin file/folder antar repository tanpa menghapus sumber | `App.transfer_antar_repo` | Ada halaman simulasi; operasi belum diimplementasikan |
| F29 | Transfer | Memindahkan antar repository: salin tujuan dahulu, baru hapus sumber | `App.transfer_antar_repo` | Ada halaman simulasi; operasi belum diimplementasikan |
| F30 | Transfer | Memilih repository tujuan dan folder tujuan | Dialog transfer antar repository | Ada halaman simulasi; operasi belum diimplementasikan |
| F31 | Transfer | Menolak konflik nama/lokasi dan tidak menimpa otomatis | Validasi transfer | Belum diimplementasikan |
| F32 | Transfer | Menangani kondisi parsial jika salin sukses tetapi hapus sumber gagal | Petunjuk penggunaan V8 | Belum diimplementasikan |
| F33 | Pencarian | Pencarian nama file/folder | `App._tunda_cari`, `App._saringan` | Ada halaman simulasi; operasi belum diimplementasikan |
| F34 | Pencarian | Filter jenis/ekstensi | `App._isi_ext`, `App._saringan` | Ada halaman simulasi; operasi belum diimplementasikan |
| F35 | Pencarian | Filter waktu 24 jam, 7 hari, 30 hari | `App._label_tanggal`, `App._saringan` | Ada halaman simulasi; operasi belum diimplementasikan |
| F36 | Pencarian | Tampilan datar tanpa hierarki folder | `App._ganti_datar` | Ada halaman simulasi; operasi belum diimplementasikan |
| F37 | Pencarian | Urut nama, jenis, ukuran, tanggal; folder di atas; arah urutan dibalik saat klik ulang | `App.sort_by`, `App._urut` | Belum diimplementasikan |
| F38 | Pencarian | Memuat tanggal file dari riwayat commit bertahap | `App.start_dates`, `App._muat_tanggal` | Belum diimplementasikan |
| F39 | Perbandingan | Membandingkan folder lokal dengan folder repository | `App.bandingkan_lokal`, `App._rencana_bandingkan` | Ada halaman simulasi; operasi belum diimplementasikan |
| F40 | Perbandingan | Mengelompokkan file baru, berbeda, hanya di repo, sama, konflik, terlalu besar | `App._rencana_bandingkan` | Belum diimplementasikan |
| F41 | Perbandingan | Memilih perubahan yang diterapkan dan mengirim dalam satu commit | `DialogBandingkan`, `App._kirim_sinkron` | Belum diimplementasikan |
| F42 | Perbandingan | Peringatan jika file lokal lebih lama dari versi repo | `App._rencana_bandingkan` | Belum diimplementasikan |
| F43 | Riwayat | Menampilkan riwayat aktivitas lokal aplikasi | `App.log`, `App.lihat_riwayat` | Ada halaman simulasi; operasi belum diimplementasikan |
| F44 | Undo | Mengurungkan commit terakhir melalui commit revert baru; tidak menghapus riwayat | `App.urungkan_commit`, `GH.commit_pohon` | Ada halaman simulasi; operasi belum diimplementasikan |
| F45 | Backup | Mengunduh repository/branch sebagai ZIP | `GH.zipball`, `App.cadangkan_zip` | Ada halaman simulasi; operasi belum diimplementasikan |
| F46 | Tugas | Operasi unggah, unduh, muat, dan hapus berjalan di latar belakang | `App.run_job`, `App._pump` | Belum diimplementasikan |
| F47 | Tugas | Indikator progres dan informasi operasi berjalan | `App._progress` | Ada komponen UI simulasi; operasi belum diimplementasikan |
| F48 | Tugas | Membatalkan operasi yang mendukung pembatalan | `App.batalkan`, `Cancelled` | Belum diimplementasikan |
| F49 | Keamanan | Pemeriksaan token/izin dan penanganan error GitHub | `GH.req`, `GitHubError` | Belum diimplementasikan |
| F50 | Keamanan | Mencegah operasi perubahan pada repository terlindungi | `App.guard` | Ada halaman simulasi; operasi belum diimplementasikan |
| F51 | Keamanan | Konfirmasi tindakan berisiko dan peringatan kondisi parsial | Berbagai dialog dan guard | Ada dialog simulasi; operasi belum diimplementasikan |
| F52 | Tautan | Salin path file/folder terpilih | `App.salin_path` | Ada halaman simulasi; operasi belum diimplementasikan |
| F53 | Tautan | Salin link repository, branch, file, folder | `App.salin_link_repo`, `salin_link_branch`, `salin_link_item` | Ada halaman simulasi; operasi belum diimplementasikan |
| F54 | Tautan | Buka item terpilih di browser | `App.buka_browser` | Belum diimplementasikan |
| F55 | UI | Tema terang/gelap dan mengingat pilihan | `App.ganti_tema`, `App.apply_theme`, pengaturan JSON | Tema tersedia di prototipe; penyimpanan pilihan belum diverifikasi |
| F56 | UI | Mengingat ukuran jendela aplikasi | `App._tutup`, pengaturan JSON | Belum diimplementasikan |
| F57 | UI | Menu konteks klik kanan dan aksi terkait pilihan | `App._menu_klik` | Belum diimplementasikan |
| F58 | UI | Tombol segarkan/F5 dan muat ulang data | `App.refresh` | Ada halaman simulasi; operasi belum diimplementasikan |
| F59 | UI | Dialog pemilihan, konfirmasi, dan hasil operasi yang jelas | Berbagai kelas Dialog | Sebagian simulasi UI tersedia |
| F60 | UI | Semua fungsi tersedia melalui seluruh skin | Keputusan desain V9 | Tiga skin tersedia; pengguna melaporkan uji lima langkah berhasil |

## 4. Aturan desain dan perilaku yang tidak boleh hilang

1. Upload banyak file harus tetap dapat dibuat dalam satu commit bila sesuai perilaku V8.
2. Rename/move harus mempertahankan struktur folder dan meminta tujuan dengan jelas.
3. Transfer lintas repository adalah operasi dua tahap, bukan transaksi atomik. Jika hapus sumber gagal, sumber harus tetap aman dan status parsial dilaporkan.
4. Konflik tujuan tidak boleh ditimpa diam-diam.
5. Penghapusan repository harus memiliki pengamanan berlapis.
6. Undo harus membuat commit revert baru, bukan menghapus riwayat.
7. Perbandingan lokal harus memperingatkan kemungkinan file lokal lebih lama.
8. Operasi jaringan yang lama tidak boleh membekukan UI; gunakan worker/background job dengan komunikasi aman ke Tkinter.
9. Pembatalan harus dihormati pada tahapan yang mendukungnya.
10. Perlindungan repository harus diperiksa sebelum perubahan isi.
11. Setiap skin harus memiliki akses ke semua fitur; jangan mengimplementasikan kemampuan hanya pada satu skin.
12. Skin adalah lapisan tampilan. Mesin bisnis, validasi, keamanan, dan data harus dipakai bersama.

## 5. Temuan audit awal

- Source utama berisi 3.263 baris dan 138 metode kelas.
- Source memiliki klien GitHub khusus `GH`, aturan abaikan `AturanAbaikan`, beberapa dialog, dan kelas utama `App`.
- Petunjuk V8 menyatakan bahwa V8 mempertahankan fungsi V7 dan menambahkan daftar repository, ganti nama repository, transfer lintas repository, perlindungan repository, serta hapus repository.
- Header komentar di source masih menyebut V7 pada beberapa bagian; identitas file/release yang diaudit tetap V8 berdasarkan nama file dan dokumentasi repository. Hal ini tidak mengubah ruang lingkup audit.
- Matriks ini adalah inventaris awal. Perlu audit lebih rinci terhadap validasi, batas ukuran file, aturan token, bentuk data, error handling, dan alur konfirmasi sebelum integrasi engine.

## 6. Urutan integrasi yang disarankan

1. Fondasi: konfigurasi, penyimpanan aman, klien GitHub, penanganan error, background job.
2. Baca-saja: koneksi, daftar repo, branch, pohon file, pencarian/filter, lihat isi file.
3. Perubahan satu repo: upload, folder, rename/move, hapus, unduh, commit, progres/batal.
4. Repository/branch administration: buat, rename, hapus, perlindungan.
5. Transfer lintas repository dengan penanganan parsial.
6. Perbandingan folder lokal dan penerapan perubahan.
7. Backup ZIP, undo/revert, riwayat, salin link/path, buka browser.
8. Regresi seluruh fitur di ketiga skin dan pengujian keselamatan.

Tidak ada integrasi yang boleh dimulai sebelum kontrak data dan pengujian untuk kelompok terkait ditetapkan.

## 7. Catatan checkpoint

- Pada saat dokumen ini dibuat, V9 baru memiliki prototipe UI multi-skin dan belum memiliki operasi GitHub nyata.
- Pengguna melaporkan lima pemeriksaan UI pada tiga skin berhasil dan menyatakan menyukai hasilnya.
- Belum ada pengujian otomatis/runtime independen setelah perubahan skin.
- V8 hanya dibaca sebagai referensi; jangan ubah file V8.


## 8. Audit teknis fondasi V8 — temuan awal

| Area | Perilaku V8 yang ditemukan | Risiko/kekurangan yang harus ditangani V9 | Kontrak desain V9 |
|---|---|---|---|
| Konfigurasi | JSON lokal terpisah; default theme/sort/geometry/repo/branch/protection | Error baca/tulis ditelan; validasi tipe terbatas; tulis tidak atomik | File konfigurasi V9 terpisah, validasi schema, pesan error, simpan atomik |
| Token | Entry disamarkan; token hanya berada di memori sesi dan objek GH; tidak disimpan ke JSON | Belum ada pengelolaan kredensial lintas sesi | Jangan simpan token default; opsi kredensial kelak harus eksplisit dan memakai penyimpanan OS |
| REST client | urllib, Bearer, API version 2022-11-28, timeout 60 detik, pagination 100 | Retry default berlaku juga untuk POST; 403 izin/rate-limit belum dibedakan dengan kebijakan khusus | Retry sesuai metode; mutasi POST tidak boleh diulang buta; rekonsiliasi hasil tak pasti; hormati Retry-After/rate limit |
| Error | Mapping 401/403/404/409/422 dan error jaringan | Diagnostik internal ringkas; beberapa status lain generik | Error terstruktur: kategori, status HTTP, operasi, retryable, pesan ramah, detail diagnostik |
| Background job | Thread daemon, queue.Queue, UI polling setiap 80 ms, dua slot job | Penutupan aplikasi tidak mengoordinasikan worker; batas kepemilikan job masih implisit | Job manager terpusat, status/lifecycle jelas, shutdown aman, callback UI hanya pada thread Tkinter |
| Progres/batal | threading.Event, pembatalan kooperatif, progress callback | Tidak semua operasi dapat dibatalkan; status setelah mutasi remote perlu dibedakan dari rollback | Titik batal per tahap; status sukses/gagal/batal/parsial/tidak pasti; operasi berisiko tidak dihentikan sembarang |
| ZIP | Unduh streaming ke .part lalu os.replace; token tidak ikut ke URL redirect | Perlu uji kegagalan disk, respons tanpa Content-Length, dan shutdown | Pertahankan pola file sementara, validasi hasil, bersihkan file sementara, shutdown terkoordinasi |
| Perlindungan repo | Guard App berdasarkan nama repo; tujuan transfer juga dicek | Nama repo bukan identitas unik lintas pemilik; guard hanya kontrol aplikasi | Simpan berdasarkan repository ID atau owner/name; pusatkan guard untuk semua mutasi; migrasi aman |
| Rename/hapus repo | Rename konfirmasi; hapus dua konfirmasi + ketik owner/name; delete tidak bisa dibatalkan | Proteksi bukan larangan delete; perlu penjelasan eksplisit dan hasil remote tak pasti | Pertahankan pengamanan berlapis; jelaskan bahwa read-only bukan proteksi penghapusan; rekonsiliasi setelah timeout |

Catatan: ini temuan statis tahap awal, bukan hasil uji runtime. Tidak ada perubahan pada file V8.


## 9. Audit alur mutasi dan kontrak data — tahap 2 (30 November 2026)

Audit statis tambahan pada source V8, melanjutkan Checkpoint 06. Ruang lingkup: validasi path/branch, upload, commit multi-file, tree truncated, rename/move/delete, download, transfer lintas repository, sinkronisasi lokal, undo, dan administrasi repository.

### Temuan teknis

| ID | Area | Perilaku V8 yang diperiksa | Risiko/implikasi untuk V9 | Kontrak yang disarankan |
|---|---|---|---|---|
| M01 | Path | path_sah hanya menolak path kosong, slash awal/akhir, backslash, segmen kosong, titik, dan titik-ganda | Belum cukup sebagai validasi nama portable lintas Windows/macOS/Linux; validasi nama tunggal rename juga minimal | Validasi per segmen, karakter kontrol/reserved name, normalisasi, dan aturan portabilitas yang eksplisit |
| M02 | Branch | branch_sah memeriksa banyak karakter terlarang Git, tetapi belum sepenuhnya mereplikasi git check-ref-format per segmen | Nama yang lolos validasi aplikasi berpotensi ditolak GitHub/Git | Validasi branch berbasis aturan Git yang lengkap dan uji batas |
| M03 | Upload | Preview mengelompokkan baru/berubah/sama/bentrok/duplikat/besar; file >100 MiB dilewati; aturan abaikan dapat dioverride; banyak file menjadi satu commit | Perilaku baik yang wajib dipertahankan; keputusan preview dapat kedaluwarsa sebelum commit | Preview immutable dengan snapshot head SHA dan SHA file; revalidasi sebelum mutasi |
| M04 | Commit multi-file | commit_perubahan membaca HEAD terkini, membuat blob/tree/commit, lalu menggeser ref non-force | Tidak membandingkan SHA file yang direncanakan dengan isi terkini pada branch; perubahan kolaborator pada path sama dapat tertimpa atau terhapus walau ref update fast-forward | Terapkan precondition expected head/path SHA; bila berubah, batalkan dan minta refresh/preview ulang |
| M05 | Tree truncated | Beberapa operasi folder/transfer diblokir bila pohon terpotong | Upload dan pembuatan folder masih mengandalkan cache entries yang mungkin tidak lengkap; konflik tersembunyi berpotensi tidak terdeteksi | Semua operasi yang memerlukan deteksi konflik lengkap harus menolak tree truncated atau melakukan pemeriksaan path langsung |
| M06 | Rename/move | File/folder dipindah dengan menambahkan path baru dan menghapus path lama dalam satu commit; folder diblokir saat tree truncated | Mengandalkan daftar entries dan SHA lama; perubahan remote setelah pohon dimuat bisa membuat data baru terhapus atau versi lama yang dipindahkan | Validasi ulang setiap sumber dan tujuan terhadap snapshot terbaru; cegah move ke descendant dan collision |
| M07 | Delete | File/folder dihapus dalam satu commit; folder memerlukan konfirmasi ketik HAPUS dan tree lengkap | Penghapusan berdasarkan path tanpa precondition SHA dapat menghapus versi terbaru yang berubah setelah daftar dimuat | Hapus hanya bila expected SHA masih cocok; tampilkan perubahan sejak preview |
| M08 | Download | Blob diunduh lalu ditulis langsung dengan write_bytes ke tujuan lokal | File lokal dengan nama sama dapat tertimpa tanpa konfirmasi; kegagalan di tengah penulisan dapat meninggalkan file parsial | Deteksi collision lokal; kebijakan skip/replace/rename eksplisit; tulis ke .part lalu atomic replace |
| M09 | Transfer lintas repo | Tujuan diperiksa untuk konflik; copy dilakukan dahulu, move menghapus sumber dalam commit terpisah; error penghapusan dilaporkan | Sumber memakai SHA cache lama, sementara delete berdasarkan path; perubahan sumber sesudah pemuatan dapat menyebabkan versi baru terhapus. Operasi lintas repo tidak atomik | Snapshot kedua repository/branch; verifikasi ulang source SHA dan destination head/conflict sebelum copy; setelah copy sukses, verifikasi source SHA lagi sebelum delete; laporkan status parsial |
| M10 | Sinkronisasi lokal | Perbandingan mengelompokkan baru/beda/repo-only/sama/bentrok/besar; cek tanggal GitHub untuk maksimum 60 file beda yang tanggalnya belum diketahui | File beda di luar 60 kandidat tidak memperoleh pemeriksaan tanggal; peringatan lokal lebih lama mungkin tidak lengkap | Tampilkan cakupan pemeriksaan dan status tanggal tidak diketahui; sediakan pemeriksaan penuh yang dapat dilanjutkan |
| M11 | Undo | Undo hanya untuk commit terakhir dengan satu parent; membuat commit baru berisi tree parent, riwayat tidak dihapus | Perilaku aman secara historis; hasil tetap dapat konflik jika branch berubah setelah konfirmasi | Pertahankan revert commit; ikat tindakan pada head SHA yang ditinjau dan batalkan jika head berubah |
| M12 | Repo admin | Delete repository memakai dua konfirmasi dan ketik full_name; rename memakai konfirmasi | Guard read-only tidak dipanggil langsung oleh fungsi rename/delete repository; delete hanya memberi peringatan tambahan bila protected | Definisikan apakah read-only melarang rename/delete; enforcement terpusat dan konsisten, tanpa mengandalkan peringatan saja |

### Urutan risiko yang harus ditangani sebelum operasi nyata V9

1. **Kritis:** cegah overwrite/delete berdasarkan snapshot basi (M04, M06, M07, M09).
2. **Tinggi:** cegah konflik tersembunyi pada tree truncated (M05).
3. **Tinggi:** lindungi file lokal saat download (M08).
4. **Tinggi:** definisikan cakupan perlindungan repository (M12).
5. **Menengah:** lengkapi validasi path/branch (M01, M02).
6. **Menengah:** transparansi batas pemeriksaan tanggal (M10).

### Batas pemeriksaan

- Audit bersifat statis berdasarkan source V8 pada branch main.
- Tidak menjalankan operasi GitHub nyata dan tidak mengubah file V8.
- Temuan merupakan risiko desain yang perlu dikonfirmasi melalui pengujian terkontrol sebelum implementasi final.


## 10. Kontrak engine V9 — rancangan tahap 08

Dokumen lengkap: `KONTRAK_ENGINE_V9.md`.

| Kelompok | Kontrak minimum V9 | Keterkaitan matriks |
|---|---|---|
| Identitas/snapshot | RepositoryIdentity, BranchSnapshot immutable, TreeEntry, tree_complete/truncation_reason | F01–F18, F33–F42 |
| Mutasi aman | MutationPlan, expected_head_sha, expected path state/SHA, preview fingerprint, non-force ref update | F19–F32, F41, F44 |
| GitHub client | Error terstruktur, timeout, pagination, rate-limit, retry berdasar idempotensi; no blind POST retry | F01–F04, F19–F25, F45, F49 |
| Config/token | Config V9 terpisah, schema validation, atomic write, token memory-only default | F55–F56, F49 |
| Background job | Lifecycle/status, queue event immutable, progress, cooperative cancel, shutdown coordinator | F46–F48 |
| Protection | repository_id atau owner/name; semua mutasi melalui guard; admin policy terpisah | F50–F51, F05–F12 |
| Download | Collision policy, .part staging, validasi stream, atomic replace | F23–F25, F45 |
| Transfer | Snapshot dua repo, verifikasi tujuan, verifikasi ulang source SHA sebelum delete, partial outcome | F28–F32 |
| Validasi | Path portable per-segment; branch setara aturan Git ref | F13–F18, F19–F22 |
| Skin/UI | Ketiga skin memanggil application services sama; tidak ada akses API langsung dari skin | F55–F60 dan seluruh F01–F54 |

### Gate sebelum implementasi
- Semua 15 tes keselamatan pada bagian 14 `KONTRAK_ENGINE_V9.md` harus direncanakan dan kemudian lulus pada unit/mock test yang relevan.
- Tidak ada operasi mutasi live sampai mock test precondition, retry, partial/uncertain outcome, protection, dan shutdown lulus.
- Status semua F01–F60 tetap belum operasional sampai fitur masing-masing benar-benar diimplementasikan dan diuji.
- Dokumen kontrak merupakan rancangan; belum ada kode engine baru.


## 11. Status implementasi kontrak tahap A — Checkpoint 09

| Artefak | Status | Bukti |
|---|---|---|
| RepositoryIdentity | Prototipe awal | `engine_v9/contracts.py` |
| SnapshotState | Prototipe awal | `engine_v9/contracts.py` |
| PathPrecondition / MutationPlan | Prototipe awal | `engine_v9/contracts.py` |
| AppError / OperationResult | Model awal | `engine_v9/contracts.py` |
| Precondition validator | Unit-tested | HEAD, path SHA, collision, tree completeness |
| Retry policy | Unit-tested | GET retry terbatas; mutasi rekonsiliasi |
| ProtectionService | Unit-tested | Identitas repo dan pemisahan admin action |
| Mock transport | Belum dibuat | Tahap A berikutnya |
| Job lifecycle/cancellation | Belum dibuat | Tahap A/B |
| ConfigStore / DownloadManager / GitHubClient | Belum dibuat | Tahap B/D |
| Operasi GitHub nyata | Nonaktif | Tidak ada koneksi jaringan dalam prototipe |

13 unit test awal lulus pada salinan kerja lokal. Status tersebut tidak boleh ditafsirkan sebagai fitur F01–F60 sudah selesai; kesetaraan fitur tetap belum dibuktikan sampai implementasi dan regresi lengkap.

## 12. Bukti implementasi fondasi keselamatan V9 — Checkpoint 10

| Area kontrak | Implementasi prototipe | Bukti uji | Status |
|---|---|---|---|
| Validasi branch | `engine_v9/validation.py`, dipakai oleh SnapshotState dan MutationPlan | Nama valid dan pola ref terlarang | Unit-tested awal |
| Validasi path | `engine_v9/validation.py`, dipakai PathPrecondition | Traversal, reserved Windows names, trailing dot, backslash, karakter terlarang | Unit-tested awal |
| Retry aman | `engine_v9/policies.py` + `transport.py` | GET timeout retry; POST timeout/503 tidak retry buta | Mock-tested |
| Job lifecycle | `engine_v9/jobs.py` | Progress monoton, cancel sebelum mutasi, uncertain sesudah mutasi | Unit-tested awal |
| Partial/uncertain | `OperationStatus` dan `JobState` | Representasi status partial/uncertain | Unit-tested model; workflow transfer belum diuji |
| Transport | Protocol + ScriptedMockTransport | Respons skrip deterministik; tidak ada jaringan | Mock-tested |

### Batas status kesetaraan
Tabel ini hanya bukti fondasi keselamatan. Ini **tidak** mengubah status fitur V8 F01–F60 menjadi selesai/tersedia di V9. Fitur aplikasi belum terhubung ke GitHub dan seluruh operasi tetap belum operasional.


## 13. Bukti kontrak transfer lintas repository — Checkpoint 11

| Skenario | Pengamanan V9 saat ini | Bukti uji |
|---|---|---|
| Snapshot sumber/tujuan basi | Tolak sebelum copy | Unit test |
| Path tujuan sudah ada | Tolak, tanpa overwrite | Unit test |
| SHA sumber berubah sejak preview | Tolak transfer | Unit test |
| Tree truncated untuk folder | Tolak transfer folder | Unit test |
| Tujuan tidak memiliki blob identik | PARTIAL; sumber tetap dipertahankan | Unit test |
| Sumber berubah setelah copy | Jangan hapus sumber | Unit test |
| Copy sukses, delete sumber gagal | PARTIAL; tujuan tetap ada | Unit test |
| Delete sumber timeout/tidak pasti | UNCERTAIN; jangan retry buta | Unit test |
| Copy-only | SUCCESS setelah tujuan diverifikasi | Unit test |

Catatan: yang diuji adalah kontrak dan klasifikasi hasil lokal, bukan operasi GitHub nyata. Fitur transfer V8 belum dianggap sudah tersedia di V9. Implementasi adapter/API tetap belum dimulai.

## 9. Checkpoint 12 — Mock Workflow Adapter

Status: prototipe mock workflow; belum operasional dan tidak terhubung ke GitHub.

| Tahapan/perilaku | Implementasi | Bukti uji khusus |
|---|---|---|
| Preflight dua snapshot dan path | `MockTransferWorkflowAdapter.execute` memanggil `validate_transfer_plan` | Conflict tujuan berhenti sebelum copy |
| Copy tujuan | `MockTransferBackend.copy_to_destination` | Copy tidak terkonfirmasi menghentikan alur |
| Verifikasi tujuan | `verify_destination` lalu cocokkan setiap destination SHA dengan source SHA | SHA tujuan salah tidak memicu refresh/delete |
| Refresh sumber | `refresh_source` setelah verifikasi tujuan | Log urutan membuktikan refresh terjadi sesudah verify |
| Revalidasi sumber | `verify_destination_and_source_before_delete` | Source SHA berubah menghentikan delete |
| Delete dengan latest HEAD | Satu-satunya call site delete menerima HEAD hasil refresh | Tes memastikan latest HEAD dipakai |
| Delete failure/uncertain | Hasil PARTIAL/UNCERTAIN; tanpa retry dan tanpa rollback tujuan | Tes memastikan delete maksimal satu kali |
| Copy-only | Berhenti setelah tujuan terverifikasi | Tidak ada refresh/delete |
| Operasi live | Tidak tersedia | Tidak ada HTTP/API/token/jaringan |

File baru: `engine_v9/workflow_adapter.py`, `tests/test_workflow_adapter.py`.

Tes adapter khusus: 10 skenario lulus pada harness lokal terisolasi. Pengujian regresi lengkap pada salinan branch belum dinyatakan lulus. Status F01–F60 tetap mengikuti implementasi masing-masing; mock workflow ini bukan fitur transfer GitHub operasional.

## 10. Checkpoint 13 — multi-file dan portable path safety

| Kontrol | Implementasi | Status bukti |
|---|---|---|
| Case-insensitive collision | NFC + casefold collision key | Tes ditambahkan; belum ada hasil run penuh |
| Unicode composed/decomposed | Unicode NFC normalization | Tes ditambahkan; belum ada hasil run penuh |
| File-vs-folder prefix collision | Pemeriksaan prefix pada path canonical | Tes ditambahkan; belum ada hasil run penuh |
| Multi-file destination verification | Semua destination SHA diverifikasi sebelum source delete | Tes ditambahkan |
| Multi-file source refresh | Semua source SHA diperiksa ulang sebelum delete | Tes ditambahkan |
| Satu item gagal | Seluruh operasi delete ditahan | Tes ditambahkan |
| CI | Workflow read-only compileall + unittest | File tersedia; run belum terlihat saat checkpoint |

Suite diharapkan berisi 56 test methods. Belum boleh dicatat lulus sampai hasil CI atau eksekusi lokal lengkap tersedia. Tidak ada pengujian filesystem Windows/macOS nyata.


### Hasil regresi Checkpoint 13
GitHub Actions run `46357361704` menyelesaikan compileall dan seluruh **56/56 unittest** dengan status SUCCESS pada Ubuntu/Python 3.11. Dua kegagalan integrasi awal telah diperbaiki sebelum run sukses. Belum ada pengujian filesystem Windows/macOS nyata.


## 11. Checkpoint 14 — JobLifecycle/cancellation

| Perilaku | Hasil kontrak mock |
|---|---|
| Cancel sebelum copy | CANCELLED; tidak ada backend mutation |
| Cancel sesudah copy | Tujuan tetap diverifikasi; move berhenti sebelum refresh/delete jika diminta |
| Cancel sesudah verify | Move berhenti sebelum refresh/delete |
| Cancel sesudah refresh | Sumber telah dibaca ulang; delete tidak dipanggil |
| Cancel sesudah delete dimulai | Hasil mengikuti SUCCESS/PARTIAL/UNCERTAIN yang diketahui |
| Copy-only, cancel terlambat | SUCCESS jika tujuan telah terverifikasi |
| Job ID mismatch | Ditolak sebelum workflow |

CI run `46357501688`: compileall sukses dan 63/63 tes lulus. Batas: belum menguji race condition thread atau pembatalan di tengah HTTP request; tidak ada HTTP/live API di prototipe.


## 12. Checkpoint 15 — exception/timeout workflow

| Tahap | Hasil aman ketika exception |
|---|---|
| Copy sebelum/sesudah commit | UNCERTAIN; jangan retry tanpa rekonsiliasi |
| Verifikasi tujuan | PARTIAL; sumber tetap |
| Refresh sumber | PARTIAL; delete ditahan |
| Delete sebelum/sesudah efek | UNCERTAIN; jangan retry sebelum cek sumber |

GitHub Actions run `46357610113`: compileall sukses dan 69/69 tes lulus. Timeout masih disimulasikan di memory, belum merupakan uji jaringan nyata.
