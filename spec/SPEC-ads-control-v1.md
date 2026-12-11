# Spesifikasi: Approval & Ads Control Engine — Phase 5 V1

Status: V1 selesai (tanpa penulisan ke Meta). Antarmuka UI lokal ditambahkan
kemudian; lihat `SPEC-local-ui-v1.md`.

Keputusan cakupan 2026-12-12: penulisan ke Meta dan `create_campaign` tidak
akan dibangun dalam roadmap ini; executor tetap `DisabledAdsWriter`. Saluran
approval resmi adalah UI lokal dan CLI; tidak ada approval lewat Telegram atau
tool MCP. Lihat `docs/COMPLETION_PLAN.md`.

## Tujuan

Membangun mesin kontrol yang memastikan **setiap perubahan iklan** melewati
usulan tertulis, validasi kebijakan, persetujuan manusia, masa berlaku, kill
switch, dan audit trail — sebelum kemampuan menulis ke Meta diaktifkan. V1
membangun seluruh jalur kecuali penulisan ke Meta itu sendiri.

## Batas Keamanan V1

- `ENABLE_META_WRITE` tetap dikunci `false` oleh validator konfigurasi.
  Mengaktifkannya membutuhkan izin terpisah yang eksplisit dari pemilik proyek.
- Executor hanya memiliki `DisabledAdsWriter`, yang menolak setiap penulisan.
  Eksekusi yang disetujui tetap berakhir `blocked` dan tercatat di audit trail.
- Tidak ada perubahan skema: memakai tabel `approval_requests` dan
  `approval_audit_logs` yang sudah ada. Semua tulis dibatasi ke staging.
- Tool MCP tetap hanya-baca; agent tidak dapat mengusulkan, menyetujui, atau
  mengeksekusi aksi.

## Aksi yang Didukung

| Aksi | Data wajib |
| --- | --- |
| `pause_campaign` | kampanye, alasan |
| `resume_campaign` | kampanye, alasan |
| `set_daily_budget` | kampanye, budget lama (opsional), budget baru, alasan |

`create_campaign` berada di luar V1 (membutuhkan kreatif, targeting, dan izin
write).

## Siklus Status

```text
pending ──approve──▶ approved ──execute──▶ executed | failed | blocked
   │                    │
   ├─reject──▶ rejected └─(lewat expires_at)──▶ expired
   ├─cancel──▶ cancelled
   └─(lewat expires_at)──▶ expired
```

- Transisi memakai `UPDATE … WHERE status = <status lama>` sehingga dua
  operator/proses tidak dapat memproses usulan yang sama dua kali.
- Setiap transisi menulis satu baris `approval_audit_logs` (event, actor,
  detail).
- Persetujuan memerlukan nama `--actor` manusia; aktor `hermes` (sistem)
  ditolak sebagai penyetuju.

## Kebijakan (ControlPolicy, dapat diatur lewat konfigurasi)

| Aturan | Default |
| --- | --- |
| Budget harian maksimum per kampanye | Rp50.000 |
| Total budget harian akun (spending limit) | Rp50.000 |
| Kenaikan budget maksimum per perubahan | 20% dari budget lama |
| Budget harian minimum | Rp10.000 |
| Masa berlaku usulan | 24 jam |
| Alasan wajib | minimal 10 karakter |

Kebijakan divalidasi saat usulan dibuat **dan** diulang tepat sebelum
eksekusi. Total akun dihitung dari budget terbaru yang disetujui atau
dieksekusi untuk setiap kampanye lain ditambah usulan ini.

## Kill Switch

File `control/kill_switch.json` (diabaikan git). **Fail-closed**: file tidak
ada, rusak, atau `engaged: true` berarti seluruh eksekusi diblokir. Perubahan
status kill switch memerlukan `--actor` dan dicatat di audit trail.

## Antarmuka

- CLI `services/ads_control/cli.py`: `propose`, `list`, `show`, `approve`,
  `reject`, `cancel`, `expire`, `execute`, `record-budget`,
  `kill-switch status|engage|release`. Perintah
  tulis menggunakan dry-run kecuali `--commit`.
- Tool MCP hanya-baca `list_approvals`.

## Pengujian

- Unit test kebijakan (setiap batas), siklus status, konkurensi transisi,
  kedaluwarsa, kill switch fail-closed, executor yang selalu diblokir, audit
  trail, dan guard staging. Uji mutasi untuk setiap guard.
