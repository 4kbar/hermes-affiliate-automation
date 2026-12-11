# Catatan Keamanan

## Secret dan kredensial

- Akses Meta menggunakan header bearer `Authorization`; access token tidak dikirim melalui parameter query, dan URL `paging.next` dari Meta dibuang dari respons.
- `META_ACCESS_TOKEN` dan `DB_PASSWORD` menggunakan Pydantic `SecretStr` dan disamarkan oleh formatter log terstruktur.
- Jangan pernah commit file `.env`, menampilkan kredensial, atau menyertakan kredensial dalam log maupun argumen command line.
- Token bot Telegram disimpan oleh Hermes Agent, bukan di repository.

## Perubahan iklan

- `ENABLE_META_WRITE` dibatasi agar tetap `false`; validator konfigurasi menolak `true` dan tidak ada method untuk mengubah Meta.
- Executor ads control hanya memiliki writer nonaktif, sehingga setiap eksekusi berakhir `blocked`.
- Approval wajib aktor manusia; aktor sistem (`hermes`, `system`, `agent`, `bot`, `cron`) ditolak.
- Kill switch `control/kill_switch.json` bersifat fail-closed: file hilang atau rusak dianggap aktif.

## Database

- Semua CLI, UI, MCP, dan job cron hanya menerima `hermes_affiliate_staging` dan memverifikasi `current_database()`. Laporan berjalan dalam transaksi `READ ONLY`.
- Role PostgreSQL `affiliate_app` tidak boleh diberi hak `CREATEDB`. Role tersebut boleh membuat objek di dalam staging sesuai kebutuhan owner database.
- Aplikasi tidak menerapkan migration database saat startup. Tinjau dan setujui setiap migration sebelum dijalankan.

## Permukaan akses

- API FastAPI (`api/main.py`) belum memiliki autentikasi; jalankan hanya di `127.0.0.1` dan jangan diekspos.
- UI lokal hanya bind ke loopback, memakai token akses acak per start, cookie HttpOnly `SameSite=Strict`, token CSRF, cek header Host/Origin, dan header keamanan (CSP, `X-Frame-Options`, `no-store`).
- MCP server berjalan lewat stdio tanpa port jaringan, dan seluruh tool-nya hanya-baca.
- Data sensitif lokal (`imports/`, `reports/`, `control/`, `logs/`) diabaikan git dan tidak boleh dibagikan.

## Pengujian

- Automated test Meta menggunakan `httpx.MockTransport` dan token palsu saja.
- Guard keamanan diuji dengan mutasi manual (lihat [TESTING.md](TESTING.md)).
