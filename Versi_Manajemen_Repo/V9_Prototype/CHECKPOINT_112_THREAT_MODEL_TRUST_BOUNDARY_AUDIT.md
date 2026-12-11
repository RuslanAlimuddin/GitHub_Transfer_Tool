# Checkpoint 112 — threat model dan trust boundary audit

Branch: v9-engine-foundation
Jenis pekerjaan: audit read-only + threat model/rancangan; tidak ada implementasi keamanan.

## 1. Tujuan dan batas

Menganalisis ancaman pada local journal tampering, manifest/event digest dan authenticity, store identity/database substitution, remote evidence authenticity dan replay, clock rollback/timestamp manipulation, serta fencing authority compromise. Output mencakup attacker capability, impact, detection, mitigation, residual risk, dan acceptance matrix.

Tidak mengubah source/test code, SQLite journal v3, replay API v5, workflow produksi, transport nyata, recovery mutatif, main, V8, golden v4/v5, atau parser v4.

## 2. Trust boundary dan attacker capability

Batas kepercayaan yang harus dibedakan:
1. Local process boundary: data SQLite/file lokal. Structural checks tidak membuktikan file dibuat oleh aplikasi tepercaya.
2. Storage identity boundary: path bukan identitas kriptografis; file dapat diganti, disalin, dipindahkan, atau di-symlink.
3. Integrity/authenticity boundary: digest mendeteksi perubahan hanya jika expected digest berasal dari sumber tepercaya terpisah. Digest berdampingan dengan data dapat ditulis ulang bersama.
4. Remote observation boundary: remote status harus terikat ke target, request, waktu observasi, dan verifier. Journal state bukan bukti remote.
5. Time boundary: wall clock lokal dapat mundur/maju atau disetel; bukan otoritas freshness.
6. Fencing authority boundary: lease in-memory/owner token acak bukan durable monotonic authority.
7. Operator/credential boundary: kompromi proses, OS, token remote, atau signing key dapat mengalahkan kontrol dalam boundary yang sama.

Attacker capability yang dianalisis:
- A0: akses baca journal/log.
- A1: menulis/mengganti file journal lokal tanpa menguasai signing authority.
- A2: mengubah file dan digest/metadata yang disimpan berdampingan.
- A3: mengubah system clock atau timestamp lokal.
- A4: menguasai proses aplikasi atau akun OS yang menjalankannya.
- A5: mencuri/menyalahgunakan credential remote atau kunci signing/fencing.
- A6: menunda, mengulang, mengurutkan ulang, atau memalsukan respons pada jalur observasi yang tidak terautentikasi.

## 3. Temuan dari implementasi yang diperiksa

- recovery_event_v5.py memiliki canonical JSON deterministik, validasi metadata, timestamp UTC kanonis, dan replay sequence/state. Ini membantu determinisme dan validasi format, bukan signature/MAC.
- Event envelope tidak menyediakan cryptographic signature chain atau trusted external digest anchor yang membuktikan penerbitnya.
- SQLite journal v3 memvalidasi quick_check, foreign key, schema version, sequence, dan konsistensi metadata tertentu. Penulis yang dapat mengubah semua baris terkait masih dapat membuat database yang konsisten secara internal.
- journal_meta berada di database yang sama; schema_version di sana bukan trust anchor eksternal.
- ConcurrencyCoordinator menyimpan lease/owner/quarantine in-memory; tidak ada durable monotonic fencing authority.
- Dalam cakupan file yang diperiksa, tidak ditemukan bukti remote evidence ditandatangani atau diikat ke target/postcondition dengan trust anchor eksternal.
- Tidak ditemukan mekanisme anti-rollback durable untuk clock lokal maupun fencing generation.

Batas kesimpulan: temuan dibatasi pada file/simbol yang diperiksa; ini bukan klaim bahwa kontrol OS, backup, atau deployment eksternal tidak ada.

## 4. Threat matrix

| ID | Ancaman dan capability | Impact | Detection | Mitigation | Residual risk |
|---|---|---|---|---|---|
| TM-01 | A1/A2: row operation/event/resource diubah konsisten | Status operasi palsu; recovery salah; resource dianggap bebas | Quick check, FK, sequence, replay, cross-source compare, audit eksternal | Integrity anchor di luar DB; append-only/WORM backup; ACL; fail-closed | Admin/root yang menguasai anchor dapat memalsukan state |
| TM-02 | A2: event dan digest lokal dihitung ulang | Digest check tetap lolos | Bandingkan dengan signature/MAC dari anchor terpisah | Sign/MAC manifest dan checkpoints; kunci di keystore/HSM/remote signer | Kompromi key/signer menghasilkan bukti palsu valid |
| TM-03 | A1/A2: manifest diganti dan count/digest disesuaikan | Stream terpotong/ditukar tampak lengkap | Provenance, operation ID, count, sequence range, signed checkpoint | Manifest signed/MACed; ikat store identity, operation ID, revision, stream digest | Signature lama dapat direplay tanpa anti-rollback |
| TM-04 | A1: database path diganti dengan file lain/clone/backup lama | State valid internal tetapi bukan store yang diharapkan | Store identity mismatch, generation rollback | Store UUID diikat ke external anchor; OS identity hanya sinyal tambahan | Clone dapat menyalin UUID; perlu generation eksternal |
| TM-05 | A1/A2: database lama dipulihkan | Operasi unresolved hilang; generation mundur | Compare trusted monotonic checkpoint | External monotonic checkpoint; backup recovery protocol | Offline tanpa anchor tak dapat membuktikan freshness |
| TM-06 | A6: remote evidence palsu/diubah di jalur observasi | Remote state salah dinilai aman | TLS/server identity, target binding, request correlation | Respons API terautentikasi; simpan target, ref, object ID, waktu, verifier | Endpoint/credential/provider compromise tetap berisiko |
| TM-07 | A1/A2/A6: evidence dari repo/branch/operation lain dipakai ulang | False reconciliation lintas target | Validasi repository ID, ref, operation ID, postcondition, nonce | Evidence envelope signed/MACed dan target-bound | Provider mungkin tak mendukung nonce/snapshot immutable |
| TM-08 | A3: clock rollback/forward jump | Evidence stale tampak fresh; expiry keliru | Wall-clock anomaly; monotonic comparison dalam satu boot | Server-observed time, skew bound; UNKNOWN bila time authority tak ada | Monotonic clock reset saat reboot; server clock juga dapat salah |
| TM-09 | A3/A2: timestamp event dimodifikasi | Ordering/freshness menyesatkan | Canonical format/order checks, signed checkpoint | Timestamp ikut signed payload; sequence/revision sebagai ordering authority | Signer compromised dapat backdate |
| TM-10 | A4/A5: fencing issuer/validator dikompromi | Stale owner diterima; duplicate mutation | Independent audit, dual control, key rotation, monotonicity | Authority terpisah, least privilege, signed epochs, revocation, atomic validation | Full authority/host compromise dapat menerbitkan token sah palsu |
| TM-11 | A4: worker lama hidup setelah coordinator restart | Dua worker melakukan side effect | Process registry/heartbeat dan durable epoch check | Fencing check setiap boundary; serialization/quarantine | Remote API tanpa fencing tak menolak request yang sudah terkirim |
| TM-12 | A5: credential remote dicuri | Attacker mengubah remote state | Provider audit logs, access alerts | Least privilege, short-lived scoped token, rotation | Abuse dapat terjadi sebelum terdeteksi |
| TM-13 | A1/A2: file lock/ACL/backup dimanipulasi | Race, overwrite, rollback, bukti hilang | OS audit, file identity, backup checks | Restrict directory, atomic file handling, protected backups | Admin/root melewati ACL lokal |
| TM-14 | A0: journal/evidence dibaca | Kebocoran nama repo, branch, operation metadata | Access audit, data classification | Minimize secrets/PII, redact diagnostics, encrypt backups | Metadata dapat bocor dari memory/logs |
| TM-15 | A2/A4: verifier/binary diubah agar selalu valid | Semua kontrol lokal dilewati | Code signing, verified release, independent audit | Signed artifacts, protected update channel, separate verifier/authority | OS/admin compromise dapat mengganti binary/trust roots |

## 5. Digest, signature, dan store identity

- Canonical JSON memberi representasi deterministik, bukan authenticity.
- Digest mendeteksi corruption/perubahan jika digest tepercaya tidak ikut diubah. Jika data dan digest berada pada write boundary yang sama, A2 dapat menghitung ulang keduanya.
- Hash chain mendeteksi perubahan/penghapusan di tengah chain hanya bila head terakhir dipercaya dari luar. Tanpa external trusted head, attacker dapat membangun ulang seluruh chain.
- Hash tidak mencegah replay versi lama; diperlukan monotonic checkpoint/generation di luar store.
- Signature asimetris memisahkan signer dan verifier; MAC memerlukan shared secret. Kunci tidak boleh disimpan dalam journal yang dilindungi oleh signature itu sendiri.
- Signed payload harus mengikat store identity, schema, operation ID, sequence/count, manifest digest, stream head, revision/generation, purpose/domain separator, key ID, dan canonicalization version.
- Rotation, revocation, algorithm allowlist, key-loss recovery, dan signer authorization harus ditetapkan.
- Signature valid membuktikan payload disahkan key tertentu, bukan bahwa klaim benar secara faktual atau remote postcondition benar-benar terjadi.
- Path, filename, inode, SQLite application_id, atau store UUID dalam DB adalah identifier, bukan autentikator mandiri.
- Store UUID perlu diikat ke external enrollment record/anchor dan monotonic generation. Clone/restore perlu prosedur re-enrollment atau rollback validation.

## 6. Remote evidence authenticity dan freshness

Evidence minimum: canonical repository ID/account scope; ref/branch dan observed object/head SHA; operation ID dan expected pre/postcondition; provider/API endpoint identity; request/correlation ID; response status; observed_at dari remote bila ada; fetched_at lokal; verifier identity/version; payload digest; authentication metadata; freshness policy, max age, skew limit, dan anti-replay nonce bila didukung.

Aturan:
1. TLS melindungi kanal dan autentikasi endpoint sesuai trust store; bukan non-repudiation jangka panjang.
2. Evidence diverifikasi sebelum disimpan/diterima sebagai remote proof.
3. Evidence lintas repository/ref/operation tidak boleh dipakai ulang.
4. Evidence stale, timestamp tidak tepercaya, atau request binding tidak lengkap menjadi UNKNOWN.
5. Remote evidence membuktikan observasi pada satu waktu, bukan bahwa state tidak berubah setelahnya.
6. Credential tidak boleh disimpan dalam evidence, journal, atau diagnostic output.

## 7. Clock rollback dan temporal authority

- Wall clock lokal untuk diagnostik/perbandingan kasar, bukan satu-satunya sumber lease expiry atau freshness.
- Monotonic clock cocok untuk interval dalam satu boot/process domain, bukan perbandingan lintas reboot dan bukan anti-tamper terhadap kernel/binary compromise.
- Server timestamp perlu autentikasi sumber dan clock-skew policy.
- Sequence/revision durable mengatur urutan lokal; trusted external checkpoint diperlukan untuk anti-rollback.
- Jika trusted time tidak tersedia atau clock anomaly terdeteksi, freshness = UNKNOWN dan unresolved resources tetap quarantine.
- Jangan memperbaiki clock rollback dengan mengurutkan ulang event atau mengubah timestamp lama.

## 8. Fencing authority compromise

Model minimum: authority terpisah dari worker/coordinator UI; setiap resource scope memiliki epoch monotonik; token terikat pada authority ID, resource set, operation ID, owner, epoch, issue/expiry metadata, key ID, dan signature; validasi atomik dilakukan di mutation boundary; revocation/supersession dan key rotation dapat diaudit; stale epoch ditolak walau worker lama hidup.

Jika remote API tidak memahami fencing token, aplikasi tidak boleh mengklaim end-to-end fencing. Local gate hanya membatasi aplikasi sendiri; request yang sudah keluar mungkin tetap diproses provider. Authority compromise memerlukan fail-closed, key revocation/rotation, quarantine, dan independent reconciliation. Jangan auto-release berdasarkan lease expiry.

## 9. Precedence hasil audit

- Signature/MAC invalid, canonicalization/schema invalid, atau operation/store binding invalid → INVALID.
- Dua sumber valid bertentangan pada generation, identity, target, atau postcondition → CONFLICT.
- Trust anchor/signer/store metadata/required remote endpoint tidak dapat diakses → UNAVAILABLE.
- Timestamp tidak tepercaya, evidence stale, anti-rollback anchor tidak tersedia, atau fencing belum dapat diverifikasi → UNKNOWN.
- CONSISTENT_LOCAL hanya menyatakan konsistensi internal, bukan authenticity terhadap attacker yang dapat menulis database.
- REMOTE_VERIFIED hanya jika local snapshot, provenance/trust anchor, remote authenticity, target binding, freshness, dan policy semuanya lolos.
- Jika A4/A5 terindikasi, hasil yang bergantung pada komponen kompromi diturunkan ke UNKNOWN/INVALID; operasi terdampak tetap quarantine. Validator tidak boleh menjadi satu-satunya pihak yang menyatakan dirinya tepercaya.

## 10. Acceptance test matrix

| ID | Skenario | Hasil wajib | Larangan |
|---|---|---|---|
| TM-A01 | Satu byte event berubah tanpa digest update | Integrity mismatch | Terima sebagai trusted |
| TM-A02 | Event dan digest lokal diubah bersama | Digest lokal bukan authenticity | Klaim anti-tamper |
| TM-A03 | Signed manifest diubah tanpa key | Signature gagal → INVALID | Fallback ke digest |
| TM-A04 | Manifest operation ID berbeda | INVALID/CONFLICT | Mengganti expected ID |
| TM-A05 | Chain dipotong, signed checkpoint mengharuskan count lebih besar | Truncation terdeteksi | Anggap prefix lengkap |
| TM-A06 | Chain lama direplay dengan signature valid tetapi generation lebih rendah | Rollback → CONFLICT/INVALID | Terima karena signature valid |
| TM-A07 | Database diganti dengan file schema-valid | Store identity mismatch | Percaya path/filename |
| TM-A08 | Clone memiliki UUID sama tetapi generation lama | External anchor menolak rollback | Percaya UUID DB saja |
| TM-A09 | External trust anchor unavailable | UNKNOWN/UNAVAILABLE | REMOTE_VERIFIED |
| TM-A10 | Canonical JSON key order berbeda | Digest stabil sesuai canonicalization version | Encoding tak terdokumentasi |
| TM-A11 | Algorithm/key ID tidak diizinkan | INVALID | Downgrade otomatis |
| TM-A12 | Revoked key dipakai untuk evidence baru | INVALID | Abaikan revocation |
| TM-A13 | Evidence repository ID berbeda | CONFLICT/INVALID | Cross-target reconciliation |
| TM-A14 | Ref benar tetapi head SHA/postcondition tidak cocok | CONFLICT | Mark reconciled |
| TM-A15 | Response lama di-replay dengan request ID/nonce lama | Ditolak atau UNKNOWN | Anggap fresh |
| TM-A16 | Fetched_at baru tetapi observed_at lama | UNKNOWN stale | Gunakan fetched_at saja |
| TM-A17 | Local wall clock mundur | Anomaly; freshness tidak meningkat | Anggap evidence fresh |
| TM-A18 | Local wall clock maju jauh | Skew anomaly → UNKNOWN | Expire lease tanpa rekonsiliasi |
| TM-A19 | Monotonic clock reset setelah reboot | Tidak dibandingkan lintas boot | Simpulkan elapsed time lintas reboot |
| TM-A20 | Signed timestamp di-backdate oleh compromised signer | Signature bukan bukti waktu faktual | Anggap signed timestamp pasti benar |
| TM-A21 | Epoch 7 datang setelah epoch 8 diterbitkan | Epoch 7 ditolak di boundary | Stale worker mutasi |
| TM-A22 | Fencing authority unavailable | UNKNOWN/UNAVAILABLE; quarantine | Owner token dianggap cukup |
| TM-A23 | Authority key compromised/revoked | Fail-closed dan quarantine | Auto-release |
| TM-A24 | Worker lama hidup setelah coordinator restart | Boundary menolak stale epoch | Andalkan proses lokal |
| TM-A25 | Remote API tidak mendukung fencing token | Tidak ada klaim end-to-end fencing | Klaim provider menolak stale request |
| TM-A26 | Verifier binary gagal code-signing policy | INVALID/SAFE_MODE | Gunakan verifier tak tepercaya |
| TM-A27 | Journal details/diagnostics berisi credential | Security test gagal; redaction wajib | Tampilkan secret |
| TM-A28 | Audit diulang pada snapshot/policy sama | Deterministik dan read-only | Write journal, release lease, network mutation |

## 11. Prioritas mitigasi

P0 — sebelum klaim trust/remote verification:
1. Nyatakan attacker model dan trust roots.
2. Jangan menyebut digest lokal sebagai authenticity.
3. Bind operation ID, store identity, manifest, stream, revision, dan purpose ke signed/MACed checkpoint eksternal.
4. Terapkan anti-rollback generation di luar database.
5. Remote evidence harus target-bound, authenticated, postcondition-specific, dan fresh.
6. Trust authority unavailable/compromised harus fail-closed.

P1 — sebelum integrasi fencing:
1. Durable authority terpisah dari worker.
2. Monotonic epoch, revocation, dan key rotation.
3. Atomic validation di mutation boundary.
4. Dokumentasikan keterbatasan jika provider tidak mendukung fencing.

P2 — hardening operasional:
1. File ACL, protected backups, OS audit.
2. Signed application artifacts dan update channel.
3. Secret redaction, least privilege, scoped short-lived credentials.
4. Monitoring clock anomaly, signer misuse, store rollback, dan key revocation.

## 12. Kesimpulan CP112

**Status: threat model disusun; implementasi keamanan belum disetujui.**

Ancaman paling kritis: attacker dengan write access ke journal dapat mengubah data dan digest lokal bersama-sama; database dapat di-rollback/diganti; remote evidence dapat dipakai ulang lintas target; clock lokal dapat dimanipulasi; dan fencing in-memory tidak dapat menolak stale worker lintas restart. Kontrol yang berada dalam trust boundary yang sama tidak dapat melindungi dirinya dari attacker yang menguasai boundary tersebut.

Tidak ada source/test code berubah. Tidak ada tes/CI dijalankan. Tidak ada transport nyata, SQLite journal v3, replay API v5, workflow produksi, recovery mutatif, main, V8, golden v4/v5, parser v4, auto-retry, atau force-kill worker yang disentuh.