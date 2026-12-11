# Spesifikasi: Controlled Live Pilot — Phase 7 V1

Status: perangkat pilot selesai; pilot langsung belum berjalan.

## Tujuan

Menguji satu produk dengan iklan Meta sungguhan secara terkendali:
Rp50.000/hari, persetujuan manusia sebelum kampanye berjalan, monitoring
harian, validasi komisi Shopee aktual, evaluasi profit, uji pause/stop, dan
keputusan scale-up berbasis bukti.

## Batas Tanggung Jawab

Hermes **tidak** membuat, mengaktifkan, atau menghentikan iklan:
`ENABLE_META_WRITE` tetap `false` dan executor selalu `blocked`. Operator
membuat dan mengubah kampanye di Meta Ads Manager. Hermes menyediakan
pemilihan produk, gerbang GO/NO-GO, monitoring, kriteria stop, bukti uji
pause, dan evaluasi. Semua akses database hanya-baca terhadap staging, kecuali
alur persetujuan Phase 5 yang sudah ada.

## Definisi Pilot

File lokal `control/pilot.json` (diabaikan git; path `PILOT_FILE_PATH`),
dibuat dengan `pilot init`:

- `shop_product_id`, `meta_campaign_id`, `sub_id` (wajib diawali
  `ADS_SUB_ID_PREFIX`, mis. `meta_pilot1`), `daily_budget` (default dan batas
  atas `ADS_MAX_CAMPAIGN_DAILY_BUDGET`, minimal `ADS_MIN_DAILY_BUDGET`),
  `start_date`, `planned_days` (7–30).
- `creative`: `source` (`own` atau `licensed`) dan `reference` (lokasi file
  atau bukti lisensi) — operator menyatakan hak atas kreatif.
- `created_by`/`created_at`.

Komisi pilot = komisi yang salah satu Sub ID-nya **sama persis** dengan
`sub_id` pilot (tanpa membedakan huruf besar/kecil).

## Perintah

1. `candidates`: peringkat produk dari komisi nyata (organik) — pesanan tidak
   batal, total komisi, komisi rata-rata per pesanan (= **CPA break-even**:
   biaya iklan maksimum per pesanan agar tidak rugi), tingkat batal, dan hari
   aktif. Default menyaring produk dengan < 10 pesanan atau tingkat batal > 20%.
2. `init`: menulis definisi pilot setelah validasi; menolak menimpa tanpa
   `--force`.
3. `preflight`: gerbang GO/NO-GO. Wajib lulus: definisi valid, hak kreatif,
   budget dalam kebijakan, prefix Sub ID, kampanye sudah di-ingest ke staging,
   kampanye dipetakan ke produk pilot, budget harian kampanye tercatat dan
   tidak melebihi budget pilot, total budget akun tidak melewati batas, serta
   **persetujuan manusia** berupa permintaan `resume_campaign` berstatus
   `approved`/`blocked`/`executed` untuk kampanye pilot. Informasi:
   `ENABLE_META_WRITE` dan status kill switch.
4. `status`: monitoring harian — hari ke-N, spend hari itu dan kumulatif,
   komisi pilot (tervalidasi/tertunda/batal), pesanan, CPA, ROAS, dan kriteria
   stop. Kode keluar 3 bila kriteria stop terpenuhi (untuk cron).
5. `evaluate`: evaluasi akhir dan putusan scale-up.

## Kriteria Stop (status)

- `over_cap`: spend satu hari > `ADS_MAX_CAMPAIGN_DAILY_BUDGET` → pause.
- `no_orders`: spend kumulatif ≥ 3 × budget harian tanpa pesanan pilot → stop.
- `roas_below_one`: ≥ 3 hari ber-spend dan spend ≥ Rp150.000 dengan ROAS
  kumulatif (tervalidasi + tertunda) < 1,0 → stop.
- `planned_end`: hari ke-N melewati `planned_days` → evaluasi.
- Peringatan `stale_spend` bila tidak ada data spend 2 hari terakhir.

## Putusan Evaluasi

- `stop`: ROAS kumulatif < 1,0 setelah data cukup, atau tanpa pesanan.
- `wait_for_validation`: ROAS dengan komisi tertunda ≥ 1,5 tetapi ROAS
  tervalidasi < 1,5 — tunggu Shopee memvalidasi.
- `scale_up_candidate`: ≥ 7 hari ber-spend, ROAS tervalidasi ≥ 1,5, ≥ 5
  pesanan pilot, tidak ada hari melewati batas, dan uji pause tercatat.
  Kenaikan budget mengikuti kebijakan Phase 5 (maks. 20% per langkah, tetap di
  bawah batas akun).
- `continue_testing`: selain itu.

## Uji Pause/Stop

Bukti diambil dari alur Phase 5: permintaan `pause_campaign` untuk kampanye
pilot yang disetujui manusia (eksekusi `blocked` selama Meta write nonaktif),
diikuti pause manual di Ads Manager dan ingestion Meta yang menunjukkan status
kampanye tidak aktif. `evaluate` melaporkan permintaan tersebut dan status
kampanye terakhir.

## Di Luar Cakupan V1

- Penulisan ke Meta (membuat/mengaktifkan/menghentikan iklan) — butuh izin
  terpisah.
- Pilot lebih dari satu produk/kampanye.
- Biaya selain iklan dalam net profit.
