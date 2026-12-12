# Rencana Penyelesaian Roadmap sampai 100%

Disusun 2026-12-12 dari rincian butir di [ROADMAP.md](ROADMAP.md). Saat ini
**55,5 / 69 (80%)**, kurang **13,5 poin**. Perbarui dokumen ini setiap kali satu
langkah selesai; hapus bila roadmap sudah 100%.

## Keputusan cakupan (2026-12-12)

Diputuskan pemilik proyek:

1. **Hermes tidak mengubah iklan (Opsi 1B).** Butir Phase 5 "pembuatan
   kampanye" dan "kontrol iklan via Meta Marketing API" dikeluarkan dari
   roadmap (71 → 69 butir). `ENABLE_META_WRITE` tetap `false`. Butir
   "penyesuaian budget" dan "pause/resume" didefinisikan ulang sebagai alur
   usulan → approval manusia → perubahan manual di Ads Manager → bukti lewat
   ingestion atau `record-budget`.
2. **UI lokal adalah saluran approval resmi (Opsi 2B).** CLI tetap tersedia.
   Telegram hanya untuk laporan dan notifikasi; tidak ada approval lewat chat,
   dan tool MCP tetap hanya-baca. Butir "approval via UI/Telegram" menjadi ✅.

Bila kelak Hermes perlu mengubah iklan sendiri atau menerima approval dari
Telegram, rencanakan sebagai fase baru dengan spesifikasi dan izin terpisah.

## Ringkasan

| Kelompok | Poin | Penahan | Siapa |
| --- | --- | --- | --- |
| **A. Konfigurasi** | 1,5 | Izin mengubah konfigurasi Hermes Agent dan menjadwalkan job | Claude (dengan izin) |
| **B. Pilot iklan sungguhan** | 13,5 | Data spend Meta dan komisi bertag `meta` belum ada | Operator, Hermes memantau |

Butir 🟡 baru menjadi ✅ bila **terbukti dengan data nyata**. Hasil pilot yang
rugi tetap menyelesaikan butirnya: yang diukur adalah bahwa sistem terbukti
benar, bukan bahwa produknya untung.

## Butir yang belum selesai

| Fase | Butir | Kelompok | Syarat ✅ |
| --- | --- | --- | --- |
| 2 | Ingestion Meta | B | `ingest_cli meta --commit` menyimpan kampanye pilot dan spend harian; ingest ulang tidak menggandakan baris |
| 3 | Kampanye ↔ produk | B | Kampanye pilot dipetakan, laporan profit menampilkannya `single_campaign` |
| 3 | Biaya ↔ komisi | B | Komisi bertag `meta_pilot1` masuk kanal `ads` dan terhubung ke spend kampanye |
| 3 | Net profit | B | Angka laporan cocok dengan hitungan manual dari Ads Manager + ekspor Shopee |
| 3 | ROAS / CPC / CPM / CTR | B | Idem; CTR/CPC/CPM cocok dengan Ads Manager |
| 3 | Break-even | B | Break-even CPC/CPA cocok dengan hitungan manual |
| 3 | Analisis produk | B | Laporan produk pilot benar untuk periode pilot |
| 3 | Analisis kampanye | B | Halaman Kampanye dan laporan kampanye benar |
| 3 | Rekomendasi scale/maintain/stop | B | Rekomendasi keluar dari data nyata dan sesuai aturan saat dicek manual |
| 4 | Integrasi Hermes Agent | A | MCP terdaftar di `config.yaml`; tool terpanggil dari chat/Telegram dan tercatat di log |
| 4 | Scheduler & automated workflow | B | Job pilot (`meta-ingest`, `pilot-status`, `approval-expiry`) terdaftar dan berjalan beberapa hari tanpa gagal |
| 4 | Agent memory & execution logs | A | Memory Hermes dicek berfungsi, aturan "tidak menyimpan data proyek" ditulis di spec MCP; log eksekusi terisi dari pemakaian nyata |
| 5 | Penyesuaian budget | B | Satu usulan `set_daily_budget` disetujui di UI → budget diubah manual di Ads Manager → `record-budget` → audit lengkap |
| 5 | Pause/resume | B | Uji pause: usulan disetujui → pause manual → ingest menunjukkan nonaktif; lalu resume lewat alur yang sama |
| 6 | Dashboard afiliasi | B | Dashboard periode pilot benar dengan data nyata |
| 6 | Dashboard Meta Ads | B | Idem, untuk spend/klik/impresi |
| 6 | Dashboard net profit | B | Idem, untuk net profit |
| 6 | Monitoring kampanye | B | Halaman Kampanye menampilkan kampanye pilot dengan benar |
| 6 | Alert iklan merugi | B | Alert dievaluasi pada data nyata: menyala saat rugi, diam saat tidak |
| 6 | Alert budget | B | Idem untuk batas budget harian/akun |
| 6 | Laporan harian & mingguan | A | Laporan harian juga terjadwal dan terkirim ke Telegram |
| 7 | Satu produk | B | Produk dipilih dari `candidates` dan pilot didefinisikan |
| 7 | Kreatif milik sendiri/berizin | B | Tercatat di definisi pilot, iklan disetujui Meta |
| 7 | Budget Rp50.000/hari ditegakkan | B | Spend pilot tidak melewati batas, atau sinyal `pause` muncul dan ditindaklanjuti |
| 7 | Persetujuan manual sebelum berjalan | B | `preflight` = GO dengan approval `resume_campaign` asli |
| 7 | Monitoring harian | B | `pilot-status` berjalan setiap hari selama pilot |
| 7 | Validasi komisi aktual | B | Komisi pilot berpindah dari tertunda ke tervalidasi di ekspor Shopee |
| 7 | Evaluasi profit | B | `pilot.cli evaluate` dijalankan pada hari terakhir |
| 7 | Uji pause/stop | B | Sama dengan bukti pause/resume Phase 5 |
| 7 | Evaluasi scale-up | B | Putusan akhir tercatat (apa pun hasilnya) |

Semua butir di atas bernilai 0,5 saat ini (🟡).

## Tahapan

### Tahap 0 — Rapikan repo (sekarang)

Bukan butir roadmap, tetapi prasyarat: commit perubahan dokumen yang tertunda,
buka PR `feature/phase3-analytics-report-cli` → `development`, lalu pasang
required status checks. Tentukan tanggal mulai, produk, dan budget pilot (mis.
Rp350.000 untuk 7 hari).

### Tahap 1 — Konfigurasi tanpa data (+1,5 → 55,5 / 80%)

**Status 2026-12-12: selesai (+1,5).**

- ✅ MCP terdaftar (`hermes mcp add` + launcher `scripts/hermes_mcp_server.py`),
  `hermes mcp test` lulus, gateway di-restart, panggilan tool nyata ke staging
  tercatat di log.
- ✅ `hermes-daily-report` (08:00) dan `hermes-alerts` (19:30) terjadwal.
- ✅ Memory Hermes dicek; aturan "tanpa data proyek" masuk instruksi server dan
  spec MCP.
- ✅ Tes integrasi PostgreSQL dijalankan ulang di cluster sementara: lulus.
- ✅ Integrasi agent dan memory (+1): login ulang Nous Portal (`hermes auth add
  nous`), model diganti ke gratis `upstage/solar-mini-4-5:free` karena saldo $0
  menolak model berbayar. Agent menjawab "ada approval pending?" lewat tool
  `list_approvals` (tercatat di log), folder memory Hermes tetap kosong.
  Model kecil itu awalnya membaca "ada" sebagai nama orang; diperbaiki dengan
  paragraf konteks proyek di `%LOCALAPPDATA%\hermes\SOUL.md` (backup
  `backups\SOUL.md.pre-affiliate-context-20261212`).
- ✅ Laporan harian terkirim pertama kali 2026-12-12 08:00 (`Last run ok`): +0,5.

| Langkah | Butir | Poin |
| --- | --- | --- |
| Daftarkan MCP server di `%LOCALAPPDATA%\hermes\config.yaml`, restart Hermes, uji satu pertanyaan dari Telegram | 4: integrasi Hermes Agent | +0,5 |
| Daftarkan `hermes-daily-report` (08:00) dan `hermes-alerts` | 6: laporan harian & mingguan | +0,5 |
| Cek memory Hermes Agent, tulis kebijakan "tanpa data proyek" di spec MCP, pastikan log eksekusi terisi | 4: memory & logs | +0,5 |
| Jalankan ulang 3 tes integrasi PostgreSQL di cluster sementara | (catatan Phase 2) | 0 |

### Tahap 2 — Pilot berjalan (operator, minimal 7 hari ber-spend, +12)

Ikuti [PILOT_RUNBOOK.md](PILOT_RUNBOOK.md).

**Keputusan 2026-12-12:** produk pilot **Holder HP Mobil eevo AutoGrip+ EA09**
(`shop_product_id` 23171610972; 122 pesanan organik dalam 40 hari, CPA impas
≈ Rp9.483). Pemilik proyek punya barangnya dan merekam video sendiri
(`--creative-source own`), disunting dengan affiliate-video-factory. Belum
ditentukan: tanggal mulai, mode budget, dan izin job pilot (ingest Meta dan
kedaluwarsa approval menulis ke staging).

**2a. Persiapan sampai GO (+3 → 58,5 / 85%)**

1. Pasang rem di Meta (batas pengeluaran akun, lifetime budget, 2FA).
2. `pilot.cli candidates` → pilih produk.
3. Buat link Shopee dengan Sub ID `meta_pilot1`; buat kampanye paused di Ads Manager.
4. `ingest_cli meta --commit`, `map-campaign`, `record-budget`.
5. `pilot.cli init` (sarankan budget total, mis. Rp350.000 / 7 hari).
6. Ajukan `resume_campaign` dan setujui di UI → `pilot.cli preflight` = **GO**.
7. Daftarkan job pilot: `meta-ingest`, `pilot-status`, `approval-expiry` (butuh izin, menulis staging).
8. Aktifkan kampanye manual di Ads Manager.

Butir yang selesai: 2 ingestion Meta; 3 kampanye↔produk; 7 satu produk,
kreatif, budget ditegakkan, persetujuan manual.

**2b. Selama pilot (+9 → 67,5 / 98%)**

- Setiap hari: ingest Meta (otomatis), impor ekspor Shopee terbaru, baca status
  pilot.
- Setelah ≥ 3 hari ber-spend dan ada komisi bertag: cocokkan laporan profit
  dengan hitungan manual dari Ads Manager + ekspor Shopee (satu lembar kerja
  rekonsiliasi). Bila cocok, butir Phase 3 dan Phase 6 menjadi ✅.
- Sekali di tengah pilot, **uji pause/resume**: usulan pause → setujui di UI →
  pause manual → ingest (kampanye nonaktif) → usulan resume → setujui → aktifkan
  manual.
- Sekali di tengah pilot, **uji ubah budget**: usulan `set_daily_budget` yang
  **menurunkan** budget (mis. Rp50.000 → Rp45.000, tanpa risiko biaya tambahan)
  → setujui di UI → ubah di Ads Manager → `record-budget`.
- Scheduler Phase 4 menjadi ✅ setelah job pilot berjalan beberapa hari tanpa
  gagal.

Butir yang selesai: 3 biaya↔komisi, net profit, ROAS, break-even, analisis
produk/kampanye, rekomendasi; 4 scheduler; 5 penyesuaian budget, pause/resume;
6 dashboard afiliasi/Meta/net profit, monitoring kampanye, alert merugi, alert
budget; 7 monitoring harian, uji pause/stop.

### Tahap 3 — Evaluasi dan validasi komisi (+1,5 → 69 / 100%)

1. Hari terakhir: `pilot.cli evaluate` dan `reporting.cli dashboard` periode
   pilot.
2. Tunggu Shopee memvalidasi komisi (status `Selesai`). Waktunya bergantung
   pada Shopee, bisa beberapa minggu setelah pesanan.
3. Impor ulang ekspor, jalankan `evaluate` lagi, catat putusan akhir.

Butir yang selesai: 7 validasi komisi aktual, evaluasi profit, evaluasi
scale-up.

## Proyeksi progres

| Titik | Nilai | Progres |
| --- | --- | --- |
| Sekarang (Tahap 1 selesai) | 55,5 / 69 | 80% |
| Pilot GO (2a) | 58,5 / 69 | 85% |
| Pilot ≥ 7 hari + rekonsiliasi + uji pause & budget (2b) | 67,5 / 69 | 98% |
| Evaluasi + validasi komisi (3) | 69 / 69 | **100%** |
