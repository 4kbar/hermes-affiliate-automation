# Peta Jalan Pengembangan Hermes

Diperbarui 2026-12-10. Status mencerminkan kode yang telah diperiksa dan
validasi yang tercatat, bukan asumsi bahwa sebuah perintah berhasil.

Roadmap terdiri atas tujuh fase yang ditetapkan pemilik proyek: Application
Foundation, Database Readiness & Integrations, Affiliate Intelligence & Profit
Engine, Hermes Agent & MCP Integration, Approval & Ads Control Engine,
Monitoring/Dashboard/Reporting, dan Controlled Live Pilot. Setiap fase baru
memerlukan spesifikasi dengan tujuan, non-goals, acceptance criteria, risiko,
dan bukti tes sebelum implementasi.

## Phase 1 — Application Foundation

**Status: selesai.** FastAPI, Pydantic Settings, model SQLAlchemy, pemeriksaan
kesehatan PostgreSQL, logging terstruktur, klien Meta hanya-baca, dan unit test
tersedia. `ENABLE_META_WRITE` harus tetap `false`.

## Phase 2 — Database Readiness & Integrations

**Status: implementasi selesai; kesiapan akses langsung saat ini perlu
ditangani.** Akun sebelumnya lulus pemeriksaan hanya-baca, tetapi sekarang
mengembalikan penolakan autentikasi. Ingestion menunggu kredensial yang valid
dan data kampanye yang tersedia.

Selesai:

- Database staging PostgreSQL 17 dibuat dari backup custom yang sudah
  diverifikasi.
- Setelah migration, staging memiliki tujuh tabel aplikasi serta ledger
  Alembic `alembic_version`. Seluruh tabel aplikasi tetap kosong; baseline
  production yang dicatat juga memiliki nol baris pada setiap tabel.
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
- Pemeriksaan CLI terbaru menerima penolakan autentikasi Meta untuk semua
  endpoint; jumlah data dan izin dilaporkan tidak tersedia. Tidak ada
  kredensial yang diubah. Perbarui token secara lokal sebelum pemeriksaan
  kesiapan langsung dapat kembali lulus.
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

- Perbarui token Meta secara lokal, verifikasi akun iklan yang dipilih, lalu
  jalankan kembali CLI kesiapan. Setelah kampanye terlihat, jalankan CLI
  ingestion dalam dry-run, lalu `--commit` ke staging setelah disetujui.
  Campaign tidak perlu dibuat hanya untuk menyelesaikan implementasi.
- Uji parser Shopee dengan file ekspor asli (dry-run) untuk memastikan nama
  kolom dikenali atau menetapkan `--map` yang tepat.
- Jalankan ulang tes integrasi PostgreSQL opsional pada cluster sementara.

## Phase 3 — Affiliate Intelligence & Profit Engine

**Status: sedang berlangsung (fondasi saja).** Metrik biaya iklan (spend, CTR,
CPC, CPM) dan CLI laporan staging hanya-baca tersedia. Mesin profit belum
dimulai karena bergantung pada aturan atribusi.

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

- Atribusi pendapatan/ROAS dari baris komisi Shopee ke kampanye. Skema saat ini
  tidak membuktikan bahwa sebuah komisi berasal dari kampanye tertentu;
  pencocokan berdasarkan produk saja dapat mengatribusikan komisi ganda jika
  beberapa kampanye mempromosikan produk yang sama. Tetapkan aturan kode
  pelacakan/atribusi terlebih dahulu. Perubahan skema apa pun memerlukan
  migration Alembic yang ditinjau.
- Eksposur API analytics/dashboard publik. API saat ini belum memiliki
  autentikasi aplikasi, sehingga akses kontrol yang disetujui harus dirancang
  sebelum endpoint performa mengekspos data akun.
- Rekomendasi budget/bid otomatis memerlukan ambang yang disepakati, bukti
  yang dapat dijelaskan, dan kontrol persetujuan. Rekomendasi akan tetap
  bersifat saran dan hanya-baca.

Belum ada: pengisian `ad_campaigns.product_id` dan
`affiliate_links.tracking_code`, pembacaan kolom pelacakan dari laporan Shopee,
commission revenue, net profit, ROAS, break-even, analisis produk, dan
decision engine.

## Phase 4 — Hermes Agent & MCP Integration

**Status: belum dimulai.** Cakupan: integrasi Hermes Agent dengan API internal,
MCP server dengan tools untuk membaca kampanye, insights, komisi Shopee,
analisis profit, dan rekomendasi; scheduler dan automated workflow; agent
memory dan execution logs. Prasyarat: API internal terautentikasi (API saat ini
belum memiliki autentikasi) dan data Phase 3 yang tervalidasi. Tools dimulai
dalam mode hanya-baca.

## Phase 5 — Approval & Ads Control Engine

**Status: belum dimulai; hanya tabel `approval_requests` dan
`approval_audit_logs` yang tersedia di skema.** Cakupan: approval workflow
melalui UI atau Telegram; pembuatan kampanye, penyesuaian budget, pause dan
resume melalui Meta Marketing API; policy validation, budget guard, spending
limit, approval expiration, audit trail, dan kill switch. Seluruh tindakan yang
mengubah iklan wajib melalui persetujuan manual. Fase ini memerlukan izin
terpisah yang eksplisit untuk mengaktifkan Meta write; validator konfigurasi
saat ini sengaja menolak `ENABLE_META_WRITE=true`.

## Phase 6 — Monitoring, Dashboard & Reporting

**Status: belum dimulai; baru tersedia health check dan log JSON.** Cakupan:
dashboard performa afiliasi, Meta Ads, komisi Shopee, dan net profit;
monitoring kampanye; ranking performa produk; alert untuk iklan merugi dan
kampanye yang melewati batas budget; Grafana/Prometheus atau dashboard
internal; laporan performa harian dan mingguan.

## Phase 7 — Controlled Live Pilot

**Status: belum dimulai; bergantung pada Phase 3, 5, dan 6.** Cakupan: pilot
dengan satu produk dan video kreatif milik sendiri atau berizin, budget awal
Rp50.000/hari yang ditegakkan oleh budget guard, persetujuan manual sebelum
kampanye berjalan, monitoring harian, validasi komisi aktual Shopee, evaluasi
profit, pengujian pause/stop, dan evaluasi kelayakan scale-up.

Kode saat ini tidak membuat atau mengubah iklan sungguhan.
