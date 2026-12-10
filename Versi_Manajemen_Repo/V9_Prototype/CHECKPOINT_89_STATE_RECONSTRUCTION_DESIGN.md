# Checkpoint 89 — State reconstruction and integrity evidence design

Branch: `v9-engine-foundation`

Starting point: Checkpoint 88.

## Status

Audit dan rancangan desain selesai. Belum ada perubahan kode produksi atau schema database pada checkpoint ini.

## Kondisi yang diverifikasi

### 1. Event belum menjadi sumber kebenaran state yang lengkap

Tabel `operation_events` menyimpan:
- `event_id`, `sequence_no`, `idempotency_key`;
- `event_type`, `stage`, `created_at_utc`;
- `details_json`.

Tabel `operations` menyimpan state terkini seperti `state`, `last_stage`, dan `remote_outcome`. Tabel `operation_resources` menyimpan `recovery_state` setiap resource.

`append_event()` memperbarui tabel operasi dan resource dalam transaksi yang sama dengan penambahan event, tetapi payload event tidak secara konsisten mencatat snapshot state sebelum dan sesudah perubahan. Event pertama hanya mencatat `{"state":"PENDING"}`. Event berikutnya menerima `details` dari pemanggil dan tidak menjamin kontrak state yang lengkap.

### 2. Apa yang bisa dan belum bisa dibuktikan

Validasi saat ini membuktikan beberapa invariants:
- struktur SQLite dan foreign key valid;
- sequence event untuk setiap operasi lengkap;
- urutan event konsisten;
- event penciptaan ada;
- `last_stage` cocok dengan stage event terbaru.

Namun validasi belum dapat membuktikan bahwa `operations.state`, `remote_outcome`, atau `operation_resources.recovery_state` adalah hasil sah dari riwayat event. Nilai-nilai tersebut dapat diedit langsung sementara pemeriksaan yang ada tetap lolos, jika struktur/sequence dan stage tidak diubah.

Ini bukan bukti bahwa file database dimodifikasi. Ini adalah batas kemampuan deteksi saat ini.

### 3. Startup fail-closed

`RecoveryBootstrap.initialize()` memanggil `journal.validate()` sebelum membaca dan memulihkan quarantine ke coordinator. Kegagalan validasi mengaktifkan global `SAFE_MODE` dan tidak memulihkan resource quarantine sebagian.

Tetapi jika perubahan langsung terhadap state tidak terdeteksi oleh `journal.validate()`, bootstrap dapat menerima nilai tersebut sebagai kondisi journal saat ini. Karena itu, pemeriksaan startup memerlukan sumber bukti state yang lebih lengkap.

## Rancangan target untuk schema v4

Perubahan berikut harus dirancang dan diuji sebelum diterapkan:

1. **Event transition envelope**
   - Setiap event memuat snapshot `before` dan `after` yang terstruktur.
   - Snapshot mencakup operation state, remote outcome, last stage, dan seluruh resource state yang terdampak.
   - Nilai sebelum harus sama dengan hasil rekonstruksi event sebelumnya.
   - Nilai sesudah harus sama dengan perubahan yang akan disimpan ke tabel current-state.
   - Event pembuatan mencatat seluruh initial state dan resource.

2. **Deterministic replay**
   - Validator merekonstruksi state dari event berurutan.
   - Hasil akhir dibandingkan dengan baris `operations` dan `operation_resources`.
   - State yang tidak bisa direkonstruksi, transisi yang tidak sah, resource yang hilang/bertambah, atau snapshot yang berbeda harus menghasilkan `JournalIntegrityError`.
   - Replay bersifat read-only dan tidak boleh memperbaiki database.

3. **Event contract**
   - Setiap tipe event memiliki schema payload yang eksplisit.
   - Field yang tidak dikenal, hilang, tipe salah, atau nilai enum tidak valid ditolak.
   - Event idempotent harus membandingkan seluruh envelope, bukan hanya beberapa field bebas.
   - Event yang tidak mengubah state tetap mencatat before/after yang identik.

4. **Migration compatibility**
   - Schema v3 tidak memiliki bukti transisi lengkap untuk seluruh riwayat. Migrasi tidak boleh mengarang state historis.
   - Opsi aman yang harus dievaluasi: tandai operasi v3 yang masih ada sebagai legacy/unverifiable dan blokir pemulihan otomatis sampai bukti dapat diverifikasi; atau sediakan proses ekspor/arsip terpisah yang mempertahankan database lama read-only.
   - Jangan menulis ulang event lama seolah-olah snapshot-nya pernah tercatat.
   - Jangan otomatis mengubah semua operasi lama menjadi state yang dianggap konsisten.

5. **Tamper-evidence**
   - Hash chain per operasi dapat mendeteksi perubahan/urutan ulang event jika anchor tepercaya tersedia.
   - Hash chain yang seluruhnya disimpan di database yang sama tidak cukup melindungi dari pihak yang dapat mengganti seluruh database dan menghitung ulang hash.
   - Anchor harus berada di lokasi terpisah/tepercaya atau memakai MAC/signature dengan kunci yang tidak disimpan bersama database. Pengelolaan kunci, backup, restore, rotasi, dan kehilangan kunci harus dirancang sebelum fitur ini dipakai.
   - Hash/MAC tidak menggantikan deterministic replay; keduanya membuktikan hal yang berbeda.

## Matriks deteksi yang ditargetkan

| Perubahan | Validator v3 sekarang | Target v4 |
|---|---|---|
| Event dihapus / sequence berlubang | Terdeteksi | Terdeteksi |
| Event disusun ulang | Terdeteksi pada kasus urutan ID/sequence bertentangan | Terdeteksi |
| `last_stage` diubah | Terdeteksi | Terdeteksi |
| `operations.state` diubah langsung | Belum terjamin | Dibandingkan dengan replay |
| `remote_outcome` diubah langsung | Belum terjamin | Dibandingkan dengan replay |
| `recovery_state` resource diubah langsung | Belum terjamin | Dibandingkan dengan replay |
| Seluruh event dan current-state diganti konsisten | Tidak terjamin | Hanya dapat dideteksi jika anchor eksternal tepercaya tersedia |
| File database diganti seluruhnya | Tidak terjamin | Memerlukan anchor/identitas database eksternal |

## Keputusan checkpoint

- Tidak menaikkan schema v3 pada tahap ini.
- Tidak menambahkan event envelope parsial yang akan memberi rasa aman palsu.
- Tidak membuat migrasi yang mengarang sejarah.
- Tidak menambah aksi recovery, UI, transport GitHub nyata, atau force-kill thread.
- Tidak mengubah branch `main`.

## Verifikasi CI terakhir

Workflow: `V9 Engine Safety Tests`

Run #454: [48641666707](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48641666707) — **SUCCESS**.
- Ubuntu: 435 tests passed; 2 tes khusus platform dilewati.
- Windows: 435 tests passed.
- Compile dan test suite lengkap berhasil pada kedua platform.

Catatan: run #454 menguji kode Checkpoint 88. Checkpoint 89 ini hanya menambahkan dokumen desain sehingga tidak mengubah hasil CI kode tersebut.

## Rekomendasi Checkpoint 90

Implementasikan kontrak event envelope v4 dalam lapisan terisolasi terlebih dahulu:
- definisi schema payload per event;
- fungsi pure untuk replay dan validasi transisi;
- fixture event valid/tidak valid;
- uji state mismatch untuk operation dan resource;
- tanpa mengubah schema database atau migrasi produksi sampai kontrak dan cakupan seluruh pemanggil `append_event()` telah diaudit.

Setelah kontrak lolos pengujian, baru rancang migrasi dan kebijakan penanganan database v3 yang masih memiliki operasi unresolved.
