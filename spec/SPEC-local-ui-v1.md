# Rencana: UI Lokal — Approval, Budget & Efektivitas Kampanye (V1)

Status: disetujui dan **selesai** 2026-12-11 (tahap 1–5). Belum dipakai dengan
data kampanye nyata: staging belum punya spend Meta sampai pilot berjalan.

## Tujuan

Mengganti perintah CLI yang panjang dengan halaman web yang hanya berjalan di
laptop (`http://127.0.0.1:8765`) untuk tiga pekerjaan:

1. **Approval**: melihat, mengajukan, menyetujui, menolak, dan membatalkan
   permintaan perubahan iklan.
2. **Budget**: mencatat budget harian kampanye yang dibaca dari Ads Manager
   dan melihat batas kebijakan.
3. **Monitor efektivitas tiap kampanye**: spend, klik, order, komisi, ROAS,
   net profit, dan rekomendasi per kampanye, beserta tren hariannya.

Tidak perlu server publik, domain, atau port yang dibuka ke internet.

## Batas Tanggung Jawab (tidak berubah dari CLI)

- UI **tidak mengubah Meta Ads**. Tidak ada tombol *execute*; pause, resume,
  dan ubah budget tetap dilakukan operator di Ads Manager.
  `ENABLE_META_WRITE` tetap `false`.
- UI **tidak memanggil Meta API**. Semua data dibaca dari database staging
  (`hermes_affiliate_staging`) yang diisi oleh `ingest_cli`.
- UI hanya menulis apa yang sudah bisa ditulis CLI `ads_control`: tabel
  approval, audit log, dan `ad_campaigns.daily_budget`. Tidak ada migration
  dan tidak ada tabel baru.
- Semua aksi tulis memakai fungsi engine yang sama dengan CLI
  (`services/ads_control/engine.py`). Validasi kebijakan, staging guard, aktor
  manusia, dan audit log berlaku persis sama. UI tidak menambah logika bisnis.

## Arsitektur

```
browser (127.0.0.1)
   │  GET halaman / POST form
   ▼
src/affiliate_automation/ui/          ← modul baru, terpisah dari api/main.py
   app.py        FastAPI app + rute
   security.py   token akses, CSRF, cek Host/Origin
   pages.py      render HTML (memakai gaya & helper reporting/html.py)
   __main__.py   jalankan uvicorn di 127.0.0.1
   │
   ├── baca:  build_monitoring, summarize_product_profit, list_requests,
   │          audit_trail, pilot_status, KillSwitch.status
   └── tulis: engine.propose/approve/reject/cancel/record_campaign_budget,
              KillSwitch.set(engaged=True)  (lewat Runtime.write = staging guard)
```

- **Tanpa dependensi baru.** FastAPI dan uvicorn sudah ada. HTML dirender di
  server dengan string template dan `html.escape`, seperti
  `reporting/html.py`. Form dibaca dengan `urllib.parse.parse_qs`, jadi tidak
  perlu `python-multipart` atau Jinja2. JavaScript minimal, hanya untuk tooltip
  grafik yang sudah ada.
- **Terpisah dari `api/main.py`.** API lama memanggil Meta API dan belum punya
  autentikasi; UI tidak dipasang di app yang sama.
- **Launcher**: `scripts/hermes_ui.py` men-set
  `DB_NAME=hermes_affiliate_staging`, menjalankan server, lalu membuka browser.
  Bisa dibuat shortcut di desktop.

## Halaman

### 1. Ringkasan (`/`)

- Status kill switch (aktif/tidak, oleh siapa, alasan).
- Kartu pilot bila `control/pilot.json` ada: hari ke-N, spend kumulatif vs
  batas budget, ROAS vs ambang stop 1,2, dan baris TINDAKAN (dari
  `pilot_status`, sama dengan pesan Telegram).
- Jumlah approval *pending* dan yang lewat tenggat.
- Alert terbaru (kritis/serius/perhatian) dan baris "Data terakhir: komisi s/d …
  · spend Meta s/d …".

### 2. Kampanye — efektivitas (`/campaigns`)

Filter di satu baris: periode (7 / 14 / 30 hari / rentang sendiri) dan mode
atribusi (`sub_id` bawaan, atau `product`).

Tabel satu baris per kampanye:

| Kolom | Sumber |
|---|---|
| Nama, ID, status | `ad_campaigns` |
| Budget harian tercatat | `daily_budget` |
| Spend, hari ber-spend, spend terakhir | `build_monitoring().campaigns` |
| Impresi, klik, CTR, CPC, CPM | `summarize_product_profit().campaigns` |
| Order, komisi, ROAS, net profit, CPC impas | idem (hanya atribusi `single_campaign`) |
| Rekomendasi: scale / maintain / stop / data kurang | `build_profit_report` |
| Penanda ambang | ROAS < ambang stop → merah; ≥ ambang scale → hijau |

Aturan tampilan:
- Kampanye `shared_product` atau `unmapped` menampilkan komisi/ROAS sebagai
  "—" dengan keterangan (mis. "belum dipetakan ke produk, jalankan
  map-campaign"). Angka tidak boleh dikarang.
- Ambang stop memakai `stop_roas` pilot (1,2) untuk kampanye pilot, dan
  `DecisionRules` (stop < 1,0, scale ≥ 1,5) untuk kampanye lain. Ambang yang
  dipakai ditulis di halaman.
- Status memakai ikon + label, tidak hanya warna.

Detail kampanye (`/campaigns/{meta_campaign_id}`):
- Grafik harian spend vs komisi (satu sumbu, Rupiah) dan tabel hariannya.
- Riwayat budget tercatat (audit `campaign_budget_recorded`).
- Riwayat approval kampanye ini.
- Tombol "Ajukan pause" / "Ajukan ubah budget" yang membuka form approval
  sudah terisi.

Perubahan kecil di analytics (hanya-baca): seri harian per kampanye untuk
atribusi `single_campaign`, diambil dari seri harian produknya.

### 3. Approval (`/approvals`)

- Daftar dengan filter status (`pending`, `approved`, `rejected`, …), penanda
  lewat tenggat, dan tautan ke detail.
- Detail (`/approvals/{id}`): data permintaan + jejak audit lengkap.
- Aksi: **Setujui**, **Tolak**, **Batalkan** (nama aktor + catatan opsional).
- Form **Ajukan**: aksi (pause / resume / ubah budget harian), kampanye,
  alasan (min. 10 karakter), budget baru.
- Untuk permintaan berstatus `approved`: keterangan "Lakukan perubahan di Ads
  Manager". Tidak ada tombol execute.

### 4. Budget (`/budget`)

- Tabel kampanye: budget tercatat, kapan dan oleh siapa terakhir dicatat.
- Batas kebijakan dari konfigurasi: min Rp10.000, maks per kampanye dan per
  akun Rp50.000/hari, kenaikan maks 20%, TTL approval 24 jam.
- Total budget aktif akun vs batas akun.
- Form **Catat budget** (kampanye, budget harian, aktor).

### 5. Kill switch

- Status tampil di semua halaman (banner merah bila aktif).
- Tombol **Aktifkan kill switch** (aktor + alasan wajib). Berlaku langsung,
  sama seperti CLI.
- **Melepas kill switch tetap lewat CLI.** Sengaja dibuat lebih sulit daripada
  menghentikan.

## Alur Aksi Tulis: Pratinjau → Konfirmasi

Sama dengan pola `--commit` di CLI:

1. Isi form → **Pratinjau**. Fungsi engine dijalankan lalu transaksi
   di-*rollback*. Hasil atau pelanggaran kebijakan ditampilkan (mis. "budget
   melebihi Rp50.000").
2. **Konfirmasi** → fungsi yang sama dijalankan dengan commit, lalu halaman
   menampilkan hasil dan entri audit baru.

Pengecualian: mengaktifkan kill switch langsung berlaku tanpa pratinjau.

## Keamanan

| Risiko | Pengaman |
|---|---|
| Diakses dari jaringan lain | Server hanya bind ke `127.0.0.1`; menolak start bila host bukan loopback |
| Situs lain di browser mengirim form ke localhost (CSRF) | Token CSRF di setiap form + cookie `SameSite=Strict`; cek header `Origin` |
| DNS rebinding | Header `Host` wajib `127.0.0.1:<port>` atau `localhost:<port>` |
| Program/pengguna lain di laptop membuka UI | Token akses acak per start (seperti Jupyter): URL berisi token, lalu disimpan di cookie |
| Salah database | Menolak start bila `DB_NAME` bukan staging; setiap tulis tetap lewat staging guard |
| Aktor palsu (`hermes`, `bot`, …) | Ditolak engine (aktor manusia wajib) |
| XSS dari nama kampanye/alasan | Semua output di-escape |
| Kebocoran rahasia | UI tidak membaca `.env` ke halaman, tidak menampilkan token Meta, log tanpa data order |

## Pengujian

Memakai `fastapi.testclient` (httpx sudah ada) dan database SQLite di memori,
seperti tes yang ada sekarang.

- Setiap halaman tampil dengan data contoh dan dengan database kosong.
- Pratinjau tidak menyimpan apa pun; konfirmasi menyimpan dan menulis audit.
- Pelanggaran kebijakan tampil sebagai pesan, bukan error 500.
- POST tanpa/ dengan token CSRF salah → 403; Host asing → 400; tanpa token
  akses → 401.
- Server menolak start di host non-loopback dan di database non-staging.
- Tidak ada rute execute; modul executor tidak dipanggil.
- Nama kampanye berisi `<script>` tampil ter-escape.
- Angka per kampanye sama dengan output `analytics.profit_report` untuk data
  yang sama.
- Mutation testing pada aturan keamanan dan penanda ambang.

## Tahapan

Setiap tahap: kode + tes + dokumen, lalu berhenti untuk minta izin commit.

| Tahap | Isi | Menulis DB? |
|---|---|---|
| 1 | Kerangka app, keamanan (token, CSRF, Host), launcher, halaman Ringkasan | Tidak |
| 2 | Halaman Kampanye + detail kampanye | Tidak |
| 3 | Approval: daftar, detail, ajukan, setujui/tolak/batalkan | Ya, staging (tabel approval) |
| 4 | Budget + tombol aktifkan kill switch | Ya, staging (`daily_budget`, audit) |
| 5 | Dokumen: PILOT_RUNBOOK, INTEGRATION_GUIDE, CHANGELOG, TESTING, HANDOFF, ROADMAP | — |

Dampak ROADMAP bila selesai: Phase 5 "approval via UI/Telegram" (UI selesai,
Telegram belum) dan butir dashboard Phase 6 naik progresnya.

## Catatan Data Saat Ini

Staging belum punya data spend Meta ("spend Meta s/d belum ada"). Halaman
Kampanye akan kosong sampai pilot berjalan dan `ingest_cli meta` mengisi data.
Pengembangan dan tes memakai data contoh di SQLite, bukan staging.

## Di Luar Cakupan V1

- Mengeksekusi perubahan ke Meta Ads, membuat kampanye.
- Akses dari HP atau internet, hosting publik, multi-pengguna dan login.
- Tombol approve di Telegram.
- Import order Shopee dan `pilot init` lewat UI (tetap CLI).
- Melepas kill switch lewat UI.

## Keputusan yang Perlu Dikonfirmasi (dengan usulan bawaan)

1. Port: **8765**.
2. Melepas kill switch: **hanya CLI**.
3. Token akses per start: **ya**.
4. Urutan tahap: **Ringkasan → Kampanye → Approval → Budget**. Bagian yang
   hanya-baca lebih dulu, supaya bisa dipakai memantau sebelum ada aksi tulis.

Keempat usulan disetujui pemilik proyek pada 2026-12-11.

## Catatan Implementasi Tahap 1

- Modul `src/affiliate_automation/ui/`: `security.py`, `backend.py`, `pages.py`,
  `app.py`, `__main__.py`; launcher `scripts/hermes_ui.py`.
- Ringkasan memakai 7 hari penuh terakhir (sampai kemarin), sama dengan
  laporan mingguan.
- File kill switch yang tidak ada dibaca sebagai **aktif** (fail-closed, sama
  dengan CLI), sehingga banner merah tampil sampai kill switch dilepas lewat
  CLI.
- Penjaga juga menambah header `Content-Security-Policy`, `X-Frame-Options`,
  `Referrer-Policy: no-referrer` dan `Cache-Control: no-store`; halaman
  `/docs` dan `/openapi.json` dimatikan.
- Tes: `tests/test_ui.py`; mutation test pada penjaga keamanan dan
  escaping.

## Catatan Implementasi Tahap 2–4

- Kampanye: `ui/campaigns.py` menggabungkan `build_profit_report` dengan
  `campaign_activity`/`daily_campaign_spend` (dibuat publik di
  `reporting/monitoring.py`). Seri harian kampanye `single_campaign` memakai
  seri harian produknya; tidak ada perubahan pada profit engine. Grafik memakai
  `_line_chart` dashboard dengan seri yang bisa diatur.
- Filter periode: 7/14/30 hari sampai kemarin, atau tanggal sendiri (maks. 92
  hari); atribusi `sub_id` atau `product`.
- Approval: daftar, detail + jejak audit, ajukan, setujui/tolak/batalkan.
  Validasi aksi dan keputusan ada di engine/backend; route hanya meneruskan.
  Permintaan yang lewat tenggat ditandai kedaluwarsa saat diputuskan, sama
  dengan CLI.
- Budget: daftar budget tercatat, batas kebijakan, total budget aktif akun,
  dan peringatan untuk kampanye aktif tanpa budget tercatat (approval budget
  lain ditolak sampai dicatat).
- Kill switch: diaktifkan dulu, baru diaudit; bila audit gagal, kill switch
  tetap aktif dan halaman memberi tahu. Melepas tetap lewat CLI.
- Form: hanya `application/x-www-form-urlencoded`, maks. 16 KB, token CSRF.
  Nama aktor diingat di cookie HttpOnly `hermes_ui_actor`.
