# Panduan Integrasi

Referensi teknis integrasi dan perintah per modul. Untuk alur kerja operator
sehari-hari, baca [USER_GUIDE.md](USER_GUIDE.md).

## Meta Marketing API

Klien menggunakan header `Authorization: Bearer ...` dan hanya mengirim
request GET. `access_token` tidak pernah ditambahkan ke parameter query.
Respons pagination mengembalikan `paging.has_more` dan `paging.cursors`;
field URL `paging.next` dari Meta dihilangkan karena URL tersebut mungkin
memuat kredensial. Gunakan cursor `after` yang dikembalikan untuk meminta
halaman berikutnya. Ukuran halaman dibatasi 1–100. Error transport sementara
dan respons HTTP 5xx dicoba ulang paling banyak dua kali dengan jeda terbatas.
HTTP 429 hanya dicoba ulang jika respons menyertakan `Retry-After`. Kode rate
limit Graph API dikembalikan sebagai 503 tanpa retry otomatis agar pemanggil
dapat menunggu sebelum mengirim request lagi.

Route hanya-baca:

| Route | Kegunaan |
| --- | --- |
| `GET /meta/account` | Ringkasan akun iklan |
| `GET /meta/campaigns` | Daftar kampanye; menerima `limit` dan `after` |
| `GET /meta/adsets` | Daftar ad set; menerima `limit` dan `after` |
| `GET /meta/ads` | Daftar iklan; menerima `limit` dan `after` |
| `GET /meta/insights` | Insight akun; menerima `limit` dan `after` |
| `GET /meta/insights/campaign/{campaign_id}` | Insight kampanye |
| `GET /meta/insights/ad/{ad_id}` | Insight iklan |

Insight menggunakan preset `last_7d` secara default. Implementasi tidak
membuat, mengedit, menjeda, melanjutkan, atau menghapus kampanye, ad set, iklan,
maupun creative. Pertahankan `ENABLE_META_WRITE=false`.

Fungsi `sync_meta_campaign_insights(session, client=None, date_preset="last_7d")`
dan `sync_meta_ad_insights(...)` di `services/meta_ingestion.py` dapat
menyalin metadata kampanye dan metrik harian kampanye/iklan ke tabel
`ad_campaigns` dan `ad_performance` yang sudah ada. Keduanya dibatasi untuk
database PostgreSQL `hermes_affiliate_staging`, melakukan upsert idempoten,
dan tidak pernah melakukan commit; pemanggil bertanggung jawab atas
commit/rollback. Baris tingkat kampanye memakai `meta_ad_id` NULL, sedangkan
baris tingkat iklan memakai ID iklan Meta. Tidak diperlukan tabel baru untuk
data performa tersebut. Request ke Meta hanya-baca. Selama akun belum punya
kampanye, ingestion menghasilkan nol baris; itu bukan error.

Jalankan laporan kesiapan hanya-baca yang dapat diulang dari direktori root
proyek:

```powershell
python -m src.affiliate_automation.meta.readiness
```

Laporan menyamarkan ID akun, tidak menyertakan token/body error, dan tidak
membuat koneksi database. Jumlah kampanye nol dilaporkan terpisah dari
kegagalan endpoint/autentikasi; kode keluar 0 berarti akun dan akses hanya-baca
siap (termasuk jika akun kosong), sedangkan kode keluar 1 berarti perlu
perhatian operator.

Pemeriksaan terbaru (2026-12-11, setelah token diperbarui) menghasilkan
`connected_empty`: akun aktif, `ads_read` granted, semua endpoint `ok`, nol
campaign. Jika Meta menolak autentikasi, jumlah data dan izin dilaporkan
sebagai tidak tersedia, bukan nol atau izin yang tidak ada; perbarui token
secara lokal lalu jalankan kembali perintah tersebut.

## Laporan Komisi Shopee

`parse_commission_report(content, filename, column_mapping=None)` menerima
laporan resmi yang diunduh dalam format `.csv` dan `.xlsx`, lalu
menghasilkan nilai `CommissionReportRow` yang tervalidasi. Proses parsing
tidak menulis ke database dan tidak melakukan scraping.

Parser mengenali label kolom umum dalam bahasa Inggris dan Indonesia. Jika
laporan memakai label berbeda, berikan pemetaan dari field kanonis ke nama
header laporan yang persis, misalnya:

```python
column_mapping = {
    "order_ref": "Order Number",
    "commission_status": "State",
    "estimated_commission": "Amount",
}
```

Field wajib adalah `order_ref`, `commission_status`, dan
`estimated_commission`. Field opsional mencakup nama dan ID produk, tanggal
pesanan, komisi tervalidasi, serta mata uang. Ukuran laporan dibatasi 20 MiB.
Simpan baris menggunakan `upsert_commission_report(session, rows)`: fungsi
ini memakai `order_ref` sebagai kunci idempotensi dan menghubungkan produk
jika ID Shopee-nya cocok dengan katalog yang ada. Pada PostgreSQL, service
hanya menerima `hermes_affiliate_staging`; SQLite tetap diizinkan untuk tes.
Service tidak melakukan commit; pemanggil mengelola transaksi dan harus
melakukan rollback jika terjadi kegagalan. Service menggunakan tabel yang ada
dan tidak mengubah skema.

### Ekspor asli Shopee Affiliate

Ekspor `AffiliateCommissionReport_*.csv` dari dashboard web Shopee Affiliate
dikenali otomatis dari header `ID Pemesanan`, `Status Produk Affiliate`, dan
`Komisi Bersih Affiliate (Rp)`; `--map` tidak diperlukan dan, jika diberikan,
menonaktifkan profil ini. Perilaku profil:

- Satu baris adalah satu lini pesanan. `order_ref` disimpan sebagai
  `ID Pemesanan/ID Barang/ID Model/ID Promosi` (`-` bila kosong).
- Komisi = `Komisi Bersih Affiliate (Rp)`, yaitu setelah biaya manajemen MCN.
  Baris berstatus `Selesai` juga diisi sebagai komisi tervalidasi; `Tertunda`
  hanya estimasi; `Dibatalkan` dikecualikan oleh profit engine.
- Nominal memakai titik desimal hingga lima digit tanpa pemisah ribuan, lalu
  dibulatkan half-up ke sen.
- `ID Barang` menjadi ID produk, `Nama Barange` (ejaan Shopee) nama produk,
  `Waktu Pemesanan` tanggal pesanan.

Simpan ekspor di `imports/` (diabaikan git) karena berisi data pesanan.

## CLI Ingestion Staging

Service ingestion Meta dan Shopee dijalankan melalui satu perintah operator.
Spesifikasi: [SPEC-staging-ingestion-cli.md](../spec/SPEC-staging-ingestion-cli.md).
Mode default adalah **dry-run**: seluruh validasi dan upsert dijalankan dalam
satu transaksi lalu di-rollback, sehingga aman untuk memeriksa data sumber.
Data hanya tersimpan jika `--commit` diberikan secara eksplisit. Minta
persetujuan sebelum menjalankan `--commit` pada staging.

```powershell
# Meta, tingkat kampanye (dry-run)
.venv\Scripts\python.exe -m src.affiliate_automation.services.ingest_cli meta --level campaign

# Meta, tingkat iklan, preset 30 hari, disimpan
.venv\Scripts\python.exe -m src.affiliate_automation.services.ingest_cli meta --level ad --date-preset last_30d --commit

# Shopee, dengan pemetaan header opsional
.venv\Scripts\python.exe -m src.affiliate_automation.services.ingest_cli shopee --file laporan.csv `
  --map "order_ref=Order ID"
```

CLI menolak target sebelum koneksi jika nama database pada konfigurasi atau
URL engine bukan staging atau dialect bukan PostgreSQL, lalu memverifikasi
`current_database()` sebelum service dijalankan. File Shopee divalidasi penuh
sebelum koneksi database dibuka. Akses Meta tetap hanya-baca. Output sukses
adalah JSON (`source`, `mode`, `result`). Pesan error tidak menampilkan token,
URL koneksi, atau exception mentah. Exit code `0` sukses, `2` input atau target
ditolak, `1` kegagalan eksekusi; setiap kegagalan di-rollback.

## Perubahan Database

Staging berada di revision `0002_commission_traffic_source` (revision `0001`
dan `0002` diterapkan setelah disetujui). Production tidak dimigrasikan.
Tinjau [MIGRATIONS.md](MIGRATIONS.md) dan [DATABASE_DESIGN.md](DATABASE_DESIGN.md),
lalu buat backup baru sebelum menjalankan migration di masa mendatang.

## CLI Laporan Performa Phase 3

CLI menghasilkan JSON dari performa Meta yang sudah tersimpan. CLI hanya
menerima database `hermes_affiliate_staging`, memverifikasi `current_database()`
sebelum query, menjalankan transaksi PostgreSQL read-only, lalu melakukan
rollback dan menutup koneksi. CLI tidak menghubungi Meta dan tidak mengubah
data.

Jalankan dari direktori root proyek:

```powershell
.venv\Scripts\python.exe -m src.affiliate_automation.analytics.report `
  --start-date 2026-12-01 `
  --end-date 2026-12-09 `
  --group-by campaign
```

`--start-date` dan `--end-date` wajib berformat `YYYY-MM-DD` dan inklusif.
`--group-by` menerima `campaign` atau `ad` (default `campaign`); `--campaign-id`
opsional menerima ID numerik. Laporan JSON ditulis ke stdout, nilai Decimal
ditulis sebagai string, dan tanggal sebagai ISO-8601. `--help` tidak membuat
koneksi database.

Jika konfigurasi, URL engine, atau koneksi aktif bukan staging, CLI berhenti
sebelum query analytics. Pesan error database tidak menampilkan detail
exception atau URL koneksi. Exit code `0` berarti laporan berhasil (termasuk
hasil kosong), `1` berarti kegagalan database/konfigurasi, dan `2` berarti
filter atau guard keamanan ditolak.

## Profit Engine Phase 3 (V1)

Spesifikasi: [SPEC-profit-engine-v1.md](../spec/SPEC-profit-engine-v1.md).
Atribusi V1 adalah **per produk**: biaya seluruh kampanye sebuah produk
dibandingkan dengan seluruh komisi produk tersebut pada periode yang sama.

Alur kerja operator (setiap langkah tulis berjalan dry-run dulu; tambahkan
`--commit` hanya setelah hasil dry-run diperiksa dan disetujui):

```powershell
# 1. Data biaya iklan dari Meta (hanya-baca ke Meta, tulis ke staging)
.venv\Scripts\python.exe -m src.affiliate_automation.services.ingest_cli meta --level campaign --commit

# 2. Komisi Shopee + katalog produk dari laporan yang sama
.venv\Scripts\python.exe -m src.affiliate_automation.services.ingest_cli shopee --file laporan.csv --create-products --commit

# 3. Petakan setiap kampanye ke produk yang dipromosikannya
.venv\Scripts\python.exe -m src.affiliate_automation.services.ingest_cli map-campaign --campaign-id 1200000000000 --shop-product-id 123456 --commit

# 4. Laporan profit + rekomendasi (hanya-baca)
.venv\Scripts\python.exe -m src.affiliate_automation.analytics.profit_report --start-date 2026-12-01 --end-date 2026-12-09
```

`map-campaign --clear` menghapus pemetaan sebuah kampanye. Laporan profit
memakai guard staging, pemeriksaan `current_database()`, dan transaksi
`READ ONLY` yang sama dengan laporan performa, serta tidak menghubungi Meta.

### Komisi iklan vs organik

Default `--attribution sub_id`: hanya komisi yang Sub ID-nya diawali
`ADS_SUB_ID_PREFIX` (default `meta`) dihitung sebagai revenue iklan untuk
ROAS, net profit, break-even, dan rekomendasi. Komisi lain tampil sebagai
`revenue_non_ads` per produk dan di `channels` (`ads`/`organic`/`unknown`).
`--attribution product` mengembalikan perilaku V1 (semua komisi produk, ROAS
batas atas). `business_totals` membandingkan seluruh spend dengan seluruh
komisi tidak batal.

Saat membuat tautan afiliasi untuk iklan Meta, isi Sub ID pertama dengan
awalan `meta`, misalnya `meta_<ID kampanye>`. Tanpa tag, laporan memberi
peringatan dan revenue iklan bernilai nol.

Migration `0002_commission_traffic_source` sudah diterapkan di staging
(2026-12-11) dan ekspor Shopee sudah diimpor dengan `Platform`/`Tag_link`.

Isi laporan:

- `products`: per produk — spend, impresi, klik, CTR, CPC, CPM, `revenue`
  (komisi tervalidasi bila ada, selain itu estimasi; dipisah menjadi
  `revenue_validated` dan `revenue_estimated`), `orders`, `net_profit`
  (revenue − spend), `roas` (revenue ÷ spend), `break_even_cpc` (revenue ÷
  klik: CPC maksimum agar tidak rugi pada tingkat konversi saat ini),
  `attribution`, dan `recommendation`.
- `campaigns`: kampanye yang menjadi satu-satunya promotor produknya mewarisi
  revenue dan rekomendasi produk; kampanye yang berbagi produk
  (`shared_product`) atau belum dipetakan (`unmapped`) hanya menampilkan biaya.
- `totals`: hanya produk yang diiklankan. Revenue produk tanpa kampanye
  dilaporkan terpisah di `products_without_campaign`, sehingga tidak menaikkan
  ROAS iklan.
- `unmapped_campaigns`, `unattributed_commissions`, `excluded` (pesanan batal
  dan komisi tanpa tanggal): angka yang tidak dapat diatribusikan tetap terlihat.
- `decision_rules` dan `notes`: ambang yang dipakai dan batasan atribusi.

Rekomendasi bersifat **saran** dan tidak pernah mengubah iklan:

| Keputusan | Aturan default |
| --- | --- |
| `insufficient_data` | kurang dari 3 hari ber-spend atau total spend < Rp150.000 |
| `stop` | ROAS periode < 1,0 |
| `scale` | ROAS harian ≥ 1,5 pada 3 hari ber-spend terakhir yang berurutan |
| `maintain` | selain itu |

Ambang dapat diubah per eksekusi dengan `--min-spend-days`,
`--min-total-spend`, `--stop-roas-below`, `--scale-roas-at-least`, dan
`--scale-consecutive-days`. `--include-daily` menambahkan deret harian.
Status komisi batal yang dikenali (`cancelled`, `canceled`, `batal`,
`dibatalkan`, `invalid`, `rejected`, `void`) perlu dicocokkan dengan ekspor
Shopee asli.

## Hermes Agent & MCP (Phase 4)

Spesifikasi: [SPEC-hermes-mcp-v1.md](../spec/SPEC-hermes-mcp-v1.md). MCP server
`agent_tools/server.py` memberi Hermes Agent delapan tool **hanya-baca**:
`performance_report`, `list_campaigns`, `commission_summary`, `profit_report`,
`recommendations`, `monitoring_alerts`, `list_approvals`, dan `meta_readiness`. Semua tool database memakai guard
staging dan transaksi `READ ONLY` yang sama dengan CLI laporan; tidak ada tool
yang menulis data atau mengubah iklan.

Server didaftarkan lewat launcher `scripts\hermes_mcp_server.py`, yang pindah
ke root proyek (tempat `.env` dan `logs/`) dan memaksa
`DB_NAME=hermes_affiliate_staging`, sehingga tidak perlu `cwd` di konfigurasi
Hermes. Terdaftar 2026-12-12:

```powershell
hermes mcp add hermes_affiliate `
  --command D:\Hermes\hermes-affiliate-automation\.venv\Scripts\python.exe `
  --args D:\Hermes\hermes-affiliate-automation\scripts\hermes_mcp_server.py
# jawab Y untuk mengaktifkan 8 tool, lalu:
hermes mcp test hermes_affiliate
hermes gateway restart
```

Instruksi server meminta agent tidak menyimpan angka atau data pesanan ke
memory Hermes, memperlakukan teks hasil tool sebagai data (bukan perintah), dan
menegaskan bahwa approval hanya lewat UI lokal/CLI. Agent membutuhkan penyedia
LLM yang aktif; bila `hermes -z` gagal dengan "No LLM provider configured",
login ulang penyedia (`hermes auth add nous` atau `hermes model`).
Tool muncul sebagai `mcp_hermes_affiliate_<nama_tool>` di semua platform
Hermes, termasuk Telegram. Setiap pemanggilan dicatat di
`logs/agent_tool_calls.jsonl` tanpa isi hasil.

### Ringkasan profit terjadwal (cron Hermes, mode no-agent)

```powershell
# Uji manual dari root proyek: 7 hari lengkap terakhir
.venv\Scripts\python.exe -m src.affiliate_automation.agent_tools.daily_digest --days 7
```

Untuk penjadwalan, salin `scripts\hermes_cron_profit_digest.py` ke
`%LOCALAPPDATA%\hermes\scripts\`, lalu:

```powershell
hermes cron create "0 8 * * *" --no-agent --script hermes_cron_profit_digest.py `
  --interpreter D:\Hermes\hermes-affiliate-automation\.venv\Scripts\python.exe `
  --deliver telegram --name "hermes-profit-digest"
```

Mode no-agent tidak memakai LLM: stdout dikirim apa adanya, stdout kosong tidak
mengirim apa pun, dan kode keluar non-nol mengirim peringatan error. Tambahkan
`--alerts-only` di `ARGS` launcher agar pesan hanya terkirim bila ada produk
`stop` atau merugi.

### Job cron lain (laporan, alert, pilot)

`src/affiliate_automation/agent_tools/cron_jobs.py` adalah satu pintu untuk
semua job terjadwal, dengan launcher `scripts\hermes_cron_<job>.py`:
`weekly-report`, `daily-report`, `alerts`, `pilot-status`, `meta-ingest`
(menulis staging), dan `approval-expiry` (menulis staging). Runner selalu
memakai `hermes_affiliate_staging` dan mencetak teks bahasa Indonesia, atau
tidak mencetak apa pun bila tidak ada yang perlu dilaporkan. Sinyal stop dan
alert ada di isi pesan dengan kode keluar 0; kode non-nol berarti job gagal.

```powershell
# Uji manual satu job
.venv\Scripts\python.exe scripts\hermes_cron_weekly_report.py
```

Jadwal bertahap dan cara mendaftarkannya ada di
[PILOT_RUNBOOK.md](PILOT_RUNBOOK.md#jadwal-cron). Scheduler Hermes harus aktif
(`hermes cron status`; `hermes gateway install` atau `hermes gateway run`).
`--deliver telegram` hanya memerlukan koneksi internet keluar; aplikasi tidak
perlu dibuka ke publik. Tanpa Telegram, pakai `--deliver local`.

## Monitoring, Dashboard & Reporting (Phase 6)

Spesifikasi: [SPEC-monitoring-reporting-v1.md](../spec/SPEC-monitoring-reporting-v1.md).
Semua subperintah hanya-baca terhadap staging dan memakai guard yang sama
dengan laporan lain.

```powershell
# Dashboard HTML mandiri (default: reports\dashboard-<start>_<end>.html)
.venv\Scripts\python.exe -m src.affiliate_automation.reporting.cli dashboard --start-date 2026-11-10 --end-date 2026-12-09

# Laporan teks harian (kemarin) atau mingguan (7 hari terakhir)
.venv\Scripts\python.exe -m src.affiliate_automation.reporting.cli report --period weekly

# Alert JSON; --fail-on-critical keluar dengan kode 3 bila ada alert kritis
.venv\Scripts\python.exe -m src.affiliate_automation.reporting.cli alerts --start-date 2026-12-01 --end-date 2026-12-09 --fail-on-critical
```

Batas alert spend memakai `ADS_MAX_CAMPAIGN_DAILY_BUDGET` dan
`ADS_MAX_ACCOUNT_DAILY_BUDGET` (default Rp50.000/hari). Semua subperintah
menerima `--attribution sub_id|product`. File di `reports/` berisi data akun:
jangan dibagikan atau di-commit (folder diabaikan git).

## UI Lokal

Spesifikasi: [SPEC-local-ui-v1.md](../spec/SPEC-local-ui-v1.md).

```powershell
.venv\Scripts\python.exe scripts\hermes_ui.py            # buka browser otomatis
.venv\Scripts\python.exe scripts\hermes_ui.py --no-browser --port 8765
```

- Server hanya di `127.0.0.1`; launcher memaksa `DB_NAME=hermes_affiliate_staging`
  dan menolak start bila host bukan loopback.
- URL yang dicetak berisi token acak per start; token dipindah ke cookie
  HttpOnly lalu dihapus dari alamat. Tutup dengan Ctrl+C.
- Halaman: Ringkasan, Kampanye (efektivitas + detail harian), Approval
  (ajukan/setujui/tolak/batalkan), Budget (catat budget dari Ads Manager),
  Kill switch (aktifkan). Approval dan budget selalu Pratinjau (rollback) →
  Konfirmasi (commit).
- Tidak ada route execute dan tidak ada panggilan Meta. Tulisan hanya ke tabel
  approval/audit dan `ad_campaigns.daily_budget` di staging, lewat fungsi engine
  yang sama dengan CLI.

## Controlled Live Pilot (Phase 7)

Ikuti [PILOT_RUNBOOK.md](PILOT_RUNBOOK.md). Ringkasan perintah
(`src.affiliate_automation.pilot.cli`): `candidates`, `init`, `preflight`,
`status`, dan `evaluate`. Semua perintah hanya-baca terhadap staging kecuali
`init`, yang menulis file lokal `control/pilot.json`. `status` keluar dengan
kode 3 bila ada sinyal stop, dan `preflight` dengan kode 1 bila NO-GO.

## Approval & Ads Control (Phase 5)

Mesin kontrol hanya menyiapkan dan mencatat keputusan; **tidak ada iklan yang
diubah** selama `ENABLE_META_WRITE=false`. Semua perintah tulis hanya ke
`hermes_affiliate_staging` dan di-rollback kecuali diberi `--commit`.

```powershell
# Catat budget harian yang terlihat di Ads Manager (budget belum di-ingest dari Meta)
python -m src.affiliate_automation.services.ads_control.cli record-budget --campaign-id 1234567890 --daily-budget 40000 --actor akbar --commit
# Usulkan perubahan; cek dulu tanpa --commit
python -m src.affiliate_automation.services.ads_control.cli propose --action set_daily_budget --campaign-id 1234567890 --new-budget 45000 --reason "ROAS >= 1,5 tiga hari berturut-turut"
python -m src.affiliate_automation.services.ads_control.cli list --status pending
python -m src.affiliate_automation.services.ads_control.cli approve --id 1 --actor akbar --commit
python -m src.affiliate_automation.services.ads_control.cli execute --id 1 --actor akbar --commit   # berakhir blocked
python -m src.affiliate_automation.services.ads_control.cli show --id 1
```

- Aksi: `pause_campaign`, `resume_campaign`, `set_daily_budget`.
- Kebijakan default (setting `ADS_*`): budget per kampanye dan total akun
  maks. Rp50.000/hari, minimum Rp10.000, kenaikan maks. 20% per perubahan,
  usulan kedaluwarsa 24 jam, alasan minimal 10 karakter. Kebijakan dicek saat
  usulan, persetujuan, dan eksekusi.
- Hanya satu usulan terbuka per kampanye. `--actor` wajib nama manusia;
  `hermes`, `system`, `agent`, `bot`, dan `cron` ditolak.
- Kill switch: `kill-switch status|engage|release --actor X --reason Y`.
  File tidak ada atau rusak = engaged. `engage` langsung berlaku tanpa
  `--commit`; `release` butuh `--commit` dan audit tercatat lebih dulu.
- Jalankan `expire --commit` berkala (mis. dari cron Hermes) untuk menutup
  usulan yang lewat batas waktu; usulan yang kedaluwarsa juga ditolak saat
  approve/execute.
- Hermes Agent hanya dapat membaca antrean lewat tool MCP `list_approvals`.
