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
- Siapkan video milik sendiri atau yang lisensinya bisa kamu buktikan.
- Siapkan budget maksimal Rp50.000/hari selama rencana pilot (default 14
  hari, jadi maksimal ±Rp700.000).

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
   dengan tag pilot, misalnya `meta_pilot1`. Awalannya wajib `meta`.
2. Di Ads Manager, buat kampanye dengan budget harian **≤ Rp50.000**, pakai
   link bertag tadi, dan simpan dalam keadaan **paused**.
3. Ambil data kampanye ke staging, lalu petakan ke produk dan catat
   budgetnya:

```powershell
services.ingest_cli meta --commit
services.ingest_cli map-campaign --campaign-id <ID kampanye> --shop-product-id <ID produk> --commit
services.ads_control.cli record-budget --campaign-id <ID kampanye> --daily-budget 50000 --actor <nama> --commit
```

## 3. Definisikan pilot

```powershell
pilot.cli init --shop-product-id <ID produk> --campaign-id <ID kampanye> --sub-id meta_pilot1 `
  --start-date <YYYY-MM-DD> --creative-source own --creative-ref "<lokasi video / bukti lisensi>" --actor <nama>
```

Definisi pilot disimpan di `control/pilot.json` (diabaikan git).

## 4. Persetujuan dan GO/NO-GO

```powershell
services.ads_control.cli propose --action resume_campaign --campaign-id <ID> --reason "Mulai pilot meta_pilot1" --commit
services.ads_control.cli approve --id <request id> --actor <nama> --commit
pilot.cli preflight
```

`preflight` harus menghasilkan **GO**. Kalau hasilnya NO-GO, kolom `detail`
tiap pemeriksaan menjelaskan apa yang kurang. Setelah GO, **aktifkan
kampanye secara manual di Ads Manager.** Eksekusi oleh Hermes selalu `blocked`.

## 5. Monitoring harian

Setiap pagi:

```powershell
services.ingest_cli meta --commit                                  # spend kemarin
services.ingest_cli shopee --file imports\<ekspor terbaru>.csv --commit
pilot.cli status                                                   # kode keluar 3 = ada sinyal stop
reporting.cli report --period daily
```

Tindak lanjuti `recommended_action`:

| Nilai | Tindakan |
| --- | --- |
| `pause` | Spend melewati batas Rp50.000/hari. Pause di Ads Manager hari itu juga, lalu periksa pengaturan budget. |
| `stop` | Spend sudah ≥ 3× budget harian tanpa pesanan, atau ROAS < 1 setelah ≥ 3 hari dan ≥ Rp150.000. Hentikan kampanye. |
| `evaluate` | Hari pilot sudah habis. Lanjut ke langkah 7. |

Komisi Shopee tercatat terlambat. Impor ekspor terbaru sebelum menilai beberapa
hari terakhir.

## 6. Uji pause/stop (wajib sebelum scale-up)

1. Ajukan pause lewat Hermes, lalu setujui:

```powershell
services.ads_control.cli propose --action pause_campaign --campaign-id <ID> --reason "Uji pause pilot" --commit
services.ads_control.cli approve --id <id> --actor <nama> --commit
services.ads_control.cli execute --id <id> --actor <nama> --commit
```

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
| `scale_up_candidate` | ≥ 7 hari ber-spend, ROAS tervalidasi ≥ 1,5, ≥ 5 pesanan, tidak ada hari melewati batas, dan uji pause sudah dilakukan. |

Kenaikan budget mengikuti kebijakan: maksimal 20% per langkah. Selama batas
kebijakan masih Rp50.000/hari, menaikkan budget di atas itu memerlukan
keputusan terpisah untuk mengubah `ADS_MAX_*`.

## Darurat

- Pause kampanye langsung di Ads Manager. Jangan menunggu Hermes.
- `services.ads_control.cli kill-switch engage --actor <nama> --reason "<alasan>" --commit`
  memblokir semua eksekusi Hermes.
