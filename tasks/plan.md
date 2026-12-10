# Rencana Implementasi: CLI Laporan Performa Phase 3

Spesifikasi sumber: [spec/SPEC-performance-report-cli.md](../spec/SPEC-performance-report-cli.md)

Status: selesai; perubahan lokal tersedia untuk peninjauan.

## Ringkasan

Tambahkan CLI lokal untuk operator yang menghasilkan laporan JSON dari agregat performa kampanye dan iklan yang sudah tersimpan di PostgreSQL. Perintah ini hanya boleh mengakses `hermes_affiliate_staging`, memverifikasi identitas database aktif, membuka transaksi hanya-baca, dan menyerahkan perhitungan metrik kepada `summarize_ad_performance`.

## Keputusan Arsitektur

- Pertahankan agregasi di `analytics/performance.py`; CLI menangani argumen, pemeriksaan keamanan, serialisasi, dan kode keluar.
- Gunakan kembali `db.engine` dan pengaturan yang ada agar tidak membuat jalur konfigurasi atau koneksi database baru.
- Periksa nama database pada konfigurasi dan hasil `current_database()` sebelum query laporan; tolak target selain staging.
- Tetapkan transaksi PostgreSQL sebagai hanya-baca sebelum query, lalu selalu lakukan rollback dan tutup sesi.
- Tulis hasil laporan sebagai JSON yang dapat diproses mesin ke stdout. Tulis pesan error aman ke stderr tanpa detail exception yang dapat membocorkan kredensial atau informasi koneksi.
- Gunakan session/engine tiruan dan fixture analytics berbasis SQLite yang sudah ada untuk pengujian; tes otomatis tidak boleh terhubung ke staging atau production.

## Daftar Tugas

### Fase 1: Fondasi CLI

- [x] Tugas 1: Buat parsing argumen, validasi tanggal/filter, dan serialisasi JSON yang konsisten.
- [x] Tugas 2: Tambahkan pemeriksaan database khusus staging dan pengelolaan transaksi hanya-baca.

### Titik Pemeriksaan: Keamanan CLI

- [x] Tes membuktikan input tidak valid dan target selain staging ditolak sebelum query analytics.
- [x] Tes membuktikan pengaturan hanya-baca diterapkan sebelum query laporan dan sesi selalu dibersihkan.

### Fase 2: Perilaku Laporan

- [x] Tugas 3: Hubungkan CLI ke `summarize_ad_performance` dan terapkan output sukses/data kosong serta error yang aman.
- [x] Tugas 4: Tambahkan tes CLI untuk struktur JSON, angka desimal/tanggal, filter, data kosong, dan jalur kegagalan.

### Titik Pemeriksaan: Fitur Selesai

- [x] Tes terfokus dan seluruh rangkaian pytest lulus.
- [x] Dokumentasi penggunaan CLI akurat serta menjelaskan batasan hanya-baca dan khusus staging.

## Risiko dan Mitigasi

| Risiko | Dampak | Mitigasi |
|---|---|---|
| URL database yang salah mengarah ke production | Tinggi | Wajibkan nama konfigurasi staging dan verifikasi `current_database()` sebelum query analytics. |
| Transaksi hanya-baca dimulai terlambat | Tinggi | Jadikan inisialisasi transaksi eksplisit dan uji urutan pernyataannya. |
| Exception SQLAlchemy/database membocorkan kredensial atau detail server | Sedang | Tampilkan pesan aman yang tetap; jangan cetak exception mentah atau URL koneksi. |
| Nilai Decimal tidak dapat diserialisasi ke JSON atau kehilangan presisi | Sedang | Serialisasikan Decimal sebagai string dan tanggal sebagai string ISO; sertakan unit test. |
| `db.py` membuat engine saat import dengan pengaturan aplikasi | Sedang | Isolasi tes dengan patch dependency CLI sebelum fungsi perintah dijalankan; jangan masukkan isi rahasia konfigurasi ke output. |

## Verifikasi

- Perintah tes terfokus: `.venv\Scripts\python.exe -m pytest tests/test_analytics_report.py tests/test_analytics_performance.py`
- Seluruh tes: `.venv\Scripts\python.exe -m pytest`
- Tes otomatis tidak boleh memerlukan kredensial staging/production sungguhan atau akses ke Meta API.
- Tidak ada penulisan database, migration, atau operasi Meta dalam rencana ini.

## Pertanyaan Terbuka

- Tidak ada; cakupan khusus staging dan output JSON lokal telah disetujui bersama spesifikasi sumber.
