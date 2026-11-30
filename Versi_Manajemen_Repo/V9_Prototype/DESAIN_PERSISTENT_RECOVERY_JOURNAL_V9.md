# Desain Persistent Recovery Journal V9

Status: DESAIN DISETUJUI; fondasi repository SQLite Tahap 1 sudah diimplementasikan dan diuji. Mutation barrier durable, startup recovery, migrasi, backup/restore, single-instance guard, dan integrasi coordinator belum diimplementasikan. Dokumen ini bukan izin mengaktifkan transport GitHub.

## 1. Tujuan dan batas

Recovery journal harus mempertahankan jejak pekerjaan mutasi dan resource yang perlu dikunci ketika aplikasi ditutup normal, crash, listrik terputus, atau respons remote hilang. Setelah restart, aplikasi wajib memulihkan status konservatif sebelum menerima mutasi baru.

Journal bukan bukti bahwa remote sudah berubah atau belum berubah. Journal hanya bukti lokal tentang tahapan yang telah dicatat aplikasi. Keadaan remote tetap harus diperiksa ulang melalui prosedur rekonsiliasi yang kelak dirancang terpisah.

Cakupan desain:
- Satu aplikasi desktop dan satu proses lokal pada tahap pertama.
- Operasi mock/local sekarang; rancangan mempersiapkan kebutuhan sebelum transport nyata, tetapi tidak mengaktifkannya.
- Recovery lintas proses hanya setelah single-instance guard dan mekanisme fencing/ownership disetujui.
- Tidak menyimpan token, password, credential, atau isi file repository.

## 2. Pilihan penyimpanan

Rekomendasi: SQLite melalui modul standar Python `sqlite3`, bukan file JSON/JSONL sebagai sumber kebenaran.

Alasan:
- transaksi atomik untuk operasi + daftar resource + event;
- constraint unik untuk operation ID dan urutan event;
- pembacaan status terakhir dan recovery query lebih aman daripada mem-parsing append log yang mungkin terpotong;
- tersedia di Python tanpa dependensi eksternal;
- mudah dibackup sebagai satu database, dengan prosedur backup SQLite yang benar.

Konfigurasi awal yang disyaratkan:
- `journal_mode=WAL` agar pembaca tidak menghalangi penulis secara berlebihan;
- `synchronous=FULL` untuk meminta SQLite melakukan sinkronisasi durable pada commit;
- `foreign_keys=ON`;
- `busy_timeout` terbatas dan eksplisit;
- koneksi dibuat per thread/worker; jangan berbagi satu connection SQLite lintas thread tanpa desain sinkronisasi;
- semua transaksi perubahan status memakai `BEGIN IMMEDIATE` atau mekanisme setara agar penulis memperoleh hak tulis sebelum memeriksa/mengubah status.

Catatan platform: SQLite dan sistem file tetap bergantung pada perilaku OS, driver, media penyimpanan, dan cache perangkat. `FULL` memperkuat durability tetapi bukan janji absolut terhadap kerusakan perangkat atau filesystem. Jangan mengklaim perlindungan terhadap semua power-loss.

## 3. Model data konseptual

### 3.1 Tabel operations

Kolom minimum:
- `operation_id TEXT PRIMARY KEY` — UUID kanonis.
- `schema_version INTEGER NOT NULL` — versi format record.
- `created_at_utc TEXT NOT NULL` — timestamp UTC ISO-8601.
- `updated_at_utc TEXT NOT NULL`.
- `state TEXT NOT NULL` — PENDING, LEASED, MUTATION_STARTED, SUCCEEDED, FAILED, CANCELLED, PARTIAL, UNCERTAIN, QUARANTINED, RECONCILED.
- `operation_kind TEXT NOT NULL` — misalnya copy/move.
- `last_stage TEXT NOT NULL` — tahapan terakhir yang dicatat.
- `source_identity_json TEXT` dan `destination_identity_json TEXT` — identitas minimal, tanpa credential.
- `plan_fingerprint TEXT NOT NULL` — fingerprint rencana; bukan isi file.
- `remote_outcome TEXT` — known/unknown/not_started.
- `recovery_note TEXT` — instruksi ringkas yang tidak mengandung rahasia.
- `app_instance_id TEXT NOT NULL` — identitas proses yang membuat operasi.

Jangan menyimpan owner token lease mentah sebagai credential. Token ownership in-memory hanya berlaku selama proses berjalan. Setelah restart, lease lama tidak boleh dianggap hidup atau aman dilepas hanya karena token tidak lagi ada.

### 3.2 Tabel operation_resources

Satu baris untuk setiap branch resource:
- `operation_id TEXT NOT NULL` — foreign key ke operations.
- `repository_key TEXT NOT NULL` — identitas kanonis lokal.
- `branch_name TEXT NOT NULL` — case-preserving.
- `resource_role TEXT NOT NULL` — source/destination/other.
- `recovery_state TEXT NOT NULL` — locked/quarantined/reconciled.
- Primary key: `(operation_id, repository_key, branch_name)`.

Indeks pencarian wajib pada `(repository_key, branch_name, recovery_state)`. Saat startup, semua resource dari operasi nonterminal/UNCERTAIN/QUARANTINED diperlakukan sebagai terkunci sampai pemeriksaan recovery memutuskan sebaliknya.

### 3.3 Tabel operation_events

Append-only untuk jejak transisi:
- `event_id INTEGER PRIMARY KEY AUTOINCREMENT`.
- `operation_id TEXT NOT NULL`.
- `sequence_no INTEGER NOT NULL`.
- `event_type TEXT NOT NULL`.
- `stage TEXT NOT NULL`.
- `created_at_utc TEXT NOT NULL`.
- `details_json TEXT NOT NULL` — data diagnostik terstruktur dan disaring.
- UNIQUE `(operation_id, sequence_no)`.\n- UNIQUE `(operation_id, idempotency_key)` agar retry pencatatan setelah caller timeout tidak menggandakan event.

Event tidak diedit atau dihapus dalam operasi normal. Koreksi dibuat sebagai event baru yang merujuk event/keputusan sebelumnya.

## 4. Urutan tulis dan mutation barrier

Urutan yang wajib sebelum transport nyata:

1. Buat operasi PENDING dan semua operation_resources dalam satu transaksi.
2. Commit transaksi.
3. Akuisisi lock coordinator in-memory.
4. Catat LEASED dan event lease_acquired secara durable.
5. Refresh snapshot dan lakukan preflight ulang.
6. Tepat sebelum pemanggilan mutasi pertama, dalam satu transaksi catat MUTATION_STARTED, remote_outcome=unknown, stage, serta event mutation_boundary; commit dengan durability yang disyaratkan.
7. Baru setelah commit langkah 6, izinkan transport melakukan mutasi.
8. Setelah setiap respons remote terkonfirmasi, catat hasil tahap tersebut sebelum melanjutkan ke mutasi berikutnya.
9. Setelah seluruh hasil final diketahui, tulis status terminal dan event final dalam satu transaksi.
10. Lepas in-memory lock hanya setelah transaksi terminal berhasil commit. Jika commit journal gagal setelah mutasi mungkin terjadi, jangan melepaskan lock; tandai/quarantine dan minta recovery.

Prinsip utama: tidak boleh ada mutasi remote sebelum record MUTATION_STARTED berhasil durable. Jika proses crash setelah barrier tetapi sebelum request terkirim, recovery akan menganggap hasil tidak diketahui dan melakukan rekonsiliasi konservatif. Ini false positive yang aman, bukan alasan untuk retry buta.

Untuk move, copy destination dan delete source adalah dua mutation boundary berbeda yang harus memiliki event/attempt masing-masing, misalnya DESTINATION_COPY_STARTED dan SOURCE_DELETE_STARTED. Setiap tahap mutasi harus memiliki stage/attempt ID stabil dan hasilnya tercatat terpisah. Satu flag MUTATION_STARTED global tidak cukup untuk menjelaskan dua efek remote berbeda. Delete hanya boleh dicatat setelah destination verification dan source refresh berhasil.

## 5. Transaksi, atomicity, dan event ordering

- Perubahan state operation, resource recovery_state, dan event yang mewakili transisi harus berada dalam transaksi database yang sama.
- Nomor sequence bertambah monoton per operation.
- Validasi transisi dilakukan di service layer dan, jika layak, diperkuat dengan CHECK/trigger.
- Transisi terminal bersifat final; perubahan setelah terminal hanya boleh melalui event rekonsiliasi terpisah.
- Idempotency: setiap aksi pencatatan membawa idempotency_key stabil selain operation_id + sequence_no. Jika caller timeout setelah commit lalu mengulang, repository mengembalikan hasil event lama; tidak membuat event duplikat. Sequence unik saja tidak cukup untuk mengenali retry yang sequence-nya belum diketahui caller.
- Jika proses gagal sebelum transaksi commit, seluruh transaksi rollback. Jika commit sukses, recovery menganggap seluruh perubahan transaksi tersebut tercatat.
- Jangan membuat asumsi bahwa dua file JSON terpisah dapat diperbarui atomik.

## 6. Startup recovery

Sebelum UI mengizinkan mutasi:

1. Buka database dan periksa integritas/schema version.
2. Jalankan pemeriksaan database yang sesuai, misalnya `PRAGMA quick_check`; mode perbaikan tidak otomatis dilakukan.
3. Migrasikan schema hanya melalui migrasi bernomor dan transaksi; backup database sebelum migrasi.
4. Cari operasi nonterminal, MUTATION_STARTED, PARTIAL, UNCERTAIN, dan QUARANTINED.
5. Pulihkan semua operation_resources terkait sebagai quarantined/blocked dalam coordinator baru.
6. Tampilkan daftar recovery kepada pengguna/operator dengan operation ID, repository/branch, tahap terakhir, dan alasan.
7. Jangan otomatis melanjutkan copy/delete, jangan retry mutasi, dan jangan membuka resource hanya karena proses lama sudah mati.
8. Buka resource satu per satu hanya setelah rekonsiliasi menghasilkan bukti dan keputusan eksplisit.

Operasi yang tercatat PENDING/LEASED tetapi tidak memiliki mutation barrier dapat dinilai tidak memulai mutasi, tetapi tetap memerlukan validasi konsistensi journal dan identitas resource sebelum dibersihkan.

## 7. Crash, torn write, dan korupsi

- SQLite WAL/transaction recovery menjadi mekanisme utama untuk transaksi terpotong.
- Jika `quick_check` gagal, schema version tidak dikenal, foreign key rusak, atau event sequence berlubang, masuk SAFE_MODE global: seluruh mutasi aplikasi diblokir. Jika database tidak dapat dibaca sehingga resource list tidak dapat dipercaya, jangan hanya memblokir resource yang berhasil diparse; blokir semua mutasi sampai recovery/manual repair.
- Jangan menghapus database rusak otomatis atau membangun ulang state kosong.
- Simpan salinan file database, WAL, dan SHM secara konsisten menggunakan SQLite backup API; jangan menyalin file aktif secara manual tanpa prosedur yang benar.
- Sediakan ekspor diagnostik read-only dengan penyaringan data sensitif.
- Pemulihan dari backup harus mencatat provenance dan usia backup; resource dari operasi setelah waktu backup tidak boleh diasumsikan aman.

## 8. Retensi dan privasi

- Simpan event audit minimal yang diperlukan untuk recovery dan investigasi.
- Jangan simpan token, header Authorization, password, isi file, atau payload repository.
- Nama repository/branch dan path mungkin sensitif; dokumentasikan lokasi database dan batasi izin file berdasarkan akun OS.
- Retensi operasi terminal dapat dibatasi melalui kebijakan eksplisit, tetapi jangan hapus record yang masih terkait quarantine/recovery.
- Penghapusan/arsip hanya boleh dilakukan setelah terminal state dan tidak ada resource yang masih blocked.
- Backup harus dilindungi seperti database utama.

## 9. Single-instance dan fencing

SQLite journal lokal bukan distributed lock. Dua proses aplikasi masih dapat memiliki pandangan coordinator in-memory yang berbeda.

Sebelum mendukung multi-instance:
- gunakan single-instance mutex OS atau lock file dengan mekanisme stale-owner yang aman;
- jangan menghapus lock file hanya berdasarkan umur;
- tambahkan monotonically increasing fencing epoch per app instance/resource;
- setiap mutation stage harus membuktikan epoch terbaru; tanpa enforcement di sisi transport/server, fencing lokal saja tidak mencegah proses lama mengirim request;
- jika fencing tidak dapat ditegakkan, dukung satu instance saja dan fail closed.

## 10. Backup, restore, dan migrasi

- Gunakan SQLite backup API untuk snapshot konsisten.
- Restore dilakukan ketika aplikasi tertutup dan setelah backup salinan journal saat ini.
- Migrasi schema memiliki nomor versi, checksum/migration marker, dan tes dari setiap versi yang didukung.
- Migrasi gagal harus rollback dan mempertahankan backup; aplikasi masuk SAFE_MODE, bukan melanjutkan dengan schema parsial.
- Uji upgrade, downgrade yang ditolak, database kosong, database korup, disk penuh, permission denied, dan crash di antara commit.

## 11. Matriks pengujian sebelum implementasi

| Skenario | Perilaku wajib |
|---|---|
| Crash sebelum mutation barrier | Recovery tidak menganggap remote sudah berubah; tidak ada retry otomatis |
| Crash setelah barrier sebelum request | Quarantine dan rekonsiliasi konservatif |
| Crash setelah copy response sebelum event terminal | Quarantine; verifikasi tujuan sebelum tindakan lanjut |
| Crash setelah copy verified sebelum delete barrier | Jangan delete otomatis; review ulang source dan destination |
| Crash setelah delete barrier | Quarantine kedua resource; rekonsiliasi keduanya |
| Database busy/disk full saat barrier | Mutasi tidak boleh dimulai |
| Database gagal commit setelah remote mungkin berubah | Lock tetap/quarantine; jangan lepaskan |
| Event duplicate/out-of-order | Ditolak atau dipulihkan ke SAFE_MODE |
| WAL recovery / torn transaction | Hanya transaksi committed yang dianggap tercatat |
| Schema version lebih baru/tidak dikenal | SAFE_MODE, tidak ada mutasi |
| Database corrupt/foreign-key failure | SAFE_MODE, ekspor diagnostik |
| Restore backup lama | Resource pasca-backup tidak boleh dianggap aman |
| Dua proses aplikasi | Ditolak oleh single-instance gate pada tahap pertama |

## 12. Keputusan yang masih perlu disetujui

Sebelum implementasi:
1. Lokasi database (rekomendasi Windows: `%LOCALAPPDATA%\\GitHubTransferTool\\V9\\recovery.sqlite3`; per-user app data, bukan folder repo yang sedang dipindahkan).
2. Apakah satu instance aplikasi diwajibkan pada rilis awal (rekomendasi: ya).
3. Kebijakan retensi event terminal dan backup.
4. Apakah operasi terminal yang sukses dapat diarsipkan setelah masa tertentu.
5. UX untuk SAFE_MODE, recovery queue, dan keputusan rekonsiliasi.
6. Batas disk penuh dan perilaku saat journal tidak dapat ditulis.

## 13. Larangan tahap ini

- Dokumen ini tidak menambahkan SQLite atau file persistence.
- Tidak ada transport, GitHub API, credential, jaringan, worker UI, atau mutasi repository nyata.
- Jangan menganggap journal lokal sebagai distributed lock atau jaminan remote exactly-once.
- Implementasi baru hanya setelah desain direview dan persetujuan eksplisit diberikan.
\n\n## 14. Status implementasi Tahap 1\n\n`SQLiteRecoveryJournal` menyediakan create/read operation, atomic resource registration, append event, unique idempotency, stable event sequence, recovery list, integrity/schema/foreign-key validation, dan SAFE_MODE signal melalui `JournalIntegrityError`. Pengujian mencakup WAL/FULL/FK configuration, atomic rollback, duplicate operation, duplicate event idempotency, payload mismatch, terminal-state guard, corrupt/empty/unknown-schema database, dan recovery query.\n\nTahap 1 tidak menyatakan startup recovery atau mutation barrier sudah aman; dua hal tersebut belum tersedia.

## 15. Implementasi Tahap 2 — durable barriers pada mock workflow

Status: IMPLEMENTASI MOCK-ONLY; CI terakhir 135/135 tests lulus (run `46365699378`, commit `b44be14e56f180c4e4cd4da521c8b18b2f485caa`).

`CoordinatedMockTransferWorkflow` kini menerima `SQLiteRecoveryJournal` opsional. Bila journal diberikan:
1. Validasi integritas journal dilakukan setelah in-memory lease diperoleh dan sebelum workflow adapter berjalan.
2. Operation, dua resource, dan event awal dibuat secara atomik; event lease `LEASED` harus commit sebelum preflight adapter.
3. Sebelum mock backend menjalankan copy, adapter menandai JobLifecycle mutation-started, lalu coordinator mengunci lease dari pembatalan aman, kemudian event `MUTATION_STARTED/copy` harus commit. Callback tidak kembali ke adapter jika commit gagal, sehingga backend copy tidak terpanggil.
4. Pada move, delete adalah mutation attempt terpisah dan wajib memiliki event barrier `MUTATION_STARTED/delete` tersendiri sebelum backend delete.
5. Terminal event harus commit sebelum coordinator melepas in-memory lease.
6. Kegagalan journal sesudah operation tercatat mempertahankan karantina in-memory. Kegagalan pre-mutation dicatat sebagai FAILED terlebih dahulu; bila pencatatan gagal, resource dikarantina.
7. Hasil UNCERTAIN atau exception setelah mutation dicatat QUARANTINED; tidak ada retry otomatis.

State transitions dibatasi secara eksplisit: PENDING → LEASED → MUTATION_STARTED → state hasil yang diizinkan. PARTIAL/UNCERTAIN/QUARANTINED memerlukan transisi rekonsiliasi; state terminal tidak menerima event lanjutan.

Batas:
- Implementasi ini masih mock-only dan tidak mengaktifkan transport.
- Belum ada startup recovery yang memuat unresolved journal ke coordinator saat aplikasi dibuka ulang.
- Belum ada single-instance OS guard, backup API, retention/archiving, migration runner, atau child-process crash tests.
- SAFE_MODE masih berupa exception/sinyal fail-closed di repository, belum menjadi pengunci global seluruh aplikasi.


## 16. Implementasi Tahap 3 — startup recovery dan hard-crash harness

Status: IMPLEMENTASI INTI MOCK-ONLY; CI run `46366282125`, commit `b7814c5ae5bf2eaf83f8f2967a9b1946445d465c`, **144/144 tests passed**.

Komponen baru `engine_v9/recovery_bootstrap.py`:
- `RecoveryBootstrap.from_path(...)` membuka database secara fail-closed; kegagalan konstruksi mengaktifkan SAFE_MODE global pada coordinator.
- `initialize()` memvalidasi database, membaca seluruh operation unresolved dan semua resource terlebih dahulu, baru memulihkan quarantine. Tidak ada mutasi selama bootstrap.
- Operation unresolved memulihkan seluruh resource terkait menjadi quarantine.
- Klaim resource unresolved yang saling tumpang tindih dianggap inkonsistensi dan mengaktifkan SAFE_MODE global sebelum restore parsial.
- Jika metadata branch/repository tidak valid atau journal rusak/tidak dapat dibaca, coordinator masuk SAFE_MODE dan menolak acquire untuk resource mana pun.
- Tidak ada auto retry dan tidak ada inferensi bahwa operasi aman hanya berdasarkan state yang belum lengkap.

`ConcurrencyCoordinator` mendapat:
- global SAFE_MODE gate pada acquire dan waiter;
- `restore_quarantine()` untuk membangun quarantine dari journal setelah restart;
- indikator SAFE_MODE dan alasan pada snapshot.

Child-process crash harness memakai `subprocess` dan `os._exit(77)` (hard exit tanpa finalizer/cleanup Python) untuk mensimulasikan crash:
1. sesudah lease durable tetapi sebelum mutation barrier;
2. sesudah mutation barrier durable tetapi sebelum mock side effect;
3. sesudah mock side effect marker dibuat.

Ketiga skenario harus pulih dengan resource tetap dikarantina. Pengujian tambahan mencakup database corrupt pada saat dibuka, metadata resource tidak valid, overlapping unresolved claims, dan operasi terminal yang tidak perlu dikarantina.

Batas:
- Bootstrap adalah komponen startup yang siap dipanggil, belum dihubungkan ke entrypoint/UI aplikasi karena host aplikasi V9 belum dibangun.
- Tidak ada transport nyata; side effect crash test hanya marker mock lokal.
- Belum ada SQLite Backup API, retensi 90 hari, migration runner, single-instance OS guard, atau UI keputusan rekonsiliasi.
- SAFE_MODE global coordinator tersedia; integrasi ke seluruh aplikasi tetap menunggu application host.

 
## 17. Implementasi Tahap 4 — storage reliability

Status: implementasi lokal/mock-only, CI run `46394402881`, **159 tests: 158 passed, 1 skipped**.

### Schema migration

- Journal schema saat ini versi 3.
- Migrasi v1 → v2 memperkenalkan index retensi awal; migrasi v2 → v3 mengubah index menjadi `(state, updated_at_utc)` supaya masa simpan 90 hari dihitung dari update terminal, bukan tanggal operasi dibuat.
- Migration runner membaca `journal_meta.schema_version`, menolak versi lebih tinggi, dan menjalankan setiap migrasi dalam `BEGIN IMMEDIATE` transaction.
- Kegagalan migrasi melakukan rollback; tidak ada penggantian database rusak dengan database kosong.
- Data operasi dan event yang sudah ada dipertahankan.

### Backup dan restore

- Backup memakai SQLite Online Backup API melalui `Connection.backup()`, sehingga committed data dari WAL ikut disertakan secara konsisten.
- File backup ditulis ke staging, divalidasi (`integrity_check`, `foreign_key_check`, schema), lalu dipindahkan secara atomik.
- Restore mensyaratkan instance guard aktif, memvalidasi backup ke staging terlebih dahulu, meminta WAL checkpoint aktif berhasil, kemudian mengganti database dengan `os.replace`.
- Backup corrupt atau tidak kompatibel gagal sebelum penggantian database aktif.
- Restore tidak menjalankan ulang operation dan bukan alat untuk menyimpulkan status remote.

### Single-instance guard

- Named mutex Windows memakai namespace `Local\\` dan identitas username yang di-hash.
- Duplikasi proses ditolak dengan `ERROR_ALREADY_EXISTS`.
- Handle mutex harus dijaga sepanjang application host aktif dan dilepas saat shutdown.
- `Local\\` membatasi mutex pada sesi logon Windows; ini bukan distributed lock lintas mesin/sesi.
- CI Linux menguji kontrak guard dengan backend fake; tes native Windows disediakan sebagai tes khusus Windows dan dilewati di runner Ubuntu.

### Retensi

- Default retensi 90 hari.
- Hanya SUCCEEDED, FAILED, CANCELLED, dan RECONCILED yang dapat dihapus.
- PARTIAL, UNCERTAIN, QUARANTINED, dan semua nonterminal state selalu dipertahankan.
- Operasi tepat pada cutoff 90 hari dipertahankan; hanya timestamp lebih lama yang dihapus.
- Penghapusan child rows dan operation berlangsung atomik dengan batch terbatas.

### Batas integrasi

Fitur storage ini belum otomatis berjalan saat aplikasi dibuka karena V9 belum memiliki application host/entrypoint. Restore wajib dijalankan ketika proses memegang single-instance guard. Belum ada distributed lock, fencing remote, exactly-once, atau transport GitHub nyata. SAFE_MODE coordinator dan RecoveryBootstrap tersedia sebagai komponen, tetapi urutan startup seluruh aplikasi menjadi tugas tahap berikutnya.

 
## 18. Application Host dan startup lifecycle — Checkpoint 28

`ApplicationHost` merupakan pengendali lifecycle tingkat engine, bukan GUI desktop.

Urutan yang wajib:
1. Single-instance guard.
2. Buka/migrasi SQLite journal melalui RecoveryBootstrap.
3. Validasi dan pulihkan quarantine seluruh operation unresolved.
4. Retensi terminal history (baru setelah integrity/recovery sukses).
5. UI start.
6. Worker start.

Kegagalan pada tahap sebelum UI/worker harus menggagalkan startup. Kegagalan saat UI/worker mulai harus memicu cleanup dan global SAFE_MODE. Callback start dianggap mungkin mengaktifkan sebagian komponen; oleh sebab itu stop callback tetap dipanggil bila start callback melempar exception.

Shutdown:
- coordinator masuk closing terlebih dahulu;
- worker dihentikan sebelum UI;
- active lease yang belum selesai dikarantina, tetapi ownership lease tetap dipertahankan sebagai fail-safe;
- single-instance guard dilepas setelah cleanup.

Host tidak memulai retry operasi dan tidak melakukan operasi GitHub. UI/worker masih callback abstrak. Host belum dihubungkan ke entrypoint desktop; integrasi coordinated workflow menjadi langkah berikutnya.


 
## 19. Host job admission dan restart integration — Checkpoint 29

`ApplicationHost.submit_job()` adalah satu gerbang penerimaan pekerjaan yang disediakan host:
- Admission hanya terbuka ketika state host READY dan UI serta worker sudah aktif.
- STARTING, STOPPING, STOPPED, FAILED, dan keadaan komponen belum lengkap selalu menolak job melalui `HostJobRejected`.
- Lifecycle lock menyerialisasi pemeriksaan + handoff submitter dengan transisi host ke STOPPING. Tes threaded membuktikan shutdown menunggu handoff yang sedang berjalan selesai, lalu menutup gate. Karena handoff berlangsung di dalam lock, submitter wajib berupa callback enqueue/handoff yang cepat kembali; callback tidak boleh menjalankan seluruh transfer secara sinkron atau menunggu worker selesai.
- Shutdown menutup admission gate sebelum coordinator masuk closing dan sebelum worker dihentikan.

Integration harness menjalankan coordinated mock workflow melalui host:
- copy mock yang timeout setelah efek lokal menghasilkan state durable QUARANTINED;
- host kedua memvalidasi journal dan memulihkan seluruh resource unresolved sebelum UI/worker aktif;
- submission baru untuk resource yang sama ditolak coordinator sebelum mock backend dipanggil;
- tidak ada automatic retry.

Kegagalan bootstrap/migrasi diuji tetap fail-closed: UI/worker tidak aktif, guard dilepas, dan coordinator masuk SAFE_MODE. Mutex host juga diuji mencegah instance kedua memperoleh guard untuk restore selama host pertama aktif.

Batas: admission gate belum menjadi worker pool, scheduler, atau GUI. Seluruh workflow tetap mock-only; tidak ada transport GitHub nyata. Tes CI native Windows mutex masih dibutuhkan.


 
## 20. Worker queue dan shutdown ordering — Checkpoint 30

`HostWorkerQueue` adalah bounded in-memory queue, bukan thread pool:
- UI menyerahkan task dengan `queue.submit(host, task, ..., operation_id=...)`.
- Queue hanya menerima submission melalui `ApplicationHost.submit_job()`, sehingga admission diserialisasi dengan transisi host ke STOPPING.
- Worker consumer mengambil `QueuedJob` melalui `take_next()`, lalu menjalankan `run()`. Task menerima `JobLifecycle` melalui keyword `job`.
- Task wajib menyelesaikan lifecycle. Exception sebelum mutation_started menjadi FAILED; setelah mutation_started menjadi UNCERTAIN.
- Item hanya boleh dijalankan satu kali.

Urutan shutdown:
1. Host menutup admission gate dan menetapkan STOPPING.
2. Queue ditutup. Pending dan claimed-but-not-started items dibatalkan. Callback begin-run memeriksa queue state secara atomik agar item claimed tidak dapat mulai setelah shutdown menang race.
3. Queue mengirim cooperative cancellation kepada item yang sedang berjalan. Jika mutation_started sudah true, JobLifecycle menjadi CANCELLING dan tidak boleh menjadi CANCELLED.
4. Coordinator masuk closing, lalu worker_stop callback harus menghentikan/menggabungkan worker thread aktif.
5. Resource yang masih memiliki lease unresolved dikarantina; WAL checkpoint dilakukan sebelum instance guard dilepas.

Item yang telah diambil tetapi belum mulai tetap dapat dibatalkan. Item yang sudah menjalankan task dianggap active; worker_stop harus join task. ApplicationHost belum mengimplementasikan deadline/grace period atau mekanisme paksa untuk thread yang macet. Itu harus dirancang eksplisit pada Checkpoint 31, tanpa menganggap thread dapat dihentikan paksa dengan aman.

### Keandalan SQLite yang ditemukan pada CI Windows

- `get_operation` dan `list_recovery_operations` sebelumnya memakai `with self._connect()`; context manager koneksi SQLite tidak menutup koneksi. Keduanya dipindahkan ke reader context yang menutup koneksi.
- `_connect` menutup handle parsial jika PRAGMA gagal.
- Header file SQLite diperiksa sebelum membuka file existing; file non-SQLite ditolak tanpa mengaktifkan WAL.
- Host melakukan WAL checkpoint setelah worker berhenti.

CI matrix Ubuntu + Windows lulus pada run `46406018737`: 178 tests di kedua platform; Ubuntu 1 skip untuk native mutex, Windows seluruh 178 lulus termasuk native named mutex.


### Checkpoint 31 — Worker executor dan deadline shutdown

WorkerExecutor menjalankan item HostWorkerQueue pada thread terbatas. ApplicationHost menggunakan satu ShutdownDeadline absolut berbasis monotonic clock untuk semua join. Deadline tidak menghentikan thread secara paksa.

Jika worker belum berhenti saat deadline:
- job aktif sudah menerima cooperative cancellation dari queue;
- job pasca-mutation tetap harus menyelesaikan rekonsiliasi dan tidak boleh dilabel CANCELLED;
- host tetap STOPPING;
- single-instance guard dan journal tetap dimiliki host;
- WAL checkpoint dan pelepasan guard ditunda sampai semua worker berhenti.

Keputusan mempertahankan guard penting: tanpa itu, instance kedua dapat memulai recovery ketika thread pertama masih mungkin menulis terminal journal event atau menyelesaikan operasi. Jika worker kemudian berhenti, shutdown dapat dipanggil lagi untuk menyelesaikan cleanup. Jika proses mengalami hard crash, durable mutation barrier dan startup recovery tetap menjadi mekanisme pemulihan; thread daemon tidak menggantikan mekanisme tersebut.

Deadline harus finite dan positif. Tidak ada force-kill thread, retry otomatis, atau transport nyata.
