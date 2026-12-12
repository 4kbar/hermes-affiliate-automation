# Dokumen Handoff Context — Hermes Affiliate Ads Automation

Dokumen ini merangkum konteks teknis, kondisi terakhir, batas keamanan, dan
langkah lanjutan agar pekerjaan dapat diteruskan pada sesi berikutnya.

## Ringkasan Proyek

Hermes mengotomatisasi pengambilan dan analisis data performa Meta Ads serta
data produk/komisi afiliasi. Integrasi Meta saat ini hanya-baca. Operasi yang
membuat atau mengubah iklan tidak termasuk dalam perilaku yang diizinkan.

## Cakupan dan Tujuan Akhir Proyek

Handoff ini mencakup Hermes dari fondasi sampai kesiapan operasional akhir,
bukan hanya CLI Phase 3. Sasaran produk adalah otomasi afiliasi dan iklan yang
mengambil data Meta dan laporan Shopee secara aman, menyimpannya dengan benar,
menyajikan analitik yang dapat dipercaya, lalu mendukung proses keputusan dan
perubahan iklan yang terkendali. Kondisi saat ini **belum** berarti proyek
siap production atau seluruh tujuan produk telah selesai.

Proyek dapat dinyatakan selesai setelah ruang lingkup produk disepakati dan
semua hal berikut dibuktikan:

- alur data Meta dan Shopee yang disetujui berjalan konsisten dan dapat
  dipulihkan dari kegagalan, dengan idempotensi dan audit yang memadai;
- definisi atribusi komisi, pendapatan, ROAS, dan metrik bisnis disetujui serta
  divalidasi terhadap data sumber;
- pengalaman operator (API/dashboard atau antarmuka lain) menyediakan akses
  yang terautentikasi dan kontrol akses yang sesuai;
- bila kelak diizinkan, perubahan Meta melewati persetujuan eksplisit,
  pembatasan, audit, dan perlindungan agar tidak ada tindakan tak sengaja;
- observabilitas, keamanan, backup/restore, deployment, rollback, dan runbook
  telah diuji untuk lingkungan target;
- seluruh acceptance criteria tiap fase, test/quality gates, dokumentasi, dan
  review PR telah terpenuhi. Pengaktifan Meta write bukan prasyarat untuk
  menyatakan implementasi read-only selesai; hal itu membutuhkan izin terpisah.

## Kondisi Terakhir

- Phase 1 — Application Foundation: selesai; dependensi kini dipin dan CI
  `Tests` menjalankan pytest.
- Phase 2 — Database Readiness & Integrations: bagian kode ditutup pada
  2026-12-10 (guard staging Shopee, pagination berbatas, CLI ingestion staging
  dengan dry-run default). Pada 2026-12-11 token Meta diperbarui;
  pemeriksaan kesiapan `connected_empty` (akun aktif, `ads_read` granted) dan
  ingestion Meta dry-run ke staging lulus dengan nol campaign. Akun memang belum
  memiliki campaign; jangan menganggap nol campaign sebagai kegagalan API.
  `DB_NAME` di `.env` lokal bukan staging, sehingga CLI ingestion menolak jalan;
  untuk dry-run, timpa per proses dengan `DB_NAME=hermes_affiliate_staging`.
- Phase 3 — Affiliate Intelligence & Profit Engine: Profit Engine V1 dengan
  atribusi per produk selesai (revenue, net profit, ROAS, break-even CPC,
  rekomendasi scale/maintain/stop, CLI `profit_report`, `map-campaign`).
  Menunggu validasi data nyata; lihat `spec/SPEC-profit-engine-v1.md`.
- Phase 4 — Hermes Agent & MCP: MCP server stdio hanya-baca (8 tool termasuk
  `monitoring_alerts` dan
  `list_approvals`) dan ringkasan profit harian untuk cron Hermes. Terdaftar
  di Hermes Agent 2026-12-12 (`hermes_affiliate`, launcher
  `scripts/hermes_mcp_server.py`; backup config di
  `%LOCALAPPDATA%\hermes\backups\config.yaml.pre-mcp-hermes-affiliate-20261212`).
  Agent terverifikasi menjawab lewat tool (`list_approvals`) dengan model gratis
  `upstage/solar-mini-4-5:free`; saldo Nous Portal $0, jadi model berbayar
  ditolak. Konteks proyek ditambahkan ke `%LOCALAPPDATA%\hermes\SOUL.md`
  agar model kecil memahami pertanyaan berbahasa Indonesia. Lihat
  `spec/SPEC-hermes-mcp-v1.md`.
- Phase 5 — Approval & Ads Control Engine: V1 selesai tanpa penulisan ke Meta
  (`services/ads_control/`). Eksekusi yang disetujui selalu berakhir `blocked`
  selama `ENABLE_META_WRITE=false`. Kill switch fail-closed di
  `control/kill_switch.json` (diabaikan git). Belum ada request yang dibuat di
  staging. Lihat `spec/SPEC-ads-control-v1.md`.
- Phase 3 V1.1 — komisi iklan vs organik: kolom `traffic_channel`/`sub_ids`,
  migration `0002_commission_traffic_source` diterapkan ke staging
  2026-12-11 (backup `D:\Hermes\backups\staging-pre-0002-20261211-155458.dump`);
  staging kini berisi 118 produk dan 1.374 komisi Shopee asli, prefix Sub ID iklan `ADS_SUB_ID_PREFIX`
  (default `meta`). Profit engine default `--attribution sub_id`.
- Phase 7 — Controlled Live Pilot: perangkat selesai (`pilot/`), panduan di
  `docs/PILOT_RUNBOOK.md`, definisi pilot di `control/pilot.json`
  (`PILOT_FILE_PATH`). Pilot langsung dijalankan operator di Ads Manager.
  Ambang stop bawaan ROAS 1,2 (`stop_roas`), mode budget total tersedia.
- Cron: runner `agent_tools/cron_jobs.py` dan launcher `scripts/hermes_cron_*.py`
  siap dan teruji di staging. Scheduler Hermes aktif sejak 2026-12-11
  (`hermes gateway install`, login item Windows di folder Startup). Job
  terdaftar: `hermes-weekly-report` (Senin 08:00 WIB), `hermes-daily-report`
  (setiap hari 08:00) dan `hermes-alerts` (setiap hari 19:30), semuanya
  `--deliver telegram --catch-up on`; salinan launcher di
  `%LOCALAPPDATA%\hermes\scripts\`.
  Bot Telegram Hermes dipasang pengguna lewat `hermes gateway setup` (token
  disimpan Hermes, bukan di repo; akses dibatasi ke ID pengguna). Pesan tes
  dan satu jalan manual laporan mingguan terkirim 2026-12-11. Job tahap pilot (`meta-ingest`,
  `approval-expiry` menulis staging; `pilot-status`) hanya didaftarkan setelah
  pilot dimulai dan dengan izin terpisah.
- Phase 6 — Monitoring, Dashboard & Reporting: V1 selesai (`reporting/`,
  `reports/` diabaikan git). Lihat `spec/SPEC-monitoring-reporting-v1.md`.
- CLI menghasilkan JSON dari data performa yang sudah tersimpan; mendukung
  rentang tanggal, pengelompokan campaign/ad, dan filter campaign opsional.
- CLI menargetkan `hermes_affiliate_staging`, memverifikasi nama database aktif,
  dan menggunakan transaksi PostgreSQL read-only. CLI tidak menghubungi Meta.
- Parser impor Shopee CSV/XLSX dan layanan analytics telah tersedia.
- UI lokal (`spec/SPEC-local-ui-v1.md`): selesai (Ringkasan, Kampanye,
  Approval, Budget, Kill switch) lewat `scripts/hermes_ui.py`. Halaman
  Kampanye menunggu data spend Meta dari pilot.
- Catatan verifikasi terakhir: `411 passed, 3 skipped` (2026-12-12); tes
  menggunakan mock/fixture dan tidak seharusnya membutuhkan akses ke Meta atau
  database nyata.

## Repository dan Git

- Direktori: `D:\Hermes\hermes-affiliate-automation`
- Remote: `origin` → `github.com/4kbar/hermes-affiliate-automation`.
- Pada 2026-12-10 remote diperiksa dan masih kosong. Strategi yang disepakati:
  basis kosong agar baseline masuk lewat PR dan dapat di-review.
  - `main` dan `development` di-push dari commit kosong `7d76ac2`
    (`chore: initialize repository`).
  - Branch fitur `feature/phase3-analytics-report-cli` di-rebase ke atas basis
    tersebut lalu di-push. Isinya: `4747100` — baseline proyek (dulu `74b1e89`;
    isi tree identik), `6616ebf` — dokumen handoff ini, dan commit pembaruan
    bagian git ini.
- Penutupan Phase 2 di-commit dan di-push (`0ad6a7c`..`09aacd5`). Profit
  Engine Phase 3 dikerjakan di branch yang sama; commit selalu menunggu
  konfirmasi pengguna.
- Pull request `feature/phase3-analytics-report-cli` → `development` perlu
  dibuka oleh pengguna di GitHub (`gh` CLI tidak terpasang di mesin ini). Jangan
  merge secara otomatis.
- Push langsung yang membuat branch `development` tidak ditolak ruleset;
  pengguna perlu memastikan ruleset `development` aktif dan membuat ruleset
  untuk `main`.
- Alur repository yang ditetapkan: branch fitur → pull request ke `development`
  → pull request rilis dari `development` ke `main`. Jangan push, merge, atau
  mengubah pengaturan GitHub tanpa izin eksplisit.
- Ruleset `development` dilaporkan pengguna sudah dibuat dengan required
  approvals = 0. Status checks perlu dipilih sesuai nama check workflow yang
  benar-benar berjalan di GitHub.

## Batas Keamanan Wajib

- Jangan membaca atau menampilkan `.env`, password, access token, atau secret.
- `ENABLE_META_WRITE` harus tetap `false`; akses Meta tetap read-only.
- Jangan membuat, mengubah, mengaktifkan, atau menghentikan iklan.
- Jangan menjalankan ingestion atau menulis data ke PostgreSQL tanpa instruksi
  dan otorisasi yang sesuai. Production tidak boleh menjadi target penulisan.
- CLI laporan Phase 3 hanya boleh mengakses staging dan bersifat read-only.
- Jangan menjalankan migration, backup, restore, atau operasi database yang
  mengubah keadaan tanpa persetujuan eksplisit.
- Jangan commit, push, merge, atau mengubah GitHub tanpa persetujuan eksplisit.

## Komponen Utama

- `src/affiliate_automation/config.py`: konfigurasi berbasis Pydantic Settings.
- `src/affiliate_automation/meta/client.py`: klien Meta API.
- `src/affiliate_automation/meta/readiness.py`: pemeriksaan readiness akun dan
  resource Meta.
- `src/affiliate_automation/services/meta_ingestion.py`: ingestion Meta.
- `src/affiliate_automation/services/ingest_cli.py`: CLI ingestion staging
  Meta/Shopee; dry-run default, `--commit` eksplisit.
- `src/affiliate_automation/analytics/performance.py`: agregasi metrik performa.
- `src/affiliate_automation/analytics/report.py`: CLI laporan staging read-only.
- `src/affiliate_automation/shopee/importer.py` dan
  `src/affiliate_automation/services/shopee_ingestion.py`: impor data Shopee.
- `migrations/versions/0001_daily_performance_identity.py`: migration identitas
  performa harian; sudah diterapkan di staging menurut konteks sesi sebelumnya.
- `spec/SPEC-performance-report-cli.md`: spesifikasi CLI Phase 3.
- `spec/SPEC-staging-ingestion-cli.md`: spesifikasi CLI ingestion staging.
- `src/affiliate_automation/analytics/profit.py`, `decisions.py`, dan
  `profit_report.py`: Profit Engine V1; spesifikasi
  `spec/SPEC-profit-engine-v1.md`.
- `src/affiliate_automation/agent_tools/server.py` dan `daily_digest.py`: MCP
  server hanya-baca dan ringkasan profit harian (Phase 4).
- `src/affiliate_automation/services/ads_control/`: kebijakan, siklus
  persetujuan, kill switch, executor nonaktif, dan CLI operator (Phase 5).
- `src/affiliate_automation/ui/`: UI lokal 127.0.0.1 (FastAPI, HTML dari server);
  launcher `scripts/hermes_ui.py`.
- `.github/workflows/tests.yml`: CI pytest tanpa secret/database.
- `docs/USER_GUIDE.md`: panduan pengguna operator; wajib diperbarui bersama
  setiap perubahan fitur yang berdampak pada pengguna (aturan di `AGENTS.md`).

## Perintah Pengembangan

Jalankan dari direktori root proyek dengan virtual environment proyek aktif:

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m src.affiliate_automation.analytics.report --help
```

Contoh CLI (hanya setelah konfigurasi menunjuk ke staging):

```powershell
.venv\Scripts\python.exe -m src.affiliate_automation.analytics.report `
  --start-date 2026-12-01 `
  --end-date 2026-12-09 `
  --group-by campaign
```

Jangan memasukkan secret sebagai argumen command. CLI harus menolak database
selain `hermes_affiliate_staging` dan tidak boleh menampilkan detail exception
yang dapat mengungkap kredensial.

## Langkah Lanjutan yang Direkomendasikan

1. Selesai: riwayat remote diperiksa dan branch di-push (lihat bagian
   Repository dan Git).
2. Buka PR branch fitur ke `development`. Setelah workflow `Branch policy` dan
   `Tests` berjalan, pilih nama check-nya sebagai required status check; jangan
   menebak nama check sebelum workflow menjalankannya.
3. Selesai: code review baseline; temuan guard staging Shopee, guard ingestion
   iklan yang tidak teruji, dan pagination tanpa batas sudah diperbaiki.
4. Selesai: workflow CI `Tests` dan pin dependensi.
5. Validasi operasional Phase 2: Meta selesai 2026-12-11 (kesiapan dan
   ingestion dry-run lulus, nol campaign). Shopee selesai 2026-12-11: ekspor
   asli lulus dry-run (1.374 komisi). `--commit` ke staging hanya setelah
   disetujui. Ekspor berisi data pesanan: simpan di `imports/` (diabaikan git).
6. Pilih dan spesifikasikan pekerjaan berikutnya berdasarkan roadmap di bawah;
   jangan mengasumsikan detail fase yang belum ditetapkan.

## Peta Jalan sampai Penyelesaian

Ikuti status di `docs/ROADMAP.md` sebagai sumber status fase. Roadmap tersebut
menetapkan fase dan tema besar; fase mendatang belum memiliki acceptance
criteria lengkap. Jangan mengubah tema umum berikut menjadi implementasi
berdasarkan asumsi tanpa spesifikasi dan keputusan produk.

| Fase | Cakupan yang tercatat | Status/kriteria untuk handoff |
| --- | --- | --- |
| Phase 1 — Application Foundation | Konfigurasi, FastAPI, Pydantic Settings, PostgreSQL, model SQLAlchemy, logging terstruktur, keamanan secret, unit test, health check. | Selesai. Dependensi dipin; CI `Tests` tersedia. Pertahankan `ENABLE_META_WRITE=false`. |
| Phase 2 — Database Readiness & Integrations | PostgreSQL staging, Alembic, Meta read-only, ingestion Meta/Shopee idempoten yang dibatasi ke staging, parser, pagination, integration test. | Kode selesai, termasuk CLI ingestion staging. Akses Meta tervalidasi 2026-12-11 (`connected_empty`, dry-run lulus). Parser Shopee tervalidasi dengan ekspor asli 2026-12-11 (dry-run 1.374 komisi). Tertunda: akun belum punya campaign. |
| Phase 3 — Affiliate Intelligence & Profit Engine | Kaitan kampanye↔produk dan biaya↔komisi; revenue, net profit, ROAS, break-even; analisis produk/kampanye; rekomendasi scale/maintain/stop dengan rule-based engine. | Profit Engine V1.1 selesai: atribusi per produk + pemisahan komisi iklan/organik via Sub ID (`meta…`). Komisi Shopee asli sudah di staging; validasi ROAS/net profit menunggu spend Meta dari pilot. |
| Phase 4 — Hermes Agent & MCP Integration | Agent ke API internal, MCP server dan tools baca kampanye/insights/komisi/profit/rekomendasi, scheduler, agent memory, execution logs. | V1 selesai: MCP server stdio hanya-baca dan ringkasan profit harian untuk cron. Belum didaftarkan di Hermes Agent; cron belum dijadwalkan. |
| Phase 5 — Approval & Ads Control Engine | Approval via UI/Telegram, create/budget/pause/resume kampanye via Meta, policy validation, budget guard, spending limit, expiration, audit trail, kill switch. | V1 selesai tanpa Meta write (`services/ads_control/`): policy, budget guard, approval, kedaluwarsa, audit trail, kill switch. Eksekusi `blocked` selama `ENABLE_META_WRITE=false`. Keputusan cakupan 2026-12-12: Hermes tidak mengubah iklan (create campaign dan kontrol via Meta API keluar dari roadmap); approval resmi lewat UI lokal, Telegram hanya notifikasi. Rencana sisa: `docs/COMPLETION_PLAN.md`. |
| Phase 6 — Monitoring, Dashboard & Reporting | Dashboard afiliasi/Meta/Shopee/net profit, ranking produk, alert rugi dan budget, Grafana/Prometheus atau internal, laporan harian/mingguan. | V1 selesai (`reporting/`): dashboard HTML statis, alert, laporan harian/mingguan, tool MCP `monitoring_alerts`. Menunggu data nyata di staging; cron belum dijadwalkan. |
| Phase 7 — Controlled Live Pilot | Satu produk, kreatif milik sendiri/berizin, Rp50.000/hari, approval manual, monitoring harian, validasi komisi, evaluasi profit, uji pause/stop. | Perangkat selesai (`pilot/`, `docs/PILOT_RUNBOOK.md`); pilot langsung menunggu operator. Hermes tidak mengubah iklan. |

### Urutan kerja yang disarankan

1. **Tutup validasi operasional Phase 2:** verifikasi akses Meta read-only
   dengan credential lokal yang valid. Bila data campaign masih kosong, catat
   akun kosong; ingestion data nyata menunggu data sumber dan persetujuan untuk
   menulis ke staging.
2. **Rinci Phase 3:** sepakati sumber identitas klik/pelacakan untuk mengaitkan
   komisi Shopee ke campaign/ad. Tetapkan definisi revenue, atribusi, jendela
   atribusi, mata uang, refund/cancel, dan penanganan multi-campaign. Buat
   spesifikasi serta migration review jika perubahan skema diperlukan.
3. **Rancang akses operator:** putuskan apakah perlu API/dashboard, identitas
   pengguna, role, audit akses, dan batas data. Jangan mengekspos laporan akun
   melalui API tanpa autentikasi dan authorization.
4. **Rinci fase approval dan Meta change workflow:** tulis daftar aksi yang
   mungkin, batas nilai, approval manusia, idempotency, audit trail, simulasi,
   kill switch, dan rollback. Pertahankan write disabled sampai tiap aksi
   memiliki persetujuan eksplisit serta test yang sesuai.
5. **Rinci monitoring dan production readiness:** tetapkan log/metric/alert,
   retensi dan privasi, scheduler/queue bila dibutuhkan, retry/rate-limit,
   backup/restore drill, migrasi, deployment, rollback, serta runbook.
6. **Selesaikan melalui PR bertahap:** implementasikan di feature branch,
   jalankan tests dan pemeriksaan keamanan, siapkan PR ke `development`, lalu
   rilis melalui PR terpisah dari `development` ke `main` setelah review.

Setiap fase baru harus memiliki tujuan, non-goals, acceptance criteria, risiko,
strategi migrasi/rollback bila ada, dan bukti test. Status "selesai" berarti
criteria tersebut lulus, bukan sekadar kode telah ditulis.

## Catatan untuk Agen/Sesi Berikutnya

- Baca `AGENTS.md` dan dokumen ini sebelum melanjutkan.
- Status tes di atas adalah hasil terakhir yang tercatat, bukan hasil eksekusi
  baru pada sesi handoff.
- Jangan menyimpulkan kondisi database atau Meta terkini dari catatan historis;
  lakukan pemeriksaan read-only baru jika memang diperlukan dan diizinkan.
- Perbarui dokumen ini jika branch, commit, status Phase, tes, atau keputusan
  arsitektur berubah.
