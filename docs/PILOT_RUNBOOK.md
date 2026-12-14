# Runbook Pilot Langsung (Phase 7)

Panduan untuk operator yang menjalankan pilot iklan Meta satu produk.
Spesifikasi: [SPEC-live-pilot-v1.md](../spec/SPEC-live-pilot-v1.md).

Pembagian tugas:
- **Kamu:** membuat, mengaktifkan, dan menghentikan iklan di Meta Ads Manager.
- **Hermes:** memilih produk, menjalankan pemeriksaan GO/NO-GO, memantau, dan menilai.

Hermes tidak pernah mengubah iklan (`ENABLE_META_WRITE=false`).

Semua perintah dijalankan dari root proyek dan diawali
`.venv\Scripts\python.exe -m src.affiliate_automation.`. Contoh di bawah
ditulis tanpa awalan itu.

## 0. Sebelum mulai

- Jalankan `pilot.cli` hanya terhadap staging. Jika `DB_NAME` di `.env`
  bukan staging, set dulu `$env:DB_NAME = "hermes_affiliate_staging"` di sesi
  PowerShell.
- Siapkan video milik sendiri atau yang lisensinya bisa kamu buktikan. Simpan
  video final yang diunggah ke Ads Manager di `creatives\pilot1\final\`. Folder `creatives/` diabaikan git
  (file video besar); pakai path video final untuk `--creative-ref`.
- Tentukan budget: **harian** (maks. Rp50.000/hari) atau **total** untuk
  seluruh pilot (misalnya Rp350.000 untuk 7 hari, rata-rata Rp50.000/hari).
  Untuk pilot pertama, **budget total** lebih disarankan karena batas
  rugi maksimalnya pasti.
- Baca bagian [Risiko & rem di Meta](#risiko--rem-di-meta) dan pasang rem di
  akun iklan **sebelum** kampanye dibuat.

## Risiko & rem di Meta

Hermes hanya memantau. Rem yang benar-benar menghentikan biaya ada di Meta,
jadi pasang semuanya sebelum pilot:

| Rem / risiko | Yang dilakukan |
| --- | --- |
| **Batas pengeluaran akun** (Account spending limit) | Di Ads Manager → Billing & payments, set batas sedikit di atas budget pilot (mis. Rp400.000 untuk pilot Rp350.000). Saat batas tercapai, semua iklan di akun berhenti. Ini rem terkuat. |
| **Lifetime budget** | Pakai budget total dengan tanggal selesai. Meta tidak akan melewati total itu, tetapi spend per hari bisa tidak rata. |
| **Overspend harian** | Dengan budget harian, Meta boleh menghabiskan hingga ±75% di atas budget pada hari tertentu, dengan batas total per minggu 7× budget harian. Jangan kaget bila satu hari tertulis Rp80.000 untuk budget Rp50.000. |
| **Metode bayar** | Bila akunmu mendukung saldo prabayar/pembayaran manual, pakai itu: iklan berhenti saat saldo habis. Dengan kartu, Meta menagih otomatis. |
| **Pajak** | Tagihan Meta bisa ditambah PPN. Cek invoice pertama dan hitung PPN sebagai biaya iklan. |
| **Akses akun** | Jadilah satu-satunya admin akun iklan dan Business portfolio, aktifkan 2FA, dan jangan bagikan token. |
| **Syarat Shopee Affiliate** | Baca ketentuan Shopee Affiliate tentang promosi lewat iklan berbayar (mis. penggunaan merek Shopee dan jenis link) sebelum memasang iklan. Pelanggaran bisa membatalkan komisi. |
| **Hak cipta** | Jangan pakai video unduhan dari seller atau kreator lain tanpa izin. Iklan bisa ditolak, akun bisa dibatasi, dan klaim hak cipta bisa muncul. |
| **Penolakan iklan / pembatasan akun** | Akun baru sering ditinjau lebih ketat. Kalau iklan ditolak, perbaiki konten; jangan membuat akun baru untuk menghindari pembatasan. |

**Batas stop ROAS: 1,2.** ROAS 1,0 berarti komisi = biaya iklan, padahal
masih ada PPN, pesanan yang batal/retur setelah divalidasi, dan waktumu.
Karena itu Hermes menyarankan stop bila ROAS kumulatif **< 1,2** setelah
spend ≥ 3× rata-rata budget harian (Rp150.000 untuk Rp50.000/hari) dan
≥ 3 hari ber-spend. Kamu tetap boleh menghentikan pilot kapan saja: pause di
Ads Manager selalu berlaku seketika dan tidak perlu persetujuan Hermes.

## 1. Pilih produk

```powershell
pilot.cli candidates --start-date 2026-10-01 --end-date 2026-12-09
```

`break_even_cpa` adalah komisi rata-rata per pesanan, yaitu biaya iklan
maksimum per pesanan agar pilot tidak rugi. Utamakan produk dengan
`break_even_cpa` tinggi, tingkat batal rendah, dan penjualan yang konsisten
(`active_days`). Produk dengan komisi per pesanan sangat kecil hampir pasti
rugi di iklan berbayar.

## 2. Buat link afiliasi bertag dan kampanye (di luar Hermes)

1. Di Shopee Affiliate, buat link untuk produk terpilih dan isi **Sub ID 1**
   ("Tag ke 1") dengan tag pilot, misalnya `metapilot1`. Awalannya wajib `meta`,
   dan Shopee hanya menerima huruf dan angka (tanpa `_`, `-`, atau spasi). Tag
   ke 2–5 boleh dikosongkan.
2. Di Ads Manager, buat kampanye dengan link bertag tadi dan simpan dalam
   keadaan **paused**. Pilih salah satu:
   - budget harian **≤ Rp50.000**, atau
   - **lifetime budget** (mis. Rp350.000) dengan tanggal mulai dan selesai
     sesuai rencana pilot (mis. 7 hari).
3. Ambil data kampanye ke staging, lalu petakan ke produk dan catat
   budgetnya. Untuk lifetime budget, catat **rata-rata hariannya**
   (Rp350.000 / 7 = 50000):

```powershell
services.ingest_cli meta --commit
services.ingest_cli map-campaign --campaign-id <ID kampanye> --shop-product-id <ID produk> --commit
services.ads_control.cli record-budget --campaign-id <ID kampanye> --daily-budget 50000 --actor <nama> --commit
```

Lewat UI lokal: halaman **Budget** → "Catat budget dari Ads Manager" →
Pratinjau → Konfirmasi.

## 3. Definisikan pilot

```powershell
pilot.cli init --shop-product-id <ID produk> --campaign-id <ID kampanye> --sub-id metapilot1 `
  --start-date <YYYY-MM-DD> --creative-source own --creative-ref "<lokasi video / bukti lisensi>" --actor <nama>
```

Tanpa opsi budget, pilot memakai budget harian sebesar batas kebijakan
(Rp50.000; ubah dengan `--daily-budget`). Untuk budget total, tambahkan
`--total-budget` dan sesuaikan jumlah hari:

```powershell
pilot.cli init ... --planned-days 7 --total-budget 350000
```

Opsi ambang stop (bawaan sudah sesuai saran di atas):

| Opsi | Bawaan | Arti |
| --- | --- | --- |
| `--stop-roas` | `1.2` | Sarankan stop bila ROAS kumulatif di bawah angka ini (boleh 1,0–1,5). |
| `--min-spend-before-stop` | 3× rata-rata budget harian | Spend minimum sebelum aturan ROAS berlaku. |

Definisi pilot disimpan di `control/pilot.json` (diabaikan git).

## 4. Persetujuan dan GO/NO-GO

```powershell
services.ads_control.cli propose --action resume_campaign --campaign-id <ID> --reason "Mulai pilot metapilot1" --commit
services.ads_control.cli approve --id <request id> --actor <nama> --commit
pilot.cli preflight
```

Lewat UI lokal: **Approval** → "+ Ajukan perubahan" (Resume kampanye) →
Pratinjau → Konfirmasi, lalu buka permintaannya → "Pratinjau setujui" →
Konfirmasi. `preflight` tetap lewat CLI.

`preflight` harus menghasilkan **GO**. Kalau hasilnya NO-GO, kolom `detail`
tiap pemeriksaan menjelaskan apa yang kurang. Setelah GO, **aktifkan
kampanye secara manual di Ads Manager.** Eksekusi oleh Hermes selalu `blocked`.

## 5. Monitoring harian

Setiap pagi:

```powershell
services.ingest_cli meta --commit                                  # spend kemarin
services.ingest_cli shopee --file imports\<ekspor terbaru>.csv --commit
pilot.cli status --format text                                     # kode keluar 3 = ada sinyal stop
reporting.cli report --period daily
```

Tindak lanjuti `recommended_action`:

| Nilai | Tindakan |
| --- | --- |
| `pause` | Budget harian: spend melewati batas Rp50.000/hari. Budget total: spend kumulatif melewati total pilot. Pause di Ads Manager hari itu juga, lalu periksa pengaturan budget. |
| `stop` | Spend sudah ≥ 3× rata-rata budget harian tanpa pesanan, atau ROAS kumulatif < `stop_roas` (bawaan 1,2) setelah ≥ 3 hari dan spend ≥ `min_spend_before_stop`. Hentikan kampanye. |
| `evaluate` | Hari pilot sudah habis. Lanjut ke langkah 7. |

Dengan budget total, satu hari di atas Rp50.000 hanya menjadi peringatan
*pacing*, bukan sinyal pause, selama total spend masih di bawah budget.
Peringatan "ahead of pace" muncul bila spend berjalan > 25% lebih cepat dari
laju rata.

Ringkasan dan efektivitas per kampanye bisa dilihat di browser lewat UI lokal
(halaman Ringkasan dan Kampanye):

```powershell
.venv\Scripts\python.exe scripts\hermes_ui.py
```

Launcher membuka `http://127.0.0.1:8765/?token=…` (token baru setiap start;
tutup dengan Ctrl+C). UI hanya membaca staging dan tidak mengubah iklan.

Komisi Shopee tercatat terlambat. Impor ekspor terbaru sebelum menilai beberapa
hari terakhir. Baris "Data terakhir" di laporan menunjukkan tanggal komisi dan
spend terbaru yang ada di staging.

## 6. Uji pause/stop (wajib sebelum scale-up)

1. Ajukan pause lewat Hermes, lalu setujui:

```powershell
services.ads_control.cli propose --action pause_campaign --campaign-id <ID> --reason "Uji pause pilot" --commit
services.ads_control.cli approve --id <id> --actor <nama> --commit
services.ads_control.cli execute --id <id> --actor <nama> --commit
```

   Lewat UI lokal: halaman kampanye → "Ajukan pause" → Pratinjau → Konfirmasi,
   lalu setujui di halaman permintaannya. UI tidak punya tombol execute.

2. Hasil `execute` adalah `blocked`, dan memang begitu seharusnya. Pause
   kampanye secara manual di Ads Manager.
3. Jalankan `services.ingest_cli meta --commit`. Status kampanye di staging
   harus menjadi tidak aktif, dan spend berhenti pada hari berikutnya.

## 7. Evaluasi

```powershell
pilot.cli evaluate --date <hari terakhir>
reporting.cli dashboard --start-date <mulai> --end-date <selesai>
```

| Putusan | Arti |
| --- | --- |
| `stop` | Iklan rugi atau tidak menghasilkan pesanan. |
| `wait_for_validation` | ROAS bagus tetapi sebagian besar komisi masih tertunda. Impor ulang setelah Shopee memvalidasi. |
| `continue_testing` | Data atau bukti belum cukup. Lihat `reasons`. |
| `scale_up_candidate` | ≥ 7 hari ber-spend, ROAS tervalidasi ≥ 1,5, ≥ 5 pesanan, tidak ada hari melewati batas (budget total: spend tidak melewati total), dan uji pause sudah dilakukan. Untuk budget total, `suggested_next_total_budget` memberi total pilot berikutnya. |

Kenaikan budget mengikuti kebijakan: maksimal 20% per langkah. Selama batas
kebijakan masih Rp50.000/hari, menaikkan budget di atas itu memerlukan
keputusan terpisah untuk mengubah `ADS_MAX_*`.

## Jadwal cron

Job berjalan lewat Hermes Agent (mode `--no-agent`) memakai launcher di
`scripts\hermes_cron_*.py`. Semua job memakai database staging dan hanya
mengirim teks. Sinyal stop dan alert ada di isi pesan. Hermes mengirim pesan
gagal hanya kalau job itu sendiri error.

| Tahap | Job | Jadwal | Menulis DB? |
| --- | --- | --- | --- |
| Sekarang | `weekly-report` | Senin 08:00 | Tidak |
| Opsional | `daily-report`, `alerts` | 08:00 / sesuai kebutuhan | Tidak |
| Pilot | `meta-ingest` (diam bila berhasil; kirim pesan hanya saat gagal) | 07:00, 13:00, 19:00 | Ya, staging |
| Pilot | `pilot-status` | 08:30 | Tidak |
| Pilot | `approval-expiry` | 00:30 | Ya, staging |

Job tahap pilot didaftarkan hanya setelah pilot dimulai dan dengan persetujuan
terpisah, karena dua di antaranya menulis ke staging. `pilot-status` diam
sebelum `control/pilot.json` ada atau sebelum tanggal mulai. `alerts` dan
`approval-expiry` diam bila tidak ada yang perlu dilaporkan.

Mendaftarkan satu job (contoh laporan mingguan):

```powershell
New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\hermes\scripts"
Copy-Item scripts\hermes_cron_weekly_report.py "$env:LOCALAPPDATA\hermes\scripts\"
hermes cron create "0 8 * * 1" --no-agent --script hermes_cron_weekly_report.py `
  --interpreter D:\Hermes\hermes-affiliate-automation\.venv\Scripts\python.exe `
  --deliver telegram --no-wrap-response --catch-up on --name hermes-weekly-report
```

Syarat agar job benar-benar berjalan:
- Scheduler Hermes harus aktif (`hermes cron status`). Jalankan
  `hermes gateway install` (servis pengguna) atau `hermes gateway run`.
- Komputer harus menyala. Dengan `--catch-up on`, jadwal yang terlewat saat
  komputer mati dijalankan sekali begitu menyala kembali.
- `--deliver telegram` hanya butuh koneksi internet keluar, bukan server
  publik. Tanpa bot Telegram, pakai `--deliver local` dan lihat hasilnya di
  `hermes cron runs`.

## Darurat

- Pause kampanye langsung di Ads Manager. Jangan menunggu Hermes.
- `services.ads_control.cli kill-switch engage --actor <nama> --reason "<alasan>" --commit`
  memblokir semua eksekusi Hermes. Di UI lokal: halaman **Kill switch** →
  "Aktifkan kill switch sekarang". Melepasnya hanya lewat CLI.
