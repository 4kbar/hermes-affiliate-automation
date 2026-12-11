# Dokumentasi API

Aplikasi menyediakan endpoint berikut:

- `GET /health` — memeriksa kesehatan proses.
- `GET /db/health` — memeriksa PostgreSQL dengan `SELECT 1`.
- `GET /meta/account` — membaca detail akun.
- `GET /meta/campaigns`, `/meta/adsets`, `/meta/ads` — membaca daftar resource.
- `GET /meta/insights` — membaca insight tingkat akun.
- `GET /meta/insights/campaign/{campaign_id}` dan
  `/meta/insights/ad/{ad_id}` — membaca insight tingkat objek.

Endpoint koleksi Meta menerima parameter cursor `limit` (1–100) dan `after`.
Endpoint insights menerima `date_preset` jika didukung. Respons mempertahankan
data dan nilai cursor dari Meta, tetapi tidak menyertakan URL `paging.next` agar
kredensial tidak terefleksi di body respons. Error konfigurasi Meta dipetakan
ke 503, parameter tidak valid ke 422, timeout ke 504, rate limit ke 503, dan
kegagalan transport/API Meta lainnya ke 502.

Token kedaluwarsa/dicabut dan izin baca yang tidak tersedia dipetakan ke 503
dengan pesan umum. Log hanya mencatat kejadian dan operasi, tidak pernah token
atau body error mentah dari Meta.

Parsing laporan Shopee saat ini tersedia sebagai service Python, bukan endpoint
HTTP. Tidak ada endpoint yang mengubah iklan Meta.

API ini belum memiliki autentikasi: jalankan hanya di `127.0.0.1`. Laporan
profit, monitoring, approval, dan budget **tidak** tersedia lewat API ini;
gunakan CLI atau UI lokal (`scripts/hermes_ui.py`, aplikasi terpisah di port
8765). Lihat [USER_GUIDE.md](USER_GUIDE.md).
