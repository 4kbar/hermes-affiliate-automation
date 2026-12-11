# Spesifikasi: Monitoring, Dashboard & Reporting — Phase 6 V1

Status: implementasi V1; menunggu peninjauan dan data nyata di staging.

## Tujuan

Memberi operator satu tempat untuk melihat performa afiliasi, Meta Ads,
komisi Shopee, dan net profit; memantau kampanye; mengurutkan produk; dan
menerima alert untuk iklan yang merugi serta spend yang melewati batas budget.
Semua bersifat hanya-baca terhadap staging dan tidak mengubah iklan.

## Keputusan V1

1. **Dashboard internal statis, bukan Grafana/Prometheus atau endpoint API.**
   API belum memiliki autentikasi, sehingga data akun tidak boleh dibuka lewat
   HTTP. CLI menghasilkan satu file HTML mandiri (tanpa aset eksternal, tanpa
   JavaScript dari luar) di `reports/`, yang diabaikan git. Grafana/Prometheus
   dapat ditinjau lagi setelah ada autentikasi dan kebutuhan metrik real-time.
2. **Sumber data:** profit engine (mode atribusi sama: default `sub_id`),
   ringkasan komisi, dan baris performa tingkat kampanye (`meta_ad_id` NULL).
3. **Alert** (status tetap: `critical`, `serious`, `warning`):
   - `loss_making` (critical): produk beriklan dengan rekomendasi `stop`.
   - `negative_net` (serious): produk beriklan dengan net profit < 0 tanpa
     rekomendasi `stop` (mis. data belum cukup).
   - `account_over_cap` (critical): total spend akun pada satu hari melebihi
     `ADS_MAX_ACCOUNT_DAILY_BUDGET`.
   - `campaign_over_cap` (critical): spend kampanye pada satu hari melebihi
     `ADS_MAX_CAMPAIGN_DAILY_BUDGET`.
   - `campaign_over_budget` (warning): spend kampanye pada satu hari melebihi
     `daily_budget` kampanye yang tercatat (Meta dapat membelanjakan lebih dari
     budget harian pada hari tertentu; alert ini untuk ditinjau).
   - `stale_spend` (warning): kampanye berstatus aktif tanpa baris spend pada
     dua hari terakhir periode.
   - `unmapped_spend` dan peringatan atribusi profit engine (warning).
4. **Ranking produk:** berdasarkan total komisi tidak batal (iklan + non-iklan),
   dengan revenue iklan, spend, net profit iklan, ROAS, dan rekomendasi.
5. **Laporan periodik teks** untuk Telegram/cron Hermes: `daily` (kemarin vs
   hari sebelumnya) dan `weekly` (7 hari terakhir vs 7 hari sebelumnya), berisi
   KPI dengan perubahan, 5 produk teratas, dan alert.
6. **Kesegaran data:** laporan, dashboard, dan alert teks menampilkan tanggal
   komisi dan spend terbaru di staging (tidak dibatasi periode). Komisi dianggap
   belum mutakhir bila tanggal pesanan terbaru lebih dari 2 hari sebelum akhir
   periode; laporan lalu menyarankan impor ekspor Shopee terbaru.
7. **Alert teks** (`alerts --format text`): kosong bila tidak ada alert,
   sehingga job cron tidak mengirim pesan.

## Komponen

- `reporting/monitoring.py`: `build_monitoring` (KPI, deret harian, ranking,
  kampanye, alert) dan `period_report` (laporan teks); fungsi alert murni.
- `reporting/html.py`: `render_dashboard` — HTML mandiri dengan grafik SVG,
  tooltip, tabel alternatif, mode gelap, dan seluruh teks di-escape.
- `reporting/cli.py`: subperintah `dashboard`, `report`, dan `alerts`; memakai
  guard staging dan transaksi `READ ONLY` yang sama dengan laporan lain.
- Tool MCP hanya-baca `monitoring_alerts`.

## Di Luar Cakupan V1

- Grafana/Prometheus, endpoint dashboard, dan autentikasi API.
- Penjadwal sendiri. Pengiriman memakai cron Hermes Agent (mode `--no-agent`)
  lewat `agent_tools/cron_jobs.py` dan launcher `scripts/hermes_cron_*.py`;
  lihat `docs/PILOT_RUNBOOK.md` bagian "Jadwal cron".
- Alert real-time di luar data yang sudah di-ingest ke staging.
