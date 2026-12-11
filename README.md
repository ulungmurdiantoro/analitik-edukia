# Analitik Edukia: gudang data + Superset

Analitik lanjutan untuk CBT/LSP: operasional sertifikasi, mutu soal PG (psikometri), integritas ujian, kalibrasi
asesor, prediksi dan resertifikasi, serta validasi durasi ujian. Hasilnya berupa tabel *mart* di gudang data.
Superset membaca tabel itu untuk enam dashboard.

Repo ini terpisah dari aplikasi CBT (`cbt.sistemedu.com`). Aplikasi hanya menyediakan ekspor CSV
(`php artisan analitik:ekspor`); semua yang lain ada di sini. Keduanya terhubung lewat folder ekspor saja, dengan
kontrak kolom di [`analitik_edukia/kontrak.py`](analitik_edukia/kontrak.py) (lihat *Kontrak dengan aplikasi CBT*).

```
Aplikasi CBT (Laravel)                    Pengolah Python (repo ini)                 Superset
php artisan analitik:ekspor   ──CSV──▶    python -m analitik_edukia jalankan  ──▶    gudang Postgres (baca-saja)
 (kolom whitelist, tanpa PII)              (numpy/pandas → mart + snapshot)           6 dashboard (dibuat lewat API)
```

## Aturan privasi (jangan dilonggarkan)

Database aplikasi **tidak pernah** dihubungkan langsung ke Superset. Yang keluar dari Laravel hanya kolom yang
didaftar satu per satu di `App\Services\Analitik\EksporAnalitikService`:

- **Tidak diekspor:** NIK, email, no. HP, alamat, tanggal lahir (diganti kelompok usia), tanda tangan, kata sandi,
  teks jawaban esai, catatan bebas asesor, alasan kerjakan ulang, dan isian lokasi TUK bebas (hanya pilihan baku Rev.1).
- **Jawaban esai** hanya keluar sebagai jumlah kata + *sidik MinHash* (`App\Support\Analitik\MinHash`): 128 angka
  dari shingle 3 kata. Kemiripan antar-jawaban bisa dihitung, tetapi teksnya tidak bisa dibangun ulang.
- **Nama peserta** hanya ikut bila `--dengan-nama` diberikan. Bawaannya No. Peserta saja.
- Superset memakai user Postgres **`gudang_baca`** (baca-saja), jadi SQL Lab tidak bisa mengubah gudang.
- Semua port hanya terbuka di `127.0.0.1`. Untuk membuka ke jaringan, pasang reverse proxy HTTPS ditambah VPN atau
  whitelist IP. Jangan buka port Superset langsung ke internet.

## 1. Ekspor dari Laravel (di repo/server aplikasi CBT)

```bash
php artisan analitik:ekspor                    # → storage/app/private/analitik/ekspor/
php artisan analitik:ekspor --folder=/srv/ekspor --dengan-nama
```

Di server, jalankan sebagai user web server supaya izin folder `private` tetap benar:
`sudo -u www-data php artisan analitik:ekspor`.

Pengaturan ada di `config/analitik.php`:

| env | bawaan | fungsi |
|---|---|---|
| `ANALITIK_FOLDER` | `storage/app/private/analitik/ekspor` | folder tujuan |
| `ANALITIK_DENGAN_NAMA` | `false` | `true` = selalu sertakan nama peserta (sama dengan `--dengan-nama`) |
| `ANALITIK_ZONA_WAKTU` | `Asia/Jakarta` | stempel waktu aplikasi (UTC) dikonversi ke zona ini; jam sesi tidak (sudah waktu lokal) |
| `ANALITIK_EKSPOR_TERJADWAL` | `false` | `true` = ekspor otomatis lewat scheduler Laravel setiap hari |
| `ANALITIK_JAM_EKSPOR` | `02:00` | jam ekspor terjadwal |

Ekspor ditulis ke berkas sementara lalu diganti sekaligus. `manifest.json` ditulis paling akhir, jadi pengolah
tidak pernah membaca ekspor yang setengah jadi.

## 2. Mengolah (tanpa Docker)

Butuh Python 3.10+ dengan `numpy` dan `pandas`. SQLAlchemy dan psycopg2 hanya diperlukan untuk gudang Postgres.

```bash
pip install -r requirements.txt
python -m analitik_edukia jalankan --ekspor /path/cbt/storage/app/private/analitik/ekspor --keluaran olah   # CSV saja
python -m analitik_edukia jalankan --ekspor … --gudang sqlite:///gudang.db                          # SQLite
python -m analitik_edukia jalankan --ekspor … --gudang postgresql+psycopg2://gudang_tulis:…@host/gudang
```

- Tabel `mart_*`, `fakta_hasil`, dan `dim_sesi` **diganti** setiap kali dimuat.
- Tabel `snap_*` **ditambah** per tanggal snapshot. Menjalankan ulang pada tanggal yang sama mengganti baris tanggal
  itu, jadi aman diulang.
- Tabel `_pemuatan` mencatat setiap pemuatan.

### Arsip CBT Edukia lama (opsional)

Data sistem CBT lama (database `cbt_edukia`, `_2`, `_3`: Jan 2025 – Apr 2026) diekspor sekali oleh aplikasi CBT dari
salinan database lokal, **bukan** dari database produksi:

```bash
# di repo CBT, setelah dump lama dipulihkan ke MySQL lokal sebagai arsip_edukia_1/2/3
php artisan analitik:ekspor-arsip 1=arsip_edukia_1 2=arsip_edukia_2 3=arsip_edukia_3 --sertifikat=arsip_sertifikat --folder=/path/arsip
python -m analitik_edukia jalankan --ekspor … --arsip /path/arsip --gudang …
```

- Format & kontrak kolom sama dengan ekspor harian; `manifest.json` bertanda `"jenis": "arsip"`. ID sesi/peserta
  digeser (`nomor sumber × 1.000.000 + id lama`) supaya tidak bentrok dengan CBT — pengolah menolak bila beririsan.
  Peserta lama **tidak** disatukan dengan peserta CBT (No. Peserta lama dipakai ulang antar-database).
- Arsip hanya berisi peserta, sesi, nilai & jawaban PG/Esai (tanpa permohonan, wawancara, nilai esai asesor,
  keputusan, SK/SP), jadi hanya dipakai **Psikometri PG** dan **Integritas**. Operasional, Asesor, Prediksi dan Validasi
  durasi tetap dari CBT saja (durasi ujian lama pun berbeda, mis. LI ISO 17025: 100 vs 120 menit).
- Dimensi (skema, ujian, soal) memakai versi CBT bila ID-nya sama; ujian yang hanya ada di arsip (mis. LI SPMI lama,
  ujian 7/8) ikut dari arsip.
- **Sertifikat lama** (`--sertifikat`: database `verifikasi-sertifikat`, 104 sertifikat Apr 2024 – Jul 2025) → berkas
  `sertifikat_lama.csv` (skema, batch, No. Sertifikat, terbit, berlaku sampai; tanpa nama/gelar/No. SK) → ditambahkan ke
  `mart_resertifikasi` dengan `sumber` = "Sertifikat lama (2024–2025)". Tidak tertaut ke peserta/permohonan, jadi dikenali
  lewat No. Sertifikat dan "sudah daftar ulang" selalu 0. Tanggal tanpa hari ("April 2024") = tanggal 1.
- Mart Integritas punya kolom `sumber` (`CBT`, `Arsip (sistem lama)`, `CBT + arsip` untuk pasangan lintas sistem) dan
  filter *Sumber data* di dashboard.

## 3. Superset dengan Docker

```bash
python -m analitik_edukia siapkan-env        # sekali: .env berisi kata sandi acak (tidak menimpa .env yang ada)
# lalu isi ANALITIK_EKSPOR_HOST di .env = path lengkap folder ekspor CBT
docker compose up -d                          # Postgres (gudang + metadata Superset), Redis, Superset
docker compose run --rm olah                  # ekspor → gudang
docker compose run --rm olah superset         # buat/perbarui koneksi, dataset, chart & dashboard
```

Superset (6.1, `SUPERSET_VERSION`) berjalan di <http://127.0.0.1:8088>. Login admin = `SUPERSET_ADMIN_USERNAME` /
`SUPERSET_ADMIN_PASSWORD` dari `.env`. Port host diatur `SUPERSET_HOST_PORT` dan `GUDANG_HOST_PORT` (ganti bila
bentrok dengan Superset/Postgres lain). Jangan memakai nama `SUPERSET_PORT`: image Superset membacanya sebagai port
di **dalam** kontainer.

- `superset` aman dijalankan ulang. Yang sudah ada diperbarui, bukan dibuat dobel. Chart yang diubah manual di
  Superset akan **ditimpa** bila namanya sama dengan chart bawaan, jadi simpan chart buatan sendiri dengan nama lain.
- Di akhir, `superset` menjalankan query setiap chart lewat API (`/api/v1/chart/data`). Bila ada kolom atau filter
  yang tidak cocok dengan mart, perintahnya gagal dan menyebut chart mana. Jalankan ulang setelah mengubah mart.
- Setiap kontainer hanya menerima rahasia yang dipakainya. Superset tidak memegang kata sandi superuser Postgres
  maupun user tulis gudang.
- `ANALITIK_EKSPOR_HOST` wajib diisi: path lengkap folder ekspor di host (mis.
  `/var/www/lsp-cbt.sistemedu.com/storage/app/private/analitik/ekspor`; di Windows `C:/…/storage/app/private/analitik/ekspor`).
  Kontainer `olah` harus bisa membacanya. Bila Docker berjalan di server aplikasi yang sama, setel
  `OLAH_USER=10001:33` (grup `www-data`). Bila servernya berbeda, salin folder ekspor (rsync/scp) lalu arahkan
  `ANALITIK_EKSPOR_HOST` ke salinan itu.
- Postgres membuat user `superset`, `gudang_tulis`, dan `gudang_baca` saat volume pertama kali dibuat
  (`postgres/init.sh`). Mengganti kata sandi di `.env` setelah itu **tidak** mengubah kata sandi di database.
- Begitu juga admin Superset: dibuat sekali saat inisialisasi. Setelah mengganti `SUPERSET_ADMIN_PASSWORD` di `.env`,
  samakan kata sandi di Superset dengan:
  `docker compose run --rm --no-deps --entrypoint sh superset-init -c 'superset fab reset-password --username "$SUPERSET_ADMIN_USERNAME" --password "$SUPERSET_ADMIN_PASSWORD"'`

**Deploy ke server** (Debian 13, nginx + HTTPS di `analitik-edukia.sistemedu.com`, timer harian systemd):

```bash
sudo git clone https://github.com/ulungmurdiantoro/analitik-edukia.git /var/www/analitik-edukia
sudo bash /var/www/analitik-edukia/deploy/deploy.sh pasang      # berikutnya: … deploy.sh perbarui
```

Penjelasan langkahnya ada di [docs/deploy-debian-13.md](docs/deploy-debian-13.md), dan berkas konfigurasinya di
`deploy/`. Di belakang reverse proxy HTTPS, `SUPERSET_HTTPS=1` (skrip menyetelnya).

Jadwal harian (cron di host), mis. setelah ekspor Laravel pukul 02:00:

```cron
30 2 * * *  cd /var/www/analitik-edukia && docker compose run --rm olah >> /var/log/analitik-olah.log 2>&1
```

## Dashboard dan mart

| Dashboard | Mart | Isi |
|---|---|---|
| Operasional Sertifikasi | `fakta_hasil`, `mart_waktu_proses`, `dim_sesi`, `snap_hasil` | tahap per peserta (Belum dinilai → Dokumen terkirim), kelulusan per skema/bulan, lama tiap tahap, riwayat harian |
| Mutu Soal PG | `mart_ujian_pg`, `mart_soal_pg`, `mart_pengecoh_pg`, `mart_dif_pg` | KR-20 & SEM, kesukaran, daya beda (point-biserial terkoreksi, indeks D), IRT 2PL, analisis pengecoh, DIF jenis kelamin (Mantel-Haenszel, kategori ETS) |
| Integritas Ujian | `mart_kemiripan_pg`, `mart_kemiripan_esai`, `mart_esai_mirip_kunci`, `mart_waktu_ujian` | jawaban salah identik (p Poisson-binomial + Bonferroni), kemiripan esai (MinHash), esai mirip kunci, waktu pengerjaan janggal |
| Penilaian Asesor | `mart_asesor`, `mart_asesor_beban` | efek keparahan (lunak/keras) per komponen & skema, sebaran nilai, beban per bulan |
| Prediksi & Resertifikasi | `mart_resertifikasi`, `mart_permohonan_bulanan`, `mart_validitas_apl03`, `mart_validitas_kriteria`, `mart_model_risiko`, `mart_faktor_risiko`, `mart_risiko_peserta` | sertifikat yang akan habis, ramalan permohonan (Holt teredam, pita 80%), validitas FR.APL.03, model risiko tidak lulus |
| Validasi Durasi Ujian | `mart_durasi_metode`, `mart_durasi_peserta` | bahan formulir *A. Rekaman Validasi Durasi Ujian Tertulis*: menit PG/Esai per peserta (tabel 2) dan min/median/P90/maks, % habis waktu, soal kosong & nilai per skema × paket × metode (tabel 3). Filter Skema / Paket / Bulan sesi / Sesi |

## Cara membaca hasilnya

- **Integritas = indikasi, bukan bukti.** Pasangan mirip harus dicek dengan konteks (pengawas, Verifikasi TUK,
  rekaman) sebelum ada tindakan. Sesi hasil impor (semua peserta punya jam mulai/selesai yang sama) tidak dinilai
  dari sisi waktu.
- **Mutu soal:** ujian dengan < 20 peserta diberi kategori *Sampel kecil*. IRT baru dihitung bila n ≥ 30, dan
  hasilnya masih indikatif selama n < 100. Kategori *Terlalu mudah* wajar di ujian kompetensi.
- **Asesor:** efek keparahan membandingkan nilai esai/wawancara/praktik dengan perkiraan dari nilai PG peserta yang
  sama. Angka ini untuk bahan kalibrasi, bukan penilaian kinerja asesor.
- **Model risiko** hanya dipakai bila AUC validasi silang ≥ 0,65 dan data tidak lulus cukup. Jangan dipakai untuk
  menolak peserta.
- **Validitas FR.APL.03** terbatas rentangnya: hanya pemohon yang layak yang sampai ke ujian.
- **Durasi ujian** = jam dinding dari Mulai sampai diakhiri (waktu offline ikut terhitung; tanpa jeda istirahat).
  Percobaan yang *habis waktu* tetap dihitung, tetapi waktu yang sebenarnya dibutuhkan ≥ alokasi, jadi median/P90
  ujian dengan banyak kasus habis waktu berada di bawah kebutuhan nyata. Melewati alokasi + 30 menit toleransi
  koneksi atau diberi ulang = *dipisah* (tidak ikut statistik, alasannya tetap tampil). P90 hanya bila ≥ 20 data.
  *Acuan P90 + 20%* hanya titik awal: durasi usulan, akomodasi, revisi MUK dan keputusan tetap diisi Manajer Skema.

## Yang belum bisa

- **Kesepakatan antar-asesor** butuh penilaian ganda (dua asesor menilai jawaban yang sama). Datanya belum ada.
- **Penyetaraan (equating) antar-versi paket soal** butuh soal jangkar yang sama di kedua versi.
- **Analisis esai dengan AI** (rangkuman/umpan balik jawaban) **sengaja belum dibuat**, karena teks jawaban peserta
  harus dikirim ke layanan luar. Perlu keputusan lembaga lebih dulu.

## Kontrak dengan aplikasi CBT

| Sisi | Berkas | Isi |
|---|---|---|
| CBT | `app/Services/Analitik/EksporAnalitikService.php` | kolom yang diekspor, `VERSI_FORMAT`; `manifest.json` mencatat daftar kolom per berkas |
| CBT | `app/Support/Analitik/MinHash.php` | sidik esai, `MinHash::VERSI` |
| CBT | `tests/Feature/AnalitikEksporTest.php` | konstanta `KOLOM` mengunci daftar kolom ekspor |
| repo ini | `analitik_edukia/kontrak.py` | `VERSI_FORMAT`, `MINHASH_VERSI`, `KOLOM_EKSPOR` (kolom yang dibutuhkan) |

- Saat membaca ekspor, pengolah mencocokkan `KOLOM_EKSPOR` dengan daftar kolom di manifest. Bila ada berkas atau
  kolom yang hilang, pengolah berhenti dengan pesan yang menyebut berkas dan kolomnya.
- **Menambah kolom/berkas** di ekspor: aman, pengolah lama tetap jalan. Tambahkan ke `KOLOM_EKSPOR` saat mulai dipakai.
- **Mengganti nama, menghapus, atau mengubah arti kolom:** naikkan `VERSI_FORMAT` di kedua repo, perbarui
  `KOLOM_EKSPOR` dan `KOLOM` di test CBT, lalu rilis keduanya bersamaan.
- **Mengubah MinHash** (shingle, jumlah hash, koefisien): naikkan `MinHash::VERSI` dan `MINHASH_VERSI`, karena sidik
  lama tidak bisa dibandingkan dengan sidik baru.

## Pengembangan

```bash
python -m unittest discover -s tests -t .     # numpy + pandas cukup
```

- `tests/test_jalankan.py` membuat ekspor sintetis dari `KOLOM_EKSPOR`. Test `KolomDashboardTest` memastikan setiap
  kolom yang dipakai dashboard (termasuk kolom filter native) ada di mart; `tests/test_superset.py` menguji pembuatan
  dashboard dengan API tiruan.
- Test sisi ekspor ada di repo CBT: `php artisan test --filter=AnalitikEkspor`.
