# CLAUDE.md — analitik-edukia

Gudang analitik + Superset untuk aplikasi CBT/LSP `cbt.sistemedu.com` (repo terpisah, biasanya di folder
sebelahnya). Panduan pemakaian: `README.md`.

## Batas dengan aplikasi CBT

- Aplikasi CBT hanya menyediakan `php artisan analitik:ekspor` (CSV + `manifest.json`, kolom whitelist tanpa data
  pribadi). Repo ini **tidak pernah** tersambung ke database aplikasi.
- Kontrak = `analitik_edukia/kontrak.py` (`VERSI_FORMAT`, `MINHASH_VERSI`, `KOLOM_EKSPOR`). Sisi CBT:
  `EksporAnalitikService::VERSI_FORMAT`, `MinHash::VERSI`, konstanta `KOLOM` di `tests/Feature/AnalitikEksporTest.php`.
  Ganti nama/hapus kolom → naikkan versi di kedua repo. Kolom baru → aman.
- **Arsip CBT lama** (`php artisan analitik:ekspor-arsip`, `--arsip` / env `ANALITIK_ARSIP` / `.env` `ANALITIK_ARSIP_HOST`):
  folder ekspor berformat sama, manifest `"jenis": "arsip"`, ID sesi/peserta digeser (n × 1.000.000). `muat.EksporGabungan`
  menggabungkannya; `MODUL` di `__main__.py` menandai modul yang memakainya (Psikometri PG & Integritas saja — arsip tanpa
  permohonan/keputusan/asesor). Mart modul itu diberi kolom `sumber` (`beri_sumber`). Modul baru yang membaca arsip → mart-nya
  harus tetap benar tanpa kolom keputusan/asesor. Berkas tambahan arsip `sertifikat_lama.csv` (sertifikat 2024–2025, tanpa nama;
  `muat.KOLOM_SERTIFIKAT_LAMA`, `EksporGabungan.sertifikat_lama()`) hanya ditambahkan ke `mart_resertifikasi`
  (`prediksi.tambah_sertifikat_lama`, setelah semua modul).
- Data pribadi (NIK, email, HP, alamat, tanggal lahir, teks esai, catatan bebas) tidak boleh masuk gudang. Butuh
  kolom baru dari aplikasi → tambahkan di ekspor CBT, bukan membaca database aplikasi dari sini.

## Struktur

| Berkas | Isi |
|---|---|
| `analitik_edukia/muat.py` | baca ekspor, cek manifest & kontrak kolom; `EksporGabungan` = ekspor CBT + arsip lama |
| `analitik_edukia/statistik.py` | statistik dasar (numpy saja): korelasi, AUC, Poisson-binomial, regresi logistik ridge, Holt |
| `operasional.py`, `psikometri.py`, `integritas.py`, `asesor.py`, `prediksi.py`, `durasi.py` | modul mart; masing-masing `jalankan(eks)` |
| `analitik_edukia/gudang.py` | tulis mart (diganti) & `snap_*` (per tanggal) ke CSV / SQLite / Postgres |
| `analitik_edukia/superset.py` | spesifikasi 6 dashboard (+ filter native `FILTER_NATIVE`) + bootstrap REST API (idempoten) + pemeriksaan query tiap chart |
| `docker-compose.yml`, `superset/`, `postgres/init.sh` | Postgres (user `gudang_tulis` & `gudang_baca` baca-saja), Redis, Superset 6.1 |
| `docs/deploy-debian-13.md`, `deploy/` | panduan deploy produksi (analitik-edukia.sistemedu.com) + konfigurasi nginx & timer systemd; `deploy/deploy.sh pasang\|perbarui\|https\|status` menjalankan langkah panduan itu (idempoten) |

## Konvensi

- **Repo ini publik** (github.com/ulungmurdiantoro/analitik-edukia). Jangan komit `.env`, hasil ekspor, data peserta,
  atau nama/kontak orang. Data di test dan dokumen harus rekaan.
- Ubah langkah deploy di `docs/deploy-debian-13.md` → samakan `deploy/deploy.sh` (dan sebaliknya). Skrip tidak boleh
  mencetak isi `.env` atau menimpa `.env`, situs web, atau sertifikat yang sudah ada.
- Analisis hanya numpy + pandas (tanpa scipy/sklearn); SQLAlchemy/psycopg2 hanya untuk gudang Postgres.
- Mart kosong tetap punya kolom lengkap (konstanta `KOLOM_*` di modul) supaya dashboard & gudang tidak rusak.
- Kolom yang dipakai dashboard harus ada di mart (`KolomDashboardTest`). Nama chart unik (dicari lewat nama).
- Filter native berlaku ke semua chart dashboard lewat **nama kolom**: kolom filter harus ada di setiap tabel yang
  dipakai dashboard itu. Metrik yang harus ikut filter (median, P90, persen) dihitung di SQL chart, bukan di mart.
- Env port host = `SUPERSET_HOST_PORT` / `GUDANG_HOST_PORT` — **bukan** `SUPERSET_PORT` (dibaca image Superset sebagai
  port di dalam kontainer). Setiap kontainer hanya menerima rahasia yang dipakainya (tanpa `env_file`).
- Produksi = `SUPERSET_HTTPS=1` (kuki sesi Secure). Bootstrap tetap memanggil `http://superset:8088`, jadi `Klien` memakai
  `KebijakanKuki` agar kuki Secure dikirim balik (tanpa itu: "CSRF session token is missing"). Uji perubahan bootstrap juga
  dengan `SUPERSET_HTTPS=1 docker compose up -d superset`.
- Jangan cetak isi `.env` (kata sandi). Test: `python -m unittest discover -s tests -t .`
