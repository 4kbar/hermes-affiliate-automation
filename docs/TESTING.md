# Pengujian

Jalankan seluruh unit test dari virtual environment proyek:

```powershell
python -m pytest -q
```

Tes klien Meta menggunakan `httpx.MockTransport`; tes tidak memakai request
Meta atau token sungguhan. Pengujian unit mencakup konfigurasi, penyamaran log,
kesehatan database, constraint model, pagination/retry, serta parsing CSV/XLSX
Shopee. Tes CLI analytics memakai koneksi dan session tiruan; tidak terhubung ke
PostgreSQL staging/production.

Tes integrasi PostgreSQL opsional di `test_meta_ingestion_postgres.py`
menggunakan `HERMES_TEST_DATABASE_URL` dan memerlukan cluster PostgreSQL lokal
sementara pada port selain 5432, dengan database bernama
`hermes_affiliate_staging`. Tes hanya membuat dan menghapus schema uji unik di
cluster yang dikonfigurasi. Tanpa variabel tersebut, pytest melewati tes ini.
Jangan arahkan variabel tersebut ke staging atau production.

Seluruh rangkaian terakhir lulus dengan 71 tes; tiga tes integrasi PostgreSQL
opsional dilewati secara default. Ketiga tes integrasi pernah dijalankan
terpisah terhadap cluster PostgreSQL 17 sementara. Database staging dan
production tidak digunakan dalam rangkaian terakhir.
