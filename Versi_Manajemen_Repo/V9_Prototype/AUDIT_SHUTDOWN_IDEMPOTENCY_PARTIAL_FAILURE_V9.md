# Audit Idempotency dan Partial Failure Shutdown V9

## Checkpoint 74 — admission closure, retry, dan retensi guard

### Temuan dan perubahan
1. Orchestrator sebelumnya menutup host lalu diagnostics secara berurutan tanpa menangani kegagalan di salah satu batas. Jika penutupan host melempar exception, diagnostics tidak mendapat instruksi stop. Kini kedua penutupan admission dicoba secara independen; kegagalan salah satu tidak mencegah upaya terhadap yang lain. Orchestrator tetap melempar error generik jika salah satu fase gagal, sehingga caller tidak menganggap close berhasil.
2. Ditemukan bahwa hanya menutup coordinator belum cukup untuk menolak pekerjaan baru jika coordinator gagal. Ditambahkan `ApplicationHost.begin_shutdown()`: gate lokal `_accepting_jobs` ditutup di bawah lifecycle lock terlebih dahulu, baru coordinator diberi instruksi shutdown. Jika coordinator gagal, `submit_job()` tetap menolak pekerjaan baru.
3. Service diagnostics `begin_shutdown()` idempotent; request baru ditolak, pending dan queued result dibuang, active snapshot tidak dipublikasikan setelah stopping.
4. Setelah diagnostics worker berhasil berhenti tetapi host checkpoint gagal, orchestrator dapat dipanggil ulang dengan deadline absolut baru. Service tetap stopping dan tidak hidup kembali; host tetap STOPPING serta mempertahankan referensi journal dan guard hingga retry sukses.
5. `ApplicationHost.shutdown()` melepaskan guard hanya bila semua fase sukses, deadline belum habis, dan tidak ada worker executor yang masih hidup. Retry yang sukses mengosongkan `host.guard` dan `shutdown_deadline`.

### Fault-injection tests
- Coordinator admission failure: diagnostics admission tetap ditutup, host local job gate tetap menolak submit, lalu retry menyelesaikan shutdown.
- Diagnostics admission failure: host local job gate dan coordinator tetap ditutup; retry menutup service dan menyelesaikan shutdown.
- Host journal checkpoint failure setelah diagnostics worker berhenti: guard/journal tetap tersedia dan host STOPPING; retry dengan deadline baru menyelesaikan cleanup.
- Existing coverage tetap menguji deadline timeout, worker aktif, queue/pending discard, idempotent service stop, dan exact same deadline object diteruskan ke host.

### Catatan koreksi tes
CI run awal untuk commit `518093e` menemukan assertion test yang membaca `host.guard` setelah guard berhasil dilepas (nilai yang benar adalah `None`). Test diperbaiki dengan menyimpan handle guard sebelum retry; tidak ada perubahan perilaku produksi yang diperlukan untuk kegagalan assertion tersebut. Perubahan lanjutan menambahkan local job gate pada host agar admission tetap tertutup meskipun coordinator admission closure gagal.

### Verifikasi final
- GitHub Actions Run [48578360311](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48578360311): SUCCESS.
- Ubuntu: 393 tests, 392 passed, 1 skipped (native Windows mutex test).
- Windows: 393 tests passed.
- `python -m compileall -q engine_v9 tests`: sukses pada kedua OS.
- Implementation commits: `518093e4d89aab42c8bed8bd74eb65d0cea7c93f`, `166beec4e98086eee96edbef1e9b479b0e428149`, `a80c3dfd3c5fe79e093516203846c8290dd98af0`.

### Batasan
- Tidak ada GUI page, aksi recovery mutatif, GitHub transport nyata, perubahan V8, atau merge ke main.
- Jika fase admission benar-benar gagal permanen, shutdown tetap diblokir dan error dilaporkan. Sistem tidak mengklaim close berhasil; host local gate dan diagnostics gate yang sudah berhasil ditutup tetap tertutup.
