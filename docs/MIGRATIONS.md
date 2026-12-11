# Migration Database

Alembic digunakan untuk menjalankan perubahan skema. Migration tidak pernah
dijalankan otomatis saat API startup.

Revision pertama menambahkan index ekspresi unik PostgreSQL untuk baris
performa iklan harian. Index ini memperlakukan `meta_ad_id` NULL sama dengan
ID kosong, sehingga menutup celah duplikasi pada perilaku unique constraint
default PostgreSQL. Sebelum membuat index, migration memeriksa identitas
duplikat `(campaign_id, COALESCE(meta_ad_id, ''), report_date)`. Jika ada
duplikasi, migration berhenti dan membiarkan data tetap utuh agar operator
dapat meninjau baris tersebut secara eksplisit.

Untuk database baru, inisialisasi tabel saat ini dengan operasi eksplisit
proyek `init_db()`, lalu jalankan `alembic upgrade head`. Untuk database
yang sudah ada, buat backup, pastikan strukturnya sesuai dengan model saat ini,
tinjau pemeriksaan duplikasi, lalu jalankan migration secara sengaja.
`create_all()` tidak memperbarui tabel yang sudah ada; revision Alembic
menangani perubahan index.

Untuk membatalkan revision index, gunakan `alembic downgrade -1`. Operasi ini
tidak menghapus data aplikasi.

Revision `0002_commission_traffic_source` menambahkan kolom nullable
`affiliate_commissions.traffic_channel` (VARCHAR 60) dan `sub_ids`
(VARCHAR 255) untuk memisahkan komisi iklan dan organik. Bersifat aditif,
tidak menulis ulang data; baris lama bernilai NULL (channel `unknown`).
Downgrade menghapus kedua kolom. Pratinjau SQL tanpa koneksi:
`alembic upgrade 0001_daily_performance_identity:0002_commission_traffic_source --sql`.

## Catatan Eksekusi di Staging

Pada 2026-12-11, revision `0002_commission_traffic_source` diterapkan ke
`hermes_affiliate_staging` setelah persetujuan eksplisit. Sebelumnya: revision
`0001`, ketujuh tabel aplikasi kosong, kolom baru belum ada; backup penuh
`pg_dump -Fc` dibuat di
`D:\Hermes\backups\staging-pre-0002-20261211-155458.dump` dan diverifikasi
dengan `pg_restore --list` (8 tabel termasuk `alembic_version`). Sesudahnya:
revision tercatat `0002`, kedua kolom ada dan nullable, jumlah baris tidak
berubah. Ekspor Shopee asli lalu diimpor (`--create-products --commit`): 118
produk, 1.374 komisi; impor ulang tidak menambah baris. Production tidak
dihubungkan atau dimigrasikan.


Pada 2026-12-09, revision `0001_daily_performance_identity` diterapkan ke
`hermes_affiliate_staging` setelah mendapat persetujuan eksplisit. Pemeriksaan
awal memastikan unique constraint lama sesuai harapan, tidak ada identitas
ternormalisasi yang duplikat, tidak ada constraint dependen maupun dependensi
katalog langsung, serta belum ada index ternormalisasi. Validasi setelah
migration memastikan revision tercatat, index unik ternormalisasi valid/siap,
constraint lama sudah tidak ada, dan jumlah baris tetap nol pada ketujuh tabel
aplikasi. Production tidak dihubungkan atau dimigrasikan.

Migration ini bersifat transaksional. Migration membuat index unik biasa
(bukan concurrent), yang dapat memblokir penulisan ke `ad_performance`
selama index dibangun; migration juga mengambil lock kuat sebentar untuk
menghapus unique constraint lama. Tabel staging kosong saat migration
dijalankan. Untuk tabel production yang besar, ukur durasi lock tulis dan
pertimbangkan penerapan index concurrent melalui rencana terpisah yang telah
ditinjau sebelum menjalankan revision ini di sana.
