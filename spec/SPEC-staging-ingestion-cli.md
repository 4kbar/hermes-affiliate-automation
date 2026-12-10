# Spesifikasi: CLI Ingestion Staging — Penutupan Phase 2

Status: implementasi selesai; menunggu peninjauan.

## Tujuan

Menyediakan satu perintah operator untuk menjalankan service ingestion yang
sudah ada (`sync_meta_campaign_insights`, `sync_meta_ad_insights`, dan
`upsert_commission_report`) ke `hermes_affiliate_staging`. Sebelumnya service
tersebut hanya dapat dipanggil dari Python shell, sehingga validasi
operasional Phase 2 dengan data nyata tidak dapat dijalankan secara aman dan
berulang.

## Asumsi

1. Target satu-satunya adalah `hermes_affiliate_staging`; production bukan
   target yang valid.
2. Mode default adalah **dry-run**: seluruh validasi dan upsert dijalankan di
   dalam transaksi, lalu di-rollback. Data hanya tersimpan jika operator
   menambahkan `--commit` secara eksplisit.
3. Akses Meta tetap hanya-baca (request GET melalui `MetaClient`). Dry-run
   tetap membaca Meta karena validasi membutuhkan data sumber.
4. Tidak ada perubahan skema, migration, scheduler, atau route API.

## Perintah

```powershell
# Meta: snapshot kampanye + insight harian tingkat kampanye (dry-run)
python -m src.affiliate_automation.services.ingest_cli meta --level campaign

# Meta: insight harian tingkat iklan, preset tanggal lain, simpan permanen
python -m src.affiliate_automation.services.ingest_cli meta --level ad --date-preset last_30d --commit

# Shopee: impor laporan komisi; --map opsional untuk header non-standar
python -m src.affiliate_automation.services.ingest_cli shopee --file laporan.csv `
  --map "order_ref=Order ID" --commit
```

Opsi:

- `meta --level campaign|ad` (default `campaign`), `--date-preset` (default
  `last_7d`; divalidasi oleh `MetaClient`).
- `shopee --file PATH` (CSV/XLSX, maksimal 20 MiB), `--map FIELD=HEADER`
  dapat diulang.
- `--commit`: simpan perubahan. Tanpa opsi ini, transaksi selalu di-rollback.

Output sukses berupa JSON ke stdout: `source`, `mode` (`dry_run` atau
`committed`), dan `result` (jumlah baris dari service).

## Perilaku

- Tolak target sebelum koneksi jika nama database pada konfigurasi atau URL
  engine bukan staging, atau dialect bukan PostgreSQL.
- Setelah koneksi, verifikasi `current_database()` sebelum service dijalankan.
- File Shopee divalidasi (ukuran, format, header, nilai) sebelum koneksi
  database dibuka.
- Rollback pada dry-run dan pada setiap error; commit hanya jika `--commit`
  diberikan dan service berhasil. Session selalu ditutup.
- Pesan error tidak menampilkan token, password, URL koneksi, atau exception
  database mentah. Kode keluar: 0 sukses, 2 input/target tidak valid,
  1 kegagalan eksekusi.

## Strategi Pengujian

- Unit test dengan engine/session tiruan: urutan guard, rollback dry-run,
  commit eksplisit, rollback saat error, penutupan session, pesan aman.
- Validasi file Shopee tanpa membuka koneksi database.
- Tidak ada tes yang menghubungi Meta, staging, atau production.

## Batasan

- Selalu: dry-run sebagai default, staging saja, Meta hanya-baca.
- Tanyakan terlebih dahulu: menjalankan perintah dengan `--commit` pada
  staging, menambah scheduler, atau mengekspos ingestion melalui API.
- Jangan pernah: menulis ke production, menjalankan migration, atau melakukan
  operasi perubahan Meta Ads.

## Di Luar Cakupan

- Penjadwalan otomatis (Phase 4).
- Atribusi komisi ke kampanye (Phase 3; butuh aturan atribusi).
