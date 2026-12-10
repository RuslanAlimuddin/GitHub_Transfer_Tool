# Audit Checkpoint 81 — Dispatcher disposal dan event-loop teardown

## Ruang lingkup
Audit meliputi disposal owner-thread dispatcher, callback pending/running, queue saturation, timeout race, repeated close, timer `root.after`, shutdown worker timeout, dan retry setelah event loop kembali melayani callback. Tidak ada GUI page baru, aksi recovery mutatif, atau GitHub transport nyata.

## Temuan dan perubahan

1. **Dispatcher disposal dikunci ke terminal lifecycle**
   - `RecoveryCenterApplication.dispose_owner_thread_dispatcher()` hanya mengizinkan disposal dari UI owner thread dan ketika aplikasi berada pada NEW (belum ada resource yang dibuka) atau CLOSED (cleanup sudah terminal).
   - Jalur CLOSED pada controller hanya tercapai setelah orchestrator berhasil menyelesaikan shutdown host; ApplicationHost tidak melaporkan STOPPED sebelum guard release sukses.
   - Dispatcher menolak close ketika callback masih RUNNING. Close berulang bersifat idempotent.
   - Setelah close, termasuk pemanggilan inline dari owner thread, dispatch ditolak; drain tidak menjalankan antrean yang tersisa.

2. **Pending, saturation, dan timeout**
   - Batas antrean tetap bounded; permintaan baru saat penuh ditolak tanpa menambah antrean.
   - Close membatalkan semua callback PENDING dan membangunkan worker penunggu dengan status cancellation.
   - Timeout sebelum callback mulai mengubah task menjadi CANCELLED. Jika callback sudah RUNNING, worker menunggu hasil terminal; callback tidak boleh dianggap batal ketika efek native mungkin sedang berlangsung.
   - Callback yang gagal tetap mengembalikan error generik kepada pemanggil, bukan detail internal ke UI.

3. **Root/event-loop teardown**
   - Bootstrap memanggil disposal sebelum membatalkan timer dan menghancurkan root.
   - Jika disposal gagal atau lifecycle belum terminal, root dipertahankan dan status menjadi CLOSE_BLOCKED; tidak ada klaim cleanup sukses.
   - Penutupan sebelum startup dijalankan aman karena belum ada host/resource aktif.
   - Timer bootstrap yang masih terdaftar dibatalkan pada jalur destroy terminal; cancellation yang terlambat/berlomba ditoleransi.

4. **Shutdown worker timeout dan retry**
   - Deadline shutdown yang habis ketika event loop tidak memproses callback owner-thread menghasilkan shutdown gagal/blocked. Guard tetap held, dispatcher tetap terbuka, dan root tidak dihancurkan.
   - Setelah event loop kembali dipompa, close ulang membuat deadline baru dan dapat menyelesaikan release pada owner thread.
   - Thread Python yang sedang blocking tidak dipaksa dihentikan. Timeout adalah batas fase shutdown, bukan jaminan thread dapat dibunuh; resource tetap ditahan sampai worker/host mencapai hasil aman.

## Regression tests
- Dispatcher: bounded queue saturation, close berulang, dispatch setelah close, pending cancellation, timeout sebelum drain, dan timeout ketika callback sudah RUNNING.
- Bootstrap: dispatcher tidak ditutup saat startup cleanup blocked; ditutup sesudah cleanup terminal; close sebelum startup; close berulang; root callback/destroy tetap pada owner thread.
- Event-loop stall: worker release timeout saat owner event loop sengaja tidak dipompa; guard/root/dispatcher dipertahankan; retry setelah event loop kembali aktif menyelesaikan shutdown.
- FakeRoot/headless tests memverifikasi urutan lifecycle, bukan native Windows kernel mutex atau perilaku Tk OS-level.

## Hasil CI
- Final Run [48618051816](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48618051816) SUCCESS pada tree yang sama dengan branch HEAD final.
- Ubuntu: 418 tests, 417 passed, 1 skipped; compileall sukses.
- Windows: 418/418 tests passed; compileall sukses.
- Ada dua percobaan awal yang gagal karena asumsi test keliru (owner-thread dispatch dieksekusi inline; drain setelah close mengembalikan 0). Test diperbaiki agar queue saturation diuji dari worker kedua dan drain tertutup dinilai tidak memproses task. Implementasi tidak memerlukan perubahan tambahan untuk kegagalan test tersebut.

## Batas dan tindak lanjut
- Belum ada uji manual pada aplikasi Tk nyata di Windows.
- Tidak ada force-kill worker; jika callback native telah dimulai, penyelesaiannya tetap harus terminal.
- Pastikan penggunaan produksi hanya menghancurkan root melalui jalur lifecycle ini; pemanggilan `root.destroy()` eksternal dapat memotong event loop di luar kontrol bootstrap.
