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