# Engine V9 — Tahap A (fondasi kontrak dan test harness)

Status: prototipe lokal untuk unit test. Belum memiliki GitHub client, penyimpanan konfigurasi, UI, atau operasi jaringan.

Jalankan dari folder ini:

```bash
python -m unittest discover -s tests -v
```

Tes saat ini menguji snapshot basi, path SHA, collision tujuan, tree truncated, path belum diverifikasi, identitas repository, protection policy, dan keputusan retry. Ini belum membuktikan integrasi API GitHub atau keseluruhan 15 tes keselamatan pada spesifikasi.
