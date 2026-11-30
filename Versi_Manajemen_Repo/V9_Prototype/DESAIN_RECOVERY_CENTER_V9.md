# DESAIN RECOVERY CENTER V9 — READ-ONLY

Status: kontrak presentasi Checkpoint 37  
Versi kontrak presentasi: 1  
Sumber data: `RecoveryDiagnostics(host).snapshot()`  
Status integrasi GUI: belum diintegrasikan; dokumen dan view-model saja.

## 1. Tujuan

Recovery Center membantu pengguna memahami kondisi operasi yang belum selesai, status SAFE_MODE, journal, dan resource yang dikarantina. Halaman ini bersifat informatif. Ia bukan panel untuk memperbaiki atau melanjutkan operasi.

Prinsip utama:
- Utamakan keselamatan data daripada kemudahan melanjutkan.
- Jelaskan status dengan bahasa Indonesia sederhana.
- Tampilkan hanya field dari kontrak diagnostik yang diizinkan.
- Jangan menyimpulkan bahwa operasi berhasil hanya karena respons remote tidak tersedia.
- Jangan melakukan aksi otomatis atau remote operation.

## 2. Susunan tampilan yang direncanakan

Urutan komponen dari atas ke bawah:

1. **Status aplikasi** — label host lifecycle: Belum dijalankan, Sedang memulai, Siap, Sedang berhenti, Sudah berhenti, atau Gagal.
2. **Peringatan kritis** — tampilkan banner SAFE_MODE dan/atau journal tidak tersedia. Banner kritis harus lebih menonjol daripada ringkasan biasa.
3. **Status journal** — Tersedia dan dapat dibaca / Belum terhubung / Tidak tersedia atau gagal dibaca.
4. **Ringkasan operasi** — jumlah operasi yang membutuhkan peninjauan atau pesan kosong jika tidak ada unresolved operation.
5. **Daftar operasi** — operation ID, state, tahap terakhir, hasil remote, repository/branch terkait, dan petunjuk tindakan manual.
6. **Daftar resource karantina** — repository key, branch, dan label status.
7. **Panduan keselamatan** — teks footer yang menjelaskan hal yang tidak boleh dilakukan sampai recovery diperiksa.

Tampilan operasi dapat berupa kartu atau baris tabel. Operation ID boleh disalin pada UI masa depan, tetapi jangan menambahkan tombol aksi yang mengubah status operasi.

## 3. Pemetaan status

### Host
| Kode | Label |
|---|---|
| new | Belum dijalankan |
| starting | Sedang memulai |
| ready | Siap |
| stopping | Sedang berhenti |
| stopped | Sudah berhenti |
| failed | Gagal memulai atau menjalankan |

### Operasi
| Kode | Label |
|---|---|
| PENDING | Menunggu |
| LEASED | Resource sedang dikunci |
| MUTATION_STARTED | Perubahan mungkin sudah dimulai |
| PARTIAL | Selesai sebagian |
| UNCERTAIN | Hasil belum pasti |
| QUARANTINED | Dikarantina |
| SUCCEEDED | Berhasil |
| FAILED | Gagal |
| CANCELLED | Dibatalkan |
| RECONCILED | Sudah direkonsiliasi |
| kode lain | Status tidak dikenali |

### Tahap
| Kode | Label |
|---|---|
| lease | Penguncian resource |
| preflight | Pemeriksaan awal |
| copy | Penyalinan |
| destination_verification | Verifikasi tujuan |
| source_refresh | Pemeriksaan ulang sumber |
| delete | Penghapusan sumber |
| shutdown | Penutupan aplikasi |
| kode lain | Tahap tidak diketahui |

### Hasil remote
| Kode | Label dan aturan |
|---|---|
| not_started | Belum dimulai |
| known | Hasil tercatat; tetap periksa status operasi |
| unknown | Hasil di GitHub belum diketahui; **JANGAN ulangi operasi secara otomatis** |
| kode lain | Hasil remote tidak dikenali; pemeriksaan manual, tanpa retry otomatis |

## 4. Banner keselamatan

### SAFE_MODE aktif
Judul: **SAFE_MODE aktif**  
Pesan: Aplikasi sedang memblokir pekerjaan baru demi keselamatan data. Jangan mencoba melewati pengamanan ini.

### Journal tidak tersedia
Judul: **Catatan recovery tidak dapat dibaca**  
Pesan: Status operasi belum dapat dipastikan karena journal tidak tersedia atau rusak. Jangan aktifkan perubahan.

Jika kedua kondisi terjadi bersamaan, tampilkan kedua banner. SAFE_MODE tetap menjadi prioritas panduan footer.

## 5. Tindakan manual yang boleh dijelaskan

Teks petunjuk bukan tombol dan tidak memanggil fungsi engine.

| Kode | Judul | Panduan |
|---|---|---|
| STOP_MUTATIONS_AND_INSPECT_RECOVERY | Hentikan perubahan | Jangan mulai transfer atau perubahan baru. Periksa setiap operasi recovery secara manual. |
| KEEP_MUTATIONS_DISABLED_AND_REPAIR_JOURNAL | Journal perlu diperiksa | Jangan aktifkan perubahan. Minta pemeriksaan journal dan pemulihan database melalui prosedur terpisah. |
| MANUAL_RECONCILIATION_REQUIRED | Perlu pemeriksaan manual | Bandingkan keadaan sumber dan tujuan secara manual sebelum memutuskan langkah berikutnya. |
| REVIEW_BEFORE_RESUMING | Tinjau sebelum melanjutkan | Pastikan status operasi dan resource sudah dipahami sebelum pekerjaan baru dipertimbangkan. |
| APPLICATION_NOT_READY | Aplikasi belum siap | Tunggu sampai proses startup atau shutdown selesai dan status aplikasi diperiksa kembali. |
| NO_RECOVERY_ACTION_REQUIRED | Tidak ada tindakan recovery | Tidak ditemukan operasi recovery yang memerlukan penanganan. |

Kode yang tidak dikenal harus menghasilkan panduan generik untuk tidak melakukan perubahan otomatis.

## 6. Kontrak data presentasi

Modul: `engine_v9/recovery_center_presentation.py`

Entry point:
```python
view = build_recovery_center_view(diagnostics_report)
```

Hasil immutable:
- `RecoveryCenterView`
- `RecoveryCenterBanner`
- `RecoveryCenterOperation`
- `RecoveryCenterResource`

Kontrak menandai `read_only=True` dan `available_actions=()`. Tidak ada callback, command handler, transport, Tkinter dependency, atau objek host/coordinator/journal pada view-model.

## 7. Larangan eksplisit

Tidak boleh ada:
- Retry / jalankan ulang.
- Reconciliation otomatis.
- Release atau clear quarantine.
- Hapus/ubah recovery record.
- Restore backup langsung dari halaman ini.
- Force shutdown atau melepas instance guard.
- GitHub API, HTTP request, token, atau credential.
- Menampilkan raw exception, traceback, event details, file contents, plan fingerprint, atau path lokal.

Tindakan recovery manual yang lebih jauh harus dirancang sebagai checkpoint terpisah, dengan prosedur backup, verifikasi sumber/tujuan, otorisasi pengguna, audit log, dan pengujian fault-injection.

## 8. Pengujian Checkpoint 37

`tests/test_recovery_center_presentation.py` memeriksa:
- SAFE_MODE dan journal corrupt menghasilkan banner kritis.
- Remote outcome unknown menampilkan larangan retry otomatis.
- LEASED, MUTATION_STARTED, QUARANTINED, serta tahap operasi dipetakan ke label Indonesia.
- Host belum siap dan kondisi daftar kosong memiliki pesan yang jelas.
- Kode tidak dikenal gagal-tertutup ke teks generik.
- View-model tidak menyediakan tindakan interaktif.
- Input selain `RecoveryDiagnosticReport` ditolak.

Uji GUI manual belum dilakukan karena modul ini belum dihubungkan ke desktop UI.

## 9. Langkah berikutnya

Checkpoint 38 yang disarankan: audit kesiapan integrasi Recovery Center ke shell Tkinter V9 sebagai halaman informatif saja. Sebelum integrasi, tinjau kembali kontrak skin manager dan navigasi semua skin. Jangan tambahkan kontrol pemulihan atau hubungkan UI ke operasi GitHub nyata.
