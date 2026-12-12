# Spesifikasi: Integrasi Hermes Agent & MCP — Phase 4 V1

Status: implementasi selesai; terdaftar di Hermes Agent 2026-12-12 lewat launcher
`scripts/hermes_mcp_server.py`; menunggu peninjauan dan uji dari chat (penyedia LLM Hermes).

## Tujuan

Memberi Hermes Agent (Nous Research, terpasang di `%LOCALAPPDATA%\hermes`)
akses **hanya-baca** ke data Hermes Affiliate melalui MCP, sehingga agent dapat
menjawab pertanyaan performa, komisi, profit, dan rekomendasi dari chat
(CLI/Telegram) dan menjalankan laporan terjadwal.

## Keputusan

1. **Transport stdio.** Hermes Agent menjalankan server sebagai subprocess
   (`mcp_servers` di `config.yaml`). Tidak ada port jaringan yang dibuka,
   sehingga API HTTP tanpa autentikasi tidak perlu diekspos.
2. **Hanya-baca.** Seluruh tool database melewati runner laporan yang sudah
   teruji: staging saja, cek `current_database()`, transaksi `READ ONLY`,
   rollback, pesan error aman. Tidak ada tool yang menulis data atau mengubah
   iklan. Tool ditandai `read_only_hint=true`, `destructive_hint=false`.
3. **Memanfaatkan fitur bawaan Hermes** untuk scheduler (cron, mode no-agent),
   memory, dan pengiriman pesan (Telegram) alih-alih membangun ulang.
4. **SDK MCP resmi** `mcp==2.3.0` (API `MCPServer`).

## Tool

| Tool | Isi |
| --- | --- |
| `performance_report` | Performa Meta tersimpan per kampanye/iklan |
| `list_campaigns` | Kampanye tersimpan + produk yang dipetakan |
| `commission_summary` | Komisi Shopee per status dan per produk |
| `profit_report` | Profit Engine V1 lengkap |
| `recommendations` | Keputusan scale/maintain/stop per produk (saran) |
| `meta_readiness` | Pemeriksaan akun Meta langsung, hanya-baca |
| `monitoring_alerts` | Alert monitoring (ditambahkan di Phase 6) |
| `list_approvals` | Antrean approval (ditambahkan di Phase 5) |

Hermes mendaftarkan tool sebagai `mcp_hermes_affiliate_<nama_tool>`. Periode
dibatasi 366 hari.

## Memory

Memory Hermes Agent aktif (fitur bawaan, batas ±2.200 karakter) dan kosong saat
diperiksa 2026-12-12. Aturan: angka, data produk, dan data pesanan tidak
disimpan ke memory karena berubah setiap hari; agent memanggil tool lagi.
Aturan ini dikirim ke agent lewat instruksi server (`INSTRUCTIONS`) dan diuji.

## Log Eksekusi

Setiap pemanggilan dicatat ke `logs/agent_tool_calls.jsonl` (diabaikan git):
waktu UTC, nama tool, argumen, status, durasi, dan pesan error aman. Hasil tool
tidak dicatat. Kegagalan menulis log tidak menggagalkan tool.

## Laporan Terjadwal

`agent_tools/daily_digest.py` mencetak ringkasan profit N hari lengkap terakhir
(berakhir kemarin). `--alerts-only` diam kecuali ada produk `stop` atau merugi.
`scripts/hermes_cron_profit_digest.py` adalah launcher untuk direktori skrip
Hermes; dijadwalkan dengan cron mode no-agent dan `--interpreter` venv proyek.

## Di Luar Cakupan V1

- Tool yang menulis data atau mengubah iklan (Phase 5, wajib approval).
- Endpoint HTTP/MCP jarak jauh dan autentikasinya.
- Konfigurasi memory Hermes (fitur bawaan; tidak ada data proyek yang disimpan).

## Pengujian

- Unit test tool, pemetaan error, log, dan batas periode; tes runner staging
  memakai engine tiruan.
- Uji stdio ujung-ke-ujung dengan klien MCP resmi: inisialisasi, daftar tool,
  dan error aman (tanpa database/Meta).
