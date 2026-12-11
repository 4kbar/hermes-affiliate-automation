# Arsitektur

Hermes adalah aplikasi Python lokal yang mengambil data Meta Ads (hanya-baca)
dan komisi Shopee Affiliate, menyimpannya di PostgreSQL staging, lalu
menghitung profit, memberi rekomendasi, memantau, dan mencatat persetujuan
perubahan iklan. Hermes tidak pernah mengubah iklan: `ENABLE_META_WRITE`
dikunci `false` dan executor selalu `blocked`.

```text
Meta Marketing API ──GET──▶ meta/client.py ──▶ services/meta_ingestion.py ─┐
Ekspor Shopee CSV/XLSX ──▶ shopee/importer.py ─▶ services/shopee_ingestion ─┤
                                                                            ▼
                                       PostgreSQL hermes_affiliate_staging
                                                                            │
     ┌──────────────────────┬────────────────────┬──────────────────────────┤
     ▼                      ▼                    ▼                          ▼
 analytics/            reporting/          services/ads_control/        pilot/
 (performa, profit,    (dashboard HTML,    (kebijakan, approval,       (kandidat,
  rekomendasi)          laporan, alert)     audit, kill switch)         preflight,
     │                      │                    │                      status,
     └──────────┬───────────┴─────────┬──────────┘                      evaluate)
                ▼                     ▼
   ui/ (127.0.0.1:8765,       agent_tools/ (MCP stdio hanya-baca,
   token + CSRF)              runner cron) ──▶ Hermes Agent ──▶ Telegram
```

## Lapisan

| Lapisan | Modul | Catatan |
| --- | --- | --- |
| Konfigurasi | `config.py` | Pydantic Settings dari `.env`; secret memakai `SecretStr`; menolak `ENABLE_META_WRITE=true` |
| Database | `db.py`, `models/`, `migrations/` | SQLAlchemy + Alembic; migration tidak pernah dijalankan saat startup |
| Integrasi | `meta/`, `shopee/` | Klien Meta hanya GET dengan pagination dan retry terbatas; parser Shopee tervalidasi |
| Ingestion | `services/ingest_cli.py`, `services/*_ingestion.py`, `services/staging_guard.py` | Upsert idempoten, hanya staging, dry-run kecuali `--commit` |
| Analitik | `analytics/` | Performa, Profit Engine (atribusi `sub_id`/`product`), rule engine rekomendasi |
| Monitoring | `reporting/` | Dashboard HTML statis, laporan harian/mingguan, alert |
| Kontrol | `services/ads_control/` | Kebijakan budget, siklus approval atomik, audit, kill switch fail-closed, executor nonaktif |
| Pilot | `pilot/` | Definisi pilot di `control/pilot.json`, GO/NO-GO, sinyal stop, evaluasi |
| Antarmuka | `ui/`, `agent_tools/`, `api/` | UI lokal, MCP server + cron, API FastAPI hanya-baca tanpa autentikasi |

## Prinsip

- **Satu database target.** Semua jalur baca dan tulis memverifikasi nama
  konfigurasi dan `current_database()` = `hermes_affiliate_staging`. Laporan
  memakai transaksi `READ ONLY`.
- **Dry-run bawaan.** Penulisan di-rollback kecuali `--commit` (CLI) atau
  Konfirmasi (UI).
- **Manusia memutuskan.** Approval memerlukan aktor manusia; MCP dan job cron
  tidak bisa mengusulkan atau menyetujui.
- **Tanpa port publik.** UI hanya di loopback, MCP lewat stdio, dan pengiriman
  Telegram hanya memakai koneksi keluar. API `api/main.py` belum memiliki
  autentikasi sehingga tidak boleh diekspos.
- **Secret tidak keluar.** Token Meta dikirim lewat header, disamarkan di log,
  dan tidak pernah muncul di output atau pesan error.

Panduan pemakaian ada di [USER_GUIDE.md](USER_GUIDE.md).
