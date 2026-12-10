# Desain Database

Skema aplikasi terdiri atas tujuh tabel pada schema `public`. Setelah revision
Alembic pertama diterapkan, PostgreSQL juga memiliki tabel ledger
`alembic_version`:

- `affiliate_products`: data katalog dengan ID lokal dan ID produk Shopee
  opsional yang unik.
- `affiliate_links`: tautan produk yang unik berdasarkan
  `(product_id, affiliate_url)`.
- `ad_campaigns`: salinan data kampanye Meta yang unik berdasarkan
  `meta_campaign_id`.
- `ad_performance`: metrik harian kampanye/iklan; staging memiliki index
  ekspresi unik ternormalisasi yang diterapkan melalui migration yang disetujui.
- `affiliate_commissions`: data komisi yang unik berdasarkan `order_ref`.
- `approval_requests` dan `approval_audit_logs`: metadata persetujuan dan
  kejadian audit.

Foreign key menghubungkan performa kampanye ke kampanye; produk ke tautan
afiliasi dan kampanye; komisi ke produk dan tautan; serta baris audit ke
permintaan persetujuan. Model saat ini belum memiliki tabel terpisah untuk ad
set/iklan atau penyimpanan mentah laporan impor. Jangan mengubah skema tanpa
migration Alembic dan peninjauan.

Sebelum migration, snapshot staging hasil restore tervalidasi memiliki tujuh
tabel, tujuh sequence, dua puluh constraint, tiga belas index, dan nol baris
pada setiap tabel. Setelah revision `0001_daily_performance_identity`,
aplikasi tetap memiliki tujuh tabel kosong dan tujuh sequence; revision
tercatat dalam ledger. Skema aplikasi memiliki 19 constraint dan 13 index;
setelah index/primary key ledger dihitung, jumlah publik adalah 20 constraint
dan 14 index. Index unik ternormalisasi valid dan siap digunakan. Perbandingan
hanya-baca memastikan seluruh 67 kolom aplikasi, kepemilikan sequence, jumlah
baris, encoding, locale, dan owner sesuai dengan production. Production masih
memiliki unique constraint lama yang mengizinkan NULL; perbedaan yang
direncanakan adalah index ternormalisasi di staging. Database production tidak
dimigrasikan.
