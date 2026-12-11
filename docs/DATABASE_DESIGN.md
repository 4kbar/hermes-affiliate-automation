# Desain Database

Database kerja adalah `hermes_affiliate_staging` (PostgreSQL 17). Production
tidak dipakai dan tidak dimigrasikan. Revision Alembic terkini di staging:
`0002_commission_traffic_source` (lihat [MIGRATIONS.md](MIGRATIONS.md)).

## Tabel

Tujuh tabel aplikasi pada schema `public`, ditambah ledger `alembic_version`:

| Tabel | Isi | Kunci unik / catatan |
| --- | --- | --- |
| `affiliate_products` | Katalog produk Shopee | `shop_product_id` unik; diisi `ingest_cli shopee --create-products` |
| `affiliate_links` | Tautan afiliasi per produk | `(product_id, affiliate_url)`; belum dipakai alur mana pun |
| `ad_campaigns` | Salinan kampanye Meta | `meta_campaign_id` unik. `product_id` diisi `map-campaign`; `daily_budget` diisi `record-budget` (bukan dari Meta) |
| `ad_performance` | Metrik harian kampanye/iklan | Index unik ternormalisasi `(campaign_id, COALESCE(meta_ad_id, ''), report_date)`; baris tingkat kampanye memakai `meta_ad_id` NULL |
| `affiliate_commissions` | Komisi Shopee per lini pesanan | `order_ref` unik (kunci idempotensi). `traffic_channel` (`Platform`) dan `sub_ids` (`Tag_link1`–`5`, dipisah koma) untuk klasifikasi iklan/organik |
| `approval_requests` | Usulan perubahan iklan | Status `pending`/`approved`/`rejected`/`cancelled`/`expired`/`executed`/`failed`/`blocked`; `expires_at` dari TTL |
| `approval_audit_logs` | Jejak audit | Setiap transisi approval, pencatatan budget (`campaign_budget_recorded`), dan perubahan kill switch |

Foreign key: performa → kampanye; kampanye → produk; tautan → produk; komisi →
produk dan tautan; approval → kampanye; audit → approval (NULL untuk event di
luar approval).

Belum ada tabel metadata ad set/iklan terpisah atau penyimpanan mentah file
impor. Kill switch dan definisi pilot disimpan sebagai file lokal di
`control/`, bukan di database.

## Kondisi data staging

Per 2026-12-11: 118 produk dan 1.374 komisi Shopee asli (Okt–9 Des 2026),
seluruhnya terhubung ke produk dan berkanal `organic`. Belum ada kampanye,
spend Meta, maupun permintaan approval. Angka ini adalah catatan terakhir,
bukan hasil pemeriksaan baru; verifikasi dengan query hanya-baca bila perlu.

## Aturan perubahan skema

- Setiap perubahan skema wajib lewat revision Alembic yang ditinjau, dengan
  backup baru dan persetujuan eksplisit sebelum diterapkan.
- Terapkan ke staging dulu. Production memiliki unique constraint lama pada
  `ad_performance` dan belum menerima revision mana pun.
- `create_all()` tidak memperbarui tabel yang sudah ada.
