# Otomatisasi Iklan Afiliasi Hermes

Hermes adalah backend FastAPI untuk pelaporan Meta Marketing API hanya-baca dan impor laporan komisi afiliasi Shopee. Operasi perubahan Meta dinonaktifkan.

## Penyiapan Lokal

1. Buat dan aktifkan virtual environment proyek.
2. Pasang dependensi dengan `python -m pip install -r requirements.txt`.
3. Salin `.env.example` menjadi `.env`, lalu isi kredensial lokal. Jangan commit file `.env`.
4. Jalankan API dengan `uvicorn src.affiliate_automation.api.main:app --reload`.
5. Jalankan unit test dengan `python -m pytest -q`.

Untuk cara memakai Hermes sehari-hari (alur proses, fitur, perintah, dan pemecahan masalah), baca [Panduan Pengguna](docs/USER_GUIDE.md).

Sebelum menghubungkan layanan eksternal atau mengubah database, baca [panduan integrasi Phase 2](docs/INTEGRATION_GUIDE.md), [catatan migration](docs/MIGRATIONS.md), dan [peta jalan](docs/ROADMAP.md).

Perubahan skema database memerlukan peninjauan dan persetujuan operator secara eksplisit. API tidak menjalankan migration Alembic saat startup. Pastikan `ENABLE_META_WRITE=false`.
