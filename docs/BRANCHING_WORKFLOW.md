# Alur Branch dan Pull Request

## Alur yang digunakan

```text
feature/<deskripsi> ─┐
fix/<deskripsi> ─────┼── pull request → development
chore/<deskripsi> ──┘

development ─────────── pull request → main (rilis)
```

- Mulai pekerjaan fitur, perbaikan, dan pemeliharaan pada branch singkat dengan awalan `feature/`, `fix/`, atau `chore/`.
- Ajukan pull request untuk pekerjaan tersebut ke `development` agar dapat ditinjau dan divalidasi.
- Gunakan pull request ke `main` hanya untuk rilis, dan gunakan `development` sebagai branch sumbernya.
- Jangan gabungkan perubahan langsung ke `development` atau `main`; gunakan pull request.
- Jangan arahkan branch fitur langsung ke `main`.

## Pengaturan GitHub

Atur branch default menjadi `main`, lalu buat ruleset untuk `development` dan `main`:

- Wajibkan pull request sebelum penggabungan.
- Jumlah approval yang diwajibkan saat ini adalah 0 karena belum ada reviewer lain. Tinjau perubahan secara manual sebelum merge.
- Wajibkan pemeriksaan status `Branch policy` dan `Tests` setelah kedua workflow tersebut sudah berjalan di GitHub; pilih nama check persis seperti yang muncul pada pull request.
- Blokir force push dan penghapusan branch.
- Batasi bypass aturan dan berikan hanya jika benar-benar diperlukan.
- Untuk `main`, izinkan rilis hanya dari `development`; workflow `Branch policy` menolak branch sumber lain.

Workflow `Branch policy` hanya memvalidasi pasangan branch sumber dan tujuan. Workflow `Tests` menjalankan pytest tanpa secret maupun database (lihat [TESTING.md](TESTING.md)).

Ruleset dan perlindungan branch berlaku di GitHub dan tidak dapat diaktifkan hanya dengan menambahkan file ke repository. Buka **Settings → Rules → Rulesets** (atau **Branches** pada tampilan GitHub yang lebih lama) untuk mengaturnya.

## Daftar Periksa Pull Request

- Pilih base branch `development` untuk pekerjaan rutin.
- Pilih base branch `main` hanya untuk rilis yang bersumber dari `development`.
- Ringkas perubahan dan tautkan isu atau spesifikasi terkait.
- Laporkan tes yang dijalankan beserta hasilnya.
- Jangan sertakan `.env`, kredensial, atau data sensitif.
- Jangan jalankan migration atau operasi perubahan Meta melalui CI.
