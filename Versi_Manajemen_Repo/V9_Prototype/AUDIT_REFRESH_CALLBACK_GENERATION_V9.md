# Audit Refresh State, Callback, dan Generation — V9 Checkpoint 66

## Tujuan dan batas

Audit memeriksa state refresh controller, callback consumer, view generation, dan interaksi polling. Tidak membuat GUI page baru, tidak menambah aksi recovery mutatif, tidak mengaktifkan GitHub transport nyata, tidak mengubah V8, dan tidak menggabungkan branch ke `main`.

## Temuan

1. **Callback failure dapat memutus polling.** Sebelumnya `_on_result` dipanggil langsung dari poll path. Exception consumer dapat keluar sebelum `_schedule_poll()`, menghentikan polling. Kini callback dipanggil melalui `_notify_result`; exception normal ditahan tanpa menyalin teks exception ke UI.
2. **Status keberhasilan harus mencerminkan penerimaan consumer.** `LOADED` ditetapkan sebelum callback, tetapi last-good snapshot kini hanya diperbarui setelah callback selesai tanpa exception. Jika callback gagal, state menjadi `ERROR`; hasil baru tidak dianggap berhasil dikonsumsi.
3. **Error callback juga harus terisolasi.** Jalur error/stale menggunakan helper callback yang sama. Bila consumer gagal menerima pesan stale/error, controller tetap berada di `ERROR` dan timer polling berikutnya tetap dibuat.
4. **Poll port failure.** Exception dari `poll_result()` kini mengubah state ke `ERROR`, tidak meneruskan detail exception, dan menjadwalkan poll berikutnya.
5. **Generation invalidation.** Sebelumnya poll callback dari generation lama bisa mengambil dan membuang hasil antrean sebelum memeriksa generation. Kini generation diverifikasi sebelum membaca queue. Callback lama hanya menjadwalkan ulang polling; hasil tetap berada di queue untuk callback generation aktif.
6. **Refresh state saat hasil belum tersedia.** Jika queue kosong dan tidak ada exception, state tidak diubah; status tetap mencerminkan request yang sedang menunggu, misalnya `LOADING`.

## Perubahan

- Tambah pemeriksaan generation sebelum `poll_result()`.
- Tambah containment helper `_notify_result()` untuk kegagalan callback tanpa membocorkan exception detail.
- Last-good result diperbarui hanya setelah callback sukses.
- Poll-port exception menghasilkan state ERROR dan polling tetap berlanjut.
- Tambah regression tests untuk callback gagal pada jalur sukses/error, generation invalidation dengan hasil tetap di queue, dan poll-port exception.

## Verifikasi

- CI final Run [48570053000](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48570053000) **SUCCESS**.
- Ubuntu: 358 tests, 357 passed, 1 skipped; compileall sukses.
- Windows: 358 tests passed; compileall sukses.
- CI pertama pada perubahan test generation invalidation gagal karena fake scheduler masih menyimpan callback yang sudah disimulasikan sebagai dispatched. Test harness diperbaiki dengan mengeluarkan token lama dari callbacks aktif sebelum memanggil callback; CI final lulus di kedua OS.

## Commit

- Controller: `c9798a364033b090f468055582cc5d832b2b28d1`.
- Regression tests: `6d33d4adb65d0b7576faf535fc6941c9c294c376`.
- Test harness correction: `4544f27603d5fd2411ee979ed8cf849964c38792`.

## Kesimpulan

Callback consumer dan polling kini terisolasi: exception consumer tidak mematikan polling, detail privat tidak diteruskan, dan generation lama tidak dapat mengonsumsi hasil queue. State LOADED dan last-good snapshot hanya mencerminkan hasil yang callback-nya berhasil diselesaikan. Seluruh jalur tetap read-only.
