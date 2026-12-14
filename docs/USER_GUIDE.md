# Panduan Pengguna Hermes Affiliate Ads Automation

Panduan ini untuk **operator**, yaitu orang yang menjalankan Hermes sehari-hari:
mengimpor data, membaca laporan, menyetujui perubahan iklan, dan menjalankan
pilot iklan. Isinya mencakup apa yang dikerjakan Hermes, alur prosesnya, cara
kerja tiap fitur, dan perintah yang dipakai.

> **Versi dokumen:** 2026-12-13 — sesuai kode di branch
> `feature/phase3-analytics-report-cli` (UI lokal tahap 1–5 selesai).
> Dokumen ini wajib diperbarui setiap ada perubahan fitur. Lihat
> [Pemeliharaan dokumen](#16-pemeliharaan-dokumen-ini).

## Daftar Isi

1. [Apa itu Hermes](#1-apa-itu-hermes)
2. [Aturan keamanan yang wajib dipahami](#2-aturan-keamanan-yang-wajib-dipahami)
3. [Gambaran sistem dan alur data](#3-gambaran-sistem-dan-alur-data)
4. [Penyiapan awal](#4-penyiapan-awal)
5. [Cara menjalankan perintah](#5-cara-menjalankan-perintah)
6. [Alur proses dari awal sampai akhir](#6-alur-proses-dari-awal-sampai-akhir)
7. [Fitur 1: Pengambilan data (ingestion)](#7-fitur-1-pengambilan-data-ingestion)
8. [Fitur 2: Profit Engine dan rekomendasi](#8-fitur-2-profit-engine-dan-rekomendasi)
9. [Fitur 3: Monitoring, dashboard, dan laporan](#9-fitur-3-monitoring-dashboard-dan-laporan)
10. [Fitur 4: UI lokal di browser](#10-fitur-4-ui-lokal-di-browser)
11. [Fitur 5: Approval dan kontrol iklan](#11-fitur-5-approval-dan-kontrol-iklan)
12. [Fitur 6: Pilot iklan langsung](#12-fitur-6-pilot-iklan-langsung)
13. [Fitur 7: Hermes Agent, MCP, dan jadwal otomatis](#13-fitur-7-hermes-agent-mcp-dan-jadwal-otomatis)
14. [Rutinitas operator](#14-rutinitas-operator)
15. [Masalah umum dan solusinya](#15-masalah-umum-dan-solusinya)
16. [Pemeliharaan dokumen ini](#16-pemeliharaan-dokumen-ini)
17. [Lampiran: konfigurasi, istilah, lokasi file](#17-lampiran)

---

## 1. Apa itu Hermes

Hermes membantu menjawab satu pertanyaan bisnis: **apakah iklan Meta untuk
produk afiliasi Shopee menghasilkan untung?**

Untuk itu Hermes:

- mengambil data **biaya iklan** dari Meta Ads (hanya membaca);
- mengimpor **komisi afiliasi** dari ekspor laporan Shopee Affiliate;
- menghubungkan biaya dan komisi per produk, lalu menghitung **ROAS, net
  profit, dan break-even**;
- memberi **rekomendasi** scale / maintain / stop beserta alasannya;
- mengirim **laporan dan alert** (misalnya ke Telegram) dan menyediakan
  **dashboard**;
- mencatat **usulan perubahan iklan** yang harus disetujui manusia, lengkap
  dengan batas kebijakan dan jejak audit;
- memandu **pilot iklan** satu produk dari pemilihan produk sampai evaluasi.

### Yang TIDAK dilakukan Hermes

| Hermes tidak... | Siapa yang melakukannya |
| --- | --- |
| Membuat, mengaktifkan, mem-pause, atau mengubah budget iklan | Operator, di Meta Ads Manager |
| Membuat link afiliasi Shopee | Operator, di Shopee Affiliate |
| Mengunduh laporan komisi Shopee | Operator mengekspor file CSV/XLSX lalu mengimpornya |
| Menghitung pajak/PPN atau biaya lain ke dalam net profit | Operator memperhitungkannya sendiri |
| Menulis ke database production | Tidak ada; semua data ada di staging |

Hermes hanya memberi saran dan mencatat. **Keputusan dan eksekusi di Meta
selalu dilakukan manusia.**

---

## 2. Aturan keamanan yang wajib dipahami

1. **Meta hanya dibaca.** `ENABLE_META_WRITE` dikunci `false`. Semua
   "eksekusi" perubahan iklan oleh Hermes berakhir `blocked`. Itu memang
   disengaja, bukan error.
2. **Hanya database staging.** Semua perintah memeriksa bahwa database aktif
   adalah `hermes_affiliate_staging`. Bila bukan, perintah menolak berjalan.
3. **Dry-run adalah bawaan.** Perintah yang menulis data hanya menampilkan
   hasilnya lalu membatalkan transaksi, kecuali diberi `--commit`. Jalankan
   dulu tanpa `--commit`, periksa hasilnya, baru ulangi dengan `--commit`.
4. **Persetujuan wajib oleh manusia.** Nama aktor harus nama orang. Aktor
   sistem seperti `hermes` ditolak sebagai penyetuju.
5. **Kill switch fail-closed.** Bila file kill switch tidak ada atau rusak,
   Hermes menganggapnya **aktif** dan memblokir semua eksekusi.
6. **Jangan bagikan rahasia.** Jangan menampilkan isi `.env`, token Meta,
   atau password. Jangan menulis rahasia sebagai argumen perintah. File
   ekspor Shopee berisi data pesanan; simpan di folder `imports/` (diabaikan
   git).
7. **Darurat?** Pause langsung di Meta Ads Manager. Jangan menunggu Hermes.
   Pause manual selalu berlaku seketika dan tidak perlu persetujuan.

---

## 3. Gambaran sistem dan alur data

```text
 Meta Ads Manager ──(baca, GET)──▶ ingest_cli meta ─┐
                                                    │
 Ekspor Shopee (CSV/XLSX) ──▶ ingest_cli shopee ────┼──▶ PostgreSQL staging
                                                    │    (hermes_affiliate_staging)
 Operator ──▶ map-campaign / record-budget ─────────┘           │
                                                                │ baca saja
            ┌───────────────────────────────────────────────────┤
            ▼                    ▼                   ▼          ▼
     Profit Engine        Monitoring &          UI lokal     MCP server
  (ROAS, net profit,     laporan/alert/        127.0.0.1    (Hermes Agent,
     rekomendasi)          dashboard              :8765       chat/Telegram)
            │                    │                   │
            └──────▶ Approval & Ads Control ◀────────┘
                     (usulan → setuju → blocked)
                              │
                              ▼
                  Operator mengubah iklan secara manual
                       di Meta Ads Manager
```

### Komponen utama

| Komponen | Lokasi kode | Fungsi |
| --- | --- | --- |
| Ingestion | `services/ingest_cli.py` | Ambil data Meta, impor komisi Shopee, petakan kampanye ke produk |
| Profit Engine | `analytics/` | Hitung profit, ROAS, break-even, dan rekomendasi |
| Monitoring | `reporting/` | Dashboard HTML, laporan harian/mingguan, alert |
| Ads Control | `services/ads_control/` | Kebijakan budget, approval, audit, kill switch |
| Pilot | `pilot/` | Pilih produk, GO/NO-GO, status harian, evaluasi |
| UI lokal | `ui/`, `scripts/hermes_ui.py` | Halaman web di laptop untuk semua hal di atas |
| Agent tools | `agent_tools/` | MCP server hanya-baca dan job cron |
| API | `api/main.py` | Endpoint kesehatan dan data Meta hanya-baca (tanpa autentikasi, jangan diekspos) |

---

## 4. Penyiapan awal

Lakukan sekali di komputer operator (Windows, PowerShell), dari root proyek
`D:\Hermes\hermes-affiliate-automation`:

1. Buat virtual environment dan pasang dependensi:

   ```powershell
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Salin `.env.example` menjadi `.env`, lalu isi kredensial Meta dan
   PostgreSQL. **Jangan commit `.env`.** Daftar variabel ada di
   [Lampiran A](#a-konfigurasi-env).
3. Pastikan `ENABLE_META_WRITE=false`.
4. Pastikan database staging `hermes_affiliate_staging` sudah ada dan
   migration sudah diterapkan. Migration **tidak** dijalankan otomatis dan
   butuh persetujuan eksplisit (lihat `docs/MIGRATIONS.md`).
5. Uji instalasi:

   ```powershell
   .venv\Scripts\python.exe -m pytest -q
   ```

6. Bila `DB_NAME` di `.env` bukan staging, setel per sesi PowerShell sebelum
   menjalankan perintah Hermes:

   ```powershell
   $env:DB_NAME = "hermes_affiliate_staging"
   ```

   Launcher UI dan job cron sudah menyetel ini sendiri.

---

## 5. Cara menjalankan perintah

Semua perintah dijalankan dari root proyek dengan awalan:

```powershell
.venv\Scripts\python.exe -m src.affiliate_automation.<modul> <subperintah> [opsi]
```

Di panduan ini awalan `.venv\Scripts\python.exe -m src.affiliate_automation.`
**tidak ditulis** agar ringkas. Contoh: `pilot.cli status` berarti

```powershell
.venv\Scripts\python.exe -m src.affiliate_automation.pilot.cli status
```

Setiap modul punya bantuan: tambahkan `--help`.

| Modul | Kegunaan | Menulis data? |
| --- | --- | --- |
| `services.ingest_cli` | Ingestion Meta/Shopee, pemetaan kampanye | Ya, dengan `--commit` |
| `analytics.report` | Laporan performa Meta tersimpan | Tidak |
| `analytics.profit_report` | Laporan profit dan rekomendasi (JSON) | Tidak |
| `reporting.cli` | Dashboard, laporan teks, alert | Tidak (dashboard menulis file HTML) |
| `services.ads_control.cli` | Approval, budget, kill switch | Ya, dengan `--commit` |
| `pilot.cli` | Alat pilot | Hanya `init` (file lokal) |
| `agent_tools.daily_digest` | Ringkasan profit harian | Tidak |

**Format tanggal** selalu `YYYY-MM-DD`. Rentang tanggal bersifat inklusif.
Bila `--date` atau `--end-date` tidak diisi, bawaannya **kemarin**.

---

## 6. Alur proses dari awal sampai akhir

### 6.1 Siklus besar

```text
 [1] Impor komisi Shopee ──▶ [2] Pilih produk kandidat ──▶ [3] Siapkan link
     (data organik)              (pilot candidates)            bertag Sub ID meta_…
                                                                    │
 [8] Evaluasi & putusan ◀── [7] Monitoring harian ◀── [6] Aktifkan iklan manual
     (stop / tunggu /           (ingest, status,         di Ads Manager
      lanjut uji / scale)        laporan, alert)              ▲
                                                              │
                     [4] Kampanye dibuat (paused) ──▶ [5] Ingest, petakan, catat
                         di Ads Manager                   budget, definisikan pilot,
                                                          approval, preflight = GO
```

### 6.2 Alur data harian

```text
Pagi:  ingest Meta ──▶ impor ekspor Shopee terbaru ──▶ status pilot ──▶ laporan
                                                            │
                                                  ada sinyal stop/pause?
                                                   ├─ ya ─▶ pause di Ads Manager
                                                   └─ tidak ─▶ lanjut
```

### 6.3 Alur persetujuan perubahan iklan

```text
Usulan (propose) ──▶ validasi kebijakan ──▶ pending ──▶ disetujui manusia ──▶ approved
                         │ gagal                │ 24 jam lewat                 │
                         ▼                      ▼                              ▼
                      ditolak               expired                 execute ──▶ blocked
                                                                               │
                                              operator melakukan perubahan ◀───┘
                                              secara manual di Ads Manager
```

---

## 7. Fitur 1: Pengambilan data (ingestion)

Modul: `services.ingest_cli`. Semua subperintah **dry-run** kecuali diberi
`--commit`.

### 7.1 Data Meta

```powershell
services.ingest_cli meta                       # pratinjau
services.ingest_cli meta --commit              # simpan ke staging
services.ingest_cli meta --level ad --date-preset last_14d --commit
```

- Mengambil kampanye dan insight harian dari Meta (bawaan `--level campaign`,
  `--date-preset last_7d`).
- Hanya request GET; tidak ada yang diubah di Meta.
- Idempoten: menjalankan ulang tidak menggandakan data.
- Nol kampanye bukan error. Artinya akun memang belum punya kampanye.

### 7.2 Komisi Shopee

1. Ekspor laporan komisi dari Shopee Affiliate (CSV atau XLSX).
2. Simpan di folder `imports\`.
3. Impor:

```powershell
services.ingest_cli shopee --file imports\<ekspor>.csv                       # pratinjau
services.ingest_cli shopee --file imports\<ekspor>.csv --create-products --commit
```

- `--create-products` membuat atau memperbarui nama produk di katalog dari
  ID dan nama produk di laporan. Pakai saat impor pertama atau saat ada
  produk baru.
- `--map FIELD=HEADER` (boleh berulang) dipakai bila nama kolom laporan
  berbeda dari yang dikenali.
- Hermes menyimpan juga sumber trafik (`Platform`) dan Sub ID
  (`Tag_link1`–`Tag_link5`). Keduanya dipakai untuk memisahkan komisi iklan
  dari komisi organik.
- Komisi Shopee **tercatat terlambat** dan berubah status (tertunda →
  tervalidasi/batal). Impor ulang ekspor terbaru secara rutin. Data lama
  diperbarui, tidak digandakan.

### 7.3 Memetakan kampanye ke produk

Profit Engine perlu tahu produk mana yang dipromosikan tiap kampanye:

```powershell
services.ingest_cli map-campaign --campaign-id <ID kampanye> --shop-product-id <ID produk> --commit
services.ingest_cli map-campaign --campaign-id <ID kampanye> --clear --commit   # hapus pemetaan
```

Kampanye yang belum dipetakan tetap terlihat spend-nya, tetapi komisi dan
ROAS-nya tampil "—" dan muncul peringatan `unmapped_spend`.

---

## 8. Fitur 2: Profit Engine dan rekomendasi

### 8.1 Cara kerja

1. Biaya diambil dari data performa tingkat kampanye (agar tidak dihitung
   ganda dengan tingkat iklan).
2. Komisi dihubungkan ke produk lewat ID produk Shopee.
3. Revenue per baris komisi = komisi **tervalidasi** bila ada, selain itu
   komisi **estimasi**. Komisi batal tidak dihitung. Komisi tanpa tanggal
   pesanan tidak dihitung dan jumlahnya dilaporkan.
4. Biaya semua kampanye suatu produk dibandingkan dengan komisi produk itu
   pada periode yang sama.

### 8.2 Komisi iklan vs organik (atribusi)

Setiap komisi diklasifikasikan:

| Kanal | Syarat |
| --- | --- |
| `ads` | Salah satu Sub ID diawali `meta` (`ADS_SUB_ID_PREFIX`, tanpa membedakan huruf besar/kecil) |
| `organic` | Sumber diketahui, tetapi bukan link iklan |
| `unknown` | Tidak ada informasi sumber |

Mode atribusi (`--attribution`):

- **`sub_id` (bawaan):** ROAS dan profit hanya memakai komisi `ads`. Komisi
  lain ditampilkan terpisah sebagai `revenue_non_ads`. Ini angka yang jujur
  untuk menilai iklan.
- **`product`:** semua komisi produk dihitung. ROAS menjadi **batas atas**
  karena ikut menghitung penjualan organik.

> **Penting:** link afiliasi yang dipasang di iklan Meta **wajib** memakai
> Sub ID berawalan `meta` (misalnya `metapilot1`; Shopee hanya menerima huruf
> dan angka, jadi tanpa `_` atau `-`). Tanpa itu, mode bawaan
> melaporkan revenue iklan nol.

### 8.3 Metrik

| Metrik | Rumus / arti |
| --- | --- |
| `spend` | Biaya iklan |
| `revenue` | Komisi (tervalidasi + estimasi), dipisah `revenue_validated` dan `revenue_estimated` |
| `net_profit` | `revenue − spend` |
| `roas` | `revenue / spend`. ROAS 1,0 = impas sebelum pajak |
| `break_even_cpc` | `revenue / clicks`, biaya per klik maksimum agar tidak rugi |
| `ctr_percent`, `cpc`, `cpm` | Metrik standar iklan |
| `orders` | Jumlah pesanan |

Pembagian dengan nol menghasilkan `null`, bukan angka karangan.

### 8.4 Aturan rekomendasi

| Rekomendasi | Syarat (bawaan) |
| --- | --- |
| `insufficient_data` | < 3 hari ber-spend atau total spend < Rp150.000 |
| `stop` | ROAS periode < 1,0 |
| `scale` | ROAS harian ≥ 1,5 pada 3 hari ber-spend terakhir berturut-turut |
| `maintain` | Selain kondisi di atas |

Bila lebih dari satu kampanye mempromosikan produk yang sama dalam periode,
ROAS per kampanye tidak dihitung (ditandai `shared_product`); hanya angka
tingkat produk yang dilaporkan.

### 8.5 Perintah

```powershell
analytics.profit_report --start-date 2026-12-01 --end-date 2026-12-09
analytics.profit_report --start-date 2026-12-01 --end-date 2026-12-09 --include-daily --attribution product
analytics.report --start-date 2026-12-01 --end-date 2026-12-09 --group-by campaign
```

Ambang bisa diubah per perintah: `--min-spend-days`, `--min-total-spend`,
`--stop-roas-below`, `--scale-roas-at-least`, `--scale-consecutive-days`.

---

## 9. Fitur 3: Monitoring, dashboard, dan laporan

Modul: `reporting.cli`. Semuanya hanya membaca staging dan tidak memanggil
Meta.

```powershell
reporting.cli dashboard --start-date 2026-11-10 --end-date 2026-12-09   # file HTML di reports\
reporting.cli report --period daily                                     # kemarin vs hari sebelumnya
reporting.cli report --period weekly                                    # 7 hari vs 7 hari sebelumnya
reporting.cli alerts --start-date 2026-12-08 --end-date 2026-12-09 --format text
```

- **Dashboard** adalah satu file HTML mandiri (`reports/dashboard-<mulai>_<selesai>.html`)
  berisi KPI, grafik harian, ranking produk, kampanye, dan alert. Buka
  langsung di browser. Folder `reports/` diabaikan git.
- **Laporan teks** berisi KPI dan perubahannya, 5 produk teratas, alert, dan
  baris **"Data terakhir"** (tanggal komisi dan spend terbaru di staging).
  Bila komisi terbaru lebih dari 2 hari sebelum akhir periode, laporan
  menyarankan impor ekspor Shopee terbaru.
- **Alert** `--format text` tidak mencetak apa pun bila tidak ada alert, jadi
  job cron tetap diam. `--fail-on-critical` keluar dengan kode 3 bila ada
  alert kritis.

### Jenis alert

| Alert | Tingkat | Arti |
| --- | --- | --- |
| `loss_making` | critical | Produk beriklan dengan rekomendasi `stop` |
| `account_over_cap` | critical | Spend akun satu hari > `ADS_MAX_ACCOUNT_DAILY_BUDGET` |
| `campaign_over_cap` | critical | Spend kampanye satu hari > `ADS_MAX_CAMPAIGN_DAILY_BUDGET` |
| `negative_net` | serious | Net profit < 0 tetapi belum direkomendasikan stop (mis. data kurang) |
| `campaign_over_budget` | warning | Spend kampanye > budget harian tercatat (Meta boleh overspend harian; tinjau) |
| `stale_spend` | warning | Kampanye aktif tanpa data spend 2 hari terakhir |
| `unmapped_spend` | warning | Ada spend kampanye yang belum dipetakan ke produk |

---

## 10. Fitur 4: UI lokal di browser

UI lokal menggantikan sebagian besar perintah CLI dengan halaman web yang
hanya berjalan di laptop.

### Menjalankan

```powershell
.venv\Scripts\python.exe scripts\hermes_ui.py
```

- Browser terbuka di `http://127.0.0.1:8765/?token=…`. Token dibuat baru
  setiap start. Tutup server dengan **Ctrl+C**.
- UI hanya membaca/menulis database staging dan **tidak pernah memanggil
  Meta**.
- Tidak bisa dibuka dari HP atau komputer lain (sengaja).

### Halaman

| Halaman | Isi | Aksi |
| --- | --- | --- |
| **Ringkasan** (`/`) | KPI 7 hari, kesegaran data, kartu pilot (hari ke-N, spend vs batas, ROAS vs ambang, TINDAKAN), approval terbuka, alert, status kill switch | — |
| **Kampanye** (`/campaigns`) | Efektivitas per kampanye: spend, CTR, CPC, order, komisi, ROAS (merah < ambang stop, hijau ≥ ambang scale), net, rekomendasi. Filter 7/14/30 hari atau rentang sendiri (maks. 92 hari) dan mode atribusi | Klik kampanye → detail |
| **Detail kampanye** | Grafik harian spend vs komisi, riwayat budget, riwayat approval | "Ajukan pause", "Ajukan ubah budget" |
| **Approval** (`/approvals`) | Daftar dengan filter status dan penanda lewat tenggat; detail dengan jejak audit | Ajukan, Setujui, Tolak, Batalkan |
| **Budget** (`/budget`) | Budget tercatat per kampanye, batas kebijakan, total budget aktif akun, peringatan kampanye aktif tanpa budget | Catat budget dari Ads Manager |
| **Kill switch** | Status (banner merah di semua halaman bila aktif) | Aktifkan kill switch |

### Pola Pratinjau → Konfirmasi

Setiap aksi tulis dua langkah, sama seperti `--commit` di CLI:

1. Isi form → **Pratinjau**. Hermes menjalankan aksi lalu membatalkannya, dan
   menampilkan hasil atau pelanggaran kebijakan (mis. "budget melebihi
   Rp50.000").
2. **Konfirmasi** → aksi disimpan dan tercatat di audit.

Pengecualian: **mengaktifkan kill switch berlaku langsung** tanpa pratinjau.

### Yang sengaja tidak ada di UI

- Tombol *execute*. Perubahan iklan tetap dilakukan di Ads Manager.
- Melepas kill switch (hanya lewat CLI, agar lebih sulit daripada
  menghentikan).
- Impor Shopee dan `pilot init` (tetap lewat CLI).

---

## 11. Fitur 5: Approval dan kontrol iklan

Modul: `services.ads_control.cli`. Tujuannya: **setiap perubahan iklan punya
usulan tertulis, lolos kebijakan, disetujui manusia, dan tercatat di audit**
sebelum dikerjakan.

**Keputusan cakupan (2026-12-12):**

- Hermes **tidak akan mengubah iklan**. Setelah usulan disetujui, perubahan
  selalu dilakukan operator di Ads Manager. Hermes tidak membuat kampanye.
- **Saluran approval resmi adalah UI lokal** (dan CLI). Telegram hanya untuk
  laporan dan notifikasi. Tidak ada approval lewat chat, termasuk lewat
  Hermes Agent.

### 11.1 Aksi yang didukung

| Aksi | Data wajib |
| --- | --- |
| `pause_campaign` | kampanye, alasan |
| `resume_campaign` | kampanye, alasan |
| `set_daily_budget` | kampanye, budget baru, alasan |

### 11.2 Kebijakan (bisa diatur di `.env`)

| Aturan | Bawaan | Variabel |
| --- | --- | --- |
| Budget harian maks. per kampanye | Rp50.000 | `ADS_MAX_CAMPAIGN_DAILY_BUDGET` |
| Total budget harian akun | Rp50.000 | `ADS_MAX_ACCOUNT_DAILY_BUDGET` |
| Budget harian minimum | Rp10.000 | `ADS_MIN_DAILY_BUDGET` |
| Kenaikan budget maks. per perubahan | 20% | `ADS_MAX_BUDGET_INCREASE_PCT` |
| Masa berlaku usulan | 24 jam | `ADS_APPROVAL_TTL_HOURS` |
| Panjang alasan minimum | 10 karakter | — |

Aturan tambahan:

- Hanya **satu usulan terbuka** (pending/approved) per kampanye.
- `--actor` harus nama orang. `hermes`, `system`, `agent`, `bot`, dan `cron`
  ditolak.

Kebijakan diperiksa saat usulan dibuat, saat disetujui, **dan** diulang
sebelum eksekusi.
Total akun dihitung dari budget terbaru tiap kampanye aktif lain ditambah
usulan ini. Karena itu usulan ditolak bila ada kampanye aktif lain yang
budget hariannya belum dicatat (`record-budget`).

### 11.3 Siklus status

```text
pending ──approve──▶ approved ──execute──▶ executed | failed | blocked
   │                    │
   ├─reject──▶ rejected └─(lewat tenggat)──▶ expired
   ├─cancel──▶ cancelled
   └─(lewat tenggat)──▶ expired
```

Selama `ENABLE_META_WRITE=false`, `execute` **selalu** menghasilkan
`blocked`. Setelah usulan disetujui, lakukan perubahannya secara manual di
Ads Manager.

### 11.4 Perintah

```powershell
services.ads_control.cli record-budget --campaign-id <ID> --daily-budget 50000 --actor <nama> --commit
services.ads_control.cli propose --action pause_campaign --campaign-id <ID> --reason "ROAS di bawah 1,2" --commit
services.ads_control.cli propose --action set_daily_budget --campaign-id <ID> --new-budget 60000 --reason "..." --commit
services.ads_control.cli list --status pending
services.ads_control.cli show --id <id>
services.ads_control.cli approve --id <id> --actor <nama> --note "ok" --commit
services.ads_control.cli reject  --id <id> --actor <nama> --commit
services.ads_control.cli cancel  --id <id> --actor <nama> --commit
services.ads_control.cli execute --id <id> --actor <nama> --commit      # hasil: blocked
services.ads_control.cli expire --commit                               # tandai usulan lewat tenggat
```

### 11.5 Kill switch

File `control/kill_switch.json` (diabaikan git). Bila aktif, semua eksekusi
diblokir.

```powershell
services.ads_control.cli kill-switch status
services.ads_control.cli kill-switch engage  --actor <nama> --reason "<alasan>" --commit
services.ads_control.cli kill-switch release --actor <nama> --reason "<alasan>" --commit
```

- `--actor` dan `--reason` wajib untuk `engage` dan `release`.
- `engage` berlaku **seketika**, dengan atau tanpa `--commit`, lalu dicatat
  di audit. Bila database tidak tersedia, kill switch tetap aktif.
- `release` tanpa `--commit` hanya pratinjau. Dengan `--commit`, audit
  dicatat dulu, baru kill switch dilepas.
- Bila file belum ada, status dibaca **aktif** (fail-closed). Lepaskan lewat
  CLI bila memang ingin mengizinkan eksekusi.

---

## 12. Fitur 6: Pilot iklan langsung

Pilot menguji **satu produk** dengan iklan Meta sungguhan secara terkendali.
Panduan langkah demi langkah yang lengkap ada di
[PILOT_RUNBOOK.md](PILOT_RUNBOOK.md). Ringkasannya:

| Langkah | Perintah / tempat | Hasil |
| --- | --- | --- |
| 0. Pasang rem di Meta | Ads Manager: batas pengeluaran akun, lifetime budget, 2FA | Kerugian maksimum terkunci |
| 1. Pilih produk | `pilot.cli candidates --start-date … --end-date …` | Peringkat produk menurut `break_even_cpa` |
| 2. Buat link dan kampanye | Video final di `creatives\pilot1\final\` (tidak masuk git), Shopee Affiliate (Sub ID `metapilot1`), Ads Manager (paused) | Kampanye siap, belum jalan |
| 3. Daftarkan ke Hermes | `ingest_cli meta`, `map-campaign`, `record-budget` | Kampanye dikenal Hermes |
| 4. Definisikan pilot | `pilot.cli init …` | `control/pilot.json` |
| 5. Approval + GO/NO-GO | `propose resume_campaign`, `approve`, `pilot.cli preflight` | Harus **GO** |
| 6. Jalankan | Aktifkan kampanye manual di Ads Manager | Pilot berjalan |
| 7. Monitoring harian | `ingest_cli meta`, impor Shopee, `pilot.cli status --format text` | Sinyal pause/stop/evaluate |
| 8. Uji pause | Usulan pause → setujui → pause manual → ingest | Bukti rem bekerja |
| 9. Evaluasi | `pilot.cli evaluate`, `reporting.cli dashboard` | Putusan akhir |

### Mode budget

- **Harian** (`--daily-budget`, maks. Rp50.000).
- **Total/lifetime** (`--total-budget` + `--planned-days`). Lebih disarankan
  untuk pilot pertama karena batas rugi pasti. Catat rata-rata hariannya
  sebagai budget di Hermes.

### Sinyal dari `pilot.cli status`

Kode keluar **3** berarti ada sinyal stop.

| `recommended_action` | Penyebab | Tindakan |
| --- | --- | --- |
| `pause` | Mode harian: spend satu hari > batas. Mode total: spend kumulatif > total budget | Pause di Ads Manager hari itu juga |
| `stop` | Spend ≥ 3× rata-rata budget harian tanpa pesanan, atau ROAS kumulatif < `stop_roas` (bawaan **1,2**) setelah ≥ 3 hari dan spend ≥ batas minimum | Hentikan kampanye |
| `evaluate` | Hari pilot sudah habis | Jalankan `evaluate` |

Mengapa ROAS stop 1,2, bukan 1,0? ROAS 1,0 belum menutup PPN iklan, pesanan
batal/retur setelah validasi, dan waktu operator.

### Putusan `pilot.cli evaluate`

| Putusan | Arti |
| --- | --- |
| `stop` | Rugi atau tanpa pesanan |
| `wait_for_validation` | ROAS bagus tetapi sebagian besar komisi masih tertunda; impor ulang setelah Shopee memvalidasi |
| `continue_testing` | Bukti belum cukup; lihat `reasons` |
| `scale_up_candidate` | ≥ 7 hari ber-spend, ROAS tervalidasi ≥ 1,5, ≥ 5 pesanan, tidak melewati batas, dan uji pause sudah dilakukan |

Scale-up mengikuti kebijakan: naik maksimal 20% per langkah. Menaikkan di
atas Rp50.000/hari butuh keputusan terpisah untuk mengubah `ADS_MAX_*`.

---

## 13. Fitur 7: Hermes Agent, MCP, dan jadwal otomatis

### 13.1 MCP server (tanya data lewat chat)

Hermes Agent dapat membaca data lewat MCP server stdio (tanpa port jaringan).
Semua tool **hanya-baca** dan hanya ke staging:

| Tool | Isi |
| --- | --- |
| `performance_report` | Performa Meta tersimpan per kampanye/iklan |
| `list_campaigns` | Kampanye dan produk yang dipetakan |
| `commission_summary` | Komisi Shopee per status dan produk |
| `profit_report` | Laporan Profit Engine lengkap |
| `recommendations` | Saran scale/maintain/stop per produk |
| `monitoring_alerts` | Alert monitoring |
| `list_approvals` | Daftar usulan approval |
| `meta_readiness` | Pemeriksaan akun Meta langsung (hanya-baca) |

Agent **tidak bisa** mengusulkan, menyetujui, atau mengeksekusi perubahan.
Ini disengaja: approval hanya lewat UI lokal atau CLI.
Setiap pemanggilan tool dicatat di `logs/agent_tool_calls.jsonl` (tanpa hasil
tool). Status: terdaftar di Hermes Agent sejak 2026-12-12 sebagai
`hermes_affiliate` lewat launcher `scripts\hermes_mcp_server.py` (lihat
INTEGRATION_GUIDE). Agent baru bisa menjawab bila penyedia LLM Hermes aktif:

- "No LLM provider configured": login Hermes ke Nous Portal kedaluwarsa.
  Jalankan `hermes auth add nous`. Login di situs web Nous saja tidak cukup.
- "Billing or credits exhausted" / "requires available credits": model yang
  dipilih berbayar dan saldo Nous kosong. Jalankan `hermes model` dan pilih
  model gratis (berakhiran `:free`) yang mendukung tool calling, atau isi kredit.
  Sejak 2026-12-12 dipakai `upstage/solar-mini-4-5:free`.
- Bot bertanya balik ("Which Ada is this?") alih-alih memanggil tool: model
  tidak paham konteks. `%LOCALAPPDATA%\hermes\SOUL.md` berisi paragraf konteks
  proyek ("ada" = apakah ada, approval = antrean approval proyek); pastikan
  paragraf itu masih ada, lalu `hermes gateway restart`.

Instruksi server melarang agent menyimpan angka atau data pesanan ke memory.

### 13.2 Job terjadwal (cron)

Job dijalankan scheduler Hermes Agent (mode `--no-agent`) lewat launcher
`scripts\hermes_cron_*.py`. Semua memakai staging dan hanya mengirim teks
(mis. ke Telegram).

| Tahap | Job | Jadwal | Menulis DB? | Status |
| --- | --- | --- | --- | --- |
| Sekarang | `weekly-report` | Senin 08:00 | Tidak | **Terdaftar**, kirim ke Telegram |
| Sekarang | `daily-report` | Setiap hari 08:00 | Tidak | **Terdaftar** 2026-12-12, kirim ke Telegram |
| Sekarang | `alerts` | Setiap hari 19:30 | Tidak | **Terdaftar** 2026-12-12, diam bila tidak ada alert |
| Opsional | profit digest | sesuai kebutuhan | Tidak | Belum terdaftar |
| Pilot | `meta-ingest` | 07:00, 13:00, 19:00 | Ya, staging | **Terdaftar**; diam bila berhasil, pesan hanya saat gagal |
| Pilot | `pilot-status` | 08:30 | Tidak | Daftarkan saat pilot mulai |
| Pilot | `approval-expiry` | 00:30 | Ya, staging | Daftarkan saat pilot mulai |

Job diam bila tidak ada yang perlu dilaporkan. Pesan gagal hanya dikirim bila
job itu sendiri error. Cara mendaftarkan job ada di
[PILOT_RUNBOOK.md › Jadwal cron](PILOT_RUNBOOK.md#jadwal-cron).

Syarat job berjalan: scheduler aktif (`hermes cron status`), komputer menyala
(jadwal yang terlewat dijalankan sekali saat menyala dengan `--catch-up on`),
dan ada koneksi internet keluar untuk Telegram.

---

## 14. Rutinitas operator

### Harian (saat pilot berjalan)

- [ ] `services.ingest_cli meta --commit`
- [ ] Ekspor komisi Shopee terbaru → `services.ingest_cli shopee --file imports\<file> --commit`
- [ ] `pilot.cli status --format text` → tindak lanjuti `recommended_action`
- [ ] `reporting.cli report --period daily` atau buka UI → Ringkasan
- [ ] Periksa approval yang pending/lewat tenggat

### Mingguan

- [ ] Baca laporan mingguan (Telegram, Senin 08:00)
- [ ] Buat dashboard periode terakhir: `reporting.cli dashboard …`
- [ ] Cek rekomendasi per produk: `analytics.profit_report …`
- [ ] Pastikan budget tercatat di Hermes sama dengan Ads Manager

### Setiap mengubah iklan di Ads Manager

- [ ] Buat usulan lewat UI/CLI dan minta persetujuan sebelum mengubah
      (kecuali pause darurat)
- [ ] Setelah mengubah budget: `record-budget` agar Hermes tahu budget baru
- [ ] Jalankan `ingest_cli meta --commit` untuk memperbarui status

---

## 15. Masalah umum dan solusinya

| Gejala | Penyebab | Solusi |
| --- | --- | --- |
| Perintah menolak jalan karena database | `DB_NAME` bukan staging | `$env:DB_NAME = "hermes_affiliate_staging"` di sesi PowerShell |
| Data tidak tersimpan | Lupa `--commit` (dry-run) | Ulangi dengan `--commit` setelah hasil pratinjau benar |
| `execute` selalu `blocked` | Meta write sengaja nonaktif | Normal. Ubah iklan manual di Ads Manager |
| Banner kill switch merah padahal tidak pernah diaktifkan | File `control/kill_switch.json` belum ada (fail-closed) | `kill-switch release --actor … --reason … --commit` bila memang ingin melepas |
| Revenue iklan nol / peringatan komisi tanpa tag | Link iklan tidak memakai Sub ID berawalan `meta` | Buat ulang link dengan Sub ID berawalan `meta`, huruf dan angka saja (mis. `metapilot1`); untuk perbandingan pakai `--attribution product` |
| Komisi/ROAS kampanye "—" | Kampanye belum dipetakan atau produk dipakai >1 kampanye | `map-campaign`, atau baca angka tingkat produk |
| Komisi hari-hari terakhir kecil | Shopee mencatat terlambat | Impor ulang ekspor terbaru; perhatikan baris "Data terakhir" |
| Nol kampanye dari Meta | Akun belum punya kampanye | Bukan error |
| Usulan ditolak "Daily budget is unknown" | Ada kampanye aktif lain tanpa budget tercatat | `record-budget` untuk kampanye tersebut |
| Usulan ubah budget ditolak | Melanggar batas harian, minimum, atau kenaikan 20% | Periksa pesan pelanggaran |
| Approval tidak bisa disetujui | Lewat 24 jam (expired) atau aktor bukan manusia | Ajukan ulang; pakai nama orang sebagai `--actor` |
| `preflight` NO-GO | Salah satu gerbang belum lulus | Baca kolom `detail` tiap pemeriksaan |
| UI menolak dibuka (401/400) | Token akses salah atau host bukan 127.0.0.1 | Buka URL dari launcher terbaru; jangan pakai alamat lain |
| Konfirmasi di UI: "Asal permintaan tidak dikenal" (403) | Versi UI sebelum 2026-12-13 membuat browser mengirim `Origin: null`, atau halaman dibuka lewat alamat lain | Perbarui kode dan start ulang UI; buka lewat URL dari launcher |
| Job cron tidak mengirim pesan | Tidak ada alert/data (normal), scheduler mati, atau komputer mati | `hermes cron status`, `hermes cron runs` |

---

## 16. Pemeliharaan dokumen ini

Dokumen ini adalah **panduan pengguna resmi** Hermes dan harus selalu sesuai
dengan perilaku kode.

**Aturan:** setiap perubahan yang berdampak pada pengguna wajib memperbarui
dokumen ini **dalam perubahan (commit/PR) yang sama**. Termasuk:

- perintah, subperintah, opsi, atau nilai bawaan CLI baru/berubah/dihapus;
- halaman, tombol, atau alur di UI lokal;
- ambang, kebijakan, rumus metrik, aturan rekomendasi, atau jenis alert;
- status approval, sinyal pilot, atau putusan evaluasi;
- variabel konfigurasi `.env`;
- job cron atau tool MCP;
- batas keamanan (mis. bila Meta write kelak diizinkan).

Langkah pembaruan:

1. Perbarui bagian yang terdampak.
2. Perbarui baris **Versi dokumen** di bagian atas.
3. Tambahkan satu baris ke [Riwayat revisi](#riwayat-revisi).
4. Catat juga di `docs/CHANGELOG.md` seperti biasa.

Perubahan internal yang tidak mengubah apa yang dilihat atau dilakukan
operator (refactor, tes) tidak perlu memperbarui dokumen ini.

### Riwayat revisi

| Tanggal | Perubahan |
| --- | --- |
| 2026-12-12 | Versi pertama: Phase 1–7, UI lokal tahap 1–5, cron `weekly-report` terdaftar |
| 2026-12-12 | Aturan satu usulan terbuka per kampanye, daftar aktor sistem yang ditolak, dan pemeriksaan kebijakan saat approve |
| 2026-12-12 | Keputusan cakupan: Hermes tidak mengubah iklan; approval resmi lewat UI lokal, Telegram hanya notifikasi |
| 2026-12-12 | MCP terdaftar di Hermes Agent; job `daily-report` dan `alerts` terjadwal |
| 2026-12-12 | Pemecahan masalah agent: login Nous, model gratis saat saldo kosong, konteks proyek di `SOUL.md` |
| 2026-12-12 | Folder video final pilot `creatives\pilot1\final\` (diabaikan git) |
| 2026-12-13 | Sub ID pilot hanya huruf dan angka (`metapilot1`), mengikuti aturan tag Shopee |
| 2026-12-13 | UI: perbaikan konfirmasi ditolak "Asal permintaan tidak dikenal" (troubleshooting) |

---

## 17. Lampiran

### A. Konfigurasi `.env`

| Variabel | Bawaan | Arti |
| --- | --- | --- |
| `APP_ENV`, `APP_HOST`, `APP_PORT` | `development`, `127.0.0.1`, `8000` | Mode dan alamat API |
| `META_API_VERSION` | `v27.0` | Versi Graph API |
| `META_AD_ACCOUNT_ID`, `META_ACCESS_TOKEN` | — | Akun iklan dan token (rahasia) |
| `ENABLE_META_WRITE` | `false` | **Harus false** |
| `ADS_MAX_CAMPAIGN_DAILY_BUDGET` | `50000` | Budget harian maks. per kampanye |
| `ADS_MAX_ACCOUNT_DAILY_BUDGET` | `50000` | Total budget harian akun |
| `ADS_MIN_DAILY_BUDGET` | `10000` | Budget harian minimum |
| `ADS_MAX_BUDGET_INCREASE_PCT` | `20` | Kenaikan maks. per perubahan (%) |
| `ADS_APPROVAL_TTL_HOURS` | `24` | Masa berlaku usulan |
| `ADS_KILL_SWITCH_PATH` | `control/kill_switch.json` | File kill switch |
| `ADS_SUB_ID_PREFIX` | `meta` | Awalan Sub ID link iklan |
| `PILOT_FILE_PATH` | `control/pilot.json` | File definisi pilot |
| `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `DB_NAME` | — / `127.0.0.1` / `5432` | Koneksi PostgreSQL (`DB_NAME` = `hermes_affiliate_staging`) |

### B. Istilah

| Istilah | Arti |
| --- | --- |
| **Staging** | Database `hermes_affiliate_staging`, satu-satunya database yang dipakai Hermes |
| **Dry-run** | Menjalankan perintah lalu membatalkan transaksi; tidak ada yang tersimpan |
| **ROAS** | Return on ad spend = komisi / biaya iklan |
| **Break-even CPC** | Biaya per klik maksimum agar tidak rugi |
| **Break-even CPA** | Komisi rata-rata per pesanan = biaya iklan maksimum per pesanan |
| **Sub ID** | Tag pada link afiliasi Shopee (`Tag_link1`–`5`) untuk melacak sumber penjualan |
| **Komisi tervalidasi / tertunda** | Komisi yang sudah dikonfirmasi Shopee / masih estimasi |
| **Atribusi** | Cara menghubungkan komisi ke iklan (`sub_id` atau `product`) |
| **Approval** | Usulan perubahan iklan yang harus disetujui manusia |
| **Kill switch** | Saklar darurat yang memblokir semua eksekusi Hermes |
| **Preflight** | Pemeriksaan GO/NO-GO sebelum pilot dimulai |
| **MCP** | Protokol yang membuat Hermes Agent bisa membaca data lewat chat |

### C. Lokasi file penting

| Path | Isi | Masuk git? |
| --- | --- | --- |
| `.env` | Kredensial dan konfigurasi | **Tidak** |
| `imports/` | Ekspor Shopee (data pesanan) | Tidak |
| `control/kill_switch.json` | Status kill switch | Tidak |
| `control/pilot.json` | Definisi pilot | Tidak |
| `reports/` | Dashboard HTML | Tidak |
| `logs/agent_tool_calls.jsonl` | Log pemanggilan tool MCP | Tidak |
| `scripts/hermes_ui.py` | Launcher UI lokal | Ya |
| `scripts/hermes_cron_*.py` | Launcher job cron | Ya |

### D. Dokumen terkait

- [PILOT_RUNBOOK.md](PILOT_RUNBOOK.md): langkah pilot lengkap dan rem di Meta
- [RUNBOOK.md](RUNBOOK.md): pemeriksaan rutin dan prosedur perubahan database
- [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md): koneksi Meta dan Shopee
- [ROADMAP.md](ROADMAP.md): status dan progres fase
- [CHANGELOG.md](CHANGELOG.md): catatan perubahan
- [SECURITY.md](SECURITY.md): kebijakan keamanan
- Spesifikasi fitur di folder [`spec/`](../spec/)
