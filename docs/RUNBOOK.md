# Panduan Operasional

## Pemeriksaan Rutin

- Periksa ketersediaan proses melalui `GET /health`.
- Periksa koneksi database melalui `GET /db/health`, yang menjalankan perjalanan pulang-pergi `SELECT 1`.
- Tinjau log terstruktur untuk melihat event, operasi, kode status, dan kategori error. Jangan pernah menambahkan secret atau header otorisasi mentah ke pesan log.
- Pastikan operasi perubahan Meta tetap dinonaktifkan.

## Prosedur Perubahan Database

1. Verifikasi lingkungan tujuan dan revisi Alembic saat ini.
2. Buat dan verifikasi backup penuh yang baru.
3. Tinjau SQL migration serta risiko lock dan data.
4. Dapatkan persetujuan eksplisit sebelum menerapkan migration.
5. Terapkan hanya ke staging terlebih dahulu, lalu validasi skema dan data sebelum meninjau production.

Jangan otomatis menghapus atau membuat ulang database staging setelah restore gagal.
