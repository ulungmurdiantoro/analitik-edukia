# Deploy ke Debian 13 — analitik-edukia.sistemedu.com

Panduan ini memasang gudang analitik + Superset di server Debian 13 (trixie) dan membukanya di
**https://analitik-edukia.sistemedu.com**. Asumsinya server ini **sama** dengan server aplikasi CBT
(`/var/www/lsp-cbt.sistemedu.com`, web server berjalan sebagai `www-data`). Bila servernya berbeda, ikuti langkah biasa
lalu ganti langkah 8 dengan [bagian 10](#10-bila-server-analitik-terpisah-dari-server-cbt).

```
Browser ──HTTPS──▶ nginx :443 (Let's Encrypt) ──▶ 127.0.0.1:8088 Superset ┐
                                                                          ├─ Docker: gudang-db (Postgres), redis
Timer 02:00 WIB ─▶ php artisan analitik:ekspor ─▶ folder ekspor ─▶ olah ──┘   (port hanya 127.0.0.1)
```

Semua perintah di bawah dijalankan di server lewat SSH sebagai user ber-`sudo`. Kerjakan persiapan (bagian 0), lalu
pakai **skrip deploy** (bagian berikutnya). Langkah 1–8 menjelaskan isi skrip itu satu per satu, untuk dikerjakan
manual atau bila skrip berhenti di tengah jalan.

## 0. Persiapan

1. **DNS** — buat record `A` `analitik-edukia.sistemedu.com` → IP publik server (dan `AAAA` bila server ber-IPv6).
   Cek dari laptop: `nslookup analitik-edukia.sistemedu.com`. Bila DNS lewat Cloudflare dengan proxy aktif, setel
   SSL/TLS ke *Full (strict)*.
2. **Kapasitas** — Superset + Postgres + Redis memakai ±300 MB RAM saat diam dan lebih saat dashboard dibuka;
   siapkan ±1,5 GB RAM bebas dan ±5 GB disk untuk image Docker:
   ```bash
   free -h && df -h /
   ```
3. **Aplikasi CBT sudah memuat perintah ekspor** — deploy dulu commit CBT
   `feat(Analitik): ekspor CSV tanpa data pribadi …` seperti biasa (tanpa migrasi). Bila server memakai cache
   konfigurasi, jalankan `php artisan config:cache` setelahnya. Biarkan `ANALITIK_EKSPOR_TERJADWAL=false` di `.env`
   CBT: ekspor harian dijalankan timer di langkah 8.
4. **Port 8088 dan 5433 di 127.0.0.1 belum dipakai** (keduanya bisa diganti di `.env`):
   ```bash
   sudo ss -ltnp | grep -E ':(8088|5433)\b' || echo "port bebas"
   ```

## Cara cepat: skrip `deploy/deploy.sh`

Repo [github.com/ulungmurdiantoro/analitik-edukia](https://github.com/ulungmurdiantoro/analitik-edukia) publik, jadi
server cukup meng-klon lewat HTTPS (tanpa deploy key). Isinya hanya kode; `.env` dan data tidak pernah dikomit.

```bash
sudo apt update && sudo apt install -y git
sudo git clone https://github.com/ulungmurdiantoro/analitik-edukia.git /var/www/analitik-edukia
sudo bash /var/www/analitik-edukia/deploy/deploy.sh pasang --email ALAMAT-EMAIL-ANDA
```

`pasang` mengerjakan langkah 1–8 berurutan dan aman diulang:

1. Memasang Docker dari repo resmi bila belum ada.
2. Membuat `.env` dengan kata sandi acak, `SUPERSET_HTTPS=1` dan `OLAH_USER=10001:33`. Port yang sudah terpakai
   diganti otomatis, mis. 8088 → 8089.
3. Membangun image dan menjalankan Superset, lalu menunggu sampai sehat.
4. Menjalankan ekspor CBT sebagai `www-data`, lalu `olah` dan `olah superset` (6 dashboard).
5. Memasang timer systemd 02:00 WIB.
6. Memasang situs nginx, atau Apache bila web server yang berjalan Apache, lalu sertifikat Let's Encrypt.

`certbot` menanyakan persetujuan syarat layanan Let's Encrypt: jawab sendiri di terminal. Tanpa `--email`, certbot juga
menanyakan alamat email. `.env` yang sudah ada, situs web yang sudah ada (termasuk blok HTTPS dari certbot) dan
sertifikat yang masih berlaku tidak ditimpa.

| Perintah | Kegunaan |
|---|---|
| `sudo bash /var/www/analitik-edukia/deploy/deploy.sh pasang` | pemasangan pertama; ulangi bila ada langkah yang gagal |
| `sudo bash /var/www/analitik-edukia/deploy/deploy.sh perbarui` | setelah push commit baru: `git pull`, build, ekspor, `olah`, `olah superset`, perbarui unit systemd |
| `sudo bash /var/www/analitik-edukia/deploy/deploy.sh https` | hanya web server + sertifikat, mis. setelah DNS baru aktif |
| `sudo bash /var/www/analitik-edukia/deploy/deploy.sh status` | kontainer, kesehatan Superset, jadwal & log proses harian terakhir |

Opsi lainnya:

- `--domain NAMA` mengganti domain.
- `--cbt FOLDER` dipakai bila aplikasi CBT tidak di `/var/www/lsp-cbt.sistemedu.com`.
- `--tanpa-https` melewati web server dan sertifikat.

Bila aplikasi CBT tidak ada di server ini, ekspor dan timer dilewati; lanjutkan dengan [bagian 10](#10-bila-server-analitik-terpisah-dari-server-cbt).
Skrip tidak mencetak isi `.env`. Kata sandi admin Superset dilihat dengan
`sudo grep ^SUPERSET_ADMIN_PASSWORD= /var/www/analitik-edukia/.env`. Setelah selesai, lanjutkan ke
[bagian 7](#7-login-dan-hak-akses) untuk membuat akun.

## 1. Pasang Docker Engine

Dari repositori resmi Docker (paket Debian `docker.io` biasanya tertinggal):

```bash
sudo apt update
sudo apt install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources > /dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: $(. /etc/os-release && echo "$VERSION_CODENAME")
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo docker run --rm hello-world        # harus mencetak "Hello from Docker!"
sudo docker compose version
```

Perintah `docker` di panduan ini selalu memakai `sudo`. Jangan menambahkan user ke grup `docker`: anggota grup itu
setara root.

## 2. Ambil kode

**Cara A — git (disarankan, pembaruan cukup `git pull`).** Repo-nya publik, jadi tidak perlu kunci SSH:

```bash
sudo git clone https://github.com/ulungmurdiantoro/analitik-edukia.git /var/www/analitik-edukia
sudo chown -R "$USER": /var/www/analitik-edukia     # supaya langkah 3–9 bisa diketik tanpa sudo untuk berkas
```

Bila repo kelak dijadikan private, pakai *deploy key* baca-saja:

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/analitik_edukia_deploy -C "deploy analitik-edukia"
cat ~/.ssh/analitik_edukia_deploy.pub     # tempel di GitHub: repo → Settings → Deploy keys → Add (tanpa write access)
cat >> ~/.ssh/config <<'EOF'
Host github-analitik
  HostName github.com
  User git
  IdentityFile ~/.ssh/analitik_edukia_deploy
EOF
sudo mkdir -p /var/www/analitik-edukia && sudo chown "$USER": /var/www/analitik-edukia
git clone github-analitik:ulungmurdiantoro/analitik-edukia.git /var/www/analitik-edukia
```

**Cara B — tanpa GitHub.** Di laptop (folder repo): `git archive -o analitik-edukia.tar.gz HEAD`, salin ke server
(`scp analitik-edukia.tar.gz user@server:/tmp/`), lalu di server:

```bash
sudo mkdir -p /var/www/analitik-edukia && sudo chown "$USER": /var/www/analitik-edukia
tar -xzf /tmp/analitik-edukia.tar.gz -C /var/www/analitik-edukia
```

## 3. Buat `.env` produksi

```bash
cd /var/www/analitik-edukia
cp .env.example .env
chmod 600 .env
# Semua nilai "ganti-…" diganti string acak 64 karakter (huruf/angka saja):
for k in $(sed -n 's/^\([A-Z_]*\)=ganti-.*/\1/p' .env); do
  sed -i "s|^$k=ganti-.*|$k=$(openssl rand -hex 32)|" .env
done
# Mode produksi di belakang HTTPS + grup www-data untuk membaca folder ekspor:
sed -i -e 's|^# SUPERSET_HTTPS=1.*|SUPERSET_HTTPS=1|' -e 's|^OLAH_USER=.*|OLAH_USER=10001:33|' .env
nano .env
```

Di `nano`, periksa:

| Kunci | Isi |
|---|---|
| `SUPERSET_HTTPS` | `1`. Wajib di belakang nginx HTTPS: cookie sesi hanya lewat HTTPS dan header proxy dibaca |
| `ANALITIK_EKSPOR_HOST` | path folder ekspor CBT, bawaan `/var/www/lsp-cbt.sistemedu.com/storage/app/private/analitik/ekspor` |
| `OLAH_USER` | `10001:33`. Folder ekspor dibuat izin `0750` milik `www-data`, jadi dibaca lewat grup 33 |
| `SUPERSET_ADMIN_EMAIL` | email admin (boleh dibiarkan) |
| `SUPERSET_HOST_PORT` / `GUDANG_HOST_PORT` | ganti bila port di langkah 0.4 terpakai |

Simpan isi `SUPERSET_ADMIN_PASSWORD` (dan seluruh `.env`) di password manager. `SUPERSET_SECRET_KEY` mengenkripsi
data di metadata Superset, jadi `.env` ikut dicadangkan.
**Jangan** mengubah kata sandi database di `.env` setelah langkah 4: user Postgres dibuat sekali saat volume pertama
kali dibuat, jadi kata sandinya tidak ikut berubah.

## 4. Bangun dan jalankan

```bash
cd /var/www/analitik-edukia
sudo docker compose --profile olah build      # image Superset (+psycopg2) & pengolah — beberapa menit
sudo docker compose up -d
sudo docker compose ps                         # superset-init: Exited (0); gudang-db, redis, superset: healthy
curl -fsS http://127.0.0.1:8088/health; echo   # → OK
```

`superset` butuh ±1 menit sampai *healthy*. Bila gagal: `sudo docker compose logs --tail=100 superset superset-init`.

## 5. Ekspor pertama, isi gudang, buat dashboard

```bash
sudo -u www-data php /var/www/lsp-cbt.sistemedu.com/artisan analitik:ekspor
sudo ls -l /var/www/lsp-cbt.sistemedu.com/storage/app/private/analitik/ekspor/manifest.json

cd /var/www/analitik-edukia
sudo docker compose run --rm olah            # → "Selesai: 22 tabel mart + 2 snapshot … → gudang SQL."
sudo docker compose run --rm olah superset   # → 6 dashboard, "Pemeriksaan query: 48/48 chart berhasil"
```

Chart yang ditandai *tanpa baris (belum ada data)* wajar, misalnya daftar resertifikasi sebelum ada sertifikat yang
hampir habis. Yang harus diperbaiki hanya galat (`Query chart gagal`).

## 6. nginx + HTTPS

Cek web server yang sudah berjalan di server CBT:

```bash
systemctl is-active nginx apache2
```

**nginx** (atau belum ada web server: `sudo apt install -y nginx`):

```bash
cd /var/www/analitik-edukia
sudo cp deploy/nginx/analitik-edukia.sistemedu.com.conf /etc/nginx/sites-available/
sudo ln -s /etc/nginx/sites-available/analitik-edukia.sistemedu.com.conf /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx

sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d analitik-edukia.sistemedu.com --redirect
```

Certbot menambahkan blok 443 dan pengalihan dari HTTP, lalu memperbarui sertifikat otomatis (`certbot.timer`).
Uji pembaruannya: `sudo certbot renew --dry-run`.

**Apache** (bila aplikasi CBT dilayani Apache): `sudo a2enmod proxy proxy_http headers`, lalu buat
`/etc/apache2/sites-available/analitik-edukia.sistemedu.com.conf`:

```apache
<VirtualHost *:80>
    ServerName analitik-edukia.sistemedu.com
    ProxyPreserveHost On
    RequestHeader set X-Forwarded-Proto "expr=%{REQUEST_SCHEME}"
    ProxyPass / http://127.0.0.1:8088/ timeout=300
    ProxyPassReverse / http://127.0.0.1:8088/
</VirtualHost>
```

Aktifkan dengan `sudo a2ensite analitik-edukia.sistemedu.com && sudo apachectl configtest && sudo systemctl reload apache2`,
lalu `sudo apt install -y certbot python3-certbot-apache && sudo certbot --apache -d analitik-edukia.sistemedu.com --redirect`.

## 7. Login dan hak akses

1. Buka https://analitik-edukia.sistemedu.com dan login dengan `admin` / `SUPERSET_ADMIN_PASSWORD`.
2. Akun admin hanya untuk Anda dan perintah `olah superset`. Buat akun per orang: **Settings → List Users → +**,
   peran **Gamma** (lihat saja).
3. Dashboard memakai `DASHBOARD_RBAC`. Buka dashboard → **⋯ → Edit properties → Access → Roles**, lalu tambahkan
   peran yang boleh melihatnya. Misalnya *Validasi Durasi Ujian* untuk Manajer Skema dan Manajer Mutu, sedangkan
   *Integritas Ujian* dibiarkan hanya untuk Admin.
4. Port Superset dan Postgres hanya terbuka di `127.0.0.1`; dari internet hanya nginx (80/443). Bila dashboard hanya
   dipakai dari kantor/VPN, aktifkan `allow`/`deny` di berkas nginx lalu `sudo systemctl reload nginx`.
5. Mengganti kata sandi admin: ubah `SUPERSET_ADMIN_PASSWORD` di `.env`, lalu samakan di Superset (perintah *reset
   password* di README, bagian 3). Bila hanya diganti lewat UI, `olah superset` gagal login (HTTP 401).

## 8. Jadwal harian (systemd timer)

Timer menjalankan ekspor CBT → olah → buang cache hasil query Superset setiap pukul **02:00 WIB**, apa pun zona
waktu server. Periksa dulu path PHP dan aplikasi di `deploy/systemd/analitik-edukia-olah.service` (`command -v php`).

```bash
cd /var/www/analitik-edukia
sudo cp deploy/systemd/analitik-edukia-olah.service deploy/systemd/analitik-edukia-olah.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start analitik-edukia-olah.service          # uji sekarang (±1 menit)
sudo journalctl -u analitik-edukia-olah.service -n 30 --no-pager
sudo systemctl enable --now analitik-edukia-olah.timer
systemctl list-timers analitik-edukia-olah.timer          # NEXT = besok 02:00 WIB
```

`olah superset` tidak perlu dijadwalkan. Jalankan hanya setelah memperbarui kode (langkah 9).

## 9. Memperbarui

Di laptop: commit lalu push. Di server cukup:

```bash
sudo bash /var/www/analitik-edukia/deploy/deploy.sh perbarui
```

Bila skrip deploy ikut berubah di commit itu, versi barunya langsung dipakai. Manualnya:

```bash
cd /var/www/analitik-edukia
git pull                                        # Cara B: ekstrak tar baru ke folder ini (.env tetap)
sudo docker compose --profile olah build
sudo docker compose up -d
sudo docker compose run --rm olah
sudo docker compose run --rm olah superset
```

Bila ekspor CBT berubah format (`VERSI_FORMAT` naik), deploy aplikasi CBT dan repo ini bersamaan. Pengolah menolak
ekspor yang tidak cocok dan menyebut kolom yang kurang.

**Memindah folder instalasi** (mis. dari `/srv/analitik-edukia` lama). Data tidak hilang: nama proyek Docker ditetapkan
di `docker-compose.yml`, jadi volume gudang & metadata Superset tetap dipakai. Skrip mengenali folder repo dari letaknya
sendiri, lalu `perbarui` membuat ulang kontainer dan unit systemd dengan path baru:

```bash
cd /srv/analitik-edukia && sudo docker compose down          # kontainer berhenti; volume tetap
cd / && sudo mv /srv/analitik-edukia /var/www/analitik-edukia
sudo git -C /var/www/analitik-edukia pull
sudo bash /var/www/analitik-edukia/deploy/deploy.sh perbarui
```

Situs nginx/Apache tidak perlu diubah: isinya hanya meneruskan ke port Superset.

## 10. Bila server analitik terpisah dari server CBT

- **Server CBT:** `ANALITIK_EKSPOR_TERJADWAL=true` di `.env` CBT (ekspor 02:00 WIB lewat scheduler Laravel). Pastikan
  cron scheduler ada: `sudo crontab -u www-data -l` berisi
  `* * * * * cd /var/www/lsp-cbt.sistemedu.com && php artisan schedule:run >> /dev/null 2>&1`.
  Buat user SSH khusus baca yang menjadi anggota grup `www-data`.
- **Server analitik:** `.env` berisi `ANALITIK_EKSPOR_HOST=/srv/analitik-ekspor` dan `OLAH_USER=10001:10001`. Di
  berkas service, ganti langkah 1 (ekspor) dengan salinan via rsync, lalu ubah `OnCalendar` di timer ke `02:30:00`
  supaya ekspor sudah selesai:
  ```ini
  ExecStart=/usr/bin/rsync -a --delete --chmod=D755,F644 -e "ssh -i /root/.ssh/cbt_ekspor" baca@lsp-cbt.sistemedu.com:/var/www/lsp-cbt.sistemedu.com/storage/app/private/analitik/ekspor/ /srv/analitik-ekspor/
  ```
  (`sudo apt install -y rsync` di kedua server; kunci SSH `/root/.ssh/cbt_ekspor` dibuat dengan
  `sudo ssh-keygen -t ed25519 -N "" -f /root/.ssh/cbt_ekspor` lalu didaftarkan di `~baca/.ssh/authorized_keys` server
  CBT. Jalankan perintah rsync itu sekali secara manual dengan `sudo` untuk menerima *host key* server CBT.)

## 10a. Arsip CBT Edukia lama (opsional, sekali)

Data sistem CBT lama (Jan 2025 – Apr 2026) masuk ke dashboard *Mutu Soal PG* dan *Integritas* (sertifikat 2024–2025 ke
*Resertifikasi*) lewat folder arsip yang
dibuat sekali di komputer yang memegang dump lama (bukan dari database produksi):

1. Di repo CBT: pulihkan dump ke MySQL lokal (`arsip_edukia_1/2/3`), lalu
   `php artisan analitik:ekspor-arsip 1=arsip_edukia_1 2=arsip_edukia_2 3=arsip_edukia_3 --sertifikat=arsip_sertifikat --folder=…/arsip`
   (`--sertifikat` = dump `verifikasi-sertifikat` → sertifikat 2024–2025 ke dashboard Resertifikasi; boleh dilewati).
2. Salin folder itu ke server, mis. `/srv/analitik-arsip`, dapat dibaca `OLAH_USER`:
   ```bash
   sudo mkdir -p /srv/analitik-arsip
   sudo rsync -a --chmod=D750,F640 arsip/ /srv/analitik-arsip/
   sudo chown -R root:33 /srv/analitik-arsip      # grup sama dengan OLAH_USER (10001:33 = www-data)
   ```
3. Isi `ANALITIK_ARSIP_HOST=/srv/analitik-arsip` di `.env`, lalu jalankan `sudo systemctl start analitik-edukia-olah.service`
   (atau tunggu timer). `deploy.sh status` menampilkan folder arsip yang dipakai.

Mengosongkan `ANALITIK_ARSIP_HOST` mengeluarkan arsip lagi pada pengolahan berikutnya (mart diganti setiap kali).

## 11. Cadangan

- **`.env`** — simpan salinannya di password manager. Tanpa `SUPERSET_SECRET_KEY` yang sama, metadata Superset tidak
  bisa dibaca.
- **Metadata Superset** (akun, peran, chart buatan sendiri), mis. harian lewat cron root:
  ```bash
  sudo mkdir -p /var/backups/analitik-edukia
  cd /var/www/analitik-edukia && sudo docker compose exec -T gudang-db pg_dump -U postgres -Fc superset | sudo tee /var/backups/analitik-edukia/superset-$(date +%F).dump > /dev/null
  ```
- **Gudang** tidak perlu dicadangkan. Isinya dibangun ulang dari ekspor CBT; hanya riwayat `snap_*` (tren harian) yang
  hilang bila volume dihapus.

## 12. Masalah umum

| Gejala | Penyebab & perbaikan |
|---|---|
| 502 Bad Gateway | Superset belum *healthy* / mati: `sudo docker compose ps`, `sudo docker compose logs --tail=100 superset` |
| Login berputar kembali ke halaman login, atau dialihkan ke `http://` | `SUPERSET_HTTPS=1` belum ada di `.env` atau header `X-Forwarded-Proto` tidak dikirim. Perbaiki lalu `sudo docker compose up -d` |
| `olah superset`: HTTP 401 | Kata sandi admin di `.env` ≠ di Superset → perintah *reset password* (README bagian 3) |
| `olah superset`: `CSRF session token is missing` | Kode lama sebelum perbaikan kuki HTTPS → `git pull` + build ulang |
| `olah`: `Permission denied` / `manifest.json tidak ada` | Grup `OLAH_USER` tidak bisa membaca folder ekspor: `sudo stat -c '%U:%G %a' <folder ekspor>` (harus `www-data:www-data 750`). Ekspor yang dijalankan user lain membuat pemilik berbeda — jalankan ekspor sebagai `www-data` |
| `Ekspor tidak cocok dengan pengolah ini` | Versi aplikasi CBT dan repo ini berbeda → deploy keduanya (langkah 9) |
| Dashboard belum menampilkan data terbaru | Cache query 6 jam. Langkah 3 di service membuangnya; manual: `sudo systemctl start analitik-edukia-olah.service` |
