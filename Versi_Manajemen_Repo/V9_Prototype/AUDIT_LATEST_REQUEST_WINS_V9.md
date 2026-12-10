# Audit Latest-Request-Wins dan Coalescing Refresh V9

## Checkpoint 72 — request_id lintas service, queue, controller, consumer

### Kontrak service
- Service mengalokasikan ID monotonik di bawah condition lock.
- Request pending diganti oleh ID terbaru (coalescing); worker tetap satu.
- Hasil yang sudah berada di antrean dibuang ketika request baru masuk.
- Hasil worker aktif hanya dipublikasikan jika ID tersebut masih sama dengan `latest_request_id`; hasil lama yang selesai setelah request baru tidak dipublikasikan.
- Queue dibatasi satu hasil. Poll mengeluarkan hasil paling baru yang tersedia.

### Temuan controller
- Controller hanya menerima hasil dengan ID sama dengan request terbaru yang diajukan controller.
- Ditemukan celah: hasil duplikat dengan ID terbaru dapat diterima kembali setelah hasil pertama diproses, karena pemeriksaan lama hanya membandingkan ID dengan latest ID.
- Controller kini melacak `_last_consumed_request_id`; hasil dengan ID yang sudah dikonsumsi atau lebih rendah diabaikan. Hasil hanya dikonsumsi sekali, termasuk hasil malformed/error yang telah diproses.
- Controller memvalidasi ID dari service harus integer positif dan meningkat secara ketat. ID yang tidak monoton ditolak tanpa mengubah latest request atau refresh state.
- Callback render dapat berjalan sinkron. Callback yang memicu refresh baru tidak boleh membuat hasil request lama mengubah state menjadi LOADED/STALE/ERROR setelah callback kembali. Controller kini memeriksa ulang request ID terhadap latest ID setelah callback.
- Render consumer tetap tidak memiliki antrean sendiri; controller adalah gate tunggal sebelum callback. Dengan demikian hasil lama/duplikat tidak mencapai adapter.

### Pengujian tambahan
- Hasil lama/out-of-order tetap diabaikan (tes sebelumnya).
- Hasil terbaru duplikat tidak dirender dua kali dan tidak mengganti last-good.
- Error duplikat tidak mengubah LOADED menjadi STALE.
- ID service tidak monoton ditolak.
- Hasil queue yang sudah dipublikasikan dibuang saat request baru masuk; worker memproses request terbaru.
- Callback sukses yang memulai refresh baru tidak boleh mengubah state LOADING atau mempromosikan hasil lama.
- Callback stale yang memulai refresh baru juga tidak boleh mengubah state LOADING.

### Kesimpulan
Kontrak latest-request-wins ditegakkan di dua lapisan: service mencegah publikasi hasil yang sudah kedaluwarsa; controller menolak ID yang bukan latest dan mencegah konsumsi ulang. Re-entrancy callback juga dilindungi dengan pemeriksaan latest ID setelah callback. Tidak ada perubahan GUI, recovery mutatif, transport GitHub nyata, V8, atau main.

### Verifikasi CI
- Run [48576082445](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48576082445) — menunggu hasil Windows pada saat dokumen ini dibuat.
- Ubuntu: 388 tests, 387 passed, 1 skipped (native Windows mutex test); compileall sukses.
- Windows: hasil akhir harus dibaca dari run di atas sebelum checkpoint ditandai selesai.
- Implementation commits: `866acff0e74d6f7ca6356cf6f711a25895b8bde6`, `5a1e9f66a216580cba4c775f8c862d2a22e5f579`.

