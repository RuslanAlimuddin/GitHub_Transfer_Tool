# Audit Kontrak UI Recovery Center V9 — Checkpoint 51

Tanggal: 1 Desember 2026  
Branch: `v9-engine-foundation`  
Ruang lingkup: audit dan hardening presentasi read-only; belum membuat halaman GUI.

## 1. Keputusan

Recovery Center dapat dirancang sebagai halaman informatif, tetapi integrasi UI sebaiknya menunggu satu pemisahan port baca dan lifecycle serta penyempurnaan kontrak status refresh. Checkpoint ini tidak membuat halaman, tombol recovery, atau koneksi transport.

Satu bug presentasi yang ditemukan diperbaiki: journal yang gagal dibaca sebelumnya dapat menghasilkan teks "tidak ada operasi recovery", seolah-olah journal kosong. Sekarang laporan secara eksplisit menyatakan bahwa daftar operasi belum dapat dipastikan dan tidak menampilkan empty-state.

## 2. Pemetaan state UI yang direkomendasikan

State halaman dan state aplikasi harus dipisahkan. Data journal tidak boleh dipakai untuk menebak lifecycle desktop, dan lifecycle desktop tidak boleh dipakai untuk menyimpulkan keadaan GitHub.

### A. Lifecycle aplikasi/host

| Sumber | State | Tampilan |
|---|---|---|
| ApplicationHost | NEW | Belum dijalankan |
| ApplicationHost | STARTING | Sedang memulai |
| ApplicationHost | READY | Host aktif |
| ApplicationHost | STOPPING | Sedang berhenti |
| ApplicationHost | STOPPED | Sudah berhenti |
| ApplicationHost | FAILED | Gagal |
| RecoveryCenterApplication | STARTUP_BLOCKED | Startup terhenti; cleanup belum aman |
| RecoveryCenterApplication | CLOSING | Sedang menutup |
| RecoveryCenterApplication | CLOSE_BLOCKED | Penutupan belum aman; resources/guard dipertahankan |
| RecoveryCenterApplication | CLOSED | Sudah ditutup |

READY hanya menggambarkan lifecycle host. Bila SAFE_MODE aktif, UI harus tetap menampilkan lifecycle host secara terpisah dari status keamanan/admission. Jangan menampilkan "Siap" sebagai klaim bahwa pekerjaan baru boleh dilakukan.

CLOSE_BLOCKED adalah status lifecycle aplikasi, bukan status journal atau operasi. Status ini saat ini dikirim melalui callback lifecycle generik ke status bar. UI masa depan harus mempertahankan status tersebut secara terlihat sampai retry berhasil atau aplikasi benar-benar ditutup.

### B. Status keamanan dan journal

| Kondisi | Status yang ditampilkan | Aturan |
|---|---|---|
| SAFE_MODE aktif | SAFE_MODE aktif — pekerjaan baru diblokir | Banner kritis; tidak ada tombol untuk melewati SAFE_MODE |
| Journal tersedia | Catatan recovery tersedia | Bukan bukti semua operasi remote berhasil |
| Journal belum terpasang | Catatan recovery belum terhubung | Bukan daftar kosong |
| Journal gagal dibaca/corrupt | Catatan recovery tidak dapat dibaca | Banner kritis; jangan tampilkan empty-state atau mengklaim tidak ada operasi |
| SAFE_MODE + journal gagal | Tampilkan kedua banner | SAFE_MODE menjadi arahan keselamatan utama |

SAFE_MODE dan journal availability adalah dua fakta terpisah. Jangan menyimpulkan SAFE_MODE aktif hanya dari error tampilan; jangan pula menganggap journal error aman hanya karena flag SAFE_MODE belum terpasang pada snapshot.

### C. Status refresh halaman

Status refresh perlu menjadi state UI tersendiri, bukan dicampur dengan status operasi:

- IDLE: belum ada refresh yang diminta.
- LOADING: request sedang diproses; tidak ada I/O pada thread Tk.
- LOADED: hasil terbaru untuk request ID aktif berhasil diterima.
- ERROR: refresh gagal; hanya tampilkan kode/pesan generik.
- STALE: view terakhir masih ditampilkan, tetapi refresh terbaru sedang berlangsung atau gagal.
- CLOSING/CLOSED: permintaan refresh baru ditolak dan polling dihentikan.

Saat refresh gagal, UI boleh mempertahankan snapshot terakhir yang valid dengan penanda "data terakhir; pembaruan gagal". Jangan menggantinya dengan daftar kosong. Request ID dan generation yang sudah ada dapat mencegah hasil lama menimpa hasil baru; waktu pengamatan belum tersedia dalam kontrak dan perlu ditambahkan secara eksplisit sebelum UI menampilkan label "terakhir diperbarui".

## 3. Operasi unresolved dan remote outcome

- PENDING/LEASED: tampilkan status menunggu atau resource terkunci; jangan menganggap ada perubahan remote.
- MUTATION_STARTED/PARTIAL/UNCERTAIN/QUARANTINED: tampilkan sebagai kondisi yang perlu ditinjau; resource tetap tidak boleh digunakan.
- SUCCEEDED/FAILED/CANCELLED/RECONCILED: bila muncul pada input view-model, petakan ke label; daftar unresolved normalnya tidak memuat state terminal.
- remote outcome `not_started`: belum ada mutasi remote yang tercatat dimulai.
- remote outcome `known`: hasil tercatat, tetapi tetap periksa status operasi.
- remote outcome `unknown`: tampilkan peringatan tegas **JANGAN ulangi operasi secara otomatis**. UI tidak boleh menawarkan retry, bahkan bila pengguna menekan refresh.

Refresh hanya meminta snapshot lokal baru. Refresh bukan retry transfer, bukan reconciliation, dan bukan verifikasi remote.

## 4. Audit redaksi dan data yang boleh tampil

### Data yang diizinkan dalam kontrak sekarang
- Host lifecycle state dan SAFE_MODE boolean/kode generik.
- Status ketersediaan journal dan error code allowlist.
- Operation ID, operation state, last stage, remote outcome.
- Canonical repository key, branch name, dan resource state.
- Next-action code yang diterjemahkan menjadi petunjuk manual generik.

### Data yang tidak boleh tampil
- Raw exception/traceback atau exception message.
- SQL, event details/details_json, recovery_note.
- Plan fingerprint, app instance ID, token/credential/authorization.
- File contents, payload backend, path lokal, database path.
- Reason string internal SAFE_MODE atau alasan karantina bebas.

### Catatan hardening
- Operation ID dihasilkan sebagai UUID oleh journal, tetapi diagnostics saat ini hanya memeriksa bahwa nilainya string. Sebelum integrasi, kontrak perlu membatasi format/ukuran identifier.
- Repository key dan branch berasal dari resource kanonis yang tervalidasi pada jalur normal. Namun pembacaan journal tetap memperlakukan isi kolom sebagai teks dari sumber persisten; UI perlu menampilkan sebagai teks biasa, membatasi panjang, dan menolak/control-escape karakter kontrol. Jangan memasukkan nilai tersebut ke markup, command, URL, atau path.
- Jangan memotong nilai secara diam-diam hingga dua resource berbeda tampak sama. Jika terlalu panjang/tidak valid, tampilkan placeholder generik dan pertahankan kemampuan audit melalui ID yang aman.
- SAFE_MODE reason dan exception detail sengaja tidak diteruskan ke UI. Kode status generik sudah memadai untuk tahap read-only.

## 5. Batas port dan least privilege

Temuan penting: `RecoveryDiagnosticsPort` saat ini menggabungkan tiga method:
- `request_refresh()`
- `poll_result()`
- `shutdown(deadline)`

Controller halaman hanya membutuhkan dua method pertama. Method shutdown adalah kewenangan composition root/orchestrator, bukan halaman UI. Walaupun shutdown bukan mutasi journal, mengeksposnya ke page controller melanggar prinsip least privilege.

Sebelum integrasi GUI:
1. Pisahkan `RecoveryDiagnosticsReadPort` untuk UI: hanya request_refresh dan poll_result.
2. Pertahankan port lifecycle internal untuk shutdown dengan deadline.
3. Composition root menyimpan lifecycle port/orchestrator; page controller hanya menerima read port.
4. UI tidak menerima ApplicationHost, coordinator, journal, RecoveryDiagnostics, service, worker queue, atau executor.
5. View model tetap immutable, `read_only=True`, `available_actions=()`.

## 6. Refresh dan threading

- Satu diagnostics worker dan coalescing tetap dipertahankan.
- Worker hanya membaca snapshot dan membangun view model; tidak boleh memanggil Tk, widget, root.after, atau status callback.
- Tk main thread meminta refresh, menjadwalkan polling non-blocking, memeriksa request ID/generation, lalu merender.
- Hasil lama tidak boleh menggantikan hasil request baru.
- Halaman/skin yang dilepas harus menginvalidasi generation; callback stale tidak boleh mengakses widget lama.
- Queue hasil tetap bounded; tidak boleh ada antrean refresh tanpa batas.
- Shutdown menghentikan penerimaan refresh, membatalkan polling, menunggu diagnostics worker dengan deadline yang sama, baru menutup host/journal/guard.
- Jika worker timeout, pertahankan root, journal, dan guard. Jangan paksa thread berhenti.

## 7. Temuan presentasi dan perbaikan Checkpoint 51

### Bug: journal unavailable terlihat seperti daftar kosong

Sebelumnya, `build_recovery_center_view()` mengisi empty-state ketika tuple unresolved kosong, tanpa mensyaratkan `journal_available=True`. Jika journal gagal dibaca, UI dapat menampilkan banner error sekaligus teks "Tidak ada operasi recovery".

Perbaikan:
- Jika journal tidak tersedia, summary menjadi "Daftar operasi belum dapat dipastikan karena journal tidak tersedia."
- Empty-state dikosongkan.
- Label journal tetap "Tidak tersedia atau gagal dibaca".
- Tidak ada tindakan yang ditambahkan.

Regression test:
- `tests/test_recovery_center_presentation.py::test_unavailable_journal_never_looks_like_an_empty_recovery_list`

## 8. Pengujian yang wajib sebelum integrasi GUI

1. SAFE_MODE dan journal error muncul bersamaan tanpa menutupi salah satunya.
2. READY + SAFE_MODE tidak pernah dibaca sebagai izin menjalankan job.
3. Journal unavailable tidak menampilkan empty-state.
4. Refresh error mempertahankan snapshot lama dengan penanda stale.
5. Request lama tidak menimpa hasil request terbaru.
6. remote outcome unknown selalu memperingatkan agar tidak mengulang operasi.
7. Identifier/resource dengan panjang ekstrem atau karakter kontrol tidak merusak layout atau menyisipkan markup.
8. Page controller hanya menerima read port tanpa method shutdown.
9. CLOSE_BLOCKED tetap terlihat di status bar; retry tidak menghilangkan status sampai hasil benar-benar diketahui.
10. Semua callback Tk berjalan di main thread; worker tidak pernah memanggil UI.
11. Diagnostics timeout mempertahankan journal dan guard.
12. Tidak ada method retry/reconcile/release/restore/clear-quarantine pada page controller.

## 9. Batas checkpoint

- Tidak ada halaman Recovery Center yang dibuat.
- Tidak ada aksi pemulihan yang memutasi journal atau resource.
- Tidak ada GitHub HTTP/API, credentials, atau remote side effects.
- Tidak ada perubahan V8 dan tidak ada merge ke `main`.
- GUI display test belum dilakukan; regression tests memakai model/fake-root headless.

## 10. Langkah berikutnya

Checkpoint 52 yang direkomendasikan adalah **hardening kontrak UI sebelum integrasi**:
1. Pisahkan read port dan lifecycle port.
2. Tambahkan validasi/batas panjang dan karakter aman untuk operation ID/repository key/branch.
3. Tambahkan status refresh (loading/loaded/error/stale) dan waktu snapshot yang jelas.
4. Tambahkan regression tests untuk kombinasi READY+SAFE_MODE, journal error, stale result, identifier, dan least privilege.
5. Baru setelah kontrak lolos, susun implementasi halaman Recovery Center yang sama untuk ketiga skin.

## 11. CI Checkpoint 51

- Run [46557591763](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46557591763), commit `42ee07ef3dc7e8c3775fdd9eb0ff6195fa47808f`: Ubuntu 294 tests (293 passed, 1 skipped); Windows 294/294 passed; compileall sukses pada kedua OS.
- Run [46557595895](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/46557595895), commit `01d51c3387a2325dce3c12dbf5a7db8d155a41a9`: Ubuntu 295 tests (294 passed, 1 skipped); Windows 295/295 passed; compileall sukses pada kedua OS.
- Kedua run dan keempat job (Ubuntu/Windows) SUCCESS. Run kedua mencakup regression test untuk kondisi journal tidak tersedia.
