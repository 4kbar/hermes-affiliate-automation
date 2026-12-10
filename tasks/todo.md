# Daftar Tugas: CLI Laporan Performa Phase 3

## Tugas 1: Buat batas input CLI dan JSON

**Deskripsi:** Tambahkan titik masuk modul dan parsing argumen tanggal ISO wajib, jenis pengelompokan, serta ID kampanye opsional. Tetapkan konversi JSON yang konsisten untuk tanggal dan angka desimal.

**Kriteria penerimaan:**
- [x] Tanggal wajib, urutan tanggal, jenis pengelompokan, dan ID kampanye divalidasi sebelum akses database.
- [x] Output menggunakan tanggal ISO dan desimal dalam bentuk string dengan struktur laporan yang konsisten.
- [x] Bantuan CLI dan pemanggilan modul berfungsi tanpa menghubungi Meta atau PostgreSQL.

**Verifikasi:**
- [x] Unit test mencakup argumen valid/tidak valid dan serialisasi.
- [x] Pemeriksaan manual: `python -m src.affiliate_automation.analytics.report --help`.

**Dependensi:** Tidak ada

**File yang kemungkinan diubah:**
- `src/affiliate_automation/analytics/report.py`
- `tests/test_analytics_report.py`

**Estimasi cakupan:** Sedang: 3–5 file

## Tugas 2: Tambahkan pemeriksaan khusus staging dan transaksi hanya-baca

**Deskripsi:** Sebelum query analytics, pastikan nama database pada konfigurasi adalah staging dan periksa `current_database()` melalui koneksi aktif, lalu tetapkan transaksi PostgreSQL sebagai hanya-baca. Pastikan sesi selalu di-rollback dan ditutup, baik saat berhasil maupun gagal.

**Kriteria penerimaan:**
- [x] Database yang dikonfigurasi atau aktif selain staging ditolak sebelum query laporan dijalankan.
- [x] `SET TRANSACTION READ ONLY` dijalankan sebelum query analytics.
- [x] Sesi dibersihkan pada semua jalur keluar; tidak ada pernyataan tulis atau commit.

**Verifikasi:**
- [x] Tes berbasis mock memastikan urutan pemeriksaan dan pembersihan sesi.
- [x] Tes tidak menghubungi staging atau production.

**Dependensi:** Tugas 1

**File yang kemungkinan diubah:**
- `src/affiliate_automation/analytics/report.py`
- `tests/test_analytics_report.py`

**Estimasi cakupan:** Sedang: 3–5 file

## Titik Pemeriksaan: Keamanan CLI

- [x] Tes terfokus membuktikan validasi dan pemeriksaan staging berlangsung sebelum query analytics.
- [x] Inisialisasi transaksi hanya-baca dan pembersihan sesi telah diverifikasi.
- [x] Lakukan peninjauan sebelum melanjutkan ke integrasi laporan.

## Tugas 3: Integrasikan service analytics yang sudah ada

**Deskripsi:** Panggil `summarize_ad_performance` dengan argumen yang sudah divalidasi dan hasilkan field laporan sesuai spesifikasi, termasuk keberhasilan saat data kosong serta pesan kegagalan aman yang dapat ditindaklanjuti.

**Kriteria penerimaan:**
- [x] Pengelompokan kampanye/iklan dan filter kampanye opsional menggunakan service yang sudah ada.
- [x] Hasil kosong menghasilkan laporan JSON sukses dengan total nol, daftar grup kosong, dan rasio bernilai null.
- [x] Data dengan mata uang campuran dan kegagalan database tidak mencetak detail exception mentah atau kredensial.

**Verifikasi:**
- [x] Unit test mencakup nilai laporan, status keluar, dan pesan error aman.
- [x] Tes analytics yang ada tetap lulus.

**Dependensi:** Tugas 1–2

**File yang kemungkinan diubah:**
- `src/affiliate_automation/analytics/report.py`
- `tests/test_analytics_report.py`

**Estimasi cakupan:** Sedang: 3–5 file

## Tugas 4: Dokumentasikan dan verifikasi CLI

**Deskripsi:** Tambahkan petunjuk penggunaan yang aman ke panduan integrasi, lalu jalankan tes terfokus dan seluruh rangkaian tes.

**Kriteria penerimaan:**
- [x] Dokumentasi memuat cara menjalankan CLI khusus staging dan menyatakan bahwa perintah hanya-baca serta tidak menghubungi Meta.
- [x] Dokumentasi tidak berisi kredensial dan tidak memerlukan akses production.
- [x] Tes terfokus dan seluruh rangkaian pytest lulus, atau keterbatasan lingkungan dilaporkan.

**Verifikasi:**
- [x] Jalankan tes terfokus laporan dan service analytics.
- [x] Jalankan seluruh rangkaian pytest.
- [x] Tinjau diff akhir untuk memastikan tidak ada perubahan yang tidak dimaksudkan.

**Dependensi:** Tugas 3

**File yang kemungkinan diubah:**
- `docs/INTEGRATION_GUIDE.md`
- `tests/test_analytics_report.py`

**Estimasi cakupan:** Kecil: 1–2 file

## Titik Pemeriksaan: Selesai

- [x] Semua kriteria penerimaan terpenuhi.
- [x] Semua tes lulus tanpa koneksi database nyata atau Meta API.
- [x] Siap ditinjau; belum ada commit atau push.
