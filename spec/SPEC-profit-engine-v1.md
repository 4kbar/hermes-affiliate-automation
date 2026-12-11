# Spesifikasi: Profit Engine Phase 3 — V1 (atribusi per produk)

Status: implementasi selesai; menunggu peninjauan dan validasi data nyata.

## Tujuan

Menghubungkan biaya iklan Meta dengan komisi Shopee pada tingkat **produk**,
lalu menghitung revenue, net profit, ROAS, break-even, serta rekomendasi
scale/maintain/stop yang dapat dijelaskan. Semua output bersifat saran dan
hanya-baca; tidak ada perubahan iklan.

## Keputusan V1 (default yang disetujui pengguna, dapat diubah)

1. **Atribusi per produk.** Operator memetakan kampanye ke produk
   (`ad_campaigns.product_id`). Komisi terhubung ke produk melalui
   `shop_product_id`. Biaya seluruh kampanye sebuah produk dibandingkan dengan
   seluruh komisi produk tersebut pada periode yang sama.
2. **Revenue.** Per baris komisi: `validated_commission` bila ada, selain itu
   `estimated_commission`. Laporan memisahkan bagian tervalidasi dan bagian
   yang masih estimasi. Status batal tidak dihitung.
3. **Ambang keputusan** (konfigurasi `DecisionRules`):
   - `insufficient_data`: kurang dari 3 hari ber-spend atau total spend di
     bawah Rp150.000;
   - `stop`: ROAS periode < 1,0;
   - `scale`: ROAS harian ≥ 1,5 pada 3 hari ber-spend terakhir berturut-turut;
   - `maintain`: selain itu.

## Asumsi

- Tidak ada perubahan skema: `ad_campaigns.product_id`,
  `affiliate_products.shop_product_id`, dan `affiliate_commissions.product_id`
  sudah tersedia.
- Biaya diambil dari baris performa tingkat kampanye (`meta_ad_id` NULL) agar
  tidak dihitung ganda dengan baris tingkat iklan.
- Komisi dihitung berdasarkan `order_date` dalam rentang inklusif. Komisi tanpa
  `order_date` tidak dihitung dan dilaporkan jumlahnya.
- Status batal dikenali tanpa memperhatikan huruf besar/kecil: `cancelled`,
  `canceled`, `batal`, `dibatalkan`, `invalid`, `rejected`, `void`. Daftar ini
  perlu dicocokkan dengan ekspor Shopee asli.
- Spend dan komisi harus bermata uang sama; laporan menolak mata uang campuran.

## Batasan Atribusi (wajib tampil di laporan)

- Komisi produk dapat berasal dari lalu lintas non-iklan; ROAS V1 adalah batas
  atas kontribusi iklan.
- Jika lebih dari satu kampanye mengeluarkan biaya untuk produk yang sama dalam
  periode, ROAS per kampanye **tidak** dihitung (ditandai
  `shared_product`); hanya angka tingkat produk yang dilaporkan.
- Komisi Shopee dapat tercatat terlambat; hari-hari terakhir bisa belum
  lengkap.

## Komponen

- `analytics/profit.py`: perhitungan profit per produk dan per kampanye, harian
  dan total; mengembalikan juga spend kampanye tanpa produk dan revenue produk
  tanpa kampanye agar tidak ada angka yang hilang diam-diam.
- `analytics/decisions.py`: rule engine murni (tanpa database) yang menerima
  deret harian dan mengembalikan keputusan, alasan, dan bukti angka.
- `analytics/profit_report.py`: CLI JSON hanya-baca untuk staging, memakai
  ulang guard dan transaksi read-only `analytics/report.py`.
- `services/ingest_cli.py`: subperintah `map-campaign` (memetakan kampanye ke
  produk) dan opsi `shopee --create-products` (mengisi katalog dari laporan);
  keduanya dry-run kecuali `--commit`.

## Metrik

Per produk/kampanye: `spend`, `impressions`, `clicks`, `ctr_percent`, `cpc`,
`cpm`, `revenue`, `revenue_validated`, `revenue_estimated`, `net_profit`
(`revenue − spend`), `roas` (`revenue / spend`), `break_even_cpc`
(`revenue / clicks`, CPC maksimum agar tidak rugi pada tingkat konversi saat
ini), `orders`. Rasio dengan penyebut nol bernilai `null`.

## Strategi Pengujian

- Unit test SQLite untuk perhitungan, pembatalan, komisi tanpa tanggal,
  kampanye tanpa produk, produk tanpa kampanye, produk bersama, dan mata uang.
- Unit test rule engine untuk setiap keputusan dan batas ambang.
- Tes CLI memakai engine/session tiruan; tidak ada koneksi database nyata.

## V1.1 — Pemisahan Komisi Iklan vs Organik (2026-12-11)

Latar: ekspor asli Shopee (Okt–Des 2026) menunjukkan seluruh komisi yang tidak
batal berasal dari `Platform = Shopeevideo-Shopee` (organik). Atribusi per
produk V1 akan membebankan komisi itu ke kampanye Meta untuk produk yang sama.

Keputusan:

1. **Data sumber disimpan.** Kolom baru `affiliate_commissions.traffic_channel`
   (`Platform`) dan `affiliate_commissions.sub_ids` (`Tag_link1`–`Tag_link5`,
   dipisah koma) lewat migration aditif `0002_commission_traffic_source`
   (nullable, tanpa menulis ulang data). Upsert tidak menimpa nilai yang ada
   dengan NULL.
2. **Klasifikasi saat analisis** (`commission_channel`), sehingga aturan dapat
   berubah tanpa impor ulang:
   - `ads`: salah satu Sub ID diawali prefix iklan (`ADS_SUB_ID_PREFIX`,
     default `meta`, tanpa membedakan huruf besar/kecil);
   - `organic`: sumber diketahui (Platform atau Sub ID lain) tetapi bukan
     tautan iklan;
   - `unknown`: tanpa informasi sumber (baris lama/laporan umum).
3. **Mode atribusi** `--attribution`:
   - `sub_id` (default): revenue, net profit, ROAS, break-even, dan rekomendasi
     hanya memakai komisi `ads`. Komisi lain tampil sebagai `revenue_non_ads`
     per produk.
   - `product`: perilaku V1 (semua komisi produk; ROAS batas atas).
4. **Output tambahan:** `attribution`, `channels` (ads/organic/unknown),
   `business_totals` (seluruh spend vs seluruh komisi tidak batal),
   `warnings` (spend tanpa komisi bertag; komisi tanpa sumber). Ringkasan
   komisi menambah `by_channel` dan `by_source`.

Konsekuensi operasional: tautan afiliasi yang dipakai di iklan Meta wajib
diberi Sub ID berawalan `meta` (mis. `meta_<id kampanye>`); tanpa itu, mode
default melaporkan revenue iklan nol dan memberi peringatan.

## Di Luar Cakupan V1

- Atribusi per klik ke kampanye tertentu (Sub ID → kampanye); V1.1 hanya
  memisahkan iklan vs non-iklan, lalu tetap mengatribusikan per produk.
- Biaya selain iklan (pajak, biaya platform) dalam net profit.
- Eksekusi otomatis rekomendasi (Phase 5).
