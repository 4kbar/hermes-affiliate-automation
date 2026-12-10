# Catatan Keamanan

- Akses Meta menggunakan header bearer `Authorization`; access token tidak dikirim melalui parameter query.
- `META_ACCESS_TOKEN` dan `DB_PASSWORD` menggunakan Pydantic `SecretStr` dan disamarkan oleh formatter log terstruktur.
- `ENABLE_META_WRITE` dibatasi agar tetap `false`; tidak ada method untuk mengubah Meta.
- Role PostgreSQL `affiliate_app` tidak boleh diberi hak `CREATEDB`. Role tersebut boleh membuat objek di dalam staging sesuai kebutuhan owner database.
- Jangan pernah commit file `.env`, menampilkan kredensial, atau menyertakan kredensial dalam log maupun argumen command line.
- Aplikasi tidak menerapkan migration database saat startup. Tinjau dan setujui setiap migration sebelum dijalankan.
- Automated test Meta menggunakan `httpx.MockTransport` dan token palsu saja.
