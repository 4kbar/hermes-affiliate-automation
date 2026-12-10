# Panduan Integrasi Phase 2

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
data performa tersebut. Request ke Meta hanya-baca. Percobaan ingestion
langsung tidak menemukan kampanye dan di-rollback tanpa commit baris apa pun.

Pemeriksaan kesiapan akun langsung menemukan akun aktif dan izin `ads_read`
tersedia. Request baca akun, kampanye, ad set, iklan, dan insight akun berhasil,
dengan nol hasil pada koleksi kampanye/iklan/insight. Perlakukan ini sebagai
akun yang dapat diakses tetapi kosong, bukan error izin; verifikasi akun
terpilih dan jalankan kembali pemeriksaan kesiapan setelah data kampanye
tersedia.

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

Pada pemeriksaan terbaru, Meta menolak autentikasi untuk semua endpoint yang
diuji. Dalam kondisi ini, jumlah data dan izin dilaporkan sebagai tidak
tersedia, bukan nol atau izin yang tidak ada. Perbarui token secara lokal lalu
jalankan kembali perintah tersebut.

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

Restore ke `hermes_affiliate_staging` telah divalidasi dan revision
`0001_daily_performance_identity` diterapkan di sana setelah disetujui.
Validasi hanya-baca setelah migration lulus. Production tidak dimigrasikan.
Tinjau [MIGRATIONS.md](MIGRATIONS.md) dan buat backup baru sebelum menjalankan
migration di masa mendatang.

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
