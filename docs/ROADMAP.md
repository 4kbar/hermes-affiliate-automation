# Peta Jalan Pengembangan Hermes

Diperbarui 2026-12-12. Status mencerminkan kode yang telah diperiksa dan
validasi yang tercatat, bukan asumsi bahwa sebuah perintah berhasil.

Roadmap terdiri atas tujuh fase yang ditetapkan pemilik proyek: Application
Foundation, Database Readiness & Integrations, Affiliate Intelligence & Profit
Engine, Hermes Agent & MCP Integration, Approval & Ads Control Engine,
Monitoring/Dashboard/Reporting, dan Controlled Live Pilot. Setiap fase baru
memerlukan spesifikasi dengan tujuan, non-goals, acceptance criteria, risiko,
dan bukti tes sebelum implementasi.

## Laporan Progres

Diperbarui setiap kali kode selesai diubah. 2026-12-14: job cron `meta-ingest`
diam bila berhasil dan hanya mengirim pesan saat gagal; alert cukup dari job
`alerts` (sebelumnya alert yang sama terkirim sampai empat kali sehari). Nilai
tidak berubah. 2026-12-13: UI lokal memakai
`Referrer-Policy: same-origin` supaya formulir konfirmasi tidak ditolak
"Asal permintaan tidak dikenal"; nilai tidak berubah. Juga 2026-12-13: `pilot init` hanya
menerima Sub ID huruf dan angka (Shopee menolak `_` dan `-`); contoh menjadi
`metapilot1`. Nilai tidak berubah. 2026-12-12, Tahap 1
[COMPLETION_PLAN](COMPLETION_PLAN.md): MCP server terdaftar di Hermes Agent
lewat launcher `scripts/hermes_mcp_server.py` (8 tool, koneksi teruji, panggilan
tool nyata ke staging tercatat di log); job `hermes-daily-report` (08:00) dan
`hermes-alerts` (19:30) terjadwal; memory Hermes dicek (aktif, kosong) dan
larangan menyimpan data proyek masuk instruksi server; tes integrasi PostgreSQL
dijalankan ulang dan lulus. Laporan harian pertama terkirim 2026-12-12 08:00
(`Last run ok`), sehingga butir laporan harian & mingguan menjadi ✅ (78% → 79%).
Setelah login ulang Nous Portal dan pindah ke model gratis
(`upstage/solar-mini-4-5:free`; saldo Nous $0, model berbayar ditolak), agent
menjawab "ada approval pending?" lewat tool `list_approvals` (setelah konteks
proyek ditambahkan ke `SOUL.md` Hermes) dan folder memory tetap kosong: butir integrasi dan memory menjadi ✅ (79% → 80%). Tahap 1 selesai. Sebelumnya, keputusan cakupan
pemilik proyek (lihat [COMPLETION_PLAN.md](COMPLETION_PLAN.md#keputusan-cakupan-2026-12-12)):
Phase 5 tidak mencakup pembuatan kampanye dan kontrol iklan via Meta API
(Hermes tidak mengubah iklan; dua butir dikeluarkan, total butir 71 → 69), dan
UI lokal adalah saluran approval resmi, Telegram hanya untuk notifikasi
(butir approval menjadi ✅). Progres naik dari 75% ke 78%. Juga 2026-12-12
(hanya dokumentasi): panduan pengguna `docs/USER_GUIDE.md`, dokumen disinkronkan
dengan kondisi kode, folder `tasks/` yang sudah selesai dihapus. Sebelumnya
2026-12-11: ambang stop
pilot yang bisa diatur (bawaan ROAS 1,2), mode budget total, output teks untuk
status pilot dan alert, baris kesegaran data, serta runner dan launcher cron
Hermes per job (`agent_tools/cron_jobs.py`, `scripts/hermes_cron_*.py`).
Scheduler Hermes aktif (login item Windows) dan job `hermes-weekly-report`
terdaftar (Senin 08:00 WIB, kirim ke bot Telegram Hermes). Pengiriman
terverifikasi: pesan tes dan satu jalan manual laporan mingguan sampai di
Telegram. Nilai tidak berubah: laporan harian dan job pilot belum dijadwalkan.
UI lokal selesai (`ui/`, `scripts/hermes_ui.py`, spesifikasi
`spec/SPEC-local-ui-v1.md`): Ringkasan, efektivitas per kampanye, approval,
pencatatan budget, dan kill switch di 127.0.0.1 dengan token akses, cek
Host/Origin dan CSRF. Nilai belum berubah: butir Phase 5 "approval via
UI/Telegram" tetap 🟡 karena approval lewat Telegram belum ada, dan butir
monitoring kampanye Phase 6 menunggu data kampanye Meta.

**Cara hitung:** setiap butir roadmap bernilai 1 jika selesai dan terverifikasi
(✅), 0,5 jika kodenya ada tetapi belum tervalidasi dengan data nyata atau
cakupannya baru sebagian (🟡), dan 0 jika belum dikerjakan (⬜). Butir yang
kebenarannya bergantung pada format data sumber atau aturan atribusi (misalnya
revenue dan ROAS) tetap 🟡 sampai divalidasi dengan data nyata, meskipun sudah
lulus tes dengan data tiruan. Persentase
fase = nilai ÷ jumlah butir. Progres keseluruhan = total nilai ÷ total butir
(69), sehingga setiap butir berbobot sama. Angka ini mengukur cakupan, bukan
usaha atau waktu yang tersisa.

| Fase | Nilai | Progres |
| --- | --- | --- |
| Phase 1 — Application Foundation | 9 / 9 | `██████████` 100% |
| Phase 2 — Database Readiness & Integrations | 9,5 / 10 | `██████████` 95% |
| Phase 3 — Affiliate Intelligence & Profit Engine | 7 / 11 | `██████░░░░` 64% |
| Phase 4 — Hermes Agent & MCP Integration | 8,5 / 9 | `█████████░` 94% |
| Phase 5 — Approval & Ads Control Engine | 10 / 11 | `█████████░` 91% |
| Phase 6 — Monitoring, Dashboard & Reporting | 7 / 10 | `███████░░░` 70% |
| Phase 7 — Controlled Live Pilot | 4,5 / 9 | `█████░░░░░` 50% |
| **Keseluruhan** | **55,5 / 69** | `████████░░` **80%** |

Langkah menuju 100% dan keputusan yang diperlukan: [COMPLETION_PLAN.md](COMPLETION_PLAN.md).

<details>
<summary>Rincian butir per fase</summary>

**Phase 1** — ✅ struktur & konfigurasi · ✅ FastAPI · ✅ Pydantic Settings ·
✅ koneksi PostgreSQL · ✅ model SQLAlchemy · ✅ structured logging ·
✅ keamanan & secret · ✅ unit test + CI · ✅ health check

**Phase 2** — ✅ PostgreSQL staging · ✅ Alembic migration · ✅ Meta API
read-only · ✅ account/campaign/ad set/ads/insights · 🟡 ingestion Meta (belum
dengan data nyata) · ✅ parser Shopee (ekspor asli tervalidasi 2026-12-11) · ✅ ingestion
komisi · ✅ upsert idempoten · ✅ pagination & error handling · ✅ integration
test

**Phase 3** — 🟡 kampanye ↔ produk (CLI `map-campaign` + katalog produk) ·
🟡 biaya iklan ↔ komisi (pemisahan iklan/organik via Sub ID) · ✅ ad spend · ✅ commission revenue (data nyata staging 2026-12-11) · 🟡 net profit ·
🟡 ROAS/CPC/CPM/CTR · 🟡 break-even (break-even CPC) · 🟡 analisis produk ·
🟡 analisis kampanye · 🟡 rekomendasi scale/maintain/stop (tampil di CLI
laporan profit) · ✅ rule-based decision engine. Semua 🟡 menunggu validasi
data nyata.

**Phase 4** — ✅ integrasi Hermes Agent (terdaftar dan terhubung
2026-12-12; pertanyaan apa adanya "ada approval pending?" dan pertanyaan komisi dijawab
lewat tool dengan model gratis Nous Portal, 2026-12-12; konteks proyek ditambahkan ke `%LOCALAPPDATA%\hermes\SOUL.md` karena model kecil
sempat membaca "ada" sebagai nama orang) · ✅ MCP server · ✅ tools data kampanye ·
✅ tools insights · ✅ tools komisi Shopee · ✅ tools analisis profit ·
✅ tools rekomendasi · 🟡 scheduler & automated workflow (launcher cron per
job siap dan teruji di staging; scheduler aktif, `hermes-weekly-report`
terdaftar 2026-12-11, pengiriman Telegram terverifikasi; job lain belum
dijadwalkan) · ✅ agent memory &
execution logs (log eksekusi JSONL terisi; aturan memory di instruksi server;
setelah uji agent folder memory Hermes tetap kosong)

**Phase 5** — ✅ approval workflow (propose → approve/reject/cancel →
execute, transisi atomik) · ✅ approval via UI lokal (saluran resmi;
Telegram hanya notifikasi, keputusan 2026-12-12) · 🟡 penyesuaian budget
(usulan + approval + perubahan manual di Ads Manager + `record-budget`;
menunggu bukti di pilot) · 🟡 pause/resume (usulan + approval + perubahan
manual, terverifikasi lewat ingestion; menunggu uji pause di pilot) ·
✅ policy validation · ✅ budget guard ·
✅ spending limit (budget harian kampanye dicatat operator; belum di-ingest
dari Meta) · ✅ approval expiration · ✅ audit trail · ✅ kill switch
(fail-closed) · ✅ seluruh perubahan wajib persetujuan manusia

Di luar cakupan sejak 2026-12-12 (tidak dihitung): pembuatan kampanye dan
kontrol iklan via Meta Marketing API. Bila kelak dibutuhkan, rencanakan sebagai
fase baru dengan spesifikasi dan izin terpisah.

**Phase 6** — 🟡 dashboard afiliasi · 🟡 dashboard Meta Ads · ✅ dashboard
komisi Shopee (data nyata staging) · 🟡 dashboard net profit · 🟡 monitoring
kampanye · ✅ ranking produk (data nyata staging) · 🟡 alert iklan merugi ·
🟡 alert budget · ✅ dashboard internal (dipilih sebagai pengganti
Grafana/Prometheus) · ✅ laporan harian & mingguan (mingguan terkirim; harian
terkirim pertama kali 2026-12-12 08:00). Butir 🟡 yang tersisa menunggu data kampanye Meta.

**Phase 7** — 🟡 satu produk (`pilot candidates` dari data nyata) · 🟡 kreatif
milik sendiri/berizin (dicatat di definisi pilot) · 🟡 budget Rp50.000/hari
ditegakkan · 🟡 persetujuan manual sebelum berjalan (gerbang `preflight`) ·
🟡 monitoring harian · 🟡 validasi komisi aktual · 🟡 evaluasi profit · 🟡 uji
pause/stop · 🟡 evaluasi scale-up. Perangkat selesai dan teruji; semua butir
menunggu pilot sungguhan yang dijalankan operator.

</details>

## Phase 1 — Application Foundation

**Status: selesai.** FastAPI, Pydantic Settings, model SQLAlchemy, pemeriksaan
kesehatan PostgreSQL, logging terstruktur, klien Meta hanya-baca, dan unit test
tersedia. `ENABLE_META_WRITE` harus tetap `false`.

## Phase 2 — Database Readiness & Integrations

**Status: implementasi selesai; akses Meta siap, menunggu data nyata.** Pada
2026-12-11, setelah token diperbarui, pemeriksaan kesiapan menghasilkan
`connected_empty` (akun aktif, IDR, `ads_read` granted, semua endpoint `ok`,
nol campaign) dan ingestion Meta dry-run ke staging berjalan tanpa error (0
campaign, 0 baris, di-rollback). Ingestion nyata menunggu campaign tersedia.
Parser Shopee tervalidasi dengan ekspor asli `AffiliateCommissionReport`
(1.374 baris, Okt–Des 2026): dry-run ke staging lulus (1.374 komisi, 118
produk, di-rollback); total komisi bersih cocok dengan hitungan independen.

Selesai:

- Database staging PostgreSQL 17 dibuat dari backup custom yang sudah
  diverifikasi.
- Setelah migration, staging memiliki tujuh tabel aplikasi serta ledger
  Alembic `alembic_version`. Saat itu seluruh tabel kosong; sejak 2026-12-11
  staging berisi data komisi Shopee asli (lihat Phase 3).
- Revision `0001_daily_performance_identity` diterapkan ke staging setelah
  disetujui. Revision tercatat, jumlah duplikasi nol, index unik ternormalisasi
  valid dan siap digunakan, serta constraint lama tidak ada. Production tidak
  menjadi target.
- Perbandingan hanya-baca terbaru memastikan encoding, locale, owner database
  dan tabel, seluruh 67 kolom aplikasi, tujuh pemetaan kepemilikan sequence,
  grants, serta jumlah baris nol cocok antara production dan staging.
  Perbedaan yang diharapkan adalah constraint unik aplikasi lama di production
  dibanding index unik ternormalisasi di staging; staging juga memiliki ledger
  Alembic.
- `affiliate_app` memiliki tabel hasil restore, dapat terkoneksi dan membuat
  objek di staging, serta tidak memiliki atribut cluster `CREATEDB`.
- Endpoint Meta hanya-baca menyediakan akun, kampanye, ad set, iklan, serta
  insight tingkat akun/kampanye/iklan, dengan pagination cursor dan retry
  terbatas.
- Parser CSV/XLSX Shopee memvalidasi header dan nilai laporan; service upsert
  terpisah dengan transaksi milik pemanggil menyimpan komisi secara idempoten
  berdasarkan `order_ref` dan menghubungkan ID produk Shopee yang dikenal.
- Pembuatan SQL Alembic offline tidak lagi memuat secret aplikasi.

Implementasi dan validasi integrasi:

- Service ingestion Meta dibatasi untuk staging dan memakai transaksi milik
  pemanggil. Service menyalin metadata kampanye serta insight harian tingkat
  kampanye/iklan ke skema yang sudah ada. Upsert-nya idempoten, mewajibkan
  PostgreSQL staging, tidak melakukan commit, serta tidak diekspos sebagai
  route API atau job terjadwal. Metrik tingkat iklan memakai key
  `meta_ad_id` yang sudah ada; tidak diperlukan migration.
- Unit test mencakup upsert idempoten berbasis mock, pagination, validasi
  input, validasi sebelum penulisan, akun kosong, dan penolakan target database
  selain staging; seluruh tes: 47 lulus.
- Tes integrasi PostgreSQL opt-in memverifikasi persistensi performa Meta
  idempoten dan upsert komisi Shopee beserta tautan produk dalam schema
  terisolasi. Tes dijalankan pada cluster PostgreSQL 17 sementara; staging dan
  production tidak digunakan.
- Validasi Meta langsung hanya-baca memastikan akun aktif, izin `ads_read`
  tersedia, dan request akun, kampanye, ad set, iklan, izin, serta insight akun
  berhasil. Jumlah kampanye, ad set, iklan, dan insight adalah nol. Hasil nol
  diperlakukan sebagai akun kosong yang dapat diakses, bukan error izin.
- Menambahkan CLI kesiapan lokal yang dapat dijalankan ulang menggunakan
  helper publik `get_permissions`. Laporan menyamarkan ID akun, tidak
  menampilkan token/body error, dan membedakan jumlah yang tidak tersedia
  akibat error autentikasi dari koleksi yang kosong.
- Token Meta sempat ditolak (autentikasi gagal); setelah token diperbarui
  pada 2026-12-11, pemeriksaan kesiapan kembali lulus (`connected_empty`).
- Tidak ada tabel metadata ad set/iklan terpisah. Kebutuhan saat ini tercakup
  pada performa harian kampanye/iklan; metadata objek dapat direncanakan
  kemudian jika kebutuhan laporan mendukungnya.

Penutupan Phase 2 — bagian kode (2026-12-10):

- Upsert komisi Shopee kini dibatasi ke staging; guard staging ingestion iklan
  Meta kini teruji; pagination disatukan dengan batas 1000 halaman.
- CLI ingestion staging (`services/ingest_cli.py`) menjalankan ingestion Meta
  dan Shopee dengan dry-run sebagai default dan `--commit` eksplisit.
- Workflow CI `Tests` menjalankan pytest; seluruh dependensi dipin.
- Seluruh suite: 93 lulus, 3 tes PostgreSQL opsional dilewati.

Pemeriksaan operasional yang ditunda (syarat Phase 2 selesai penuh):

- Selesai 2026-12-11: token Meta diperbarui, CLI kesiapan `connected_empty`,
  dan ingestion Meta dry-run ke staging lulus dengan nol campaign. Setelah
  kampanye terlihat, jalankan ulang dry-run, lalu `--commit` ke staging setelah
  disetujui. Campaign tidak perlu dibuat hanya untuk menyelesaikan
  implementasi.
- Selesai 2026-12-11: parser Shopee diuji dengan ekspor asli (dry-run).
  Ekspor asli memerlukan profil khusus (lihat INTEGRATION_GUIDE): satu baris
  per lini pesanan, desimal bertitik hingga lima digit.
- Selesai 2026-12-12: tes integrasi PostgreSQL opsional dijalankan ulang pada
  cluster sementara dan lulus (3 tes).

## Phase 3 — Affiliate Intelligence & Profit Engine

**Status: Profit Engine V1.1 selesai; menunggu validasi dengan spend nyata.**
Metrik biaya iklan, CLI laporan staging hanya-baca, dan Profit Engine dengan
pemisahan komisi iklan/organik (lihat di bawah) tersedia. Sisi komisi sudah
memakai data Shopee asli; sisi spend menunggu kampanye Meta.

Cakupan fase: menghubungkan kampanye Meta dengan produk afiliasi dan biaya
iklan dengan komisi Shopee; menghitung ad spend, commission revenue, net
profit, commission ROAS, CPC, CPM, CTR, dan metrik relevan; break-even
analysis; analisis performa produk dan kampanye; rekomendasi scale, maintain,
atau stop melalui rule-based decision engine. Rekomendasi bersifat saran dan
hanya-baca sampai Phase 5.

Sudah tersedia:

- Menambahkan service analytics hanya-baca untuk performa tingkat kampanye
  dan iklan dalam rentang tanggal inklusif, dengan filter kampanye opsional.
- Menghitung ulang CTR berbobot, CPC, dan CPM dari total spend, klik, dan
  impresi. Data kampanye dan iklan tetap dipisah agar tidak dihitung ganda;
  laporan menolak total yang akan mencampur mata uang.
- Menambahkan unit test berbasis SQLite untuk total, rasio berbobot, filter,
  rentang kosong, keamanan mata uang, dan input tidak valid. Seluruh tes
  terakhir berjumlah 60 lulus. Tidak diperlukan perubahan skema atau database.
- Menambahkan CLI JSON laporan kampanye/iklan dengan filter tanggal inklusif,
  jenis pengelompokan, dan filter kampanye opsional. CLI menolak database selain
  staging sebelum koneksi, memverifikasi `current_database()`, menetapkan
  transaksi `READ ONLY`, dan selalu melakukan rollback.
- Tes CLI mencakup validasi sebelum koneksi, guard konfigurasi/URL/database
  aktif, serialisasi Decimal/tanggal, hasil kosong, serta pemetaan error aman.
  Seluruh suite terakhir: 71 lulus, 3 tes PostgreSQL opsional dilewati.

Perlu definisi/persetujuan sebelum implementasi:

- Atribusi per klik. V1 memakai atribusi per produk dan menolak menghitung ROAS
  per kampanye bila beberapa kampanye berbagi produk. Atribusi per klik
  memerlukan kolom pelacakan (misalnya Sub ID) dari ekspor Shopee asli; perubahan
  skema apa pun memerlukan migration Alembic yang ditinjau.
- Eksposur API analytics/dashboard publik. API saat ini belum memiliki
  autentikasi aplikasi, sehingga akses kontrol yang disetujui harus dirancang
  sebelum endpoint performa mengekspos data akun.
- Rekomendasi budget/bid otomatis memerlukan ambang yang disepakati, bukti
  yang dapat dijelaskan, dan kontrol persetujuan. Rekomendasi akan tetap
  bersifat saran dan hanya-baca.

Profit Engine V1 (2026-12-10, spesifikasi
[SPEC-profit-engine-v1.md](../spec/SPEC-profit-engine-v1.md)):

- `analytics/profit.py`: atribusi per produk; spend, commission revenue
  (tervalidasi lalu estimasi), net profit, ROAS, break-even CPC, CTR/CPC/CPM per
  produk dan kampanye; pesanan batal dikecualikan; spend tanpa produk, komisi
  tanpa produk, dan revenue produk tanpa kampanye dilaporkan terpisah.
- `analytics/decisions.py`: rule engine scale/maintain/stop/insufficient_data
  dengan ambang yang dapat dikonfigurasi; output berupa saran beserta alasan
  dan bukti angka.
- `analytics/profit_report.py`: CLI JSON hanya-baca untuk staging yang memakai
  ulang guard laporan performa.
- `ingest_cli map-campaign` dan `shopee --create-products`: pemetaan kampanye
  ke produk dan katalog produk, dry-run default.
- 47 tes baru; uji mutasi atas 11 aturan inti seluruhnya tertangkap.

Status batal pada ekspor asli adalah `Dibatalkan` (sudah tercakup; status lain:
`Selesai`, `Tertunda`). Temuan dari ekspor asli 2026-12-11 yang memengaruhi
atribusi: hampir semua pesanan berasal dari `Platform = Shopeevideo-Shopee`
(organik, bukan iklan Meta), sehingga atribusi per produk akan membebankan
komisi organik ke kampanye Meta yang mempromosikan produk yang sama. Kolom
`Tag_link1`–`Tag_link5` (Sub ID) tersedia tetapi kosong; jika tautan iklan
Meta diberi tag, atribusi per klik dapat memakainya.

Pemisahan komisi iklan vs organik (V1.1, 2026-12-11, lihat spesifikasi):
kolom `traffic_channel` dan `sub_ids` (migration `0002`, diterapkan ke
staging 2026-12-11 setelah backup dan persetujuan), klasifikasi ads/organic/unknown dari prefix Sub ID
(`ADS_SUB_ID_PREFIX`, default `meta`), mode `--attribution sub_id|product`
(default `sub_id`), serta `channels`, `business_totals`, dan `warnings` di
laporan. Diuji pada ekspor asli di database SQLite sementara: 1.269 komisi
tidak batal seluruhnya `organic` (Shopee Video), komisi iklan Rp0.

Staging berisi data nyata sejak 2026-12-11: 118 produk dan 1.374 komisi
(Okt–9 Des 2026) dari ekspor asli; seluruh komisi terhubung ke produk, total
komisi bersih tidak batal Rp6.757.334,15 (cocok dengan hitungan independen),
impor ulang idempoten. Laporan profit di staging: seluruh komisi `organic`,
revenue iklan Rp0, belum ada spend.

Masih terbuka: validasi ROAS/net profit/rekomendasi dengan spend nyata (perlu
kampanye Meta dengan tautan bertag `meta` dan `map-campaign`), atribusi Sub ID
ke kampanye tertentu, dan biaya selain iklan dalam net profit.

## Phase 4 — Hermes Agent & MCP Integration

**Status: V1 selesai; menunggu pendaftaran di Hermes Agent.** MCP server stdio
hanya-baca (`agent_tools/server.py`) dengan delapan tool: performa, kampanye,
komisi, profit, rekomendasi, kesiapan Meta, `monitoring_alerts` (Phase 6), dan
`list_approvals` (Phase 5). Log eksekusi JSONL tanpa isi
hasil. Ringkasan profit harian untuk cron Hermes mode no-agent. Scheduler,
memory, dan pengiriman Telegram memakai fitur bawaan Hermes Agent. Spesifikasi:
[SPEC-hermes-mcp-v1.md](../spec/SPEC-hermes-mcp-v1.md).

Cakupan awal fase: Cakupan: integrasi Hermes Agent dengan API internal,
MCP server dengan tools untuk membaca kampanye, insights, komisi Shopee,
analisis profit, dan rekomendasi; scheduler dan automated workflow; agent
memory dan execution logs. Prasyarat: API internal terautentikasi (API saat ini
belum memiliki autentikasi) dan data Phase 3 yang tervalidasi. Tools dimulai
dalam mode hanya-baca.

## Phase 5 — Approval & Ads Control Engine

**Status: V1 selesai tanpa penulisan ke Meta.** Mesin kontrol
`services/ads_control/` di atas tabel `approval_requests` dan
`approval_audit_logs` yang sudah ada (tanpa migration): usulan
pause/resume/ubah budget, validasi kebijakan (cap Rp50.000/hari per kampanye
dan per akun, kenaikan maks. 20%, minimum Rp10.000), persetujuan oleh manusia,
kedaluwarsa 24 jam, audit trail, dan kill switch fail-closed. Eksekusi selalu
berakhir `blocked` selama `ENABLE_META_WRITE=false`. Spesifikasi:
[SPEC-ads-control-v1.md](../spec/SPEC-ads-control-v1.md).

Keputusan cakupan 2026-12-12: Hermes **tidak** mengubah iklan. Pause, resume,
dan ubah budget selesai bila alurnya (usulan → approval manusia → perubahan
manual di Ads Manager → bukti lewat ingestion/`record-budget`) terbukti di
pilot. Pembuatan kampanye dan kontrol via Meta API dikeluarkan dari roadmap.
Approval resmi lewat UI lokal (dan CLI); Telegram hanya untuk notifikasi.

Cakupan awal fase (sebelum keputusan di atas): approval workflow
melalui UI atau Telegram; pembuatan kampanye, penyesuaian budget, pause dan
resume melalui Meta Marketing API; policy validation, budget guard, spending
limit, approval expiration, audit trail, dan kill switch. Seluruh tindakan yang
mengubah iklan wajib melalui persetujuan manual. Fase ini memerlukan izin
terpisah yang eksplisit untuk mengaktifkan Meta write; validator konfigurasi
saat ini sengaja menolak `ENABLE_META_WRITE=true`.

## Phase 6 — Monitoring, Dashboard & Reporting

**Status: V1 selesai; menunggu data nyata di staging.** Spesifikasi:
[SPEC-monitoring-reporting-v1.md](../spec/SPEC-monitoring-reporting-v1.md).
Modul `reporting/` hanya-baca:

- `reporting.cli dashboard`: satu file HTML mandiri di `reports/` (diabaikan
  git) — KPI (komisi total/iklan/non-iklan, spend, net iklan, ROAS, net
  bisnis), alert, grafik spend vs komisi harian, 10 produk teratas, ranking
  produk, monitoring kampanye, dan sumber komisi. Dashboard internal dipilih
  karena API belum berautentikasi; Grafana/Prometheus ditunda.
- Alert: `loss_making`, `negative_net`, `campaign_over_cap`,
  `account_over_cap`, `campaign_over_budget`, `stale_spend`,
  `unmapped_spend`, dan peringatan atribusi. `reporting.cli alerts
  --fail-on-critical` keluar dengan kode 3 untuk cron.
- `reporting.cli report --period daily|weekly`: laporan teks dengan perubahan
  terhadap periode sebelumnya, 5 produk teratas, dan alert.
- Tool MCP `monitoring_alerts`.
- Diuji dengan ekspor Shopee asli di SQLite sementara (Rp3,59 juta komisi
  organik, 30 hari) dan skenario simulasi spend untuk alert; 15 tes baru.

Dijalankan di staging 2026-12-11 dengan data komisi nyata: dashboard
30 hari, laporan mingguan, dan alert (nol alert karena belum ada spend)
berjalan tanpa error.

Tambahan 2026-12-11: baris "Data terakhir" (tanggal komisi dan spend
terbaru, peringatan bila komisi belum mutakhir) di laporan, dashboard, dan
alert; `alerts --format text` yang kosong bila tidak ada alert; launcher cron
`weekly-report`, `daily-report`, dan `alerts`.

Masih terbuka: data kampanye Meta untuk dashboard iklan, net profit, alert,
dan monitoring kampanye; laporan mingguan sudah terjadwal dan terkirim ke
Telegram, sedangkan laporan harian dan job pilot perlu izin; dan
Grafana/Prometheus bila nanti dibutuhkan.

Cakupan awal fase: dashboard performa afiliasi, Meta Ads, komisi Shopee, dan
net profit; monitoring kampanye; ranking performa produk; alert untuk iklan
merugi dan kampanye yang melewati batas budget; Grafana/Prometheus atau
dashboard internal; laporan performa harian dan mingguan.

## Phase 7 — Controlled Live Pilot

**Status: perangkat pilot selesai; pilot langsung belum berjalan.**
Spesifikasi: [SPEC-live-pilot-v1.md](../spec/SPEC-live-pilot-v1.md); panduan
operator: [PILOT_RUNBOOK.md](PILOT_RUNBOOK.md). Modul `pilot/` (hanya-baca
terhadap staging; iklan diubah manual oleh operator di Ads Manager):
`candidates` (peringkat produk menurut CPA break-even dari komisi nyata),
`init` (definisi pilot di `control/pilot.json`, diabaikan git), `preflight`
(gerbang GO/NO-GO termasuk persetujuan manusia), `status` (monitoring harian,
kode keluar 3 untuk sinyal stop), dan `evaluate` (putusan stop /
wait_for_validation / continue_testing / scale_up_candidate). Alur
persetujuan → preflight GO → eksekusi `blocked` → pause manual → uji pause
tercatat diverifikasi pada database sementara; 20 tes baru, uji mutasi atas
aturan inti tertangkap.

Tambahan 2026-12-11: ambang stop per pilot (`--stop-roas`, bawaan **1,2**;
`--min-spend-before-stop`, bawaan 3× rata-rata budget harian), mode budget
total/lifetime (`--total-budget`, mis. Rp350.000 untuk 7 hari; batasnya total
spend, hari yang tidak rata hanya menjadi peringatan pacing), `status --format
text`, launcher cron `pilot-status`, `meta-ingest`, dan `approval-expiry`
(belum didaftarkan), serta bagian "Risiko & rem di Meta" di runbook.

Peringkat kandidat dari staging (Okt–9 Des 2026): CPA break-even tertinggi
±Rp17.000 per pesanan; produk dengan pesanan terbanyak hanya ±Rp5.000 per
pesanan, sehingga iklan untuk produk itu harus menghasilkan pesanan di bawah
Rp5.000 agar tidak rugi.

Masih terbuka (oleh operator): memilih produk, menyiapkan kreatif, membuat
link bertag dan kampanye, persetujuan, menjalankan pilot, dan evaluasi.

Cakupan awal fase: pilot
dengan satu produk dan video kreatif milik sendiri atau berizin, budget awal
Rp50.000/hari yang ditegakkan oleh budget guard, persetujuan manual sebelum
kampanye berjalan, monitoring harian, validasi komisi aktual Shopee, evaluasi
profit, pengujian pause/stop, dan evaluasi kelayakan scale-up.

Kode saat ini tidak membuat atau mengubah iklan sungguhan.
