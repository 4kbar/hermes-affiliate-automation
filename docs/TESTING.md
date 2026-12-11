# Pengujian

Jalankan seluruh unit test dari virtual environment proyek:

```powershell
.venv\Scripts\python.exe -m pytest -q
```

Tes klien Meta menggunakan `httpx.MockTransport`; tes tidak memakai request
Meta atau token sungguhan. Pengujian unit mencakup konfigurasi, penyamaran log,
kesehatan database, constraint model, pagination/retry, serta parsing CSV/XLSX
Shopee. Tes CLI analytics dan CLI ingestion memakai engine, koneksi, dan
session tiruan; tidak terhubung ke PostgreSQL staging/production.

## CI

Workflow `Tests` (`.github/workflows/tests.yml`) menjalankan `pytest` pada
setiap pull request dan push ke `development`/`main` dengan Python 3.15 dan
dependensi yang dipin di `requirements.txt`. CI tidak memakai secret, file
`.env`, database, maupun Meta API; tes PostgreSQL opsional otomatis dilewati.

## Uji Mutasi Guard Keamanan

Guard keamanan diuji dengan mutasi manual: guard dihapus sementara, pytest
dijalankan, lalu file dipulihkan dari salinannya. Setiap guard berikut harus
membuat tes gagal: transaksi read-only dan cek `current_database()` di CLI
laporan; guard staging di ingestion Meta (kampanye dan iklan), upsert komisi
Shopee, dan CLI ingestion; dry-run yang selalu rollback; batas halaman dan cek
cursor berulang pada pagination; penolakan `ENABLE_META_WRITE=true`;
penghapusan URL paging yang dapat memuat kredensial; serta aturan profit engine
(pengecualian pesanan batal, total tanpa revenue organik, tanpa baris tingkat
iklan, ROAS kampanye bersama, mata uang campuran, prioritas komisi
tervalidasi, ambang stop, syarat hari berurutan untuk scale, dan guard staging
bersama), tool MCP yang wajib melewati runner staging, serta mesin kontrol
iklan Phase 5 (23 mutasi: setiap batas kebijakan, kill switch fail-closed,
blokir `ENABLE_META_WRITE`, validasi ulang saat approve/eksekusi, penolakan
aktor sistem, transisi atomik, kedaluwarsa, satu usulan terbuka per kampanye,
error writer tidak bocor ke audit, dan `kill-switch engage` yang tidak
menunggu database), dan UI lokal (`tests/test_ui.py`, 50 mutasi: cek Host,
token akses, Origin, CSRF di setiap form, batas form, cookie HttpOnly/Strict,
header keamanan, loopback dan staging saat start, escaping, pratinjau yang
tidak menyimpan, aktor sistem, alasan kill switch, audit kill switch yang gagal,
penanda ambang ROAS, dan filter periode).

Tes integrasi PostgreSQL opsional di `test_meta_ingestion_postgres.py`
menggunakan `HERMES_TEST_DATABASE_URL` dan memerlukan cluster PostgreSQL lokal
sementara pada port selain 5432, dengan database bernama
`hermes_affiliate_staging`. Tes hanya membuat dan menghapus schema uji unik di
cluster yang dikonfigurasi. Tanpa variabel tersebut, pytest melewati tes ini.
Jangan arahkan variabel tersebut ke staging atau production.

Seluruh rangkaian terakhir (2026-12-12) lulus dengan 409 tes; tiga tes integrasi PostgreSQL
opsional dilewati secara default. Ketiga tes integrasi pernah dijalankan
terpisah terhadap cluster PostgreSQL 17 sementara (sebelum perubahan penutupan
Phase 2; belum dijalankan ulang). Database staging dan production tidak
digunakan dalam rangkaian terakhir.
