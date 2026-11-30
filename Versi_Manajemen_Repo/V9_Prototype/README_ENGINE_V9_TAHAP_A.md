# Engine V9 — Tahap A (fondasi kontrak dan test harness)

Status: fondasi lokal/mock. Belum memiliki GitHub client, penyimpanan konfigurasi, UI engine, atau operasi jaringan.

Jalankan dari folder `V9_Prototype`:

```bash
python -m unittest discover -s tests -v
```

## Modul saat ini

- `engine_v9/contracts.py`: identitas repo, snapshot, path precondition, mutation plan, error/result, dan validasi snapshot.
- `engine_v9/validation.py`: validasi nama branch menurut aturan ref Git serta path repository portable untuk Windows/POSIX.
- `engine_v9/policies.py`: retry terbatas untuk GET/HEAD, rekonsiliasi untuk mutasi, dan perlindungan repository.
- `engine_v9/jobs.py`: lifecycle pekerjaan, progres monoton, pembatalan sebelum mutasi, dan fase CANCELLING saat mutasi sudah berjalan. Worker wajib menunggu hasil/rekonsiliasi sebelum menutup job sebagai SUCCESS, PARTIAL, atau UNCERTAIN.
- `engine_v9/transport.py`: Protocol transport dan scripted mock; tidak ada implementasi HTTP.
- `tests/test_contracts.py` dan `tests/test_safety_extensions.py`: unit tests kontrak, policy, validasi, job, dan mock transport.

## Hasil pengujian lokal

- 25 unit test lulus, 0 gagal.
- Cakupan tambahan membuktikan POST timeout/503 tidak diulang buta; GET timeout dapat retry terbatas; pembatalan sebelum mutasi aman; pembatalan setelah mutasi menjadi uncertain; hasil partial/uncertain dapat direpresentasikan; validasi path/branch menolak contoh tidak aman, termasuk karakter kontrol.
- Uji ini dijalankan pada salinan kerja lokal dari source branch. Ini bukan integrasi GitHub atau uji GUI.

## Batas

- Mock transport hanya simulator deterministik; belum ada koneksi HTTP.
- Belum ada GitHubClient, ConfigStore, DownloadManager, shutdown coordinator, atau integrasi UI.
- Belum seluruh 15 tes keselamatan kontrak dilaksanakan.
- Tidak ada operasi GitHub nyata dan tidak ada file V8 yang diubah.
