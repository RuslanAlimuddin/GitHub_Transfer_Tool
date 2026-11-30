# Engine V9 — Tahap A (fondasi kontrak dan test harness)

Status: fondasi lokal/mock. Belum memiliki GitHub client, penyimpanan konfigurasi, UI engine, atau operasi jaringan.

Jalankan dari folder `V9_Prototype`:

```bash
python -m unittest discover -s tests -v
python -m compileall -q engine_v9 tests
```

## Modul saat ini

- `engine_v9/contracts.py`: identitas repo, snapshot, path precondition, mutation plan, error/result, dan validasi snapshot.
- `engine_v9/validation.py`: validasi nama branch Git dan path repository portable untuk Windows/POSIX.
- `engine_v9/policies.py`: retry terbatas untuk GET/HEAD, rekonsiliasi untuk mutasi, dan perlindungan repository.
- `engine_v9/jobs.py`: lifecycle pekerjaan, progres monoton, pembatalan sebelum mutasi, dan fase CANCELLING ketika mutasi sudah berjalan.
- `engine_v9/transport.py`: Protocol transport dan scripted mock; tidak ada implementasi HTTP.
- `engine_v9/transfer.py`: kontrak transfer copy/move lintas dua repository, verifikasi tujuan, pemeriksaan ulang SHA sumber, dan hasil PARTIAL/UNCERTAIN.
- `tests/test_contracts.py`, `tests/test_safety_extensions.py`, `tests/test_transfer.py`: unit tests kontrak, policy, validasi, job, mock transport, dan transfer.

## Hasil pengujian lokal terbaru

- **38 unit test lulus, 0 gagal.**
- `python -m compileall -q engine_v9 tests` berhasil.
- Pengujian transfer mencakup snapshot sumber/tujuan basi, collision tujuan, SHA sumber berubah, tree truncated, verifikasi isi tujuan, copy-only, move sukses, delete gagal (PARTIAL), delete tidak pasti (UNCERTAIN), hasil delete tidak dikenal, dan perlindungan agar sumber/tujuan tidak dihapus otomatis saat belum aman.
- Uji ini dijalankan pada salinan kerja lokal yang direkonstruksi dari file branch yang diperiksa. Ini bukan integrasi GitHub atau uji GUI.

## Batas

- Mock transport hanya simulator deterministik; belum ada koneksi HTTP.
- `transfer.py` adalah kontrak/orchestrator hasil murni; belum menjalankan copy atau delete ke GitHub.
- Belum ada GitHubClient, ConfigStore, DownloadManager, JobManager/thread coordinator, atau integrasi UI.
- Belum seluruh 15 safety gate dilaksanakan.
- Tidak ada operasi GitHub nyata dan tidak ada file V8 yang diubah.

## Mock Workflow Adapter — Checkpoint 12

Modul baru:
- `engine_v9/workflow_adapter.py`: `MockTransferBackend` dan `MockTransferWorkflowAdapter`.
- `tests/test_workflow_adapter.py`: 10 tes urutan workflow.

Urutan move yang diwajibkan:
1. Preflight snapshot/sha/collision.
2. Copy ke tujuan.
3. Verifikasi blob tujuan.
4. Refresh snapshot dan SHA sumber.
5. Verifikasi ulang bahwa SHA sumber masih sama.
6. Delete sumber dengan `expected_head_sha` dari snapshot hasil refresh.

Pengamanan:
- Adapter hanya menerima `MockTransferBackend`; tidak ada HTTP, GitHub SDK, token, atau koneksi jaringan.
- Conflict berhenti sebelum copy.
- Copy gagal atau verifikasi tujuan gagal tidak melanjutkan ke refresh/delete.
- Perubahan SHA sumber setelah copy mencegah delete.
- Delete failure menjadi PARTIAL; delete uncertain menjadi UNCERTAIN; keduanya tidak diulang.
- Tujuan tidak dihapus otomatis saat delete sumber gagal.
- Satu instance adapter hanya menjalankan satu workflow.

Hasil uji khusus adapter di harness lokal terisolasi: 10/10 lulus dan compileall berhasil. Regresi gabungan terhadap seluruh file branch harus dijalankan kembali pada salinan kerja lengkap sebelum hasil ini dianggap sebagai kelulusan suite V9 keseluruhan.

Belum ada operasi GitHub nyata.

## Portable path and multi-file checks — Checkpoint 13

Path collision guard:
- Normalize Unicode to NFC, then casefold for conservative cross-filesystem collision detection.
- Reject case-insensitive/Unicode-equivalent source paths and destination paths.
- Reject file-vs-folder prefix collisions such as `archive` and `archive/item.txt`.

Multi-file workflow tests cover all-item destination verification, one destination mismatch blocking the entire delete phase, and one changed source SHA blocking the entire delete phase.

A read-only GitHub Actions workflow was added at `.github/workflows/v9-engine-tests.yml`. It compiles the V9 engine and runs unittest discovery on pushes to `v9-engine-foundation` and relevant pull requests. Expected suite size: 56 tests. No passing full-suite result is recorded yet; wait for an actual CI run or run locally.


### CI result — Checkpoint 13
GitHub Actions run `46357361704`: compileall passed; unittest passed **56/56** on Ubuntu/Python 3.11. This validates the current V9 unit/mock suite, not real GitHub API behavior or Windows/macOS filesystem behavior.


## Job lifecycle and cancellation — Checkpoint 14

The mock workflow adapter now accepts an optional JobLifecycle (job ID must match the transfer operation ID), updates progress, and supports deterministic cancellation injection at workflow boundaries.

Cancellation policy:
- Before copy: safely CANCELLED with no mutation.
- After copy starts: transition to CANCELLING; complete verification/reconciliation for the in-flight stage.
- Move cancellation before delete: PARTIAL, preserving source and verified destination.
- Cancellation after delete begins: final state follows the known delete outcome (SUCCESS/PARTIAL/UNCERTAIN).
- Late cancellation after a verified copy-only operation does not falsely report CANCELLED.

CI run 46357501688 passed compileall and **63/63 tests** on Ubuntu/Python 3.11. No real GitHub API, HTTP transport, or token is present.


## Exception and timeout reconciliation — Checkpoint 15

The mock backend can inject timeout exceptions before/after copy, during destination verification, source refresh, and before/after delete. The adapter maps these to safe terminal job states:
- Copy uncertainty: UNCERTAIN, reconcile destination before retry.
- Destination verification failure: PARTIAL, retain source.
- Source refresh failure: PARTIAL, do not delete.
- Delete uncertainty: UNCERTAIN, reconcile source before any retry.

CI run 46357610113 passed compileall and **69/69 tests** on Ubuntu/Python 3.11. These are deterministic in-memory simulations, not real HTTP/network tests.
