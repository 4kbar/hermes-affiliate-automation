# Spesifikasi: CLI Laporan Performa Phase 3 — V1

Status: implementasi selesai; menunggu peninjauan.

## Tujuan

Menyediakan laporan JSON lokal yang dijalankan operator untuk performa Meta
tingkat kampanye dan iklan yang sudah tersimpan di PostgreSQL. Perintah ini
memungkinkan service analytics Phase 3 digunakan tanpa mengekspos data akun
melalui API HTTP yang belum memiliki autentikasi. Perintah hanya-baca dan tidak
menghubungi Meta.

## Asumsi

1. CLI hanya menargetkan `hermes_affiliate_staging`; production bukan target
   yang valid untuk V1 ini.
2. Operator menjalankan CLI dari virtual environment proyek dengan konfigurasi
   Pydantic Settings yang sudah ada. Aplikasi memuat secret, tetapi tidak
   pernah menampilkannya.
3. Laporan menggunakan service `summarize_ad_performance` yang sudah ada dan
   metrik saat ini: spend, impresi, klik, CTR berbobot, serta CPC/CPM yang
   dihitung ulang.
4. Pendapatan, ROAS, atribusi, rekomendasi, dan dashboard tidak termasuk V1.

## Teknologi

- Python dan virtual environment proyek
- Pydantic Settings untuk konfigurasi aplikasi
- SQLAlchemy dengan PostgreSQL
- Service analytics Phase 3 yang sudah ada
- Pytest untuk menguji perilaku perintah dan laporan

## Perintah

Contoh pemanggilan dari direktori root proyek:

```powershell
python -m src.affiliate_automation.analytics.report `
  --start-date 2026-12-01 `
  --end-date 2026-12-09 `
  --group-by campaign
```

Opsi:

- `--start-date` dan `--end-date`: tanggal ISO wajib; rentangnya inklusif.
- `--group-by`: `campaign` atau `ad`; nilai default `campaign`.
- `--campaign-id`: filter ID kampanye Meta numerik yang opsional.

Laporan ditulis sebagai JSON ke stdout. Isinya mencakup periode, jenis
pengelompokan, satu mata uang, total, dan baris yang dikelompokkan. Nilai
Decimal diserialisasikan sebagai string; tanggal menggunakan format ISO-8601.

## Struktur Proyek

- `src/affiliate_automation/analytics/performance.py`: logika query agregat
  (sudah diimplementasikan).
- `src/affiliate_automation/analytics/report.py`: entry point CLI.
- `tests/test_analytics_report.py`: tes CLI dan laporan.
- `docs/INTEGRATION_GUIDE.md`: petunjuk menjalankan perintah dan batas
  keamanannya.

## Perilaku

- Pastikan nama database pada konfigurasi adalah `hermes_affiliate_staging`
  dan koneksi aktif melaporkan nama database yang sama sebelum membaca data
  laporan.
- Mulai transaksi PostgreSQL hanya-baca sebelum query analytics.
- Jangan pernah menghubungi Meta, mengubah database, menjalankan migration,
  atau menampilkan token, password, URL koneksi mentah, maupun pesan error
  database mentah.
- Data yang cocok kosong tetap menghasilkan laporan sukses dengan total nol,
  daftar grup kosong, dan rasio yang tidak terdefinisi bernilai `null`.
- Total dengan mata uang campuran dan filter tidak valid harus gagal dengan
  pesan aman yang dapat ditindaklanjuti.
- Pisahkan baris tingkat kampanye dan iklan agar tidak terjadi penghitungan
  ganda.

## Strategi Pengujian

- Unit test untuk tanggal wajib, urutan tanggal, jenis pengelompokan, ID
  kampanye, serialisasi JSON, data kosong, dan kegagalan aman.
- Uji guard database khusus staging tanpa koneksi ke database nyata.
- Gunakan kembali tes analytics yang memeriksa metrik berbobot, filter tanggal,
  dan penolakan mata uang campuran.
- Unit test tidak memerlukan koneksi ke staging atau production.

## Batasan

- Selalu: gunakan transaksi hanya-baca, targetkan staging saja, jangan
  tampilkan kredensial, dan pertahankan Meta write yang saat ini dinonaktifkan.
- Tanyakan terlebih dahulu: penambahan endpoint HTTP/dashboard yang
  terautentikasi, perubahan skema database, atau perubahan definisi metrik
  laporan.
- Jangan pernah: query/tulis ke production melalui CLI ini, melakukan operasi
  perubahan Meta Ads, menjalankan migration, melakukan atribusi komisi ke
  kampanye, menghitung ROAS, atau menjalankan tindakan budget otomatis.

## Kriteria Keberhasilan

- CLI mencetak laporan JSON valid untuk target staging yang valid.
- CLI menghasilkan laporan sukses yang kosong saat tidak ada baris yang cocok.
- CLI menolak target production/database lain sebelum query laporan.
- Transaksi hanya-baca digunakan dan semua query laporan hanya menjalankan
  SELECT.
- Error tidak membocorkan kredensial, URL koneksi, atau pesan database mentah.
- Tes lulus tanpa menghubungi Meta atau database staging/production nyata.

## Di Luar Cakupan (Ditunda)

- Atribusi komisi dan ROAS: menunggu aturan atribusi dan data pelacakan yang
  disetujui.
- API HTTP/dashboard: menunggu desain autentikasi dan kontrol akses yang
  disetujui.
- Rekomendasi budget berbasis AI atau aturan: ambang dan pengamannya perlu
  didefinisikan dalam spesifikasi terpisah; output tetap berupa saran dan
  hanya-baca.

## Keputusan yang Telah Dikonfirmasi

- CLI hanya boleh mengakses `hermes_affiliate_staging` dan mengeluarkan JSON
  lokal ke stdout.
- ID/nama kampanye boleh ditampilkan dalam laporan lokal untuk lingkungan
  operator.
