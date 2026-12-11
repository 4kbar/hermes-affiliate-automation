# Aturan Kerja Repository Hermes

## Alur Pengembangan

- Untuk fitur atau perbaikan yang telah disetujui, periksa kode terkait, implementasikan perubahan, jalankan tes terfokus lalu seluruh rangkaian tes jika memungkinkan, dan siapkan hasil untuk ditinjau tanpa meminta persetujuan pada setiap langkah rutin.
- Kerjakan pada branch singkat bernama `feature/<deskripsi>`, `fix/<deskripsi>`, atau `chore/<deskripsi>`, lalu ajukan pull request ke `development`.
- Ajukan pull request rilis hanya dari `development` ke `main`. Jangan merge pull request atau push perubahan tanpa izin eksplisit dari pengguna.
- Saat pekerjaan siap ditinjau, laporkan branch, file yang diubah, hasil verifikasi, dan risiko yang masih ada.
- Setiap perubahan fitur yang berdampak pada pengguna (perintah/opsi CLI, halaman UI, ambang, kebijakan, metrik, alert, konfigurasi, job cron, tool MCP, batas keamanan) wajib memperbarui `docs/USER_GUIDE.md` dalam perubahan yang sama, termasuk baris versi dan riwayat revisinya. Lihat bagian "Pemeliharaan dokumen ini" di panduan tersebut.

## Batasan Keamanan

- Jangan pernah membaca atau menampilkan `.env`, access token, password, atau secret lainnya.
- Operasi Meta Ads harus tetap hanya-baca dan `ENABLE_META_WRITE=false`, kecuali pengguna memberi izin terpisah secara eksplisit.
- Jangan menulis ke database production. Minta persetujuan eksplisit sebelum menjalankan migration atau operasi database yang merusak.
- Jangan commit, push, merge, atau mengubah pengaturan repository GitHub tanpa persetujuan eksplisit.
