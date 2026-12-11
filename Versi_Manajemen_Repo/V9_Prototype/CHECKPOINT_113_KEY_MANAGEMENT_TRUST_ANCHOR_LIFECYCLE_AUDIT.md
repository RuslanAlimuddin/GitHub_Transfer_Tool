# Checkpoint 113 — key management dan trust-anchor lifecycle audit

Branch: `v9-engine-foundation`
Jenis pekerjaan: audit desain/read-only.
Status implementasi: tidak ada implementasi signing, key store, trust anchor, anti-rollback, atau recovery key.

## 1. Tujuan dan batas

Mengaudit lifecycle key dan trust anchor yang diperlukan agar local journal/checkpoint tidak bergantung pada digest yang dapat ditulis ulang oleh pihak yang sama. Cakupan: provisioning, storage, rotation, revocation, key loss, signed checkpoint envelope, anti-rollback generation, dan pemisahan signer/verifier.

Audit ini melanjutkan threat model CP112. Temuan CP112 bahwa canonical JSON bukan authenticity dan digest lokal dapat dihitung ulang bersama data menjadi premis desain. Kesimpulan ini adalah rancangan target, bukan klaim fitur telah tersedia.

Tidak ada source/test code, SQLite journal v3, replay API v5, workflow produksi, transport GitHub nyata, recovery mutatif, `main`, V8, golden v4/v5, parser v4, auto-retry, atau force-kill worker yang diubah.

## 2. Kesimpulan eksekutif

**Status: lifecycle belum dapat dinyatakan siap untuk trust/remote verification.**

Kontrol minimal yang diperlukan:
1. Trust root diprovisioning secara eksplisit dan dicatat di luar journal yang dilindungi.
2. Private signing key tidak berada dalam database/journal atau file konfigurasi yang dapat ditulis oleh proses worker.
3. Verifier menggunakan trust policy independen dan tidak menerima public key baru hanya karena key tersebut tercantum di checkpoint.
4. Rotation dan revocation memiliki urutan/generation yang monotonik dan sumber otoritas eksternal.
5. Key loss tidak boleh memicu regenerasi key diam-diam, menerima signature lama tanpa validasi, atau menurunkan policy secara otomatis.
6. Signed checkpoint mengikat identitas store, operation, stream, generation, format, algoritma, key ID, dan purpose/domain.
7. Anti-rollback membutuhkan trusted monotonic state di luar database lokal. Signature valid pada checkpoint lama tidak cukup untuk membuktikan checkpoint itu masih yang terbaru.

Jika external trust/monotonic authority tidak tersedia, hasil audit tidak boleh dinaikkan menjadi REMOTE_VERIFIED. Gunakan UNKNOWN atau UNAVAILABLE sesuai apakah bukti tersedia tetapi tidak dapat dipercaya, atau dependency otoritas memang tidak dapat diakses.

## 3. Asumsi dan istilah

- Trust root: identitas awal yang dipercaya verifier melalui provisioning out-of-band atau administrasi yang terkontrol.
- Key ID: identifier versi kunci; bukan rahasia dan bukan bukti trust.
- Signer: komponen berizin menghasilkan signature.
- Verifier: komponen yang memeriksa signature, policy, identity, generation, dan revocation.
- Checkpoint: snapshot ringkas yang mengikat state store/event stream pada satu generation.
- External monotonic anchor: layanan/medium terpisah yang menyimpan generation/head minimum yang diterima.
- Key compromise: private key atau host/authority yang dapat menggunakannya tidak lagi dapat dipercaya.
- Key loss: private key tidak tersedia, tanpa bukti bahwa pihak lain telah mencurinya. Kehilangan dan compromise harus diperlakukan berbeda.

Ancaman kompromi OS/root, signer host, administrator trust root, atau external anchor tetap berada di luar perlindungan kriptografi aplikasi jika seluruh otoritas tersebut dikuasai attacker.

## 4. Key lifecycle matrix

| Tahap | Kebijakan target | Bukti/audit yang diwajibkan | Kegagalan dan respons | Status desain |
|---|---|---|---|---|
| KL-01 Provisioning trust root | Root dibuat/diadopsi melalui proses terkontrol; fingerprint diverifikasi lewat kanal independen; trust scope dan owner dicatat | Approval, fingerprint, algorithm, key ID, scope, waktu, operator/authority | Fingerprint mismatch atau provenance tidak ada → INVALID/UNAVAILABLE; jangan trust-on-first-use otomatis | Belum dibuktikan di implementasi |
| KL-02 Enrolment signer | Signer diberi key terikat pada purpose, store scope, dan policy; hak sign minimum | Enrollment record dan authorization policy | Signer tidak terdaftar/scope mismatch → INVALID | Belum dibuktikan |
| KL-03 Private key storage | Prefer hardware-backed keystore/HSM atau OS keystore dengan ACL; non-exportable jika didukung; jangan simpan dalam journal, repo, backup biasa, atau log | Attestation/keystore metadata, ACL audit, key custody record | Keystore unavailable → UNAVAILABLE; jangan fallback ke plaintext | Belum dibuktikan |
| KL-04 Key use | Signing hanya untuk payload canonical yang lolos validation dan policy; domain separation wajib | Signed payload digest, key ID, purpose, signer audit event | Payload tidak canonical atau scope salah → INVALID | Belum dibuktikan |
| KL-05 Rotation terencana | Key baru dienrol oleh trust authority; verifier menerima overlap terkontrol; cutover generation eksplisit; old key tidak otomatis dihapus sebelum policy selesai | Rotation statement ditandatangani authority tepercaya, effective generation, old/new key IDs | Rotation statement konflik/tidak sah → CONFLICT/INVALID | Belum dibuktikan |
| KL-06 Revocation | Revocation record berasal dari authority tepercaya, monotonik, dan berlaku menurut policy; verifier memeriksa status saat validasi | Revocation list/status, sequence, effective time/generation, authority signature | Revocation source stale/unavailable → UNKNOWN/UNAVAILABLE; key revoked → INVALID | Belum dibuktikan |
| KL-07 Planned retirement | Key lama dihentikan untuk signing baru; verifikasi historical signature mengikuti archival policy yang eksplisit | Retirement record, last accepted generation, retention policy | Key retired untuk generation yang tidak diizinkan → INVALID | Belum dibuktikan |
| KL-08 Key loss | Freeze signing; verifikasi checkpoint terakhir dari external anchor; recovery melalui re-enrollment dan otorisasi terpisah | Incident record, last trusted head, new key enrollment, dual approval | Tidak ada trusted head → UNKNOWN; jangan klaim continuity | Belum dibuktikan |
| KL-09 Suspected compromise | Revoke key, quarantine store/operations terdampak, evaluasi rentang generation sejak compromise, issue new trust epoch | Incident timeline dan revocation authority proof | Jangan mempercayai signature baru/lama dalam rentang yang tidak dapat dibatasi | Belum dibuktikan |
| KL-10 Backup/restore | Backup key terenkripsi dan akses terpisah; restore tidak boleh mengembalikan trust state ke generation lebih rendah | Backup provenance, restore approval, external anchor comparison | Rollback terdeteksi → CONFLICT/SAFE_MODE | Belum dibuktikan |
| KL-11 Disaster recovery | Trust root dipulihkan dari escrow/authority independen, bukan dari database yang sedang diverifikasi | Quorum/dual-control evidence, root fingerprint revalidation | Tidak dapat membuktikan root → UNAVAILABLE; tidak ada silent reset | Belum dibuktikan |
| KL-12 Audit dan disposal | Akses, rotation, revocation, sign, recovery, dan destruction diaudit; secret tidak masuk diagnostics | Tamper-evident audit trail dan disposal attestation bila relevan | Audit gap → UNKNOWN untuk klaim yang bergantung padanya | Belum dibuktikan |

### 4.1 Aturan penting

- Key ID tidak boleh menjadi satu-satunya dasar memilih public key; verifier harus memperoleh key dari trust store yang sudah dipercaya.
- Public key yang dibawa dalam envelope boleh menjadi petunjuk lookup, bukan sumber trust baru.
- Private key dan recovery material tidak boleh disimpan bersama data yang signature-nya hendak dilindungi.
- Backup key meningkatkan availability tetapi memperluas attack surface. Backup bukan alasan menyimpan private key di repo atau journal.
- Rotation tidak menghapus kebutuhan revocation. Compromise membutuhkan incident response, bukan sekadar pergantian key.
- Kehilangan private key tidak otomatis membatalkan signature historis, tetapi dapat menghilangkan kemampuan membuktikan continuity jika trusted checkpoint head juga hilang.

## 5. Signed checkpoint envelope — rancangan format

Format konseptual berikut bukan schema implementasi. Seluruh field harus masuk ke canonical signed payload; signature dan metadata algoritma tidak boleh ambigu.

| Field | Wajib | Tujuan validasi |
|---|---:|---|
| format_version | Ya | Menentukan schema envelope |
| canonicalization_version | Ya | Menghindari interpretasi bytes berbeda |
| purpose / domain | Ya | Memisahkan signature checkpoint dari konteks lain |
| repository_or_store_identity | Ya | Mengikat checkpoint pada store terdaftar |
| store_enrollment_id | Ya | Mengikat ke enrollment eksternal |
| operation_id / scope | Ya | Mencegah penggunaan lintas operasi |
| schema_version | Ya | Mengikat interpretasi data |
| generation | Ya | Urutan monotonik checkpoint |
| previous_checkpoint_digest | Ya, kecuali genesis | Mengikat chain |
| event_count dan sequence_range | Ya | Mendeteksi truncation/gap |
| manifest_digest dan event_stream_head | Ya | Mengikat manifest dan event stream |
| snapshot_revision | Ya | Mengikat snapshot konsisten |
| created_at | Ya, sebagai metadata | Diagnostik; bukan otoritas freshness tunggal |
| signer_key_id | Ya | Lookup key tepercaya |
| signature_algorithm | Ya | Validasi allowlist; no downgrade |
| signature | Ya | Autentikasi payload |
| trust_epoch / policy_version | Ya | Mengikat aturan trust yang berlaku |

Aturan verifikasi:
1. Parse envelope dengan strict schema dan batas ukuran/depth; tolak duplicate key, unknown critical field, tipe salah, dan canonicalization yang tidak dikenal.
2. Validasi purpose/domain sebelum signature dianggap relevan.
3. Ambil key dari trust store eksternal yang telah dienrol; jangan mempercayai key embedded.
4. Periksa algorithm allowlist, key status, scope, generation validity, dan revocation.
5. Verifikasi signature atas exact canonical bytes.
6. Bandingkan store identity, enrollment, operation, sequence/count, revision, dan stream head dengan snapshot yang sedang diperiksa.
7. Bandingkan generation/head dengan external monotonic anchor.
8. Hanya setelah seluruh pemeriksaan lolos, hasil dapat dipertimbangkan sebagai trusted checkpoint. Ini tetap tidak membuktikan remote postcondition kecuali remote evidence diverifikasi terpisah.

Hash chain membantu mendeteksi perubahan urutan atau penghilangan item relatif terhadap trusted head. Tanpa trusted head eksternal, attacker dapat membangun ulang chain secara lengkap. Checkpoint signature juga tidak mencegah rollback jika verifier tidak mengingat generation/head minimum yang diterima.

## 6. Anti-rollback generation design

### 6.1 Model

Simpan tuple monotonic eksternal minimal:
`(trust_domain, store_enrollment_id, generation, checkpoint_digest, trust_epoch)`

External anchor menerima update hanya jika:
- store enrollment cocok;
- generation baru strictly greater daripada generation yang tersimpan, kecuali operasi idempotent yang digest-nya identik;
- previous digest sesuai head yang diharapkan;
- trust epoch tidak mundur;
- update dilakukan secara atomic/compare-and-swap.

### 6.2 Aturan keputusan

| Kondisi | Hasil |
|---|---|
| Generation sama dan digest sama | Idempotent read/ack; tidak membuat state baru |
| Generation sama tetapi digest berbeda | CONFLICT |
| Generation lebih rendah dari anchor | Rollback → CONFLICT/INVALID |
| Generation meloncat dan policy mengizinkan gap dengan proof | Terima hanya jika chain/proof lengkap |
| Generation meloncat tanpa proof | UNKNOWN/CONFLICT |
| Anchor unavailable | UNAVAILABLE; tidak boleh klaim anti-rollback lulus |
| Anchor identity berubah/tidak terdaftar | INVALID atau CONFLICT |
| Anchor kehilangan state | UNKNOWN; re-enrollment memerlukan approval dan evidence independen |
| Backup restore membawa generation lama | Quarantine sampai external anchor comparison |
| Dua signer menerbitkan generation yang sama untuk head berbeda | CONFLICT; jangan pilih berdasarkan timestamp lokal |

### 6.3 Keterbatasan

- SQLite sequence/revision, file mtime, inode, OS wall clock, dan store UUID di database tidak cukup sebagai external monotonic anchor.
- Monotonic clock lokal tidak bertahan sebagai authority lintas reboot dan dapat dipengaruhi kompromi host.
- Jika aplikasi harus offline, verifier dapat memverifikasi signature tetapi tidak dapat memastikan tidak ada generation yang lebih baru tanpa trusted anchor/cache yang aman. Hasil harus menyatakan keterbatasan freshness/rollback.
- Anchor tunggal menjadi critical dependency; availability, backup, quorum, dan disaster recovery harus dirancang tanpa membiarkan backup lama menurunkan generation.

## 7. Pemisahan signer dan verifier

| Area | Signer | Verifier |
|---|---|---|
| Private key | Memiliki akses terbatas melalui keystore | Tidak memiliki akses private key |
| Public key/trust policy | Tidak boleh mengubah trust policy sendiri | Membaca trust store/policy independen |
| Input | Hanya payload yang sudah divalidasi dan diotorisasi | Envelope dan snapshot yang tidak dipercaya |
| Output | Signature dan audit event | Typed verification result + alasan |
| Hak filesystem | Tidak boleh menulis hasil validasi ke trust root | Read-only terhadap artefak yang diperiksa |
| Deployment | Isolasi proses/host atau HSM boundary bila layak | Binary/config terpisah dan signed release |
| Administrasi | Tidak dapat enrol/revoke key sendiri | Tidak dapat mengesahkan dirinya sebagai trust root |
| Failure mode | Tidak sign saat policy/keystore/authority unavailable | Fail-closed saat trust dependency gagal |

Pemisahan logis dalam satu proses dengan satu akun OS bukan independensi kuat. Untuk klaim trust yang menghadapi attacker lokal, signer, verifier, trust store, dan external anchor perlu memiliki boundary akses yang berbeda. Verifier harus punya trust roots yang diprovisioning di luar artefak yang sedang diverifikasi.

## 8. Key-loss dan compromise recovery matrix

| ID | Skenario | Tindakan aman | Hasil audit |
|---|---|---|---|
| KR-01 | Private key hilang, external anchor masih sehat | Hentikan signing; verifikasi head terakhir; enroll key baru dengan approval; lanjut pada trust epoch baru | Continuity hanya sejak head terakhir yang tervalidasi |
| KR-02 | Private key hilang dan external anchor tidak tersedia | Bekukan trust-dependent action; jangan buat root baru otomatis | UNKNOWN/UNAVAILABLE |
| KR-03 | Key diduga dicuri | Revoke melalui authority independen; quarantine; tentukan generation terdampak; rotasi | INVALID untuk penggunaan key revoked; state terdampak UNKNOWN sampai dinilai |
| KR-04 | Public key/trust store hilang | Pulihkan dari escrow terverifikasi dan fingerprint out-of-band | UNAVAILABLE sampai trust root diverifikasi |
| KR-05 | Database dan trust metadata lokal dipulihkan dari backup lama | Bandingkan dengan external generation/head | Rollback → CONFLICT |
| KR-06 | Root key kompromi | Gunakan recovery authority/quorum yang berbeda; audit seluruh subordinate keys | Trust domain terdampak UNKNOWN/INVALID sampai re-rooting selesai |
| KR-07 | Tidak dapat menentukan kapan compromise mulai | Jangan mengasumsikan signature sebelum tanggal tertentu aman | Seluruh rentang tak terbatasi UNKNOWN |
| KR-08 | Operator kehilangan recovery material | Tidak ada bypass atau trust-on-first-use | UNAVAILABLE; perlu proses governance re-enrollment |

Recovery harus mempertahankan bukti lama secara immutable untuk investigasi. Jangan menimpa checkpoint lama, mengubah generation agar cocok, atau auto-release resource quarantine.

## 9. Acceptance test matrix

| ID | Skenario uji | Hasil wajib | Larangan |
|---|---|---|---|
| KM-A01 | Key ID tidak dikenal | INVALID | Menerima public key dari envelope sebagai trust root |
| KM-A02 | Fingerprint root berbeda dari enrollment | INVALID | Trust-on-first-use diam-diam |
| KM-A03 | Private key tersimpan di journal/repo/log | Security failure | Menganggap enkripsi repo cukup |
| KM-A04 | Keystore unavailable | UNAVAILABLE | Fallback plaintext |
| KM-A05 | Key digunakan di luar store/purpose scope | INVALID | Signature dianggap universal |
| KM-A06 | Signature byte berubah | INVALID | Fallback ke digest lokal |
| KM-A07 | Canonicalization version tidak dikenal | INVALID | Menebak encoding |
| KM-A08 | Duplicate JSON keys/unknown critical fields | INVALID | Ambiguous parse |
| KM-A09 | Algorithm tidak di allowlist | INVALID | Downgrade otomatis |
| KM-A10 | Rotation valid dengan overlap generation | Terima hanya sesuai policy | Menghapus old key sebelum cutover terverifikasi |
| KM-A11 | Rotation statement ditandatangani key tak tepercaya | INVALID | Mempercayai key baru dari dirinya sendiri |
| KM-A12 | Revoked key menandatangani checkpoint baru | INVALID | Mengabaikan revocation |
| KM-A13 | Revocation source unavailable | UNKNOWN/UNAVAILABLE | Menganggap key aktif |
| KM-A14 | Historical signature dari key retired | Evaluasi menurut archival policy dan signed generation | Menganggap retired = otomatis valid/invalid untuk semua masa |
| KM-A15 | Checkpoint lama dengan signature valid | Ditolak oleh generation anchor | Menerima karena signature valid |
| KM-A16 | Generation sama, digest berbeda | CONFLICT | Last-write-wins |
| KM-A17 | Generation lebih tinggi tetapi previous digest salah | CONFLICT/INVALID | Memutus chain |
| KM-A18 | External anchor unavailable | UNAVAILABLE | Klaim anti-rollback lulus |
| KM-A19 | External anchor rollback/identity substitution | INVALID/CONFLICT | Mempercayai file anchor lokal tanpa enrollment |
| KM-A20 | Backup restore membawa generation lama | Quarantine dan rollback detection | Auto-advance generation |
| KM-A21 | Private key hilang tetapi anchor valid | Freeze signing; re-enroll key dengan trust epoch baru | Silent key regeneration |
| KM-A22 | Key compromise suspected | Revoke/quarantine; scope generation terdampak | Auto-release |
| KM-A23 | Root compromise | Recovery authority independen/quorum | Root lama mengesahkan root penggantinya sendiri |
| KM-A24 | Signer mencoba mengubah trust policy | Ditolak oleh separation of duties | Signer mengesahkan dirinya |
| KM-A25 | Verifier tidak punya private key | Verifikasi tetap berfungsi dengan public key | Membutuhkan secret signing |
| KM-A26 | Verifier binary/config tidak tepercaya | INVALID/SAFE_MODE | Memakai verifier yang gagal policy |
| KM-A27 | Signature valid tetapi operation/store binding salah | INVALID/CONFLICT | Menggunakan signature lintas store/operation |
| KM-A28 | Signed checkpoint valid tetapi remote proof tidak ada | Maksimal CONSISTENT_LOCAL/trusted local checkpoint | REMOTE_VERIFIED |
| KM-A29 | Wall clock mundur tetapi generation anchor stabil | Generation tetap otoritatif; freshness mengikuti trusted time policy | Mengubah urutan berdasarkan wall clock |
| KM-A30 | Dua signer menghasilkan fork pada generation sama | CONFLICT dan quarantine | Memilih berdasarkan timestamp |
| KM-A31 | Recovery trust root tidak memiliki approval independen | UNAVAILABLE/INVALID | Re-rooting otomatis |
| KM-A32 | Audit diulang pada input/policy sama | Hasil deterministik dan read-only | Menulis anchor, sign, revoke, rotate, atau mutate journal |

## 10. Prioritas desain

**P0 — sebelum ada klaim trusted checkpoint**
1. Tetapkan trust root, provisioning, fingerprint verification, ownership, dan scope.
2. Tetapkan external monotonic anchor dan recovery governance.
3. Tentukan canonical signed envelope, domain separation, strict parser, dan algorithm allowlist.
4. Tentukan revocation lookup dan fail-closed behavior.
5. Pastikan private key tidak dapat dibaca worker/verifier/journal.

**P1 — sebelum integrasi signer**
1. Pisahkan signer, verifier, trust administration, dan anchor.
2. Definisikan rotation overlap/cutover dan key-loss/compromise incident playbook.
3. Terapkan dual control untuk root/recovery authority.
4. Tentukan archival verification policy untuk signature lama.

**P2 — hardening**
1. Hardware-backed key storage bila tersedia.
2. Tamper-evident audit dan secret redaction.
3. Backup/restore drills, monitoring revocation/anchor availability, dan disaster recovery.
4. Review independen untuk verifier binary, update channel, dan trust policy.

## 11. Batas bukti audit

CP113 merupakan audit desain lanjutan dari threat model CP112. Pada pembacaan branch ini, report dan status/prompt checkpoint tersedia, tetapi lokasi source module yang disebut berdasarkan basename pada ringkasan CP112 tidak berhasil dipetakan ke path GitHub yang dapat di-fetch. Karena itu CP113 tidak mengklaim telah memeriksa implementasi key store atau menemukan implementasi signing tertentu. Semua pernyataan lifecycle di atas adalah persyaratan desain/acceptance, bukan temuan bahwa fitur tersebut sudah ada atau tidak ada di seluruh repository.

Tidak ada tes/CI dijalankan. Tidak ada source/test code berubah.
