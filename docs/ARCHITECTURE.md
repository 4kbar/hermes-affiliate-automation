# Arsitektur

Hermes saat ini terdiri atas aplikasi FastAPI, klien HTTP Meta hanya-baca,
model SQLAlchemy, parser laporan Shopee, dan service analitik performa
hanya-baca. PostgreSQL diakses melalui engine SQLAlchemy dan service eksplisit;
akses ke Meta dibatasi pada request GET. Mesin keputusan AI, scheduler, queue,
dashboard, dan alur perubahan Meta merupakan pekerjaan mendatang.

```text
Klien -> FastAPI -> klien Meta hanya-baca -> Meta Marketing API
                 -> SQLAlchemy -> PostgreSQL -> service analitik hanya-baca
Ekspor resmi Shopee -> parser tervalidasi -> ingestion dengan transaksi milik pemanggil
```

Secret dimuat saat aplikasi berjalan melalui Pydantic Settings. Pembuatan SQL
Alembic secara offline hanya menggunakan URL dialect PostgreSQL dan tidak
memuat secret aplikasi.
