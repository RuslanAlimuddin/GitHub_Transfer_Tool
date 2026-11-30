# Rancangan Concurrency Coordinator dan Resource Lock V9

Status: DOKUMEN DESAIN — belum diimplementasikan. Berlaku untuk engine V9 mock/local; bukan bukti bahwa aplikasi telah menjalankan pekerjaan paralel.

## 1. Tujuan

Mencegah dua pekerjaan V9 yang saling bertabrakan mengubah repository/branch yang sama pada waktu bersamaan. Coordinator juga harus menjaga agar pembatalan, exception, timeout, dan penutupan aplikasi tidak melepaskan pengamanan ketika hasil mutasi belum jelas.

## 2. Cakupan tahap pertama

- Mengatur pekerjaan mutasi yang berjalan di dalam satu proses aplikasi.
- Mendukung operasi yang memakai satu branch dan transfer yang menyentuh branch sumber serta branch tujuan.
- Mengizinkan pekerjaan berbeda berjalan bersamaan bila resource branch-nya tidak bertabrakan.
- Belum mengatur lintas proses/komputer, belum memakai database, belum memakai HTTP/GitHub API.
- Operasi administratif tingkat repository (rename/delete repository, ubah visibility, dan sejenisnya) memerlukan scope lock tingkat repository pada tahap desain lanjutan.

## 3. Identitas resource lock

Satu resource branch direpresentasikan sebagai pasangan:

    (repository_key, branch_name)

repository_key menggunakan repository ID GitHub bila tersedia; jika tidak, gunakan owner/repository yang dinormalisasi dengan casefold. Nama branch dipertahankan apa adanya karena nama branch tidak boleh diasumsikan case-insensitive.

Catatan penting: satu repository tidak boleh muncul dengan dua bentuk kunci yang tidak sepadan (misalnya satu objek memakai ID, objek lain hanya owner/name). Sebelum coordinator dipakai, lapisan identitas harus menyatukan alias ke satu identitas kanonis. Untuk tahap pertama, lebih aman menolak identitas ambigu daripada menganggap dua kunci berbeda pasti repository berbeda.

## 4. Aturan lock

1. Lock mutasi bersifat eksklusif per repository + branch.
2. Copy dan move lintas repository mengunci branch sumber DAN tujuan selama workflow berlangsung. Ini konservatif, tetapi mencegah sumber berubah di antara preflight, copy, refresh, dan delete.
3. Untuk operasi multi-resource, coordinator mengurutkan semua resource key secara deterministik (leksikografis atas komponen kanonis), lalu memperoleh seluruh lock secara atomik di bawah satu mutex/condition. Jangan mengambil lock satu per satu sambil menahan lock sebelumnya.
4. Jika salah satu resource sedang dipakai, tidak satu pun lock baru diberikan. Job menunggu di luar thread UI sampai batas waktu antrean atau menerima status BUSY/TIMEOUT.
5. Dua transfer berlawanan arah A:main → B:main dan B:main → A:main harus meminta set lock yang sama; pengurutan deterministik dan akuisisi atomik mencegah deadlock dan partial-lock.
6. Lock diperoleh SEBELUM snapshot final/preflight. Setelah lock didapat, snapshot dan SHA harus dimuat ulang/divalidasi kembali; rencana yang dibuat sebelum menunggu lock mungkin sudah basi.

## 5. Lease dan kepemilikan

Lease berisi operation_id, owner_token acak, resource_keys yang dikunci, waktu perolehan monotonik, dan status lease. Release wajib mencocokkan operation_id + owner_token; pemilik lain tidak boleh melepaskan lease.

Lease tidak boleh otomatis dilepas hanya karena TTL habis. Operasi jaringan yang lambat atau worker yang tertahan tidak berarti mutasi berhenti. Timeout digunakan untuk batas tunggu akuisisi dan indikator lease overdue, bukan bukti bahwa resource aman dipakai ulang. Jika nanti diperlukan lease expiry, harus ada heartbeat dan fencing token yang diverifikasi pada setiap tahap mutasi; itu di luar tahap pertama.

## 6. Aturan pelepasan dan karantina

- PENDING yang dibatalkan sebelum mutasi: lepaskan semua lock, status CANCELLED.
- FAILED yang terbukti tidak memulai mutasi: lepaskan semua lock.
- SUCCESS: lepaskan semua lock setelah worker mengirim hasil terminal dan tidak ada langkah remote tersisa.
- PARTIAL: lepaskan hanya jika seluruh langkah remote berhenti dan kondisi aktual sudah diketahui; jika masih ada tindakan/hasil yang belum direkonsiliasi, karantina resource terkait.
- UNCERTAIN: jangan lepaskan resource yang keadaan remote-nya belum diketahui. Tandai QUARANTINED dan blokir mutasi baru pada resource itu sampai rekonsiliasi eksplisit menyatakan aman.
- Exception pada jalur cleanup tidak boleh membuat lock diam-diam hilang. Coordinator harus menyimpan diagnostik dan tetap menahan/karantina resource.

Untuk transfer, hasil delete yang UNCERTAIN dapat berdampak pada branch sumber. Copy tujuan yang hasil commit-nya UNCERTAIN dapat berdampak pada branch tujuan. Karena tidak dapat diasumsikan tahap mana yang sempat terjadi, karantina awal mencakup kedua branch yang terlibat sampai rekonsiliasi menentukan resource mana yang aman dibuka kembali.

## 7. Penutupan aplikasi (shutdown)

1. Coordinator masuk mode CLOSING dan menolak job baru.
2. Job yang belum memulai mutasi diminta berhenti dan difinalisasi CANCELLED.
3. Job yang sedang menunggu respons mutasi tidak boleh dihentikan paksa; tunggu batas shutdown yang ditetapkan.
4. Jika hasil dapat dipastikan sebelum batas waktu, finalisasi sesuai hasil dan lepaskan lock.
5. Jika hasil tetap tidak diketahui, simpan catatan recovery minimal (operation_id, resource keys, tahap terakhir, state, dan instruksi rekonsiliasi) lalu tandai resource QUARANTINED. Jangan mengklaim CANCELLED atau melepaskan lock seolah tidak terjadi apa-apa.
6. Worker tidak boleh mengakses widget UI setelah UI dihancurkan; hasil dikirim ke event queue yang lifecycle-nya dimiliki coordinator.

## 8. Keadilan antrean dan batas paralel

Implementasi awal menggunakan antrean FIFO sederhana untuk mengurangi starvation. Satu job yang meminta beberapa resource harus memperoleh semuanya sekaligus. Coordinator juga memiliki batas jumlah worker aktif; batas awal sebaiknya kecil dan dapat dikonfigurasi kemudian. Tidak boleh ada thread tak terbatas per klik.

## 9. API konseptual yang akan diuji

- acquire(operation_id, resources, wait_timeout) → Lease atau BUSY/TIMEOUT.
- release(lease, terminal_result) → release atau quarantine sesuai aturan status.
- quarantine(lease, reason) → resource dikunci untuk recovery.
- reconcile(resource, evidence, recovery_decision) → membuka karantina hanya setelah bukti yang cukup.
- begin_shutdown() → menolak job baru dan memberi sinyal pembatalan aman.

API ini masih konseptual; nama dan signature final ditentukan setelah tes spesifikasi disepakati.

## 10. Matriks pengujian wajib sebelum integrasi

| Skenario | Hasil yang diwajibkan |
|---|---|
| Dua job pada repo+branch sama | Hanya satu memperoleh lock |
| Dua job pada branch berbeda | Keduanya boleh aktif |
| Dua transfer A→B dan B→A | Tidak deadlock; salah satu menunggu atau BUSY |
| Akuisisi dua resource, resource kedua sibuk | Tidak ada lock pertama yang tertinggal |
| Pemilik lease salah mencoba release | Ditolak; lock tetap dimiliki pemilik sah |
| Exception setelah lock didapat | Release atau quarantine sesuai bukti; tidak ada lock bocor |
| Hasil UNCERTAIN | Resource dikarantina, job baru ditolak |
| Rekonsiliasi selesai | Hanya resource yang terbukti aman dibuka |
| Cancel sebelum mutasi | CANCELLED dan semua lock dilepas |
| Cancel setelah mutasi dimulai | Tidak menjadi CANCELLED palsu; lock tetap sampai hasil/recovery |
| Shutdown saat job menunggu | Job dihentikan aman dan antrean dibersihkan |
| Shutdown saat mutasi tidak pasti | Recovery record dan karantina dipertahankan |

## 11. Risiko yang belum diselesaikan

- Lock in-memory hanya melindungi satu proses aplikasi; dua instance V9 yang berjalan bersamaan belum saling melihat lock.
- Crash mendadak dapat menghilangkan lock RAM; karena itu recovery journal persisten diperlukan sebelum transport nyata diaktifkan.
- Identitas repo yang berganti nama dan campuran repository ID/fallback name perlu canonical identity resolver.
- Lock branch saja belum cukup untuk operasi administratif tingkat repository yang berdampak ke semua branch.
- Fencing token dan distributed lock belum dirancang; tidak boleh diklaim terlindungi lintas komputer.

## 12. Keputusan implementasi yang direkomendasikan

Implementasikan tahap pertama sebagai coordinator in-memory yang thread-safe, akuisisi multi-resource atomik, sorted key, owner token, FIFO, dan quarantine state. Jangan memasukkan TTL auto-release. Tambahkan recovery journal lokal sebelum ada GitHub transport. Pertahankan seluruh tes deterministik dan jangan aktifkan operasi remote sampai lapisan ini lolos audit.
