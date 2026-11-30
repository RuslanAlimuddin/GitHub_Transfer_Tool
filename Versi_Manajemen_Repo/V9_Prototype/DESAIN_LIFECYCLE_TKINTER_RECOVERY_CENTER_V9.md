# DESAIN LIFECYCLE TKINTER RECOVERY CENTER V9

Status: Checkpoint 43 — controller lifecycle terisolasi, belum terhubung ke shell Tkinter.

## 1. Sasaran

Menyediakan polling dan shutdown yang aman tanpa mengimpor Tkinter ke engine atau diagnostics service. Implementasi dapat diuji dengan fake scheduler, tanpa display server.

## 2. Komponen

File: `engine_v9/recovery_center_tk_controller.py`

- `TkSchedulerPort`: kontrak minimum `after(milliseconds, callback)` dan `after_cancel(token)`. Tk root dapat dipakai sebagai adapter tanpa engine bergantung pada Tkinter.
- `RecoveryCenterTkController`: mengelola token polling, generation halaman/skin, request ID terbaru, shutdown thread, dan bounded shutdown result queue.
- `RecoveryCenterControllerState`: RUNNING, CLOSING, CLOSE_BLOCKED, CLOSED.
- UI callback `on_result`, `on_shutdown_blocked`, dan `on_destroy` hanya dipanggil oleh main thread.
- Controller belum di-wire ke `GitHub_Transfer_Tool_V9_UI_Prototype.py`; composition root kelak menjadi pemilik controller dan orchestrator.

## 3. Polling

1. `request_refresh()` meminta request melalui RecoveryDiagnosticsPort dan menyimpan ID terbaru.
2. `start_polling()` menjadwalkan satu callback `after()`.
3. Callback main thread memanggil `poll_result()` non-blocking.
4. Hasil hanya diteruskan ke UI jika request ID dan generation halaman/skin masih terbaru.
5. Callback menjadwalkan ulang satu timer.
6. `cancel_polling()` membatalkan token pada main thread. Callback lama yang tetap terkirim oleh event loop memeriksa identitas token dan tidak boleh menghapus token timer yang lebih baru.

## 4. Shutdown

1. Controller mengubah state ke CLOSING.
2. Memanggil `RecoveryCenterShutdownOrchestrator.begin_shutdown()` secara sinkron. Ini hanya menutup admission coordinator; tidak melakukan join worker atau checkpoint.
3. Membatalkan diagnostics polling pada main thread.
4. Membuat satu `ShutdownDeadline` absolut.
5. Menjalankan orchestrator pada satu background thread. Worker hanya menulis satu hasil ke `Queue(maxsize=1)`; tidak menyentuh Tkinter.
6. Main thread memeriksa bounded result queue melalui timer shutdown yang terpisah.
7. Jika berhasil, state CLOSED dan `on_destroy()` dipanggil pada main thread.
8. Jika gagal/timeout, state CLOSE_BLOCKED, root tidak dihancurkan, pesan UI generik disampaikan, dan pengguna dapat mencoba ulang dengan deadline baru.

Orchestrator menghentikan diagnostics sebelum ApplicationHost. Jika diagnostics belum berhenti, host/journal/guard tidak ditutup. ApplicationHost menerima objek deadline absolut yang sama, bukan nilai sisa relatif.

## 5. Batas thread

| Operasi | Thread |
|---|---|
| root.after / after_cancel | Tk main thread |
| diagnostics.poll_result | Tk main thread |
| render / callback UI / root.destroy | Tk main thread |
| diagnostics snapshot | Diagnostics worker |
| orchestrator shutdown dan host shutdown | Shutdown worker |
| memasukkan hasil shutdown ke queue | Shutdown worker |
| membaca hasil shutdown queue | Tk main thread |

Tidak ada worker yang menyentuh widget, root, scheduler, atau callback UI.

## 6. Pengujian

File: `tests/test_recovery_center_tk_controller.py`

- Polling dan render callback hanya di main thread.
- Hasil lama ditolak setelah generation berubah.
- Timer dibatalkan dan callback stale tidak dapat menghapus timer baru.
- Shutdown membatalkan polling.
- Root hanya dihancurkan setelah orchestrator sukses.
- Timeout/error mempertahankan root dan memungkinkan retry dengan deadline baru.
- Admission ditutup sinkron di main thread sebelum shutdown worker mulai.
- Tidak ada polling diagnostics baru setelah closing.
- Panggilan UI controller dari thread lain ditolak.

Tidak ada display/Tk GUI yang dibuat oleh tes ini.

## 7. Batas implementasi

- Tidak ada perubahan pada `GitHub_Transfer_Tool_V9_UI_Prototype.py`.
- Belum ada Recovery Center page, widget, atau composition root final.
- Controller tidak mengimpor `tkinter`.
- UI page nantinya hanya menerima `RecoveryDiagnosticsPort/Client`, bukan host, coordinator, journal, service, atau orchestrator.
- Shutdown checkpoint/SQLite adalah operasi sinkron yang tidak dapat dipaksa berhenti di tengah panggilan; deadline diperiksa sebelum/antara fase dan guard tetap dipertahankan jika batas waktu terlewati.

