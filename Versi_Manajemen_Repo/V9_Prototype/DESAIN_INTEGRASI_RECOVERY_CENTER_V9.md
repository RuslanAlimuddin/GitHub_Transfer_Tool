# AUDIT KESIAPAN INTEGRASI RECOVERY CENTER V9

Status: hasil audit Checkpoint 38 — desain saja, belum implementasi  
Tanggal: 1 Desember 2026  
Branch: `v9-engine-foundation`

## 1. Keputusan checkpoint

**Recovery Center layak direncanakan sebagai halaman informatif di shell Tkinter, tetapi belum aman untuk langsung diintegrasikan.**

Dua prasyarat teknis harus diselesaikan lebih dahulu:
1. Snapshot diagnostik perlu dibuat konsisten dan biaya baca journal tidak boleh dibebankan ke thread UI.
2. Lifecycle pembaca diagnostik harus dikoordinasikan dengan shutdown host agar tidak membaca journal saat host melakukan checkpoint/penutupan.

Checkpoint 38 tidak mengubah kode aplikasi atau engine. Tidak ada halaman GUI baru pada checkpoint ini.

## 2. File dan area yang diaudit

Branch `v9-engine-foundation`:
- `GitHub_Transfer_Tool_V9_UI_Prototype.py`
- `DESAIN_RECOVERY_CENTER_V9.md`
- `engine_v9/recovery_diagnostics.py`
- `engine_v9/recovery_center_presentation.py`
- `engine_v9/application_host.py`
- `engine_v9/worker_executor.py`
- `engine_v9/worker_queue.py`
- `engine_v9/recovery_journal.py`

UI prototype saat ini memiliki:
- Satu kelas shell `TransferToolPrototype`.
- Skin `modern_dark`, `winamp_classic`, dan `cyber_neon`.
- Modern Dark dan Winamp memakai sidebar; Cyber Neon memakai navigasi horizontal.
- Seluruh halaman dirutekan melalui `show_page(name)`.
- Skin Manager tetap tersedia di header.
- Shell dibangun ulang ketika skin/tema diganti, lalu halaman aktif dirender ulang.
- Ada 11 halaman kerja saat ini (di luar Skin Manager).

Tidak ditemukan integrasi Tkinter dengan V9 engine, timer polling, background thread, atau queue UI pada prototype saat ini. Ini konsisten dengan statusnya sebagai UI prototype data contoh.

## 3. Penempatan Recovery Center di setiap skin

Gunakan satu nama halaman dan satu page controller bersama: `Recovery Center`. Jangan membuat implementasi Recovery Center terpisah per skin.

### Modern Dark
- Tambahkan item pada kelompok **PENGAWASAN** di sidebar, dekat Activity History dan Security Center.
- Gunakan panel status dan banner yang jelas, lalu daftar operasi/resource dalam kartu atau tabel.
- Pertahankan ukuran konten dan hierarki tipografi halaman yang sudah ada.

### Winamp Classic
- Tambahkan item pada kelompok **PENGAWASAN** sidebar yang sama.
- Pertahankan bahasa visual klasik: panel kompak, garis pembatas, label status padat.
- Jangan menjadikan menu bar File/View/Repository/Tools/Help sebagai navigasi baru; pada prototype sekarang item tersebut berupa label dekoratif, bukan command.

### Cyber Neon
- Tambahkan item ke navigasi horizontal dengan label ringkas **Recovery**.
- Karena navigasi sudah memuat banyak item, lakukan pemeriksaan lebar minimum dan scaling. Jika ruang tidak cukup, gunakan pola overflow/menu sekunder yang tetap membuat semua halaman dapat ditemukan; jangan memotong atau menghilangkan halaman lain.
- Banner SAFE_MODE harus tetap terbaca dan tidak hanya dibedakan dengan warna neon.

### Konsistensi
- Ketiga skin memakai `show_page("Recovery Center")` dan view-model yang sama.
- Skin hanya mengubah layout/warna/ornamen; tidak mengubah isi diagnostik atau aturan keselamatan.
- Status kritis harus memiliki teks dan ikon/label, bukan warna saja.
- Operation ID dan repository/branch ditampilkan sebagai data teks biasa; tidak ada aksi pemulihan.

## 4. Temuan teknis penting: biaya dan konsistensi snapshot

`RecoveryDiagnostics.snapshot()` saat ini:
1. Membaca snapshot coordinator.
2. Memanggil `journal.validate()`.
3. Memanggil `list_recovery_operations()`.
4. Memanggil `get_operation()` satu kali untuk setiap operasi unresolved.

Setiap operasi journal memakai koneksi SQLite baca singkat tersendiri. Validasi journal juga menjalankan pemeriksaan integritas/schema. Karena itu:
- Snapshot tidak boleh dijalankan dari callback Tkinter.
- Jangan melakukan polling cepat atau memanggil snapshot berulang tanpa coalescing.
- Daftar operasi dan detail operasi dapat terbaca dari transaksi/waktu berbeda jika ada worker yang sedang menulis journal. Laporan berpotensi mencampur state summary dan detail resource dari momen berbeda.
- Snapshot coordinator dan journal juga berasal dari dua sumber sinkronisasi berbeda, sehingga tidak boleh diklaim sebagai satu transaksi atomik lintas komponen.

**Prasyarat sebelum integrasi:** buat API pembacaan recovery journal yang mengembalikan seluruh unresolved operations dan resources dari satu read transaction SQLite yang konsisten. Pemeriksaan integritas penuh dilakukan pada startup/recovery bootstrap; refresh UI normal cukup menggunakan query baca tervalidasi yang sesuai, bukan menjalankan quick integrity check berulang. Perubahan ini harus tetap read-only dan diuji terhadap penulisan worker yang bersamaan.

Laporan UI sebaiknya menyebut waktu pengamatan (bila timestamp ditambahkan pada kontrak) dan tidak mengklaim status real-time atomik. Timestamp perlu ditetapkan secara eksplisit pada checkpoint kontrak berikutnya.

## 5. Arsitektur adapter yang direkomendasikan

UI tidak boleh menerima atau menyimpan objek `ApplicationHost`, coordinator, journal, WorkerExecutor, atau workflow.

Lapisan komposisi aplikasi membuat satu service internal, misalnya `RecoveryDiagnosticsService`, yang memiliki akses terbatas ke `RecoveryDiagnostics`. UI hanya menerima port/protocol tipis dengan kemampuan:
- meminta refresh diagnostik;
- mengambil hasil refresh yang sudah selesai secara non-blocking;
- menghentikan service secara kooperatif.

Batas data:
- Service mengubah report diagnostik menjadi `RecoveryCenterView` di luar thread UI.
- Hasil yang dikirim ke UI adalah view-model immutable saja.
- Tidak ada method write, retry, reconcile, release, restore, atau transport.
- Jangan memberikan reference ke host/journal/coordinator kepada controller halaman.

### Model eksekusi
- Satu dedicated diagnostics worker (satu thread) terpisah dari WorkerExecutor pekerjaan transfer.
- Maksimal satu refresh aktif; permintaan baru ketika refresh berjalan digabung/coalesced, bukan menumpuk.
- Hasil disimpan dalam queue hasil terbatas; hanya hasil terbaru yang perlu ditampilkan.
- Setiap permintaan diberi generation/request ID agar hasil lama tidak menimpa hasil yang lebih baru.
- Exception tidak diteruskan sebagai teks; hasil menjadi status diagnostik generik yang aman.
- Worker tidak pernah memanggil widget, `root.after`, atau callback Tkinter.

Jangan gunakan `HostWorkerQueue` untuk refresh ini. Queue tersebut ditujukan untuk lifecycle job operasi yang dikelola host, sedangkan diagnostik adalah pembacaan informatif yang harus memiliki kebijakan prioritas dan shutdown sendiri.

## 6. Refresh dan thread UI

Rancangan refresh awal yang paling aman:
1. Ketika Recovery Center dibuka, tampilkan status "Memuat pemeriksaan..." atau snapshot terakhir yang sudah tersedia.
2. Minta satu refresh pada diagnostics service.
3. Tkinter menggunakan `root.after(...)` untuk memeriksa queue hasil secara non-blocking.
4. Jika hasil tersedia, validasi request ID, lalu render view-model pada main/UI thread.
5. Jika masih berjalan, jadwalkan pemeriksaan berikutnya dengan interval ringan; jangan melakukan I/O di callback.
6. Saat halaman ditinggalkan, hentikan polling halaman atau biarkan satu service global menyimpan hasil terbaru tanpa menyentuh widget yang sudah dihancurkan.
7. Refresh manual di masa depan hanya meminta pembacaan baru; itu bukan retry operasi recovery.

Jangan melakukan refresh otomatis berfrekuensi tinggi pada tahap pertama. Mulai dengan refresh saat halaman dibuka dan kontrol **Perbarui tampilan** yang hanya meminta snapshot baru. Interval otomatis baru boleh dipertimbangkan setelah pengukuran beban journal dan pengujian konkurensi.

## 7. Lifecycle dan shutdown

Diagnostics service harus menjadi komponen lifecycle yang dikelola oleh composition root aplikasi, bukan dibuat/dihancurkan setiap kali halaman atau skin berubah.

Urutan shutdown yang direkomendasikan:
1. Hentikan penerimaan permintaan refresh baru.
2. Batalkan callback polling `after` yang masih terjadwal pada UI thread.
3. Minta diagnostics worker berhenti dan tunggu dengan deadline shutdown bersama.
4. Setelah worker diagnostik selesai, jalankan shutdown ApplicationHost/WorkerExecutor sesuai prosedur yang sudah ada.
5. Host melakukan journal checkpoint dan hanya melepas SingleInstanceGuard setelah seluruh syarat shutdown terpenuhi.
6. Baru setelah itu root Tkinter dihancurkan.

Jika diagnostics worker tidak berhenti sebelum deadline, jangan menutup journal atau melepas guard saat pembaca masih aktif. Tampilkan pesan bahwa penutupan belum aman dan izinkan prosedur shutdown dicoba kembali. Jangan memaksa thread dihentikan.

Checkpoint integrasi nanti harus menyuntikkan satu shutdown orchestrator yang memastikan service diagnostik selesai sebelum `ApplicationHost.shutdown()`. Jangan mengubah ApplicationHost diam-diam agar menutup thread UI.

## 8. Batas keamanan

Recovery Center tetap:
- read-only;
- tidak memanggil GitHub API/HTTP;
- tidak menerima token/credential;
- tidak menampilkan raw exception, traceback, event details, plan fingerprint, file contents, atau path lokal;
- tidak menawarkan retry, reconciliation, release quarantine, restore, atau force shutdown;
- tidak mengubah SAFE_MODE atau status journal.

Tombol refresh, jika kelak ditambahkan, hanya menjalankan `request_refresh` dan harus dibedakan jelas dari aksi pemulihan.

## 9. Rencana pengujian sebelum integrasi GUI

### Unit/service
- Hanya satu refresh aktif; permintaan berulang digabung.
- Hasil lama tidak menggantikan hasil request yang lebih baru.
- Error journal menghasilkan view-model generik tanpa exception text.
- UI port tidak mengekspos host, coordinator, journal, atau method mutasi.
- View-model immutable dan bebas dari objek Tkinter.

### Concurrency dan journal
- Refresh bersamaan dengan append event tidak menghasilkan gabungan state/detail yang tidak konsisten setelah read transaction snapshot diterapkan.
- Refresh berulang tidak mengunci writer atau menimbulkan WAL checkpoint busy berkepanjangan.
- Journal corrupt tidak dibuat ulang dan tidak ditulis.
- Shutdown menunggu diagnostics worker; timeout mempertahankan guard dan journal terbuka.
- Tidak ada callback Tkinter yang dijalankan dari worker thread.

### GUI per skin
- Recovery Center dapat dibuka pada Modern Dark, Winamp Classic, Cyber Neon.
- Navigasi tetap menampilkan/menyediakan seluruh halaman.
- Pergantian skin saat refresh berlangsung tidak menyebabkan callback ke widget yang sudah dihancurkan.
- SAFE_MODE dan journal unavailable terbaca jelas pada ketiga skin.
- Hasil remote unknown selalu menampilkan larangan retry otomatis.
- Uji manual Windows dilakukan hanya setelah integrasi nyata dibuat.

## 10. Keputusan dan langkah berikutnya

Checkpoint 38 menyelesaikan audit dan desain, bukan implementasi. Tidak ada file UI/engine yang diubah pada checkpoint ini.

Checkpoint 39 yang direkomendasikan:
1. Tambahkan satu read-transaction API journal untuk snapshot unresolved operations/resources yang konsisten.
2. Refactor RecoveryDiagnostics agar tidak menjalankan validasi integritas penuh pada setiap refresh, tetapi tetap fail-closed saat query gagal.
3. Tambahkan test konkurensi reader/writer dan bukti tidak ada mutasi.
4. Baru setelah itu buat `RecoveryDiagnosticsService` single-worker/coalescing dan UI port tanpa Tkinter.
5. Integrasikan halaman UI setelah service dan lifecycle lulus tes.

Batas keras tetap: V8 tidak diubah; tidak ada GitHub transport/API atau credentials; tidak ada remote mutation; tidak ada merge ke `main`.


## 11. Implementasi RecoveryDiagnosticsService — Checkpoint 40

Implementasi yang disimpan pada branch `v9-engine-foundation`:
- `engine_v9/recovery_diagnostics_service.py`
- `tests/test_recovery_diagnostics_service.py`

Kontrak runtime:
- Service mempunyai satu thread diagnostik khusus.
- Permintaan refresh diberi request ID; ketika worker aktif, hanya ID pending terbaru yang disimpan.
- Queue hasil berkapasitas satu. Permintaan baru menghapus hasil lama yang belum dibaca.
- Worker hanya memanggil provider `snapshot()` dan pure view-model builder; tidak pernah mengakses Tkinter.
- Hasil sukses adalah `RecoveryDiagnosticsResult(status="ok", view=RecoveryCenterView)`; error menjadi `status="error"` dengan kode generik `DIAGNOSTICS_REFRESH_FAILED`.
- Stop/shutdown menerima `ShutdownDeadline` absolut. Timeout tidak mematikan thread secara paksa dan harus menghentikan urutan penutupan host sampai reader selesai.

Urutan komposisi wajib:
1. Hentikan permintaan refresh baru.
2. Batalkan polling Tkinter pada main thread (saat UI kelak diintegrasikan).
3. Panggil `RecoveryDiagnosticsService.shutdown(shared_deadline)`.
4. Jika timeout, pertahankan ApplicationHost, journal, dan SingleInstanceGuard; shutdown belum boleh berlanjut.
5. Setelah diagnostics worker berhenti, panggil `ApplicationHost.shutdown(timeout_seconds=shared_deadline.remaining())` atau adapter host yang menerima deadline yang sama.
6. Baru setelah host selesai aman, hancurkan root Tkinter.

Batas: Checkpoint 40 belum mengimplementasikan urutan komposisi ini dan belum mengubah ApplicationHost/UI. Itu menjadi ruang lingkup Checkpoint 41.

CI run [46525921937](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46525921937): Ubuntu 233 (232 passed, 1 skipped); Windows 233 passed. Kedua job sukses.



## 12. UI port dan shutdown orchestration — Checkpoint 41

File implementasi:
- engine_v9/recovery_diagnostics_adapter.py
- tests/test_recovery_diagnostics_adapter.py

UI-facing contract:
RecoveryDiagnosticsPort hanya memiliki:
- request_refresh() -> int
- poll_result() -> RecoveryDiagnosticsResult | None
- shutdown(deadline: ShutdownDeadline) -> None

RecoveryDiagnosticsClient membungkus service dan hanya mengekspos tiga method tersebut. UI tidak menerima ApplicationHost, coordinator, SQLiteRecoveryJournal, RecoveryDiagnostics, atau WorkerExecutor.

Shutdown orchestration:
- Pemanggil menyediakan satu ShutdownDeadline absolut.
- Orchestrator memanggil host.coordinator.begin_shutdown() terlebih dahulu untuk menutup admission. Ini memastikan host.is_ready false dan submit_job ditolak saat diagnostics worker sedang ditunggu.
- Kemudian service dihentikan dengan objek deadline yang sama.
- Jika worker timeout, host.shutdown tidak dipanggil. Journal dan guard tetap hidup. Host internal masih berada pada state READY tetapi coordinator closing, sehingga bukan lagi READY secara operasional (host.is_ready == False).
- Jika service berhenti, sisa waktu deadline diteruskan ke ApplicationHost.shutdown(timeout_seconds=remaining).
- Kegagalan checkpoint/cleanup host tetap mengikuti aturan ApplicationHost: guard dipertahankan dan shutdown dapat dicoba ulang.

Urutan integrasi Tkinter yang belum diimplementasikan:
1. Tutup admission.
2. Batalkan token root.after() pada main thread.
3. Stop diagnostics service.
4. Stop/checkpoint/close ApplicationHost.
5. Destroy root Tkinter hanya setelah dua tahap shutdown berhasil.
Worker diagnostik tidak pernah menyentuh widget atau memanggil after().

CI final Checkpoint 41: Ubuntu 240 (239 pass, 1 skip), Windows 240 pass; run https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46527151619.

