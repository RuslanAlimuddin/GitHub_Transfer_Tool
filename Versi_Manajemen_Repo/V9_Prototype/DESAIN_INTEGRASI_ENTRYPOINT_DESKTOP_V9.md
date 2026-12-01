# DESAIN INTEGRASI ENTRYPOINT DESKTOP V9

Status: Checkpoint 47 — entrypoint telah dihubungkan ke async bootstrap; smoke tests headless. Uji GUI/display Windows masih belum dilakukan.

## 1. Susunan kepemilikan

File entrypoint: `GitHub_Transfer_Tool_V9_UI_Prototype.py`.

Fungsi `run_desktop()` menjadi satu-satunya tempat yang:
1. memanggil `tk.Tk()` tepat satu kali;
2. memanggil `launch_desktop(root)` tepat satu kali;
3. memanggil `root.mainloop()` tepat satu kali.

Fungsi `launch_desktop(root)` mengurutkan:
1. `TransferToolPrototype(root)` — membangun shell UI pada main thread;
2. `TkinterRootLifecycleAdapter(root)` — membungkus root yang sama;
3. `create_default_v9_application(adapter)` — membangun ApplicationHost/composition tanpa membuka DB;
4. mengubah status bar menjadi "Menyiapkan recovery lokal V9...";
5. membangun `AsyncDesktopBootstrap` dengan callback status;
6. `bootstrap.start()` — memasang WM_DELETE_WINDOW, lalu menjadwalkan startup dengan `after(0)`.

Urutan penting: shell dibangun sebelum startup worker. Handler penutupan terpasang sebelum worker startup diluncurkan. Setelah itu satu mainloop berjalan.

## 2. Status UI

Status bar shell yang sudah ada dipakai untuk feedback:
- Menyiapkan recovery lokal V9...
- Siap — recovery lokal V9 selesai. Mode GitHub masih nonaktif.
- Pesan blocked generik dari bootstrap ketika cleanup tidak aman.

Tidak ada raw exception, path lokal, isi journal, token, atau data internal yang ditampilkan. Tidak dibuat dialog baru yang dapat mengganggu proses recovery.

## 3. Batas thread

Main thread:
- membuat root dan shell;
- menerapkan skin/halaman;
- memasang WM_DELETE_WINDOW;
- menjalankan after/after_cancel;
- memasang controller diagnostics setelah core startup sukses;
- mengubah status bar;
- menghancurkan root.

Bootstrap worker:
- `RecoveryCenterApplication.start(defer_ui=True)`;
- host/journal recovery dan startup service;
- partial startup cleanup dan retry.

Host callbacks default `ui_start/worker_start/ui_stop/worker_stop` tetap no-op pada composition desktop prototipe. Callback engine yang kelak diinjeksikan tidak boleh menyentuh Tk widget. Tidak ada GitHub transport.

## 4. Skin/page rebuild

Tidak ada root baru ketika:
- `apply_skin()` mengganti skin;
- `toggle_theme()` mengganti gelap/terang;
- `show_page()` membuka halaman.

Shell lama dibangun ulang pada root yang sama; halaman aktif dipulihkan sesuai kebijakan yang sudah ada. Controller lifecycle tetap dimiliki root/composition dan tidak ikut dihancurkan ketika shell direbuild.

Tes memverifikasi:
- apply_skin mempertahankan halaman dan memanggil rebuild style → shell → halaman;
- toggle_theme mempertahankan skin/halaman dan memanggil urutan rebuild yang sama;
- skin ID tidak dikenal tidak menyebabkan rebuild;
- entrypoint memakai satu root, satu shell factory, satu close handler, satu after(0), dan satu mainloop.

## 5. Smoke harness

File: `tests/test_desktop_entrypoint.py`.

Fake root memverifikasi urutan:
`root_created → shell_created → status → application_created → close_handler_installed → after_0 → mainloop`.

Tes tidak membuat display Tk sungguhan. Perilaku thread/lifecycle worker diuji terpisah di `tests/test_desktop_bootstrap.py`, sedangkan root adapter diuji di `tests/test_tkinter_root_adapter.py`.

## 6. Batas checkpoint

- Recovery Center page belum dibuat.
- Tidak ada GitHub API, HTTP transport, credential, atau remote mutation.
- Tidak ada V8 implementation yang diubah.
- Tidak ada merge ke main.
- Uji visual GUI Windows dan skin/page rebuild pada display sungguhan masih menunggu manual smoke test setelah build lokal tersedia.

## 7. Langkah berikutnya — Checkpoint 48

Audit startup UX dan operability tanpa memperluas fitur:
1. Uji jalur Windows desktop nyata jika tersedia; jangan mengklaim GUI teruji hanya dari fake root.
2. Audit failure startup: LOCALAPPDATA tidak ada, journal rusak, single-instance conflict, diagnostics failure.
3. Pastikan close retry dari STARTUP_BLOCKED/CLOSE_BLOCKED tetap dapat dipakai dan status bar tidak stale.
4. Tambahkan regression tests pada setiap temuan.
5. Belum membuat Recovery Center page atau GitHub transport nyata.
