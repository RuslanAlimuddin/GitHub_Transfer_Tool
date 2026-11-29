# GitHub Transfer Tool V7 – Multi Pilih

Versi pengembangan terpisah dari GitHub Transfer Tool V7. File V7 asli tidak diubah.

## Fitur tambahan
- Ctrl + klik untuk memilih beberapa berkas.
- Shift + klik untuk memilih rentang berkas.
- Ctrl + A untuk memilih semua berkas yang sedang tampil.
- Pindahkan beberapa berkas ke satu folder tujuan dalam satu commit.
- Penghapusan banyak berkas tetap menggunakan fitur hapus yang sudah tersedia.
- Nama berkas tetap dipertahankan saat pemindahan massal.
- Pemeriksaan konflik nama/lokasi dan konfirmasi sebelum commit.
- Pengaturan aplikasi disimpan terpisah dari V7 asli.

## Cara menjalankan di Windows
1. Unduh seluruh folder `Versi_Multi_Pilih` dari repository.
2. Pastikan Python 3 sudah terpasang.
3. Jalankan `Jalankan_Aplikasi_V7_Multi_Pilih.bat`.

## Cara memindahkan banyak berkas
1. Hubungkan aplikasi ke GitHub dan buka repository serta branch yang benar.
2. Pilih beberapa berkas dengan Ctrl + klik atau Shift + klik.
3. Klik tombol **Pindahkan banyak berkas** atau klik kanan lalu pilih **Pindahkan berkas terpilih**.
4. Pilih folder tujuan pada pohon folder.
5. Periksa daftar sumber dan tujuan, lalu konfirmasi.
6. Aplikasi memindahkan semua berkas dalam satu commit.

## Cara menghapus banyak berkas
Pilih beberapa berkas lalu tekan Delete atau gunakan tombol **Hapus terpilih**. Periksa daftar dan konfirmasi penghapusan.

## Batasan yang disengaja
- Pemindahan massal ini hanya untuk berkas, bukan folder. Pemindahan satu folder tetap menggunakan fitur **Ganti nama / pindahkan**.
- Jika dua berkas berbeda memiliki nama sama dan dipindahkan ke folder yang sama, aplikasi menolak operasi agar tidak menimpa berkas.
- Operasi folder dinonaktifkan ketika daftar pohon GitHub terpotong, mengikuti perlindungan pada V7.
- Semua perubahan tetap membutuhkan konfirmasi sebelum dikirim ke GitHub.

## Pengujian
Kode ini merupakan salinan V7 dengan penambahan fitur multi-pilih/pindah. Uji runtime Tkinter pada Windows belum dilakukan dalam sesi ini. Lakukan uji pada repository percobaan terlebih dahulu sebelum digunakan pada repository penting.
