# Checkpoint 107 — Operation Isolation, Prefix/Truncation, dan Resource Lifecycle

## Ringkasan

CP107 selesai pada branch `v9-engine-foundation`. Audit menemukan bahwa replay v5 telah memiliki batas satu `operation_id` per stream, key idempotency unik per pemanggilan replay, batas jumlah event/bytes, dan parameter `expected_event_count`. CP107 menambahkan tes regresi untuk membuktikan kontrak tersebut, menguji lease yang sama di beberapa mutation boundary, serta memperketat bukti terminal-resource lifecycle.

Tidak ada perubahan source produksi/engine pada CP107; perubahan hanya pada tes dan dokumentasi. Kesimpulan audit: aturan replay yang ada memadai untuk batas lokal per stream. Belum ada jaminan global lintas stream/proses karena tidak ada registry durable.

## Cakupan

- Branch: `v9-engine-foundation`.
- Source diperiksa: `engine_v9/recovery_event_v5.py` (tidak diubah).
- Tes diperbarui: `tests/test_recovery_event_v5.py`.
- Test commit: `ff2fb9d28cf498badd8c41c9969f64fe50c254cf`.
- CI Run: [48706872965](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48706872965).
- CI commit: `ff2fb9d28cf498badd8c41c9969f64fe50c254cf`.

## Matriks temuan

| Area | Aturan aktual | Tes CP107 | Kesimpulan |
|---|---|---|---|
| Operation isolation dalam satu stream | Replay mengunci operation_id dari event pertama dan menolak perubahan pada event berikutnya. | `test_operation_id_cannot_change_inside_one_stream` | LULUS; satu stream = satu operasi |
| Idempotency key antar operasi | `seen_keys` dibuat lokal per pemanggilan replay. Key sama pada dua stream terpisah tidak bertabrakan. | `test_same_idempotency_key_is_allowed_in_distinct_operation_streams` | Diterima sebagai scope lokal, bukan global |
| Lease multi-stage | Lease ID dari `lease_acquired` tetap diingat; setiap mutation_boundary harus menggunakan ID yang sama. | `test_one_lease_identity_is_preserved_across_multiple_mutation_stages` | LULUS; tidak ada renewal/replacement event |
| Prefix nonterminal | Prefix dengan urutan dan transisi valid dapat direplay jika tidak ada manifest jumlah event. | `test_nonterminal_prefix_is_valid_without_manifest_but_truncation_with_manifest_fails` | Diterima; bukan bukti stream lengkap |
| Truncation dengan manifest | Jumlah event aktual harus sama dengan `expected_event_count`. | Tes prefix 3 event dengan manifest 4 event | Ditolak fail-closed |
| Terminal operation/resource | Terminal SUCCEEDED/FAILED/CANCELLED/PARTIAL pasca-mutasi memerlukan remote known dan semua resource reconciled. | `test_terminal_operation_outcomes_require_all_resources_reconciled` | LULUS; quarantined resource tidak boleh tersisa |
| Terminal reconciliation/resource | RECONCILED memerlukan semua resource reconciled. | `test_reconciliation_terminal_requires_every_resource_reconciled` | LULUS; partial resource reconciliation ditolak |
| Resource identity | Identitas repository/branch/role harus stabil di seluruh snapshot. | Existing identity transition tests | Tidak diubah |

## Matriks perilaku stream

| Kondisi | Tanpa expected_event_count | Dengan expected_event_count | Interpretasi |
|---|---|---|---|
| Stream lengkap, 4 event, terminal | Diterima | Diterima jika expected=4 | Lengkap menurut input |
| Prefix 3 event, state MUTATION_STARTED | Diterima | Ditolak jika expected=4 | Prefix valid tidak sama dengan kelengkapan |
| Prefix 3 event, expected=3 | Diterima | Diterima | Hanya membuktikan cocok dengan manifest caller |
| Iterator melempar exception sebelum EOF | Ditolak | Ditolak | Truncated/error fail-closed |
| Dua operation_id dalam satu stream | Ditolak | Ditolak | Batas isolasi operasi |
| Key sama di dua stream replay terpisah | Diterima per stream | Diterima per stream | Tidak ada uniqueness global |

Catatan: `expected_event_count` hanya berguna jika manifest berasal dari sumber yang dipercaya dan konsisten dengan penyimpanan. Replay tidak dapat membuktikan kebenaran manifest itu sendiri.

## Batas desain dan risiko tersisa

1. **Idempotency global belum tersedia.** Dua operasi dapat memakai key yang sama di dua pemanggilan replay terpisah. Ini bukan bug dalam kontrak lokal; global uniqueness memerlukan durable adapter dengan atomic uniqueness constraint, transaction boundary, retention policy, dan strategi crash recovery.
2. **Replay tidak tahu operation identity yang diharapkan caller.** Ia memastikan semua event satu stream memiliki ID sama, tetapi tidak membandingkan dengan expected operation_id eksternal karena API tidak menerima parameter tersebut.
3. **Prefix valid tidak dapat dibedakan dari stream lengkap tanpa manifest.** EOF normal bukan bukti truncation. Ini harus ditangani lapisan penyimpanan/manifest, bukan ditebak oleh replay.
4. **Lease renewal belum ada.** Satu lease ID dipertahankan untuk semua mutation boundary. Jika renewal/replacement kelak diperlukan, kontrak event eksplisit baru dan aturan transisi harus dirancang; jangan diam-diam mengganti ID.
5. **Terminal resource state diverifikasi dalam replay, bukan efek remote.** State `reconciled` adalah klaim journal; tidak membuktikan remote GitHub benar-benar telah diverifikasi kecuali lapisan rekonsiliasi sebelumnya dapat membuktikannya.
6. **Tidak ada durable idempotency ledger atau multi-stream coordinator.** Belum ada transaksi lintas stream dan belum ada deduplikasi lintas proses.

## CI dan bukti

CI Run [48706872965](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48706872965) pada commit `ff2fb9d28cf498badd8c41c9969f64fe50c254cf` **SUCCESS**:
- Ubuntu: `python -m compileall -q engine_v9 tests` sukses; 563 tests; 2 skipped; log `OK (skipped=2)`.
- Windows: compileall sukses; 563 tests; 0 skipped; log `OK`.
- Kedua job status completed/conclusion success; log jumlah tes diperiksa.

## Keputusan integrasi

**Belum disetujui untuk integrasi.** CP107 hanya menambah bukti tes dan dokumentasi. Source v5 tidak berubah. Golden v4/v5, parser v4, SQLite journal v3, workflow produksi, main, V8, transport GitHub nyata, recovery mutatif, dan worker force-kill tidak disentuh. Replay tetap read-only.

## Checkpoint 108 — agenda berikutnya

1. Audit caller contract: apakah caller selalu punya operation_id dan manifest expected_event_count yang dapat dipercaya; desain expected_operation_id sebagai opsi API tanpa mengubah replay existing behavior sebelum keputusan.
2. Audit durable idempotency design secara konseptual: scope key (global/account/repository/operation), atomicity, retention, crash/retry, collision handling, tanpa implementasi adapter.
3. Audit snapshot provenance: state `reconciled` harus memiliki bukti remote verification dari lapisan caller; bedakan journal claim vs externally verified fact.
4. Uji kombinasi event stream yang valid tetapi berakhir nonterminal dan jelaskan lifecycle pending/resumable vs abandoned/expired; jangan menganggap EOF sebagai final.
5. Pertahankan read-only replay dan semua batas integrasi.

Kalimat pemanggil berikutnya:

**“Lanjutkan proyek GitHub Transfer Tool V9 dari Checkpoint 107 pada branch v9-engine-foundation. Audit caller contract dan provenance: expected_operation_id/expected_event_count dari manifest, durable idempotency design secara konseptual (tanpa implementasi), bukti remote verification sebelum resource berstatus reconciled, serta lifecycle stream nonterminal yang dapat dilanjutkan vs abandoned/expired. Pertahankan replay read-only, golden v4/v5, parser v4 tidak diubah. Jangan ubah SQLite journal v3, workflow produksi, main, V8, transport GitHub nyata, recovery mutatif, atau force-kill worker.”**
