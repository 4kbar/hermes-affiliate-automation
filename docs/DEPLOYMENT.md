# Status Deployment

Deployment production belum siap. Gunakan konfigurasi development/staging yang
terisolasi, pertahankan `ENABLE_META_WRITE=false`, dan jangan jalankan
migration Alembic saat aplikasi startup. Sebelum deployment production,
selesaikan peta jalan yang tersisa, validasi observabilitas dan pengelolaan
secret, serta dapatkan persetujuan deployment secara eksplisit.

Aplikasi lokal dapat dijalankan dengan:

```powershell
uvicorn src.affiliate_automation.api.main:app --host 127.0.0.1 --port 8000
```
