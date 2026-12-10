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

- Phase 1 — Foundation Hardening: selesai menurut catatan proyek.
- Phase 2 — Meta Account & Campaign Readiness: pemeriksaan read-only dan
  layanan ingestion tersedia. Pada pemeriksaan terdahulu, endpoint account
  berhasil tetapi campaign berjumlah nol. Pengguna mengonfirmasi akun memang
  belum memiliki campaign; jangan menganggap ini sebagai kegagalan API.
- Phase 3 — fondasi analitik dan CLI laporan performa tersedia; ruang lingkup
  analitik bisnis Phase 3 belum seluruhnya selesai.
- CLI menghasilkan JSON dari data performa yang sudah tersimpan; mendukung
  rentang tanggal, pengelompokan campaign/ad, dan filter campaign opsional.
- CLI menargetkan `hermes_affiliate_staging`, memverifikasi nama database aktif,
  dan menggunakan transaksi PostgreSQL read-only. CLI tidak menghubungi Meta.
- Parser impor Shopee CSV/XLSX dan layanan analytics telah tersedia.
- Catatan verifikasi terakhir sebelum commit: `71 passed, 3 skipped`; tes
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
- `src/affiliate_automation/analytics/performance.py`: agregasi metrik performa.
- `src/affiliate_automation/analytics/report.py`: CLI laporan staging read-only.
- `src/affiliate_automation/shopee/importer.py` dan
  `src/affiliate_automation/services/shopee_ingestion.py`: impor data Shopee.
- `migrations/versions/0001_daily_performance_identity.py`: migration identitas
  performa harian; sudah diterapkan di staging menurut konteks sesi sebelumnya.
- `spec/SPEC-performance-report-cli.md`: spesifikasi CLI Phase 3.
- `tasks/plan.md` dan `tasks/todo.md`: rencana dan daftar tugas Phase 3.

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
2. Buka PR branch fitur ke `development`. Setelah workflow `Branch policy`
   berjalan, pilih nama check-nya sebagai required status check; jangan
   menebak nama check sebelum workflow menjalankannya.
3. Lakukan code review atas baseline dan pastikan seluruh test masih lulus.
4. Tambahkan workflow CI yang menjalankan pytest agar hasil tes dapat dijadikan
   pemeriksaan wajib.
5. Pilih dan spesifikasikan pekerjaan berikutnya berdasarkan roadmap di bawah;
   jangan mengasumsikan detail fase yang belum ditetapkan.

## Peta Jalan sampai Penyelesaian

Ikuti status di `docs/ROADMAP.md` sebagai sumber status fase. Roadmap tersebut
menetapkan fase dan tema besar; fase mendatang belum memiliki acceptance
criteria lengkap. Jangan mengubah tema umum berikut menjadi implementasi
berdasarkan asumsi tanpa spesifikasi dan keputusan produk.

| Fase | Cakupan yang tercatat | Status/kriteria untuk handoff |
| --- | --- | --- |
| Phase 1 — Foundation Hardening | Konfigurasi, keamanan credential, logging, model PostgreSQL, health check, migration tooling, dan tes dasar. | Selesai menurut roadmap. Pertahankan `ENABLE_META_WRITE=false`. |
| Phase 2 — Meta Account & Campaign Readiness | Kesiapan Meta read-only, PostgreSQL staging, ingestion Meta/Shopee yang idempoten dan dibatasi ke staging, parser, serta validasi integrasi. | Implementasi selesai; pemeriksaan langsung terakhir mengalami penolakan autentikasi Meta. Perbarui credential secara lokal dan verifikasi ulang. Akun sebelumnya kosong; campaign tidak perlu dibuat untuk menutup implementasi. |
| Phase 3 — Analytics & Intelligence | Service metrik performa dan CLI JSON staging read-only tersedia. Atribusi komisi/ROAS, antarmuka terautentikasi, serta rekomendasi belum disepakati/diimplementasikan. | Sedang berlangsung pada tingkat roadmap; CLI V1 selesai. Definisikan aturan atribusi sebelum memakai komisi untuk ROAS. |
| Phase 4–8 — Approval, Meta change workflows, monitoring, production scaling | Roadmap hanya menyebut tema umum kontrol persetujuan, alur perubahan Meta, monitoring, dan penskalaan production. | Belum dipecah menjadi spesifikasi atau acceptance criteria. Tentukan urutan, batas write, kontrol, deployment, dan kriteria keberhasilan bersama pengguna sebelum implementasi. |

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
