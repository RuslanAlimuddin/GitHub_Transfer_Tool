# Test Plan Persistent Recovery Journal V9

Status: SPESIFIKASI PENGUJIAN — belum ada implementasi SQLite. Seluruh skenario di bawah adalah kriteria penerimaan untuk tahap implementasi kelak. Pengujian tidak boleh menggunakan repository GitHub sungguhan atau credential.

Dokumen terkait:
- `DESAIN_PERSISTENT_RECOVERY_JOURNAL_V9.md`
- `DESAIN_CONCURRENCY_COORDINATOR_V9.md`
- `STATUS_AUDIT_TERKINI.md`

## 1. Tujuan dan aturan keselamatan

Membuktikan bahwa journal lokal tidak pernah membuat aplikasi menganggap operasi remote aman ketika hasilnya belum diketahui.

Invarian utama:
1. Tidak ada mutasi remote sebelum mutation barrier berhasil commit durable.
2. Kegagalan menulis journal sebelum barrier berarti transport mutasi tidak boleh dipanggil.
3. Setelah barrier, crash atau kegagalan pencatatan hasil berarti resource masuk recovery/quarantine, bukan retry otomatis.
4. Lock in-memory baru boleh dilepas setelah hasil terminal tercatat durable.
5. Startup tidak menerima mutasi baru sebelum pemeriksaan journal dan pemulihan resource selesai.
6. Journal corrupt/tidak dapat dibaca berarti SAFE_MODE global; jangan membuat database kosong sebagai pengganti.
7. Satu event logis tidak boleh tercatat dua kali akibat retry pemanggilan pencatatan.
8. Credential, header authorization, isi file, dan payload repository tidak boleh masuk journal/log.

## 2. Lingkungan dan strategi pengujian

Lapisan pengujian:
- Unit: repository SQLite, schema, event writer, state transition validator.
- Integration: coordinator + journal + mock workflow.
- Fault injection: simulasi disk penuh, permission denied, SQLite busy/locked, exception saat commit, dan crash pada titik barrier.
- Process recovery: jalankan child process mock, hentikan paksa pada titik yang sudah ditentukan, lalu buka journal melalui proses baru.
- Compatibility: seluruh tes berjalan offline dan hanya menggunakan temporary directory/database.

Semua pengujian harus:
- memakai mock backend;
- tidak menghubungi GitHub atau jaringan;
- menggunakan database sementara;
- mencatat event/assertion yang menentukan apakah mutation callback sempat dipanggil;
- membersihkan temporary data setelah tes, kecuali fixture crash yang sengaja dipertahankan sampai proses recovery selesai.

Tes crash tidak cukup hanya melempar exception dalam fungsi yang sama. Minimal sebagian skenario harus menghentikan proses child secara paksa untuk membuktikan perilaku startup setelah proses benar-benar hilang.

## 3. Matrix A — schema dan migrasi

| ID | Skenario | Setup/fault | Hasil wajib |
|---|---|---|---|
| SCH-01 | Database baru | File belum ada | Membuat schema versi awal dalam transaksi; integrity check lulus |
| SCH-02 | Schema versi saat ini | Buka DB valid | Tidak ada migrasi ulang; data tetap sama |
| SCH-03 | Upgrade satu versi | Fixture DB versi N-1 | Migrasi atomik ke N; event dan resource tidak hilang |
| SCH-04 | Upgrade dari semua versi didukung | Fixture tiap versi | Semua migrasi berurutan; hasil schema identik |
| SCH-05 | Versi lebih baru | DB user_version lebih tinggi | SAFE_MODE; tidak menurunkan versi atau mengubah DB |
| SCH-06 | Versi negatif/tidak dikenal | Manipulasi user_version | SAFE_MODE dan diagnostik |
| SCH-07 | Migrasi gagal di tengah | Inject exception sebelum commit | Rollback penuh; backup lama tetap dapat dibuka |
| SCH-08 | Crash saat migrasi | Kill child process di tengah transaksi | Setelah restart DB berada di versi lama atau baru secara utuh; tidak parsial |
| SCH-09 | Foreign key | Hapus/ubah parent pada fixture | foreign_key_check gagal dan masuk SAFE_MODE |
| SCH-10 | Constraint | Duplikasi operation_id/sequence | Ditolak database; tidak membuat record ambigu |

Acceptance: setiap migrasi punya nomor versi, tes fixture sebelum/sesudah, dan tidak pernah menghapus atau mengabaikan data unresolved.

## 4. Matrix B — transaksi, atomicity, dan idempotency

| ID | Skenario | Setup/fault | Hasil wajib |
|---|---|---|---|
| TX-01 | Insert operation | Insert operation + resources + event | Semua commit atau semuanya rollback |
| TX-02 | Kegagalan insert resource | Inject constraint error | Tidak ada operation yatim |
| TX-03 | Event sequence | Tulis beberapa event | Sequence naik monoton tanpa gap yang tidak dijelaskan |
| TX-04 | Duplicate command | Kirim command pencatatan sama dua kali | Satu efek logis; retry mengembalikan hasil sebelumnya |
| TX-05 | Duplicate sequence berbeda payload | Pakai sequence yang sudah ada | Ditolak; operasi masuk diagnostic/recovery path |
| TX-06 | Duplicate idempotency key | Gunakan key yang sama | Tidak menambah event kedua |
| TX-07 | Out-of-order transition | Tulis terminal sebelum mutation stage yang diwajibkan | Ditolak |
| TX-08 | Terminal immutability | Coba ubah SUCCEEDED menjadi MUTATION_STARTED | Ditolak; koreksi hanya melalui reconciliation event |
| TX-09 | Rollback sebelum commit | Exception di tengah transaksi | Tidak ada bagian transaksi yang terlihat |
| TX-10 | Commit berhasil lalu caller timeout | Commit terjadi, hasil tidak diterima caller | Retry idempotent tidak menggandakan event |
| TX-11 | Multi-thread writers | Beberapa connection menulis event | Tidak ada sequence duplikat; konflik ditangani secara bounded |
| TX-12 | Event JSON tidak valid | Inject payload malformed | Ditolak sebelum commit |

Desain idempotency harus memakai `idempotency_key` stabil per aksi logis selain UNIQUE(operation_id, sequence_no). Sequence unik saja tidak cukup untuk mengenali retry ketika caller tidak mengetahui apakah commit sebelumnya berhasil.

## 5. Matrix C — mutation barrier dan mock transport

| ID | Titik crash/fault | Ekspektasi saat operasi berjalan | Ekspektasi setelah restart |
|---|---|---|---|
| MUT-01 | Sebelum PENDING commit | Mutasi tidak dipanggil | Tidak ada operasi atau hanya transaksi rollback |
| MUT-02 | Setelah PENDING commit, sebelum lease | Mutasi tidak dipanggil | PENDING ditinjau; tidak ada remote effect |
| MUT-03 | Setelah lease, sebelum LEASED commit | Mutasi tidak dipanggil | PENDING dianggap tidak melewati barrier; resource diverifikasi sebelum dibersihkan |
| MUT-04 | LEASED commit gagal | Mutasi tidak dipanggil | PENDING/record lama tetap konsisten |
| MUT-05 | Preflight gagal | Mutasi tidak dipanggil | FAILED sebelum mutation barrier; resource dapat dibuka setelah final event durable |
| MUT-06 | Mutation barrier commit gagal | Transport callback tidak boleh dipanggil | SAFE recovery; tidak ada asumsi mutasi terjadi |
| MUT-07 | Barrier commit sukses, sebelum request | Tidak ada retry otomatis | Resource quarantine; remote state dianggap unknown |
| MUT-08 | Request dikirim, respons hilang | Tidak ada retry mutasi otomatis | UNCERTAIN; rekonsiliasi wajib |
| MUT-09 | Respons sukses diterima, sebelum event hasil commit | Tidak ada langkah berikutnya | Recovery menganggap hasil tahap unknown dan verifikasi remote |
| MUT-10 | Hasil tahap commit sukses | Tahap tercatat | Recovery melanjutkan dari pemeriksaan tahap berikutnya, bukan mengulang mutasi |
| MUT-11 | Terminal commit sukses, sebelum release RAM | Lease masih tertahan sementara | Startup membaca terminal state dan dapat membangun ulang coordinator tanpa stale lock |
| MUT-12 | Terminal commit gagal | Lease tidak dilepas | Record barrier terakhir menyebabkan quarantine saat restart |

Pengujian wajib membuktikan urutan: journal barrier commit -> transport mock callback. Assertion hanya pada status akhir tidak cukup; tes harus merekam bahwa transport sama sekali belum dipanggil saat commit barrier gagal.

## 6. Matrix D — workflow copy/move multi-stage

| ID | Skenario | Hasil wajib |
|---|---|---|
| WF-01 | Copy sukses | Destination copy intent, remote outcome, verification, dan terminal result tercatat dalam urutan benar |
| WF-02 | Copy uncertain | Destination dan source tetap blocked sampai bukti menentukan dampak |
| WF-03 | Move: copy sukses + destination verified | Belum boleh delete source tanpa source refresh dan delete barrier |
| WF-04 | Crash setelah destination verified, sebelum source delete barrier | Tidak ada delete; recovery verifikasi ulang destination dan source |
| WF-05 | Delete barrier commit gagal | Delete source tidak dipanggil |
| WF-06 | Delete request uncertain | Source dan destination tetap blocked sampai rekonsiliasi |
| WF-07 | Delete response sukses, event hasil gagal | Recovery tidak mengulang delete; verifikasi keadaan remote |
| WF-08 | Partial known | Catat tahap sukses/gagal secara terpisah; terminal PARTIAL hanya setelah tidak ada tindakan tersisa |
| WF-09 | Exception sebelum mutation barrier | Release aman setelah FAILED durable |
| WF-10 | Exception setelah mutation barrier | Quarantine; tidak ada release optimistis |

Setiap tahap mutasi harus punya stage/attempt ID sendiri. Satu flag MUTATION_STARTED global tidak cukup untuk menjelaskan copy destination dan delete source yang merupakan dua efek berbeda.

## 7. Matrix E — disk, permission, lock, dan resource exhaustion

| ID | Skenario | Hasil wajib |
|---|---|---|
| IO-01 | Disk penuh saat PENDING | Tidak ada mutasi; UI menampilkan kegagalan journal |
| IO-02 | Disk penuh saat mutation barrier | Transport tidak dipanggil |
| IO-03 | Disk penuh saat simpan hasil setelah remote response | Lease tetap tertahan; hasil diperlakukan unknown untuk recovery |
| IO-04 | Permission denied membuka DB | SAFE_MODE; tidak membuat DB alternatif diam-diam |
| IO-05 | Permission denied saat commit | Mutasi baru diblokir; operasi yang sudah melewati barrier dikarantina |
| IO-06 | SQLite busy/locked | Retry terbatas untuk transaksi journal; jangan retry mutasi remote |
| IO-07 | Database read-only | Tidak ada mutasi baru |
| IO-08 | WAL/SHM tidak dapat ditulis | Startup gagal aman |
| IO-09 | Ruang disk menipis saat backup | DB utama tidak rusak; backup gagal dilaporkan |
| IO-10 | File database hilang | SAFE_MODE/recovery-required; jangan menganggap tidak ada operasi aktif |

## 8. Matrix F — crash, WAL, dan korupsi

| ID | Skenario | Hasil wajib |
|---|---|---|
| CR-01 | Kill sebelum transaksi commit | Tidak ada transaksi parsial |
| CR-02 | Kill setelah commit | Record committed ditemukan saat restart |
| CR-03 | Kill saat WAL aktif | SQLite memulihkan transaksi committed secara konsisten |
| CR-04 | WAL terpotong/rusak | Integrity check; SAFE_MODE jika tidak dapat dipulihkan |
| CR-05 | Main DB corrupt | SAFE_MODE global; jangan auto-recreate |
| CR-06 | Event sequence hilang | SAFE_MODE dan diagnostik |
| CR-07 | Operation resource tanpa parent | Foreign key/integrity gagal; SAFE_MODE |
| CR-08 | Event referensi operation hilang | SAFE_MODE |
| CR-09 | Quick check gagal | Tidak ada mutasi; pertahankan salinan bukti |
| CR-10 | Recovery dari DB valid setelah crash | Semua operasi unresolved dipulihkan sebagai blocked/quarantined |

Jika DB tidak bisa dibaca sehingga daftar resource tidak dapat dipercaya, SAFE_MODE harus memblokir seluruh mutasi aplikasi, bukan hanya resource yang berhasil diparse.

## 9. Matrix G — startup recovery dan keputusan rekonsiliasi

| ID | State terakhir | Bukti recovery | Hasil wajib |
|---|---|---|---|
| REC-01 | PENDING, no barrier | Tidak ada mutation event | Tidak ada remote mutasi; finalisasi/cancel hanya setelah validasi |
| REC-02 | LEASED, no barrier | Tidak ada mutation event | Tidak ada remote mutasi; validasi resource lalu bersihkan lease lama |
| REC-03 | MUTATION_STARTED | Tidak ada bukti remote | Quarantine; jangan retry |
| REC-04 | UNCERTAIN | Remote state belum diperiksa | Quarantine |
| REC-05 | PARTIAL | Tahap tersisa tidak ada, outcome diketahui | Tampilkan hasil parsial; release sesuai policy setelah durable terminal |
| REC-06 | QUARANTINED | Bukti lengkap untuk satu resource | Resource itu dapat direkonsiliasi; resource lain tetap blocked |
| REC-07 | QUARANTINED | Bukti tidak cukup/bertentangan | Tetap quarantine |
| REC-08 | SUCCEEDED/FAILED/CANCELLED terminal | DB integrity valid | Tidak dipulihkan sebagai active lease |
| REC-09 | Reconciliation command diulang | Idempotency key sama | Tidak menggandakan event atau mengubah keputusan |
| REC-10 | Dua unresolved operation share resource | Salah satunya direkonsiliasi | Resource tetap blocked sampai seluruh operasi terkait diselesaikan |

Reconciliation harus mencatat siapa/komponen yang memutuskan, timestamp, bukti ringkas, resource yang terdampak, dan keputusan. Bukti tidak boleh berupa credential atau konten file.

## 10. Matrix H — backup, restore, retensi

| ID | Skenario | Hasil wajib |
|---|---|---|
| BK-01 | Backup saat idle | Backup dapat dibuka dan integrity check lulus |
| BK-02 | Backup saat writer aktif | Snapshot konsisten melalui SQLite backup API |
| BK-03 | Restore backup | Restore dilakukan saat aplikasi tertutup dan current DB disalin dulu |
| BK-04 | Backup lebih lama dari operasi terakhir | Semua resource/operasi yang tidak ada di backup dianggap tidak diketahui; jangan buka mutasi |
| BK-05 | Backup corrupt | Ditolak; DB aktif tidak tertimpa |
| BK-06 | Retensi terminal record | Hanya record terminal yang tidak direferensikan unresolved boleh diarsipkan |
| BK-07 | Retensi quarantine | Tidak pernah dihapus otomatis |
| BK-08 | Backup berisi data sensitif | Pemeriksaan memastikan credential/payload tidak tersimpan |

Peringatan penting: restore backup lama dapat menghilangkan pengetahuan tentang operasi yang terjadi setelah backup. Karena itu restore tidak otomatis menghasilkan state aman; diperlukan recovery mode dan pemeriksaan semua operasi sejak waktu backup.

## 11. Matrix I — single-instance dan konkurensi

| ID | Skenario | Hasil wajib |
|---|---|---|
| SI-01 | Jalankan instance kedua | Ditolak sebelum menerima pekerjaan mutasi |
| SI-02 | Instance pertama crash | Lock OS dilepas oleh OS; startup kedua tetap menjalankan journal recovery |
| SI-03 | Lock file tertinggal | Tidak dihapus hanya karena umur; owner process diverifikasi |
| SI-04 | Dua worker satu proses | Setiap thread punya connection yang aman; transaksi terserialisasi dengan benar |
| SI-05 | Coordinator dan journal berbeda status | Fail closed; journal menjadi sumber recovery, tidak melepas resource diam-diam |
| SI-06 | Fencing epoch tidak tersedia | Tidak mengizinkan multi-instance/multi-process mutation |

## 12. Matrix J — privasi dan diagnostik

- Pastikan token, password, Authorization header, cookie, isi file, blob, dan payload tidak muncul pada DB, event, exception, atau ekspor diagnostik.
- Pastikan path dan nama repository/branch hanya disimpan bila diperlukan untuk recovery.
- Pastikan file DB, WAL, SHM, backup, dan ekspor diagnostik berada di direktori user yang aksesnya dibatasi.
- Pastikan error tidak mencetak SQL parameter sensitif.
- Pastikan diagnostic export read-only dan tidak mengubah status operation.

## 13. Kriteria penerimaan sebelum transport nyata dipertimbangkan

Semua syarat ini wajib terpenuhi:
1. Semua unit/integration tests lulus pada OS target, minimal Windows yang digunakan aplikasi, dan satu CI Linux.
2. Process-kill tests lulus pada setiap titik mutation barrier yang kritis.
3. Tidak ada mutasi mock yang berjalan ketika journal gagal commit barrier.
4. Semua crash-after-barrier pulih sebagai quarantine/uncertain dan tidak pernah auto-retry.
5. Disk full, permission denied, DB corrupt, unknown schema, dan restore backup lama berakhir fail-closed.
6. Idempotency terbukti untuk commit berhasil tetapi caller timeout.
7. Tidak ada credential/payload sensitif di journal.
8. Backup/restore dan migrasi teruji dari setiap schema yang didukung.
9. Single-instance gate teruji pada Windows.
10. Review keamanan dan persetujuan eksplisit dilakukan sebelum implementasi transport remote.

## 14. Keputusan desain yang direkomendasikan untuk dibahas

| Topik | Rekomendasi awal | Status |
|---|---|---|
| Lokasi DB Windows | `%LOCALAPPDATA%\\GitHubTransferTool\\V9\\recovery.sqlite3` | Usulan, belum disetujui |
| Instance | Satu instance per user/session | Usulan, belum disetujui |
| Retensi terminal | 90 hari lalu arsip; quarantine/unresolved tanpa batas | Usulan, perlu evaluasi |
| Backup | SQLite backup API sebelum migrasi dan backup berkala | Usulan, frekuensi belum diputuskan |
| SAFE_MODE | Blokir seluruh mutasi sampai integritas pulih | Prinsip wajib |
| Recovery UX | Daftar unresolved + bukti + keputusan per resource; tidak ada tombol retry mutasi langsung | Usulan UX |
| Idempotency | Stable idempotency_key per logical event/action | Kebutuhan teknis |
| Crash testing | Child process + hard termination | Kebutuhan pengujian |

## 15. Larangan

Dokumen ini hanya spesifikasi. Jangan menambahkan SQLite, file database, migrasi, backup otomatis, transport GitHub, credential, atau operasi remote sebagai bagian dari checkpoint dokumentasi ini.

 
## Hasil Checkpoint 27 — storage reliability

CI run `46394402881` memverifikasi compileall dan seluruh test suite:
- 159 test ditemukan.
- 158 lulus.
- 1 tes native Windows mutex dilewati karena runner adalah Ubuntu.
- Tidak ada kegagalan.

Kasus baru yang diuji:
- schema v1 dan v2 bermigrasi ke v3 tanpa kehilangan operation/resource/event;
- migrasi dapat dijalankan berulang;
- schema lebih baru ditolak tanpa downgrade;
- injected migration failure me-rollback index dan version metadata;
- backup memakai SQLite Backup API dan lolos integrity/schema checks;
- restore valid mengganti database aktif secara atomik ketika guard dipegang;
- backup corrupt tidak mengganti database aktif;
- restore tanpa guard ditolak;
- guard fake menguji duplicate owner, release, dan reacquire;
- retensi 90 hari dihitung dari waktu terminal (`updated_at_utc`), hanya menghapus terminal lama, tidak menghapus unresolved, dan mempertahankan record tepat pada cutoff.

Validasi lanjutan yang masih diperlukan:
- jalankan tes native mutex pada Windows;
- uji restore dengan database aktif yang sedang memiliki koneksi/busy reader;
- uji disk penuh/permission denied saat backup dan restore;
- integrasikan startup lifecycle dengan application host mock-only.

 
## Hasil Checkpoint 28 — Application Host lifecycle

CI run `46395901790`:
- Compileall SUCCESS.
- 165 tests ditemukan.
- 164 passed.
- 1 skipped (native Windows mutex test; CI runner Ubuntu).

Kasus baru pada `tests/test_application_host.py`:
- guard diperoleh sebelum bootstrap;
- unresolved quarantine pulih sebelum UI/worker start;
- UI/worker tidak dipanggil saat journal corrupt;
- guard dilepas saat startup gagal;
- guard contention mencegah database/UI dibuat;
- worker startup failure menghentikan UI dan melepas guard;
- shutdown masuk closing, mengarantina active lease, dan mencegah job baru;
- shutdown sebelum start aman dan idempotent.

Catatan: ApplicationHost masih engine-level; belum ada desktop GUI/entrypoint. Lanjutkan dengan integration harness coordinated mock workflow dan startup host pada Checkpoint 29.


 
## Hasil tambahan Checkpoint 29 — Host integration

Verifikasi final pada CI run `46401094076`:
- `ApplicationHost.submit_job` menolak job saat worker_start masih berjalan (host belum READY).
- Job diterima ketika host READY.
- Worker stop callback tidak dapat menerima job baru setelah shutdown memulai STOPPING.
- Bootstrap/migration failure tidak mengaktifkan UI/worker, mengaktifkan SAFE_MODE, dan melepaskan guard.
- Mock workflow menghasilkan QUARANTINED setelah timeout copy pasca-efek.
- Host restart memulihkan seluruh resource unresolved sebelum UI/worker aktif.
- Submission ulang ke resource yang dikarantina ditolak sebelum backend mock dipanggil.
- Mutex host mencegah proses kedua memperoleh guard restore selama host aktif.

Hasil:
- **171 tests, 170 passed, 1 skipped**.
- Compileall SUCCESS.
- Satu skip adalah native Windows mutex pada runner Ubuntu.

- Tes threaded menahan submitter handoff sambil shutdown dimulai; shutdown harus menunggu handoff selesai, lalu masuk STOPPING dan menolak submission selanjutnya.
- Commit final diuji: `c94900e540b1f93667a5fdf90f8b0614fda46e32`.

Batas interpretasi:
- Test restore memeriksa eksklusivitas guard; restore tidak dicoba ketika host aktif.
- Job submitter harus melakukan enqueue/handoff cepat. Pengujian ini tidak membuktikan implementasi worker pool atau GUI karena keduanya belum dibuat.


 
## Hasil Checkpoint 30 — Worker queue, shutdown race, dan Windows

CI run `46406018737`, commit `724177dbb2893b73d9cf7130f0e5a6f01015730e`:
- Compileall sukses di Ubuntu dan Windows.
- Ubuntu: **178 tests, 177 passed, 1 skipped**.
- Windows: **178 tests, 178 passed**.
- Native Windows named mutex test berjalan dan lulus di Windows.

Skenario baru:
- Submission melalui host hanya mengantrekan task; task tidak berjalan sampai worker mengambil item.
- Queue menolak kapasitas penuh dan queue yang sudah ditutup.
- Pending job dibatalkan ketika shutdown.
- Claimed-but-not-started job dibatalkan dan tidak dapat memulai task setelah shutdown.
- Active mutating job menerima cooperative cancellation, berubah ke CANCELLING, dan dapat selesai PARTIAL tanpa status CANCELLED palsu.
- Task exception pre-mutation menjadi FAILED; exception pasca-mutation menjadi UNCERTAIN.
- Integrasi host + queue + coordinated mock workflow melakukan restart recovery.
- Beberapa operasi unresolved dengan empat resource berbeda dipulihkan seluruhnya.
- Overlap klaim unresolved memicu SAFE_MODE tanpa quarantine parsial.
- CI Windows mengungkap dan membantu memperbaiki koneksi SQLite yang tidak ditutup dan penanganan file corrupt.

Batas:
- Queue belum membuat thread atau scheduler.
- Belum ada shutdown deadline/grace period yang dikendalikan host.
- Worker nyata dan kebijakan jika thread tidak berhenti tepat waktu menjadi fokus Checkpoint 31.


## Checkpoint 31 — WorkerExecutor dan shutdown deadline

Tes tambahan:
- WorkerExecutor mengonsumsi queue pada thread terbatas dan mengeksekusi tiap QueuedJob melalui lifecycle yang sama.
- Task exception tetap difinalisasi fail-closed oleh QueuedJob.
- Task mock yang melewati mutation boundary ditahan melewati shutdown deadline.
- Host meminta cancellation, tetap STOPPING, dan tidak melepas single-instance guard saat worker masih hidup.
- Instance host kedua tidak dapat memperoleh guard selama worker pertama belum berhenti.
- Setelah task menyelesaikan hasil UNCERTAIN dan thread berhenti, shutdown kedua menyelesaikan checkpoint dan guard release.
- Satu deadline absolut dibagikan ke semua join; timeout non-finite ditolak.

Batas tes saat ini:
- Deadline langsung diuji dengan task mock yang ditahan setelah mutation boundary.
- Blocking hooks per tahap preflight, copy, destination verification, source refresh, dan delete belum seluruhnya ditambahkan; menjadi target Checkpoint 32.
- Thread tidak pernah dipaksa mati. Guard dipertahankan selama thread masih hidup.


## Hasil Checkpoint 32 — shutdown stage hooks dan host/worker integration

GitHub Actions run [46408172352](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46408172352), commit `bc2d4ed6574ecfe272fcdd95adf2960d2868ee39`:
- Compileall SUCCESS pada Ubuntu dan Windows.
- Ubuntu: **188 tests, 187 passed, 1 skipped** (native Windows mutex).
- Windows: **188 tests, 188 passed**.
- Kedua job SUCCESS.

Skenario yang ditambahkan:
- Mock workflow menyediakan stage hooks dari preflight sampai sesudah source delete.
- Cancellation di semua blocking stage memeriksa urutan backend dan memastikan source tidak dihapus sebelum destination verification dan source refresh.
- Cancellation sebelum copy tidak menjalankan mutasi.
- Cancellation setelah copy tetap melakukan destination verification, tetapi tidak melanjutkan ke source refresh/delete bila shutdown meminta berhenti.
- Cancellation sebelum source delete melewati delete dan menghasilkan PARTIAL.
- Satu absolute deadline dipakai bersama oleh beberapa worker.
- Host shutdown timeout pada pre-copy mempertahankan STOPPING dan instance guard sampai worker berhenti; tidak ada backend mutation.
- Host shutdown timeout setelah copy menyelesaikan destination verification, tidak melakukan source refresh/delete, dan mencatat PARTIAL secara durable.

Interpretasi/batas:
- Ini membuktikan perilaku cooperative shutdown pada titik-titik workflow yang ditahan secara deterministik, bukan penghentian paksa thread.
- Hard process termination saat WorkerExecutor tertahan pada setiap stage workflow dan verifikasi proses baru terhadap journal belum dicakup oleh Checkpoint 32.
- Tidak ada transport GitHub nyata atau credential.

Target Checkpoint 33:
- Child-process hard-crash harness yang menggabungkan host, worker executor, journal, dan mock workflow.
- Kill sebelum barrier, setelah barrier, setelah mock effect, sebelum/selepas verification, serta sebelum/selepas source-delete effect.
- Restart dengan journal yang sama dan verifikasi quarantine/SAFE_MODE.
- Pastikan tidak ada auto-retry terhadap mutasi yang hasilnya tidak pasti.


## Hasil Checkpoint 33 — hard-crash recovery melalui worker workflow

CI run [46518335857](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46518335857), commit `027403f78b9bd15d3c86cf40c5a44477dfecb33f`:
- Compileall SUCCESS pada Ubuntu dan Windows.
- Ubuntu: **197 tests, 196 passed, 1 skipped**.
- Windows: **197 tests, 197 passed**.
- Kedua job SUCCESS.

Hard-crash test harness:
- Menjalankan child process yang memulai ApplicationHost, WorkerExecutor, HostWorkerQueue, coordinated workflow, dan mock backend.
- `os._exit(77)` mematikan proses dari worker hook tanpa graceful cleanup.
- Sembilan titik crash mencakup pre-mutation barrier, copy barrier/effect, destination verification, source refresh, delete barrier/effect.
- Proses pemulihan membuka journal yang sama melalui ApplicationHost dan memulihkan quarantine sebelum UI/worker aktif.
- Resource unresolved tetap terkunci; queue tidak menjadwalkan ulang pekerjaan lama.
- Windows runner menguji reacquire native named mutex sesudah child process mati.

Hasil yang diharapkan dan terverifikasi:
- Sebelum copy barrier: durable state LEASED; kedua resource tetap dikarantina.
- Setelah copy barrier: MUTATION_STARTED pada stage copy; kedua resource tetap dikarantina.
- Setelah delete barrier: MUTATION_STARTED pada stage delete; kedua resource tetap dikarantina.
- Crash setelah mock effect tetap tidak mengubah kebijakan recovery: tidak ada auto-retry dan tidak ada pelepasan quarantine.

Batas:
- Mock effect marker adalah bukti titik eksekusi lokal, bukan verifikasi remote.
- Recovery tidak otomatis menyimpulkan bahwa operasi aman diulang hanya karena crash terjadi sebelum mutation barrier; ia tetap mengarantina unresolved operation.
- Kegagalan disk/permission/WAL dan fault injection pada journal transaction menjadi target lanjutan.



## Hasil aktual Checkpoint 34 — fault injection, WAL, dan backup/restore

Status: **DIUJI LULUS pada CI Ubuntu dan Windows**, dengan batasan simulasi yang dijelaskan di bawah.

CI final:
- Run: [46520104066](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46520104066)
- Commit: `ea16ac3d0be5212b3f9808a264b508bca5c4534f`
- Ubuntu: **207 tests, 206 passed, 1 skipped** (native Windows mutex).
- Windows: **207 tests, 207 passed**.
- Compileall SUCCESS pada kedua platform.

### Matrix fault injection yang telah diuji

| Area | Fault/titik uji | Hasil aktual |
|---|---|---|
| Mutation barrier | Exception sebelum SQLite commit | Transaksi barrier rollback; event barrier tidak terlihat; backend mock tidak dipanggil; operasi dikarantina |
| Mutation barrier | SQLite `OperationalError: database or disk is full` | Backend mock tidak dipanggil; operasi dikarantina |
| Mutation barrier | SQLite `OperationalError: attempt to write a readonly database` | Backend mock tidak dipanggil; operasi dikarantina |
| Mutation barrier | Commit berhasil, exception setelah commit sebelum caller menerima acknowledgement | Event barrier tetap durable; backend mock tidak dipanggil; operasi dikarantina |
| Delete barrier | Child process hard-exit sebelum commit event delete | Copy barrier tetap ada; delete barrier tidak muncul; tidak ada partial event |
| Delete barrier | Child process hard-exit sesudah commit event delete | Copy dan delete barrier utuh; last stage adalah delete |
| Database | File database corrupt/zero-byte | Journal ditolak fail-closed; tidak dibuat ulang sebagai database kosong |
| WAL | Header WAL non-kosong rusak | Startup menolak journal dengan `JournalIntegrityError` sebelum memperlakukannya sebagai database kosong |
| Backup/restore | Backup memuat unresolved `MUTATION_STARTED` | State, stage, resource quarantine, dan recovery listing tetap utuh setelah restore |
| Backup/restore | Backup lebih lama dan kehilangan operasi baru | Restore ditolak; operasi aktif tidak dihapus |
| Backup/restore | Backup lebih lama dan kehilangan event/status/resource terbaru | Restore ditolak; journal aktif tidak diturunkan |

### Catatan interpretasi dan batas pengujian

1. Disk-full dan read-only/permission failure adalah deterministic fault injection melalui exception SQLite pada titik commit. Ini bukan pengisian disk fisik atau perubahan ACL filesystem yang sungguhan.
2. WAL test merusak header WAL. Pengujian checksum/frame corruption, kerusakan sektor, dan media storage failure belum dilakukan secara khusus.
3. Test hard-crash memakai child process dan `os._exit(77)`; ini melewati graceful cleanup Python dan memeriksa journal setelah proses baru membuka database.
4. Jika commit sudah terjadi tetapi acknowledgement hilang, event tetap tercatat. Workflow tidak melanjutkan ke backend karena pemanggil menerima exception; operasi dikarantina.
5. Jika barrier gagal sebelum commit, jalur exception tetap menulis catatan quarantine bila journal kembali dapat ditulis. Jika journal tetap gagal, coordinator tetap mempertahankan quarantine in-memory; startup recovery tetap menjadi pengaman setelah proses mati.
6. Restore lama sekarang ditolak bila akan menghapus operasi, event, atau menurunkan state/resource metadata. Belum ada mekanisme override destruktif; jangan menambahkan override tanpa desain dan persetujuan eksplisit.
7. Semua tes menggunakan temporary local SQLite dan mock backend; tidak ada GitHub API, credential, atau remote repository mutation.

### Target lanjutan — Checkpoint 35

Audit integrasi SAFE_MODE dan kegagalan journal:
- kegagalan journal saat startup/bootstrap;
- kegagalan mutation barrier;
- kegagalan terminal event sebelum coordinator melepas lease;
- kegagalan shutdown/checkpoint/close;
- host harus menolak job baru dan mempertahankan guard ketika status journal tidak dapat dipercaya;
- diagnostik recovery aman tanpa credential atau payload sensitif.



## Hasil aktual Checkpoint 35 — SAFE_MODE propagation dan host shutdown

Status: **DIUJI LULUS pada CI Ubuntu dan Windows**.

CI final:
- Run: [46521935728](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46521935728)
- Commit: `cfb9fb51712009e562f5b2f36480a31898ae40e1`
- Ubuntu: **212 tests, 211 passed, 1 skipped** (native Windows mutex).
- Windows: **212 tests, 212 passed**.
- Compileall SUCCESS pada kedua platform.

### Matrix uji Checkpoint 35

| Area | Injeksi/kondisi | Hasil aktual |
|---|---|---|
| Startup | Database corrupt / bootstrap gagal | UI dan worker tidak diaktifkan; SAFE_MODE aktif; startup gagal tertutup |
| Startup cleanup | Callback stop worker gagal setelah start parsial | Flag worker tetap aktif; guard tetap dipegang; shutdown retry berhasil menghentikan worker dan melepas guard |
| Mutation barrier | Journal append gagal sebelum commit | Backend mock tidak dipanggil; resource dikarantina; SAFE_MODE global aktif |
| Mutation barrier | Journal append gagal dan resource lain diminta | Coordinator menolak lease baru dengan CoordinatorSafeMode |
| Terminal event | Commit terminal event gagal setelah copy/verify/refresh/delete mock | Operasi dikarantina; SAFE_MODE aktif; resource lain juga ditolak |
| Host admission | Coordinator masuk SAFE_MODE ketika host sebelumnya READY | `is_ready` menjadi false; `submit_job` menolak job sebelum antrean |
| Shutdown | WAL checkpoint gagal | Host tetap STOPPING; guard tidak dilepas; SAFE_MODE aktif |
| Shutdown retry | Checkpoint berikutnya berhasil | Host menjadi STOPPED dan guard dilepas |
| Component cleanup | Callback stop UI gagal | Flag UI tetap aktif, guard tetap dipegang, callback dicoba ulang pada shutdown berikutnya |
| Guard ownership | `close()` sukses | Handle baru dibuang setelah close berhasil |

### Aturan keselamatan yang sekarang berlaku

1. SAFE_MODE global memblokir seluruh akuisisi resource, bukan hanya resource operasi yang bermasalah.
2. Host tidak READY jika coordinator berada di SAFE_MODE atau sedang closing.
3. Kegagalan durable journal tidak boleh membuat workflow melanjutkan seolah hasil akhir sudah tersimpan.
4. Shutdown tidak boleh melepas instance guard selama worker/komponen mungkin masih aktif atau cleanup/checkpoint belum berhasil.
5. Flag lifecycle hanya diubah setelah callback stop benar-benar berhasil; ini memungkinkan retry cleanup.
6. Diagnostik coordinator hanya menyimpan alasan ringkas dan jenis exception/tahap, bukan raw exception text, token, credential, atau isi file.

### Batas pengujian

- Startup corruption memakai file SQLite corrupt lokal.
- Disk/write/terminal failure memakai deterministic injected exception, bukan kerusakan media fisik.
- Shutdown checkpoint failure diinjeksi melalui method checkpoint, bukan kegagalan hardware.
- Pengujian tidak menjalankan GitHub API atau remote repository operation.
- Snapshot diagnostic belum menjadi API RecoveryDiagnostics terpisah dan belum ditampilkan ke UI.

### Target Checkpoint 36

Implementasikan API read-only `RecoveryDiagnostics` dengan allowlist field dan uji redaksi informasi:
- host lifecycle + SAFE_MODE;
- unresolved operation ID/state/last stage;
- resource repository/branch yang dikarantina;
- instruksi tindakan manual;
- tidak ada token, credential, payload file, plan fingerprint, atau raw exception text.


## Hasil aktual Checkpoint 36 — RecoveryDiagnostics read-only

Status: **DIUJI LULUS pada CI Ubuntu dan Windows**.

CI final:
- Run: [46522975223](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46522975223)
- Commit: `5c2199003445dba365468bbbdc12106f6148fb94`
- Ubuntu: **215 tests, 214 passed, 1 skipped** (native Windows mutex).
- Windows: **215 tests, 215 passed**.
- Compileall SUCCESS pada kedua platform.

### Kontrak API
- Entry point: `RecoveryDiagnostics(host).snapshot()`.
- Report: immutable `RecoveryDiagnosticReport`, `contract_version=1`.
- Serializer: `to_dict()`, hanya mengeluarkan field yang ditetapkan kontrak.
- Status host, SAFE_MODE, journal available/error code, operasi unresolved, resource, last stage, remote outcome, dan next action disediakan.
- Nilai state/stage/outcome/resource state difilter melalui allowlist.

### Kasus uji dan hasil
| Kasus | Pemeriksaan | Hasil |
|---|---|---|
| Operasi LEASED | ID, state, stage, outcome, resource tersedia | Lulus |
| Operasi MUTATION_STARTED | Ditandai perlu rekonsiliasi manual | Lulus |
| Operasi QUARANTINED | Status karantina dan tindakan manual tersedia | Lulus |
| Data sensitif pada event details | Token, file content, authorization, raw exception, plan fingerprint tidak muncul | Lulus |
| Read-only | Journal recovery rows dan coordinator snapshot sama sebelum/sesudah | Lulus |
| Determinisme | Dua snapshot berulang menghasilkan report sama | Lulus |
| Overlap klaim resource + SAFE_MODE | SAFE_MODE terlapor, coordinator tidak berubah | Lulus |
| Journal corrupt | Error generik, file tidak dibuat ulang/ditimpa | Lulus |

### Batas kontrak
- API tidak mengubah SAFE_MODE, journal, quarantine, lease, host lifecycle, atau remote state.
- API tidak melakukan retry, reconciliation, release, atau checkpoint.
- Jika journal corrupt/unreadable, caller menerima status tidak tersedia dan kode tindakan aman; perbaikan dilakukan melalui prosedur terpisah.
- Kontrak ini belum menjadi tampilan UI dan belum mengaktifkan kontrol manual apa pun.

### Target Checkpoint 37
Rancang presentasi Recovery Center read-only berdasarkan kontrak ini. Uji pemetaan label Indonesia, peringatan SAFE_MODE, status journal tidak tersedia, dan penjelasan tindakan manual. Tidak boleh ada tombol yang mengubah state atau menghubungi GitHub pada checkpoint presentasi.


## Hasil aktual Checkpoint 37 — Recovery Center presentation contract

Status: **DIUJI LULUS pada CI Ubuntu dan Windows**.

CI:
- Run: [46523554686](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46523554686)
- Commit: `090be0c21d8c078828910004f8f289c00b7c5291`
- Ubuntu: **221 tests, 220 passed, 1 skipped** (native Windows mutex).
- Windows: **221 tests, 221 passed**.
- Compileall SUCCESS pada kedua platform.

File baru:
- `engine_v9/recovery_center_presentation.py`
- `tests/test_recovery_center_presentation.py`
- `DESAIN_RECOVERY_CENTER_V9.md`

### Matriks pengujian presentasi
| Kondisi | Hasil yang diwajibkan | Hasil |
|---|---|---|
| SAFE_MODE aktif | Banner kritis dan larangan melewati pengamanan | Lulus |
| Journal corrupt/unavailable | Banner kritis; jangan aktifkan perubahan | Lulus |
| Remote outcome unknown | Peringatan JANGAN ulangi operasi otomatis | Lulus |
| LEASED | Label resource sedang dikunci | Lulus |
| MUTATION_STARTED | Label perubahan mungkin sudah dimulai | Lulus |
| QUARANTINED | Label dikarantina | Lulus |
| Host stopping | Status sedang berhenti | Lulus |
| Tidak ada unresolved operation | Pesan kondisi kosong | Lulus |
| Kode tak dikenal | Fallback generik; kode asing tidak ditampilkan | Lulus |
| View-model interaksi | `read_only=True`, `available_actions=()` | Lulus |

Batas:
- Pengujian ini memvalidasi view-model/pemetaan teks, bukan rendering visual Tkinter.
- Tidak ada tombol, callback, retry, reconciliation, release quarantine, restore, force shutdown, atau operasi GitHub.
- Integrasi UI dan uji visual/manual masih menjadi pekerjaan terpisah.


## Checkpoint 38 — audit kesiapan integrasi Recovery Center (belum merupakan hasil test)

Status: **AUDIT DESAIN SAJA**. Tidak ada test suite yang dijalankan karena tidak ada perubahan kode.

Temuan yang harus menjadi syarat pengujian Checkpoint 39:
1. RecoveryDiagnostics memanggil `journal.validate()` pada setiap snapshot. Pemeriksaan integritas penuh tidak boleh dijalankan berulang pada setiap refresh UI.
2. `list_recovery_operations()` dan `get_operation()` membuka koneksi baca masing-masing. Saat worker menulis, summary dan resource detail dapat berasal dari snapshot SQLite yang berbeda.
3. UI tidak boleh menjalankan snapshot pada main thread Tkinter.
4. Diagnostics reader wajib selesai sebelum host melakukan WAL checkpoint dan melepas instance guard.

### Test matrix wajib Checkpoint 39
| Kasus | Hasil yang diwajibkan |
|---|---|
| Read snapshot unresolved | Semua operasi + resource dibaca dalam satu read transaction |
| Writer append event bersamaan | Report tidak mencampur summary dan detail dari versi transaksi berbeda |
| Diagnostics read | Tidak ada INSERT/UPDATE/DELETE/checkpoint atau perubahan coordinator |
| Journal corrupt/unreadable | Error generik; file tidak dibuat ulang/ditimpa |
| Banyak refresh | Query tetap terbatas; tidak ada full integrity check berulang |
| SQLite WAL reader aktif | Writer tetap dapat berjalan; shutdown tidak checkpoint sebelum reader selesai |
| Query exception | Fail-closed, tidak meneruskan raw exception text |

Uji GUI dan diagnostics worker belum termasuk Checkpoint 39. Service dan UI integration baru boleh dibuat setelah kontrak read snapshot konsisten lulus.


## Checkpoint 39 — konsistensi snapshot read-only (hasil test)

CI run [46525082435](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46525082435), commit kode `e27e1eedfd48cfcdf11c76e16ce0d33580a31beb`.

| Test | Hasil |
|---|---|
| Unresolved summary + seluruh resource dalam satu joined query/read transaction | LULUS |
| Terminal operation tidak muncul dalam recovery snapshot | LULUS |
| SQLite authorizer menolak INSERT/UPDATE/DELETE/schema write/checkpoint/journal_mode saat snapshot | LULUS |
| Writer mengubah pasangan operation state + resource state dalam transaksi bersamaan dengan reader | LULUS; tidak terlihat pasangan campuran |
| RecoveryDiagnostics tidak memanggil full `validate()` saat refresh normal | LULUS |
| RecoveryDiagnostics tidak menggunakan legacy list + per-operation `get_operation()` | LULUS |
| Journal corrupt tetap fail-closed tanpa recreate/overwrite | LULUS |
| Redaction/allowlist report tetap terjaga | LULUS |

Hasil CI:
- Ubuntu: 226 tests, 225 passed, 1 skipped (native Windows mutex).
- Windows: 226 tests, 226 passed.
- Compileall sukses pada kedua OS.

Batas: transaksi baca membuat summary dan resources konsisten terhadap SQLite journal. Coordinator in-memory tetap sumber sinkronisasi terpisah dan tidak dijanjikan atomic lintas komponen.

### Checkpoint 40 — target sebelum service/UI
- Satu diagnostics worker thread; jangan pakai WorkerExecutor/HostWorkerQueue.
- Satu refresh aktif dan coalescing.
- Bounded result queue dan request ID untuk menolak hasil stale.
- UI-facing port sempit, immutable output, error redacted.
- Shutdown deadline: reader selesai sebelum host checkpoint.
- Tidak ada Tkinter dependency pada service.
- Tidak ada integrasi GUI pada checkpoint ini.


## 7. Checkpoint 40 — pengujian RecoveryDiagnosticsService

File tes: `tests/test_recovery_diagnostics_service.py`.

Cakupan:
- Provider harus memiliki method `snapshot()`.
- Single-worker: jumlah worker aktif maksimum satu.
- Coalescing: banyak refresh saat satu refresh aktif hanya menghasilkan satu pending request terbaru.
- Request ID: hasil hanya dipublikasikan jika masih merupakan request terbaru.
- Bounded result queue: kapasitas satu dan hasil lama dibuang.
- Error redaction: exception berisi path/token tiruan tidak bocor ke result; worker tetap melayani permintaan selanjutnya.
- Shutdown: pending request dibuang, refresh baru ditolak, worker dihentikan kooperatif.
- Shutdown deadline: timeout dilaporkan dan penghentian dapat dicoba ulang dengan deadline baru.
- Immutability: result dan RecoveryCenterView tidak dapat dimutasi.

Hasil CI final commit `32b3a3799cfddaab0295d11c9f2cde5bb67f51f4`, run [46525921937](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46525921937):
- Ubuntu: 233 total, 232 passed, 1 skipped.
- Windows: 233 passed.
- Compileall sukses pada keduanya.

Batas: belum ada integrasi service dengan Tkinter, belum ada end-to-end service + SQLite concurrency test, dan belum ada shutdown orchestrator. Lanjutkan pada Checkpoint 41 sebelum GUI.


## 8. Checkpoint 41 — adapter, SQLite end-to-end, dan shutdown orchestration

File: tests/test_recovery_diagnostics_adapter.py.

Cakupan:
- UI client mengekspos tepat tiga metode port: request, poll, shutdown.
- RecoveryDiagnosticsService terhubung ke RecoveryDiagnostics nyata dan SQLiteRecoveryJournal.
- Refresh service saat SQLite writer mengubah status operasi/resource; pasangan status/resource harus konsisten.
- Fault injection pada snapshot journal menghasilkan status journal tidak tersedia tanpa raw exception/path bocor.
- Diagnostics worker yang terblokir melewati deadline: orchestrator menutup admission, tidak memanggil host shutdown, mempertahankan journal dan guard, lalu retry setelah worker selesai.
- Host checkpoint failure setelah diagnostics worker berhenti: guard tetap dipegang, retry shutdown berhasil.
- Shutdown client dapat dipanggil lagi setelah service berhenti.

Hasil CI final commit 4726ed20d646c8cca9cc49ce40458e10d8140236, run https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46527151619:
- Ubuntu: 240 total, 239 passed, 1 skipped.
- Windows: 240 passed.
- Compileall sukses di kedua OS.

