# CHECKPOINT 115 — TRUST DECISION ENGINE & TYPED VERIFICATION AUDIT

- Branch: `v9-engine-foundation`
- Jenis pekerjaan: audit source dan desain read-only
- Status: selesai sebagai audit; belum ada trust verifier yang diimplementasikan
- Cakupan: local journal consistency, signed checkpoint, external anchor receipt/freshness, key revocation/trust epoch, offline cache, remote evidence authenticity, typed result precedence.

## 1. Ringkasan keputusan

CP115 menemukan bahwa source V9 belum memiliki trust decision engine end-to-end atau typed verification result. Source menyediakan beberapa komponen pendukung—SQLite journal/replay lokal, recovery diagnostics lintas sumber yang best-effort, coordinator in-memory, workflow mock, dan operation result biasa—tetapi tidak ditemukan implementasi signed checkpoint verifier, external anchor receipt verifier, key revocation authority, offline trust cache, atau remote evidence verifier.

Karena itu keenam label berikut harus diperlakukan sebagai **kontrak desain yang diusulkan**, bukan kemampuan yang sudah berjalan:

- `INVALID`
- `CONFLICT`
- `UNAVAILABLE`
- `UNKNOWN`
- `CONSISTENT_LOCAL`
- `REMOTE_VERIFIED`

Urutan precedence fail-closed tetap:
`INVALID > CONFLICT > UNAVAILABLE > UNKNOWN > CONSISTENT_LOCAL > REMOTE_VERIFIED`.

Urutan tersebut adalah prioritas pemilihan hasil akhir, bukan urutan pemeriksaan yang boleh menghentikan pemeriksaan lebih awal. Semua bukti wajib dikumpulkan/diuji sesuai kebijakan; satu kondisi dengan prioritas lebih tinggi mengalahkan kondisi yang lebih rendah. Hasil yang lebih tinggi tidak boleh diturunkan menjadi status yang lebih rendah hanya karena ada bukti positif lain.

## 2. Source yang diperiksa

Semua file berikut dibaca dari branch `v9-engine-foundation`; tidak ada yang diubah.

| File | Blob SHA | Fakta yang relevan |
|---|---|---|
| `engine_v9/contracts.py` | `5dfa3ec43798bb12a54f13cf349e907ecd6a50b9` | Memiliki `OperationResult` dan `OperationStatus` workflow; tidak memiliki typed verification result atau trust provenance. |
| `engine_v9/recovery_diagnostics.py` | `f9d4af97e01203b49ef867234b7ad64261fb7537` | Recovery report menyebut `BEST_EFFORT_NON_ATOMIC`; cross-source status advisory; snapshot timestamp terpisah. |
| `engine_v9/recovery_diagnostics_service.py` | `0d007c00415b46793b145524ca0bea4f47129dbe` | Worker refresh read-only dan hasil immutable untuk UI; bukan trust verifier. |
| `engine_v9/recovery_journal.py` | `c62a232a53dcdd2f364c656af22c6593d7fc77c1` | SQLite journal schema v3 dan replay/validasi konsistensi lokal; tidak menyediakan anchor eksternal atau bukti autentisitas. |
| `engine_v9/recovery_event_v5.py` | `8f56d001c349e04b206d0279ecf65d3f6e582b94` | Canonical event envelope deterministik; tidak mengandung signature, signer key ID, trust epoch, anchor generation, atau proof. |
| `engine_v9/coordinated_workflow.py` | `f14cb396f7b783c05128558cf3561f542dc9a2bf` | Workflow mock mengatur lease/journal dan quarantine; terminal journal state bukan remote proof. |
| `engine_v9/workflow_adapter.py` | `8bb7c67f1ef3aa80986616e5e8a26f6b0333b04b` | Adapter/backend mock dan simulasi verifikasi tujuan; tidak membuktikan autentisitas remote service. |
| `engine_v9/concurrency.py` | `47ee10fc469485458ebda9e040623e1d5d19a782` | Lease, owner, dan quarantine berada dalam coordinator in-memory; bukan durable fencing authority. |
| `engine_v9/identity.py` | `2974ed599d8f651ed927c3b014d2d50a0eabddb2` | Resolver alias identity in-memory; bukan external enrollment/trust root. |
| `engine_v9/policies.py` | `20c72bc01f8c641bd98cfe80e4d7fa02517c78c5` | Retry/protection policy; tidak ada policy key revocation atau trust decision. |
| `engine_v9/__init__.py` | `23deeff386ddace78bf9a6e b3af66474ccfab59` | Export API tidak menunjukkan verifier atau typed trust result. |

Catatan koreksi identitas blob: untuk `__init__.py`, SHA GitHub yang diterima adalah `23deeff386ddace78bf9a6ebe3af66474ccfab59`.

Pencarian source dalam repository dengan istilah signature/signed checkpoint/anchor, typed remote verification, remote evidence provenance, revocation, dan offline cache tidak mengembalikan implementasi yang cocok. Hasil pencarian kosong bukan bukti matematis bahwa tidak ada kode tersembunyi; kesimpulan dibatasi pada source set dan pencarian yang diperiksa.

## 3. Temuan utama per domain

### 3.1 Local journal consistency
Journal dapat memberi bukti bahwa struktur, urutan event, dan state lokal memenuhi aturan internal yang diperiksa. Itu hanya mendukung `CONSISTENT_LOCAL` apabila semua input lokal terikat pada satu snapshot/revision yang konsisten dan caller binding (store identity, operation ID, manifest/event stream) tervalidasi.

Batas:
- SQLite integrity/replay tidak membuktikan data tidak pernah diubah secara koheren oleh pihak yang memiliki write access.
- Digest yang disimpan bersama journal dapat dihitung ulang bersama data.
- Snapshot diagnostik journal dan coordinator saat ini non-atomic dan tidak boleh dipakai untuk klaim cross-source atomicity.
- `remote_outcome=known`, `reconciled`, atau terminal state dalam journal tetap klaim lokal.

### 3.2 Signed checkpoint
Belum ditemukan signed checkpoint envelope atau verifier pada source yang diaudit. Desain masa depan minimal harus memverifikasi:
- canonical payload dan algoritma yang di-allowlist;
- signature bytes atas domain-separated canonical payload;
- signer key ID dan key usage;
- store/trust-domain identity;
- generation, previous digest, checkpoint digest;
- trust epoch dan key-policy/revocation sequence;
- schema/protocol version dan critical extensions.

Signature valid hanya membuktikan bahwa key tertentu menandatangani payload. Itu tidak otomatis membuktikan checkpoint adalah head terbaru, tidak di-rollback, atau merepresentasikan kondisi remote saat ini.

### 3.3 External anchor receipt dan freshness
Belum ditemukan anchor client/receipt verifier. Anchor receipt harus diverifikasi terhadap external trust domain dan CAS result, bukan hanya format JSON atau hash lokal. Wajib memeriksa:
- trust-domain dan enrolled-store match;
- generation monotonicity serta previous-head digest;
- request ID/idempotency key dan status commit yang authoritative;
- receipt signature/authority authentication;
- trust epoch dan policy version;
- freshness window serta cache age;
- fork/conflict dan status anchor authority.

Receipt lama yang valid secara kriptografis tetapi bukan head terkini tidak cukup untuk `REMOTE_VERIFIED`. Timestamp receipt saja tidak cukup; freshness perlu anchor generation/head proof dan aturan waktu yang memiliki authority tepercaya.

### 3.4 Key revocation dan trust epoch
Belum ditemukan key registry/revocation verifier. Keputusan harus memeriksa status key pada sequence revocation yang konsisten dengan anchor generation dan trust epoch. Jangan menilai status key hanya dari cache lokal tanpa batas umur.

- revoked/compromised sebelum signing checkpoint: signature harus ditolak sesuai effective-time policy.
- revocation status tidak tersedia atau epoch tidak sinkron: `UNAVAILABLE` bila authority diperlukan tetapi tidak dapat diakses; `UNKNOWN` bila data tidak cukup untuk menyimpulkan.
- key rotation yang belum di-commit pada trust anchor: jangan menerima key baru sebagai trust root.
- old key yang telah retired dapat tetap diverifikasi untuk sejarah hanya bila policy mengizinkan, tetapi tidak untuk current head.

### 3.5 Offline cache
Offline cache tidak boleh mengubah bukti historis menjadi klaim current-head. Cache harus memuat signed anchor receipt, anchor generation, trust epoch, revocation sequence, fetch time/authority, expiry/max-age, dan store binding.

Jika cache melampaui max age, epoch tidak sinkron, revocation delta hilang, atau anchor freshness tidak dapat dibuktikan:
- jangan keluarkan `REMOTE_VERIFIED`;
- keluarkan `UNAVAILABLE` bila layanan otoritatif yang dibutuhkan sedang tidak tersedia;
- keluarkan `UNKNOWN` bila bukti yang tersedia tidak cukup atau tidak dapat diklasifikasikan;
- `CONSISTENT_LOCAL` hanya jika local checks lengkap dan tidak ada konflik/invalidity, dengan caveat bahwa status remote/current tidak diketahui.

### 3.6 Remote evidence authenticity
Belum ditemukan remote evidence envelope/provenance verifier. Remote proof harus terikat ke:
- repository ID dan canonical owner/repository;
- branch/ref dan target object/commit SHA;
- operation ID dan request/idempotency ID;
- expected postcondition serta observed postcondition;
- remote authority/endpoint identity;
- challenge/nonce atau anti-replay context;
- evidence sequence/receipt ID dan capture time;
- signature/authentication chain dan verifier policy.

HTTP 2xx, API response, commit SHA yang dikembalikan mock, atau journal claim tidak otomatis memenuhi kontrak ini. Untuk klaim `REMOTE_VERIFIED`, bukti harus berasal dari sumber remote yang authenticated dan terikat pada target serta postcondition yang diminta.

## 4. Typed verification result — kontrak yang diusulkan

Hasil harus immutable dan memisahkan verdict dari provenance. Minimal:

| Field | Aturan |
|---|---|
| `result_version` | Versi schema hasil; unknown critical version => `INVALID` atau `UNAVAILABLE` sesuai policy compatibility. |
| `verdict` | Salah satu dari enam verdict yang ditetapkan. |
| `scope` | Trust domain, store ID, repository ID, branch/ref, operation ID. |
| `evaluated_at` | UTC timestamp informatif; bukan freshness authority tunggal. |
| `local_snapshot` | Snapshot/revision token, journal identity, manifest digest, event range/count, replay result. |
| `checkpoint` | Checkpoint digest, generation, signer key ID, signature algorithm, signature verification outcome. |
| `anchor` | Anchor authority, generation, previous/current digest, receipt/request ID, CAS outcome, receipt verification, freshness. |
| `key_status` | Trust epoch, key-policy version, revocation sequence, signer state, effective-time interpretation. |
| `cache_status` | Cache source, fetched-at, max-age, expiry, anchor generation, epoch/revocation coverage. |
| `remote_evidence` | Authority, target identity, operation binding, postcondition digest, nonce/sequence, authentication and anti-replay outcome. |
| `provenance` | Referensi immutable ke setiap input dan validator/policy version yang menghasilkan keputusan. |
| `warnings` | Caveat eksplisit; tidak boleh menurunkan verdict yang lebih tinggi. |
| `reason_codes` | Kode alasan stabil; jangan bergantung pada teks UI untuk keputusan mesin. |

Jangan memasukkan token, private key, credential, raw sensitive payload, atau bukti rahasia yang tidak perlu ke result/UI. Simpan referensi evidence yang terkontrol, bukan salinan arbitrer.

## 5. Decision table dan precedence

Tabel ini menentukan hasil akhir dengan precedence global. Bila beberapa kondisi berlaku, pilih kondisi paling atas.

| Prioritas | Verdict | Kondisi pemicu | Apa yang boleh diklaim | Yang dilarang |
|---:|---|---|---|---|
| 1 | `INVALID` | Signature salah; canonical payload mismatch; schema/critical field malformed; invalid identity binding; revoked signer menurut authoritative policy; evidence authentication gagal; impossible generation/sequence; provenance tampered. | Bukti/masukan yang diperlukan tidak valid. | Fallback ke local consistency atau remote success. |
| 2 | `CONFLICT` | Dua head/digest berbeda pada generation yang sama; anchor head vs checkpoint mismatch; store/repository/operation identity bentrok; CAS loser dengan competing head; remote observed postcondition bertentangan. | Ada keadaan yang saling bertentangan dan perlu resolusi eksplisit. | Memilih berdasarkan timestamp, urutan kedatangan, atau nilai yang “lebih baru” tanpa authority. |
| 3 | `UNAVAILABLE` | Authority wajib tidak dapat diakses; anchor receipt/revocation source tidak dapat diperiksa; local journal/snapshot source gagal dibaca; trust service outage sehingga verdict otoritatif tak dapat dipastikan. | Verifikasi yang diperlukan tidak dapat diselesaikan. | Menganggap cache stale sebagai current; mengubah outage menjadi success. |
| 4 | `UNKNOWN` | Input tersedia tetapi tidak lengkap/ambiguous; request outcome unresolved; remote postcondition belum dibuktikan; stale/insufficient cache ketika tidak dapat ditentukan outage secara spesifik; missing provenance. | Status belum dapat ditentukan. | Mengklaim remote state known atau aman untuk retry. |
| 5 | `CONSISTENT_LOCAL` | Local snapshot dan journal valid serta konsisten; operation/store binding lengkap; tidak ada kondisi invalid/conflict/unavailable/unknown yang lebih tinggi; remote trust proof tidak tersedia/tidak diminta. | Data lokal konsisten menurut validator/policy yang disebutkan. | Mengklaim anti-rollback/current anchor head/remote postcondition verified. |
| 6 | `REMOTE_VERIFIED` | Semua syarat local consistency lulus; signed checkpoint valid; anchor receipt authenticated dan current/fresh; generation/epoch/revocation konsisten; remote evidence authenticated, target-bound, operation-bound, postcondition-bound, fresh, dan anti-replay; tidak ada conflict/unknown. | Remote postcondition tertentu terbukti oleh authority/evidence yang ditetapkan. | Menganggap verdict ini sebagai izin mutasi baru tanpa fresh precondition/fencing check. |

### Catatan penting tentang precedence
- `UNAVAILABLE` tidak boleh mengalahkan `INVALID` atau `CONFLICT`; bukti invalid tetap invalid meskipun layanan lain sedang down.
- `UNKNOWN` tidak boleh dipakai untuk menyamarkan signature failure atau fork yang sudah terbukti.
- `CONSISTENT_LOCAL` tidak dapat mengalahkan status remote yang bertentangan.
- `REMOTE_VERIFIED` hanya verdict terakhir setelah seluruh syarat yang relevan lulus; bukan default jika tidak ada error yang tertangkap.
- Jika remote evidence tidak diperlukan untuk pertanyaan lokal tertentu, hasil maksimum tetap `CONSISTENT_LOCAL`, kecuali kontrak secara eksplisit menyatakan remote verification dilakukan.

## 6. State composition / decision procedure yang direkomendasikan

1. Validasi struktur dan versi semua input; pastikan tidak ada duplicate/ambiguous field atau critical extension yang diabaikan.
2. Bind expected trust domain, store identity, repository ID, branch/ref, operation ID, manifest digest, dan event stream ke caller request.
3. Validasi local snapshot consistency dan journal replay terhadap satu snapshot/revision yang stabil.
4. Validasi signed checkpoint: canonicalization, signer identity, signature, key usage, trust epoch, dan policy.
5. Validasi external anchor receipt: authority, CAS result, generation, previous digest, request ID, receipt signature, freshness dan head equality.
6. Validasi key revocation/rotation sequence terhadap trust epoch dan anchor generation.
7. Evaluasi cache/offline policy. Cache tidak boleh dianggap authoritative melebihi max age atau bila revocation/epoch coverage tertinggal.
8. Validasi remote evidence authentication, target binding, operation binding, postcondition, freshness, nonce/sequence dan anti-replay.
9. Kumpulkan semua failure/warning, lalu terapkan precedence global; jangan early-return ke hasil lebih rendah sebelum seluruh kondisi relevan dipertimbangkan.
10. Terbitkan immutable result dengan provenance, policy version, reason codes, dan limitations.

Setiap evaluator harus pure/read-only dan tidak boleh melakukan retry, mengubah journal, memperbarui anchor, melepas quarantine, atau menjalankan mutasi remote.

## 7. Provenance contract

Satu verification result harus dapat ditelusuri ke bukti yang persis dipakai. Setiap provenance entry minimal berisi:
- `evidence_type`, `evidence_id`, `issuer/authority`, `scope`;
- digest atas canonical bytes dan algoritma digest;
- source revision/snapshot token atau anchor generation;
- signer key ID, trust epoch, revocation sequence bila relevan;
- issued-at, observed-at, expiry/max-age, dan time authority;
- verifier name/version, policy version, validation outcome;
- binding ke operation ID, repository/ref, expected postcondition;
- parent/previous evidence digest bila ada chain.

Aturan:
- Provenance harus immutable setelah keputusan dibuat.
- Mengganti satu evidence item harus menghasilkan result baru, bukan mengedit result lama.
- Missing provenance untuk claim yang membutuhkan provenance menghasilkan `UNKNOWN` atau `INVALID` bila field wajib malformed/forged.
- Provenance journal lokal tidak bisa menjadi bukti independen untuk mengautentikasi dirinya sendiri.
- UI menampilkan source/authority, age, generation, epoch, dan limitations; jangan hanya menampilkan label hijau “Verified”.

## 8. Matriks risiko dan kontrol

| ID | Risiko | Kontrol wajib | Hasil bila gagal |
|---|---|---|---|
| TD-01 | Journal ditulis ulang secara koheren | Signed checkpoint + external anchor head | INVALID/CONFLICT |
| TD-02 | Old valid checkpoint di-replay | Monotonic generation + current anchor proof | CONFLICT atau INVALID |
| TD-03 | Anchor receipt dipalsukan | Receipt signature + authority trust root | INVALID |
| TD-04 | Receipt sah tetapi stale | Freshness + current generation/head lookup | UNAVAILABLE/UNKNOWN |
| TD-05 | Key sudah revoked | Revocation sequence + effective-time policy | INVALID |
| TD-06 | Cache tidak memuat revocation baru | Epoch/sequence coverage dan max-age | UNAVAILABLE/UNKNOWN |
| TD-07 | Remote evidence berasal dari target lain | Target/repository/ref binding | INVALID |
| TD-08 | Remote evidence replay dari operasi lama | Operation ID + nonce/sequence anti-replay | INVALID |
| TD-09 | Remote response tidak membuktikan postcondition | Expected-vs-observed postcondition verification | UNKNOWN/CONFLICT |
| TD-10 | Journal dan coordinator dibaca pada waktu berbeda | Consistent snapshot token atau label non-atomic | UNKNOWN/UNAVAILABLE |
| TD-11 | Trust epoch berbeda antar sumber | Epoch binding ke anchor generation | CONFLICT/INVALID |
| TD-12 | Verifier mengabaikan field kritis baru | Strict version/critical extension handling | INVALID/UNAVAILABLE |
| TD-13 | Cache offline dianggap current | Offline bounded verdict policy | CONSISTENT_LOCAL atau UNKNOWN, bukan REMOTE_VERIFIED |
| TD-14 | Typed result dipakai sebagai izin mutasi | Fresh precondition + fencing di mutation boundary | Tolak mutasi |
| TD-15 | Provenance dirusak setelah keputusan | Immutable evidence refs/digests dan audit chain | INVALID |

## 9. Adversarial acceptance tests

Semua berikut adalah rancangan acceptance test; tidak dijalankan dalam CP115.

| ID | Skenario | Hasil wajib |
|---|---|---|
| TDE-A01 | Journal valid, event replay konsisten, tanpa signed checkpoint | CONSISTENT_LOCAL maksimum |
| TDE-A02 | Journal tampered dan digest lokal dihitung ulang | Tidak boleh REMOTE_VERIFIED; INVALID bila tampering terdeteksi oleh trusted checkpoint |
| TDE-A03 | Signed checkpoint signature invalid | INVALID |
| TDE-A04 | Signed checkpoint valid tetapi store ID berbeda | INVALID |
| TDE-A05 | Checkpoint generation lebih rendah dari anchor head | CONFLICT/INVALID sesuai bukti rollback policy; tidak pernah VERIFIED |
| TDE-A06 | Same generation dengan dua digest berbeda | CONFLICT |
| TDE-A07 | Anchor receipt signature invalid | INVALID |
| TDE-A08 | Anchor authority outage, cache expired | UNAVAILABLE |
| TDE-A09 | Anchor authority outage, cache masih fresh dan policy mengizinkan offline historical verification | Tidak REMOTE_VERIFIED untuk current head; verdict dibatasi oleh scope cache, maksimum status historical/local yang diizinkan |
| TDE-A10 | Anchor receipt valid tetapi request ID tidak cocok | INVALID |
| TDE-A11 | CAS ditolak karena head berubah | CONFLICT; fetch/review diperlukan, bukan retry buta |
| TDE-A12 | CAS commit mungkin berhasil tetapi response timeout | UNKNOWN sampai request ID diselesaikan melalui authority |
| TDE-A13 | Signer key revoked pada revocation sequence yang berlaku | INVALID |
| TDE-A14 | Revocation feed tidak tersedia dan cache melebihi max-age | UNAVAILABLE |
| TDE-A15 | Trust epoch checkpoint berbeda dari anchor epoch | CONFLICT atau INVALID sesuai autentisitas bukti; tidak VERIFIED |
| TDE-A16 | Key baru dipakai sebelum rotation enrollment committed | INVALID |
| TDE-A17 | Remote evidence signature invalid | INVALID |
| TDE-A18 | Remote evidence repository/ref tidak cocok | INVALID |
| TDE-A19 | Remote evidence operation ID berbeda | INVALID |
| TDE-A20 | Remote evidence nonce/sequence sudah pernah digunakan | INVALID |
| TDE-A21 | Remote evidence authenticated tetapi postcondition berbeda | CONFLICT |
| TDE-A22 | Remote evidence authenticated tetapi tidak memuat postcondition yang diperlukan | UNKNOWN |
| TDE-A23 | HTTP 2xx tanpa authenticated evidence envelope | UNKNOWN, bukan REMOTE_VERIFIED |
| TDE-A24 | Journal menyatakan reconciled tetapi remote evidence tidak ada | UNKNOWN atau CONSISTENT_LOCAL sesuai cakupan; bukan REMOTE_VERIFIED |
| TDE-A25 | Local snapshot dan coordinator snapshot non-atomic dengan skew melewati batas | UNKNOWN/UNAVAILABLE |
| TDE-A26 | Local journal unreadable, anchor valid | UNAVAILABLE; anchor tidak menutupi local state yang tidak dapat dibaca |
| TDE-A27 | Ada INVALID dan anchor outage bersamaan | INVALID (precedence lebih tinggi) |
| TDE-A28 | Ada CONFLICT dan remote evidence valid untuk salah satu cabang | CONFLICT |
| TDE-A29 | Ada UNAVAILABLE dan local consistency valid | UNAVAILABLE untuk keputusan gabungan yang memerlukan authority |
| TDE-A30 | Ada UNKNOWN dan local consistency valid | UNKNOWN |
| TDE-A31 | Semua local, checkpoint, anchor, key, dan remote evidence valid/fresh/bound | REMOTE_VERIFIED |
| TDE-A32 | Result REMOTE_VERIFIED dipakai beberapa menit kemudian untuk mutasi baru tanpa recheck precondition | Mutasi ditolak; verification result bukan fencing token |
| TDE-A33 | Provenance evidence diganti setelah result dibuat | Result lama tidak boleh berubah; result baru harus diverifikasi |
| TDE-A34 | Verifier menerima unknown critical extension | INVALID atau UNAVAILABLE sesuai schema policy; tidak boleh diam-diam mengabaikan |
| TDE-A35 | Cache memiliki anchor generation baru tetapi revocation sequence tertinggal | Tidak REMOTE_VERIFIED |
| TDE-A36 | Clock lokal mundur, cache masih tampak baru menurut wall clock | Freshness tidak boleh disimpulkan dari wall clock lokal saja |
| TDE-A37 | Duplicate evidence ID dengan digest berbeda | CONFLICT/INVALID |
| TDE-A38 | Caller expected operation ID berbeda dari manifest/event | INVALID |
| TDE-A39 | Signed checkpoint benar tetapi anchor receipt tidak membuktikan current head | Maksimum historical/local verdict, bukan REMOTE_VERIFIED |
| TDE-A40 | Remote postcondition verified tetapi local journal mengandung invalid sequence | INVALID |

## 10. Kriteria penerimaan desain

Desain dianggap siap untuk implementasi terisolasi hanya jika:
1. Typed result schema dan reason-code registry versioned dan immutable.
2. Precedence diimplementasikan satu tempat, diuji exhaustive untuk kombinasi kondisi.
3. Setiap verdict memiliki daftar minimum evidence dan limitations.
4. Signed checkpoint, anchor receipt, revocation, cache, dan remote evidence memiliki verifier/provenance contract masing-masing.
5. Time/freshness policy tidak bergantung hanya pada wall clock lokal.
6. Current-head claim membutuhkan anchor proof yang fresh dan terikat ke trust domain/store.
7. Remote verification memerlukan remote authority authentication serta postcondition proof.
8. Offline mode menghasilkan klaim terbatas dan tidak pernah menaikkan bukti cache lama menjadi current-head.
9. Hasil verification tidak memiliki side effect dan tidak menjadi izin mutasi otomatis.
10. TDE-A01..TDE-A40 lulus pada test harness terisolasi sebelum integrasi.

## 11. Batasan dan keputusan

- CP115 hanya audit source dan desain read-only.
- Tidak ada source code atau test code diubah.
- Tidak ada test runtime, integration test, atau CI dijalankan.
- Tidak ada signing, key custody, anchor service, SQLite journal v3, transport GitHub nyata, remote mutation, recovery mutatif, atau perubahan branch `main`.
- Golden v4/v5, parser v4, V8, dan auto-retry/force-kill worker tidak disentuh.
- Keputusan: **belum layak mengimplementasikan REMOTE_VERIFIED** sebelum external anchor receipt, signed checkpoint verifier, revocation/epoch authority, remote evidence provenance, dan consistent snapshot contract benar-benar tersedia.

## 12. Langkah berikutnya — Checkpoint 116

Audit rancangan implementasi pure/read-only untuk evaluator terpisah dan test harness: definisikan evidence input types, reason-code registry, precedence reducer yang deterministik, exhaustive combination tests, serta negative/unknown critical-field handling. Tetap tanpa signing/anchor service, SQLite journal v3, transport nyata, atau recovery mutatif.
