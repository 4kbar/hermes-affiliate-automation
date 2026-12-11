# Status Deployment

Deployment production belum siap. Gunakan konfigurasi development/staging yang
terisolasi, pertahankan `ENABLE_META_WRITE=false`, dan jangan jalankan
migration Alembic saat aplikasi startup. Sebelum deployment production,
selesaikan peta jalan yang tersisa, validasi observabilitas dan pengelolaan
secret, serta dapatkan persetujuan deployment secara eksplisit.

Saat ini Hermes berjalan di laptop operator:

```powershell
# API hanya-baca (opsional)
.venv\Scripts\python.exe -m uvicorn src.affiliate_automation.api.main:app --host 127.0.0.1 --port 8000

# UI lokal operator
.venv\Scripts\python.exe scripts\hermes_ui.py
```

Job terjadwal berjalan lewat scheduler Hermes Agent di komputer yang sama
(lihat [PILOT_RUNBOOK.md](PILOT_RUNBOOK.md#jadwal-cron)), jadi komputer harus
menyala agar job berjalan.
