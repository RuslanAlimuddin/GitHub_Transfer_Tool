# GitHub Transfer Tool V8 – Manajemen Repository

Versi terpisah berbasis V7 Multi Pilih. Tidak menimpa V5, V6, V7, atau folder Versi_Multi_Pilih.

## Fitur baru

1. **Semua repository**: tombol untuk menampilkan repository yang dapat diakses token, mencari, membuka, dan melihat branch utama/visibilitas.
2. **Ganti nama repository**: pilih repository pada jendela Semua Repository, klik tombol Ganti nama, masukkan nama baru, lalu setujui konfirmasi. GitHub mempertahankan isi, branch, file, dan riwayat commit. URL berubah; perbarui konfigurasi lokal, skrip, atau layanan eksternal yang masih memakai URL lama. GitHub biasanya mengalihkan tautan web lama, tetapi jangan mengandalkan pengalihan untuk semua integrasi.
3. **Salin/pindahkan antar repository**: pilih file/folder dari repository aktif, pilih repository tujuan, lalu pilih folder tujuan melalui pohon folder.
   - Salin: sumber tetap ada.
   - Pindahkan: file dikirim dahulu ke repository tujuan, kemudian dihapus dari repository sumber.
   - Folder dan isi di dalamnya dipertahankan strukturnya.
   - Konflik nama/lokasi ditolak; tidak ada penimpaan otomatis.
   - Branch tujuan menggunakan branch utama repository tujuan.
   - Karena GitHub tidak menyediakan transaksi atomik lintas repository, jika penyalinan berhasil tetapi penghapusan sumber gagal, aplikasi memberi peringatan dan file sumber tetap aman.
4. **Perlindungan repository melalui checkbox**: di jendela Semua repository, klik kolom Perlindungan pada baris repository untuk mengaktifkan atau menonaktifkan perlindungan. Status disimpan di pengaturan V8 dan tetap berlaku setelah aplikasi ditutup. Repository baru secara bawaan tidak dilindungi. Pengaturan lama yang sudah memiliki daftar perlindungan tetap dipertahankan dan dapat diubah melalui checkbox.
5. **Hapus repository**: tersedia dari jendela daftar repository dan menu Lainnya. Memerlukan izin token yang sesuai. Ada dua konfirmasi dan harus mengetik nama lengkap repository persis. Repository yang sedang dilindungi tetap boleh dihapus; aplikasi hanya menampilkan peringatan tambahan. Perlindungan hanya membatasi operasi perubahan isi repository, bukan hak pemilik untuk menghapusnya.

## Fitur V7 yang dipertahankan

Fitur upload/download, multi-select, hapus file/folder, pindah/rename dalam repo, branch, perbandingan folder lokal, backup ZIP, undo commit, filter/pencarian, tema gelap/terang, riwayat, salin path/link, dan aturan perlindungan untuk operasi perubahan isi tetap berasal dari V7 Multi Pilih.

## Menjalankan

1. Unduh folder `Versi_Manajemen_Repo`.
2. Pastikan Python 3 tersedia.
3. Jalankan `Jalankan_Aplikasi_V8_Manajemen_Repo.bat`.

File pengaturan V8 tersimpan terpisah: `GitHub_Transfer_Tool_V8_Manajemen_Repo_pengaturan.json`.

## Izin GitHub

- Daftar repository dan operasi baca/tulis membutuhkan akses repository pada token.
- Hapus repository membutuhkan izin administrasi/penghapusan repository (classic token: `delete_repo`; fine-grained token: izin administration yang mengizinkan delete repository). Jika token tidak memiliki izin tersebut, GitHub akan menolak permintaan.
- Jangan menaruh token di dalam source code. Masukkan token melalui kolom aplikasi.

## Catatan keselamatan dan pengujian

- Penghapusan repository bersifat permanen dan tidak dapat dibatalkan oleh aplikasi.
- Transfer antar repository dilakukan dengan commit pada repository tujuan, lalu (untuk mode pindahkan) commit penghapusan terpisah pada repository sumber.
- Jika langkah penghapusan sumber gagal setelah tujuan berhasil, aplikasi melaporkan kondisi parsial secara eksplisit.
- Kode ini belum diuji runtime Tkinter di Windows pada sesi pembuatan ini. Uji awal disarankan pada repository percobaan.
