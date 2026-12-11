# Checkpoint 108 — Caller Contract, Provenance, Idempotency Design, dan Nonterminal Lifecycle

## Ringkasan

CP108 adalah audit kontrak dan desain konseptual pada branch `v9-engine-foundation`. Tidak ada perubahan engine, API replay, journal, workflow, atau transport. Fokus audit: siapa yang mengikat stream ke operation yang diharapkan, siapa yang menyediakan manifest panjang stream, apa bukti di balik status `reconciled`, dan apakah prefix nonterminal dapat dianggap resumable atau abandoned.

**Kesimpulan utama:** replay v5 adalah validator konsistensi internal stream, bukan trust anchor. Ia tidak mengikat `operation_id` ke identitas operasi dari luar, tidak membuktikan manifest event count benar, tidak memverifikasi remote GitHub, dan tidak menentukan kedaluwarsa lease. Karena itu, hasil replay tidak boleh sendirian mengizinkan mutasi atau pelepasan quarantine.

## Cakupan dan sumber

- Branch: `v9-engine-foundation`.
- HEAD awal yang diverifikasi: `6adeb516550048c76fb916753ebd00b3a006ad30`.
- Source: `engine_v9/recovery_event_v5.py` (read-only).
- Tes: `tests/test_recovery_event_v5.py` (read-only).
- Persistence pembanding: `engine_v9/recovery_journal.py` (read-only; tidak diubah).
- Dokumen CP107, status, dan prompt lanjutan.
- CI CP107 diperiksa ulang melalui workflow run dan kedua job.

## Matriks audit

| Area | Kontrak aktual yang terbukti | Celah / risiko | Keputusan CP108 |
|---|---|---|---|
| Operation identity | Replay mengunci satu `operation_id` dari event pertama dan menolak perubahan di tengah stream. | Tidak ada argumen `expected_operation_id`; stream yang konsisten tetapi milik operasi lain dapat lolos jika caller salah memilih stream. | Caller masa depan wajib membandingkan ID hasil stream dengan ID yang diminta dari indeks/record otoritatif. Jangan ubah API replay dalam CP108. |
| Event-count manifest | `expected_event_count` harus exact positive int, dibatasi `MAX_REPLAY_EVENTS`, dan dibandingkan dengan jumlah event aktual. | Replay tidak mengetahui asal manifest; nilai yang salah atau disediakan dari sumber yang sama-sama rusak bukan bukti kelengkapan. | Manifest harus berasal dari metadata durable yang terikat ke operation ID, dan dibaca konsisten dengan event stream. |
| Current snapshot | Parameter `current` bila disediakan dibandingkan dengan hasil replay. | Kesamaan snapshot tidak membuktikan event log dan snapshot ditulis atomik oleh penyimpanan, kecuali adapter menjamin transaksi/consistency. | Adapter harus membaca manifest, events, dan current snapshot dari satu consistent read/transaction. |
| Remote verification | Terminal known/reconciled mensyaratkan `remote_outcome=known` dan resource `reconciled`. | Event schema hanya menyimpan status/summary; tidak ada remote observation ID, observed ref/head, waktu verifikasi, verifier, atau proof reference terstruktur. | `reconciled` adalah journal claim, bukan bukti remote fact. Tidak boleh menganggapnya diverifikasi tanpa provenance dari lapisan rekonsiliasi. |
| Idempotency | Key unik dalam satu pemanggilan replay; SQLite journal v3 memiliki unique constraint per `(operation_id, idempotency_key)`. | Tidak ada jaminan uniqueness global lintas operation/account/process; event v5 replay dan journal v3 adalah lapisan berbeda. | Desain durable key registry secara konseptual; tidak implementasi pada CP108. |
| Nonterminal EOF | Prefix valid berakhir PENDING/LEASED/MUTATION_STARTED/UNCERTAIN/QUARANTINED dapat direplay bila tidak melanggar transisi. | EOF normal tidak mengungkap apakah stream masih aktif, terputus, ditinggalkan, atau kedaluwarsa. | Replay hanya menyatakan prefix konsisten. Lifecycle classification wajib dilakukan oleh coordinator/lease store. |
| Lease expiry/resume | Lease ID tercatat dan konsisten pada mutation boundary. | Tidak ada expiry, heartbeat, fencing token, owner instance, atau event lease release/renewal di v5. | Tidak boleh resume hanya karena lease ID masih ada; tidak boleh mark abandoned hanya karena EOF/prefix nonterminal. |

## Temuan caller contract

1. `replay_events(initial, events, current=None, expected_event_count=None)` tidak menerima `expected_operation_id`. Pemeriksaan operation ID saat ini hanya internal: event pertama menentukan ID dan seluruh event berikutnya harus sama.
2. Kontrak aman untuk caller yang kelak mengonsumsi replay:
   - mengambil operation ID yang diminta dari record/indeks durable;
   - membaca event stream khusus ID tersebut, bukan menerima stream arbitrer;
   - memanggil replay dengan manifest event count yang terikat ke record tersebut;
   - membandingkan operation ID event pertama dengan ID yang diminta;
   - membaca current snapshot dalam consistency boundary yang sama;
   - bila salah satu binding tidak dapat dibuktikan, hasilnya UNKNOWN/SAFE_MODE, bukan izin melanjutkan.
3. Tidak ada bukti dalam modul replay v5 bahwa caller produksi sudah menerapkan wrapper/manifest tersebut. V5 saat ini adalah engine contract terisolasi; integrasi caller tidak boleh diasumsikan.

## Durable idempotency — desain konseptual, bukan implementasi

### Scope key yang disarankan

Gunakan namespace unik yang eksplisit:
- `principal/account scope` (identitas akun GitHub yang tidak berupa token);
- `operation_id`;
- `idempotency_key`.

Untuk mencegah dua operasi berbeda mengklaim key bisnis yang sama, sediakan juga unique index pada `(principal_scope, idempotency_key)` bila semantik key memang dimaksudkan unik lintas operasi. Jangan mengasumsikan key lokal operasi sama dengan key request global. Tentukan satu kontrak dan dokumentasikan.

### Aturan atomik

- Reservasi key, pencatatan request fingerprint, dan pembuatan operation/event awal harus satu transaksi durable.
- Retry dengan key + fingerprint identik mengembalikan operation/result yang sudah tercatat; tidak membuat operasi baru.
- Key sama dengan fingerprint berbeda ditolak sebagai collision/conflict; jangan menimpa record lama.
- Mutation barrier harus durable sebelum efek remote.
- Setelah timeout/connection loss, status tetap UNKNOWN sampai rekonsiliasi membuktikan hasil; jangan retry buta.
- Retention tidak boleh menghapus key saat operasi unresolved/uncertain atau selama jendela deduplikasi yang dijanjikan. Retention key harus lebih panjang atau sama dengan retention idempotency contract.
- Crash recovery harus menemukan reservasi key dan operation yang sama sehingga retry tidak membuat side effect kedua.

### Batas

Desain ini bukan bukti bahwa adapter sekarang sudah memenuhi sifat tersebut. CP108 tidak mengubah schema SQLite journal v3 atau menambahkan tabel/constraint.

## Provenance untuk status reconciled

Sebelum status resource dapat diperlakukan sebagai fakta remote terverifikasi, lapisan rekonsiliasi kelak harus menghasilkan bukti yang dapat diaudit, sekurang-kurangnya:
- identitas akun/repository/branch yang diperiksa;
- jenis pemeriksaan dan expected postcondition;
- observed remote identifier (mis. ref/head SHA atau keadaan path yang relevan);
- timestamp observasi UTC;
- hasil pemeriksaan + verifier/version;
- hubungan eksplisit ke operation_id dan mutation stage;
- referensi bukti yang disimpan aman tanpa token atau payload sensitif.

Pemeriksaan harus membandingkan postcondition yang diharapkan terhadap observed state; sekadar menerima respons sukses dari mutasi tidak cukup untuk menyimpulkan semua resource benar-benar reconciled. Bila remote tidak dapat dijangkau, bukti tidak lengkap, atau hasil bertentangan, state harus tetap UNKNOWN/QUARANTINED. CP108 tidak menambah field bukti tersebut ke envelope v5.

## Lifecycle nonterminal: klasifikasi yang aman

| Kondisi | Klasifikasi yang boleh diberikan | Syarat minimum |
|---|---|---|
| Prefix PENDING, belum ada lease | Pending/awaiting dispatch | Operation record + ownership status valid; belum ada mutasi. |
| Prefix LEASED | Potentially resumable, belum otomatis resumable | Lease owner masih hidup/valid, lease belum expired menurut authoritative clock, fencing token masih current, dan belum ada mutation boundary. |
| Prefix MUTATION_STARTED | UNKNOWN / reconciliation required | Remote side effect mungkin telah terjadi. Jangan replay workflow dari awal atau retry otomatis. |
| Prefix QUARANTINED / UNCERTAIN | Abandoned belum terbukti; reconciliation required | Butuh pemeriksaan remote dan keputusan eksplisit; expiry lease tidak mengubah remote uncertainty. |
| Lease expired + no mutation boundary | Candidate abandoned, bukan fakta final | Expiry dan fencing harus diverifikasi; resource hanya boleh dilepas setelah terbukti tidak ada mutation boundary/side effect. |
| Lease expired + mutation boundary exists | Stale owner, remote outcome tetap UNKNOWN | Fencing menolak worker lama; resource tetap quarantine sampai remote reconciliation. |
| Terminal state + complete manifest | Terminal according to journal | Tetap hanya journal claim; remote proof bergantung pada provenance terpisah. |

**Aturan penting:** expiration lease hanya menyatakan kepemilikan worker tidak lagi valid. Ia tidak membuktikan operasi remote gagal atau tidak terjadi. Resume membutuhkan lease/fencing yang baru dan keputusan state-aware; abandoned memerlukan bukti bahwa tidak ada mutasi yang mungkin terjadi atau rekonsiliasi selesai.

## Matriks risiko dan tindak lanjut

| Prioritas | Risiko | Mitigasi sebelum integrasi |
|---|---|---|
| P0 | Stream valid tetapi operation ID bukan target caller | Caller wrapper wajib enforce expected ID. |
| P0 | Manifest count tidak terikat pada stream yang dibaca | Atomic manifest + stream read dan provenance manifest. |
| P0 | `reconciled` hanya klaim journal tanpa remote evidence | Definisikan evidence record dan verifier sebelum mutasi nyata. |
| P0 | Prefix MUTATION_STARTED dianggap aman untuk retry | Selalu UNKNOWN/quarantine sampai remote verification. |
| P1 | Idempotency key collision lintas proses/operasi | Durable atomic reservation + fingerprint + collision policy. |
| P1 | Worker lama hidup setelah lease expired | Fencing token/epoch dan rejection pada setiap boundary. |
| P1 | Lease expiry disamakan dengan abandonment | Pisahkan owner expiry dari operation outcome. |

## CI dan bukti

CP108 hanya audit dan dokumentasi; tidak ada source/test code yang berubah. CI yang diverifikasi ulang adalah CI CP107 pada commit `ff2fb9d28cf498badd8c41c9969f64fe50c254cf`:
- Run: [48706872965](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48706872965).
- Ubuntu job `149720161810`: completed / success.
- Windows job `149720161382`: completed / success.
- Catatan hasil tes CP107: Ubuntu 563 tests, 2 skipped; Windows 563 tests, 0 skipped.
- Ini bukan CI baru untuk CP108; tidak ada perubahan kode yang memerlukan klaim tes baru.

## Keputusan integrasi

**Belum disetujui untuk integrasi ke workflow.** Caller contract, manifest provenance, remote verification evidence, dan lease lifecycle belum tersedia sebagai satu rangkaian implementasi terverifikasi. Replay tetap read-only. Tidak ada perubahan source, test, SQLite journal v3, workflow produksi, `main`, V8, golden v4/v5, parser v4, transport GitHub nyata, recovery mutatif, atau worker force-kill.

## Checkpoint 109 — agenda berikutnya

Audit batas antara replay v5 dan adapter penyimpanan tanpa mengubah SQLite journal v3:
1. Buat spesifikasi caller wrapper read-only yang mengikat expected operation ID, manifest, stream, dan current snapshot.
2. Tentukan consistency contract untuk mengambil event stream + manifest + current snapshot dalam satu snapshot pembacaan.
3. Rancang struktur evidence provenance terpisah untuk remote verification (desain saja).
4. Tetapkan state table untuk stale lease/fencing dan worker lama yang mencoba melanjutkan.
5. Tambahkan tes hanya jika ada pure validation layer terisolasi yang tidak mengubah schema/journal/transport; jika tidak, dokumentasikan acceptance tests.
6. Pertahankan semua batas integrasi yang tercantum di atas.

Kalimat pemanggil berikutnya:

**“Lanjutkan proyek GitHub Transfer Tool V9 dari Checkpoint 108 pada branch v9-engine-foundation. Audit desain caller wrapper read-only dan consistency boundary untuk manifest, event stream, current snapshot, remote evidence provenance, serta stale lease/fencing. Jangan implementasikan perubahan SQLite journal v3 atau transport nyata.”**
