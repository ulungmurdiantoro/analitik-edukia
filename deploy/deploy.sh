#!/usr/bin/env bash
# Deploy analitik-edukia (gudang analitik + Superset) ke Debian 13, di belakang nginx/Apache + HTTPS Let's Encrypt.
# Langkah yang sama dijelaskan satu per satu di docs/deploy-debian-13.md.
#
#   sudo apt install -y git
#   sudo git clone https://github.com/ulungmurdiantoro/analitik-edukia.git /var/www/analitik-edukia
#   sudo bash /var/www/analitik-edukia/deploy/deploy.sh pasang      # pertama kali; aman diulang
#   sudo bash /var/www/analitik-edukia/deploy/deploy.sh perbarui    # setelah ada commit baru di GitHub
#   sudo bash /var/www/analitik-edukia/deploy/deploy.sh https       # hanya web server + sertifikat (mis. DNS baru aktif)
#   sudo bash /var/www/analitik-edukia/deploy/deploy.sh status
#
# Opsi:  --domain NAMA      bawaan analitik-edukia.sistemedu.com
#        --email ALAMAT     email Let's Encrypt (tanpa ini certbot menanyakannya)
#        --cbt FOLDER       aplikasi CBT di server ini, bawaan /var/www/lsp-cbt.sistemedu.com; cukup diberi saat
#                           pasang — perintah berikutnya membacanya dari .env (ANALITIK_EKSPOR_HOST)
#        --tanpa-https      lewati web server & sertifikat (pasang sendiri / DNS belum siap)
# Variabel lingkungan (jarang perlu): APP_DIR, REPO_URL, BRANCH, WEB_USER, SUPERSET_HOST_PORT, GUDANG_HOST_PORT.
#
# Skrip ini tidak pernah mencetak isi .env. Kata sandi admin Superset dilihat dengan:
#   sudo grep ^SUPERSET_ADMIN_PASSWORD= /var/www/analitik-edukia/.env

set -Eeuo pipefail

SKRIP=$(readlink -f "${BASH_SOURCE[0]}")
# Dijalankan dari dalam klon repo (…/deploy/deploy.sh) → folder klon itulah APP_DIR, di mana pun letaknya.
# Skrip yang diunduh terpisah → APP_DIR bawaan (repo diklon ke sana).
AKAR_SKRIP=$(dirname "$(dirname "$SKRIP")")
if [[ -z ${APP_DIR:-} && -f $AKAR_SKRIP/docker-compose.yml && -f $AKAR_SKRIP/deploy/deploy.sh ]]; then
    APP_DIR=$AKAR_SKRIP
fi

DOMAIN=${DOMAIN:-analitik-edukia.sistemedu.com}
APP_DIR=${APP_DIR:-/var/www/analitik-edukia}
REPO_URL=${REPO_URL:-https://github.com/ulungmurdiantoro/analitik-edukia.git}
BRANCH=${BRANCH:-master}
CBT_DIBERI=${CBT_DIR:+1}            # --cbt / CBT_DIR diberi → jangan diganti folder yang tercatat di .env
CBT_DIR=${CBT_DIR:-/var/www/lsp-cbt.sistemedu.com}
SUFIKS_EKSPOR=/storage/app/private/analitik/ekspor
WEB_USER=${WEB_USER:-www-data}
EMAIL=${EMAIL:-}
TANPA_HTTPS=${TANPA_HTTPS:-0}

UNIT=analitik-edukia-olah
SKRIP_SIDIK=$(sha256sum "$SKRIP" | cut -d' ' -f1)
ARGS=("$@")
HTTPS_TERTUNDA=0

langkah() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
info()    { printf '    %s\n' "$*"; }
awas()    { printf '\033[1;33m[!] %s\033[0m\n' "$*" >&2; }
gagal()   { printf '\033[1;31m[x] %s\033[0m\n' "$*" >&2; exit 1; }
trap 'printf "\033[1;31m[x] Gagal di baris %s: %s\033[0m\n" "$LINENO" "$BASH_COMMAND" >&2' ERR

pakai() {
    sed -n '2,/^$/s/^# \{0,1\}//p' "$SKRIP"
    exit "${1:-0}"
}

PERINTAH=${1:-}
[[ $# -gt 0 ]] && shift
while [[ $# -gt 0 ]]; do
    case $1 in
        --domain)      DOMAIN=${2:?--domain butuh nilai}; shift 2 ;;
        --email)       EMAIL=${2:?--email butuh nilai}; shift 2 ;;
        --cbt)         CBT_DIR=${2:?--cbt butuh folder}; CBT_DIBERI=1; shift 2 ;;
        --tanpa-https) TANPA_HTTPS=1; shift ;;
        -h|--help)     pakai ;;
        *)             awas "Opsi tidak dikenal: $1"; pakai 2 ;;
    esac
done

# ── Pembantu ─────────────────────────────────────────────────────────────────────────────────────────────────────

baca_env() {  # baca_env KUNCI BAWAAN → nilai baris aktif di .env, atau BAWAAN
    local v
    v=$(sed -n "s/^$1=//p" "$APP_DIR/.env" 2> /dev/null | tail -n1 || true)
    printf '%s' "${v:-$2}"
}

setel_env() {  # setel_env KUNCI NILAI → ganti baris aktif/berkomentar, atau tambahkan di akhir
    local f=$APP_DIR/.env
    if grep -qE "^$1=" "$f"; then
        sed -i "s|^$1=.*|$1=$2|" "$f"
    elif grep -qE "^# ?$1=" "$f"; then
        sed -i "s|^# \{0,1\}$1=.*|$1=$2|" "$f"
    else
        printf '%s=%s\n' "$1" "$2" >> "$f"
    fi
}

port_bebas() {  # port_bebas AWAL → port pertama mulai AWAL yang belum didengar proses lain
    local p=$1
    while [[ -n $(ss -ltnH "sport = :$p") ]]; do p=$((p + 1)); done
    printf '%s' "$p"
}

git_repo() {  # git sebagai pemilik folder, supaya tidak kena "dubious ownership" bila diklon user biasa
    local pemilik
    pemilik=$(stat -c %U "$APP_DIR")
    if [[ $pemilik == root ]]; then git -C "$APP_DIR" "$@"; else runuser -u "$pemilik" -- git -C "$APP_DIR" "$@"; fi
}

cbt_ada()      { [[ -f $CBT_DIR/artisan ]]; }
folder_ekspor() { baca_env ANALITIK_EKSPOR_HOST "$CBT_DIR$SUFIKS_EKSPOR"; }

ingat_cbt() {  # tanpa --cbt: pakai folder CBT yang tercatat di .env (ANALITIK_EKSPOR_HOST) sejak pemasangan
    local e
    [[ -z $CBT_DIBERI && -f $APP_DIR/.env ]] || return 0
    e=$(baca_env ANALITIK_EKSPOR_HOST "")
    if [[ $e == *"$SUFIKS_EKSPOR" ]]; then CBT_DIR=${e%"$SUFIKS_EKSPOR"}; fi
}

# ── Langkah ──────────────────────────────────────────────────────────────────────────────────────────────────────

cek_root() {
    [[ $EUID -eq 0 ]] || gagal "Jalankan dengan sudo: sudo bash $SKRIP ${ARGS[*]}"
    local os
    os=$(. /etc/os-release && echo "${ID:-?} ${VERSION_CODENAME:-?}")
    [[ $os == "debian trixie" ]] || awas "Skrip ini disiapkan untuk Debian 13 (trixie); sistem ini: $os. Periksa hasilnya."
}

kunci() {
    mkdir -p /run/lock
    exec 9> /run/lock/analitik-edukia-deploy.lock
    flock -n 9 || gagal "Deploy lain sedang berjalan."
}

pasang_prasyarat() {
    langkah "Paket dasar"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq ca-certificates curl git openssl iproute2 > /dev/null
    info "ok"
}

ambil_kode() {
    langkah "Kode di $APP_DIR"
    if [[ -d $APP_DIR/.git ]]; then
        [[ -z $(git_repo status --porcelain --untracked-files=no) ]] \
            || gagal "Ada perubahan lokal di $APP_DIR (lihat: git -C $APP_DIR status). Buang/simpan dulu supaya git pull tidak bentrok."
        git_repo pull --ff-only --quiet
    elif [[ -f $APP_DIR/docker-compose.yml ]]; then
        awas "$APP_DIR bukan klon git (dari arsip) — kode dipakai apa adanya."
        return
    else
        [[ -z $(ls -A "$APP_DIR" 2> /dev/null) ]] || gagal "$APP_DIR tidak kosong dan bukan repo analitik-edukia."
        git clone --quiet --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
    fi
    info "Versi: $(git_repo log -1 --format='%h %s (%cd)' --date=short)"
}

pakai_skrip_terbaru() {  # git pull bisa membawa versi skrip ini yang lebih baru → lanjutkan dengan versi itu
    local baru=$APP_DIR/deploy/deploy.sh
    [[ -z ${ANALITIK_DEPLOY_ULANG:-} && -f $baru ]] || return 0
    [[ $(sha256sum "$baru" | cut -d' ' -f1) != "$SKRIP_SIDIK" ]] || return 0
    info "Skrip deploy di repo lebih baru — dilanjutkan dengan versi itu."
    exec 9>&-
    ANALITIK_DEPLOY_ULANG=1 exec bash "$baru" "${ARGS[@]}"
}

cek_kapasitas() {
    local ram disk
    ram=$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)
    disk=$(df -Pk /var/lib | awk 'NR == 2 {print int($4 / 1048576)}')
    info "RAM tersedia ${ram} MB, disk bebas ${disk} GB"
    ((ram >= 1500)) || awas "RAM tersedia < 1,5 GB: Superset bisa lambat atau dihentikan kernel (OOM)."
    ((disk >= 5)) || awas "Disk bebas < 5 GB: image Docker butuh ±5 GB."
}

pasang_docker() {
    langkah "Docker Engine"
    if command -v docker > /dev/null && docker compose version > /dev/null 2>&1; then
        info "Sudah terpasang: $(docker --version)"
        return
    fi
    command -v docker > /dev/null \
        && gagal "Docker ada tetapi tanpa 'docker compose'. Pasang plugin compose (docker-compose-plugin), lalu ulangi."
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    cat > /etc/apt/sources.list.d/docker.sources << EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: $(. /etc/os-release && echo "$VERSION_CODENAME")
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF
    apt-get update -qq
    apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin > /dev/null
    systemctl enable --now docker > /dev/null 2>&1
    info "Terpasang: $(docker --version), $(docker compose version --short)"
}

periksa_env() {
    local f=$APP_DIR/.env hilang
    [[ $(baca_env SUPERSET_HTTPS 0) == 1 ]] \
        || awas "SUPERSET_HTTPS bukan 1 di .env: di belakang HTTPS login akan berputar. Setel SUPERSET_HTTPS=1 lalu ulangi."
    hilang=$(comm -23 <(sed -n 's/^\([A-Z_]*\)=.*/\1/p' "$APP_DIR/.env.example" | sort -u) \
                      <(sed -n 's/^\([A-Z_]*\)=.*/\1/p' "$f" | sort -u) | tr '\n' ' ')
    [[ -z $hilang ]] || awas "Kunci di .env.example yang belum ada di .env: ${hilang}— salin bila perlu."
}

siapkan_env() {
    langkah ".env produksi"
    local f=$APP_DIR/.env k gid ps pg
    if [[ -f $f ]]; then
        info ".env sudah ada — kata sandi tidak diubah."
    else
        install -m 600 "$APP_DIR/.env.example" "$f"
        while read -r k; do
            setel_env "$k" "$(openssl rand -hex 32)"
        done < <(sed -n 's/^\([A-Z_]*\)=ganti-.*/\1/p' "$f")
        setel_env SUPERSET_HTTPS 1
        setel_env ANALITIK_EKSPOR_HOST "$CBT_DIR$SUFIKS_EKSPOR"
        # Folder ekspor dibuat 0750 milik web server → kontainer pengolah membacanya lewat grup web server.
        gid=$(getent group "$WEB_USER" | cut -d: -f3 || true)
        [[ -n $gid ]] && setel_env OLAH_USER "10001:$gid"
        ps=$(port_bebas "${SUPERSET_HOST_PORT:-8088}")
        pg=$(port_bebas "${GUDANG_HOST_PORT:-5433}")
        setel_env SUPERSET_HOST_PORT "$ps"
        setel_env GUDANG_HOST_PORT "$pg"
        info "Dibuat dengan kata sandi acak (izin 600). Superset → 127.0.0.1:$ps, gudang → 127.0.0.1:$pg"
        info "Simpan salinan .env di password manager: tanpa SUPERSET_SECRET_KEY yang sama, metadata Superset tak terbaca."
    fi
    periksa_env
}

jalankan_stack() {
    langkah "Bangun image & jalankan Superset (pertama kali beberapa menit)"
    docker compose --profile olah build
    docker compose up -d --remove-orphans
    local port _
    port=$(baca_env SUPERSET_HOST_PORT 8088)
    info "Menunggu Superset sehat di 127.0.0.1:$port …"
    for _ in $(seq 1 60); do
        if curl -fs -o /dev/null "http://127.0.0.1:$port/health"; then
            info "Superset sehat."
            return
        fi
        sleep 5
    done
    docker compose ps -a
    docker compose logs --tail=60 superset-init superset
    gagal "Superset belum sehat setelah 5 menit (log di atas)."
}

ekspor_cbt() {
    langkah "Ekspor dari aplikasi CBT ($CBT_DIR) sebagai $WEB_USER"
    local php dir
    php=$(command -v php) || gagal "php tidak ditemukan di PATH."
    (cd "$CBT_DIR" && runuser -u "$WEB_USER" -- "$php" artisan analitik:ekspor) \
        || gagal "Ekspor gagal. Sudahkah commit ekspor CBT di-deploy? Cek: sudo -u $WEB_USER $php $CBT_DIR/artisan list | grep analitik"
    dir=$(folder_ekspor)
    [[ -f $dir/manifest.json ]] \
        || gagal "manifest.json tidak ada di $dir — samakan ANALITIK_EKSPOR_HOST di .env dengan folder ekspor CBT."
    info "Folder ekspor $dir ($(stat -c '%U:%G %a' "$dir"))"
}

olah_dan_dashboard() {
    langkah "Olah ekspor → gudang"
    docker compose run --rm olah
    langkah "Dataset, chart & dashboard Superset"
    docker compose run --rm olah superset
    docker compose exec -T redis sh -c "redis-cli --scan --pattern 'superset_data_*' | xargs -r redis-cli del" > /dev/null
    info "Cache hasil query Superset dibuang — dashboard memakai data baru."
}

pasang_jadwal() {
    langkah "Jadwal harian 02:00 WIB (systemd timer)"
    local php docker runuser_bin
    php=$(command -v php)
    docker=$(command -v docker)
    runuser_bin=$(command -v runuser)
    sed -e "s|/var/www/analitik-edukia|$APP_DIR|g" \
        -e "s|/var/www/lsp-cbt.sistemedu.com|$CBT_DIR|g" \
        -e "s|/usr/sbin/runuser -u www-data|$runuser_bin -u $WEB_USER|" \
        -e "s|/usr/bin/php|$php|" \
        -e "s|/usr/bin/docker|$docker|g" \
        "$APP_DIR/deploy/systemd/$UNIT.service" > "/etc/systemd/system/$UNIT.service"
    install -m 644 "$APP_DIR/deploy/systemd/$UNIT.timer" "/etc/systemd/system/$UNIT.timer"
    chmod 644 "/etc/systemd/system/$UNIT.service"
    systemctl daemon-reload
    systemctl enable --now "$UNIT.timer" > /dev/null 2>&1
    systemctl list-timers "$UNIT.timer" --no-pager | sed -n 1,2p    # bukan head: head menutup pipa → SIGPIPE → gagal karena pipefail
}

situs_nginx() {  # situs_nginx PORT
    langkah "nginx: $DOMAIN → 127.0.0.1:$1"
    command -v nginx > /dev/null || apt-get install -y -qq nginx > /dev/null
    # Paket Debian memakai sites-available/ + sites-enabled/; nginx dari nginx.org hanya conf.d/.
    local f=/etc/nginx/conf.d/$DOMAIN.conf
    [[ -d /etc/nginx/sites-available ]] && f=/etc/nginx/sites-available/$DOMAIN.conf
    if [[ -f $f ]]; then
        info "$f sudah ada — tidak ditimpa (bisa jadi sudah berisi blok HTTPS dari certbot)."
    else
        sed -e "s|analitik-edukia\.sistemedu\.com|$DOMAIN|g" -e "s|127\.0\.0\.1:8088|127.0.0.1:$1|" \
            "$APP_DIR/deploy/nginx/analitik-edukia.sistemedu.com.conf" > "$f"
        info "Dibuat $f"
    fi
    if [[ $f == /etc/nginx/sites-available/* ]]; then
        mkdir -p /etc/nginx/sites-enabled
        ln -sfn "$f" "/etc/nginx/sites-enabled/$DOMAIN.conf"
    fi
    nginx -t 2>&1 | sed 's/^/    /'
    systemctl reload-or-restart nginx
}

situs_apache() {  # situs_apache PORT
    langkah "Apache: $DOMAIN → 127.0.0.1:$1"
    a2enmod -q proxy proxy_http headers
    local f=/etc/apache2/sites-available/$DOMAIN.conf
    if [[ -f $f ]]; then
        info "$f sudah ada — tidak ditimpa."
    else
        cat > "$f" << EOF
<VirtualHost *:80>
    ServerName $DOMAIN
    ProxyPreserveHost On
    RequestHeader set X-Forwarded-Proto "expr=%{REQUEST_SCHEME}"
    ProxyPass / http://127.0.0.1:$1/ timeout=300
    ProxyPassReverse / http://127.0.0.1:$1/
</VirtualHost>
EOF
        info "Dibuat $f"
    fi
    a2ensite -q "$DOMAIN"
    apachectl configtest
    systemctl reload apache2
}

sertifikat() {  # sertifikat nginx|apache
    langkah "Sertifikat HTTPS Let's Encrypt untuk $DOMAIN"
    if [[ -d /etc/letsencrypt/live/$DOMAIN ]]; then
        info "Sudah ada — diperbarui otomatis oleh certbot.timer."
        return
    fi
    local ip
    ip=$(getent ahosts "$DOMAIN" | awk '{print $1}' | sort -u | tr '\n' ' ' || true)
    if [[ -z $ip ]]; then
        awas "$DOMAIN belum ada di DNS. Buat record A ke IP server ini, tunggu aktif, lalu: sudo bash $APP_DIR/deploy/deploy.sh https"
        HTTPS_TERTUNDA=1
        return
    fi
    info "DNS $DOMAIN → $ip (IP di server ini: $(hostname -I 2> /dev/null || echo '?'))"
    apt-get install -y -qq certbot "python3-certbot-$1" > /dev/null
    local opsi=("--$1" -d "$DOMAIN" --redirect --no-eff-email)
    [[ -n $EMAIL ]] && opsi+=(-m "$EMAIL")
    info "certbot menanyakan email (bila --email kosong) dan persetujuan syarat layanan Let's Encrypt — jawab di sini."
    certbot "${opsi[@]}" \
        || gagal "certbot gagal. Periksa DNS & port 80 dari internet, lalu ulangi: sudo bash $APP_DIR/deploy/deploy.sh https"
}

pasang_https() {
    if [[ $TANPA_HTTPS == 1 ]]; then
        awas "--tanpa-https: web server & sertifikat dilewati (lihat docs/deploy-debian-13.md bagian 6)."
        HTTPS_TERTUNDA=1
        return
    fi
    local port
    port=$(baca_env SUPERSET_HOST_PORT 8088)
    if systemctl is-active --quiet apache2 && ! systemctl is-active --quiet nginx; then
        situs_apache "$port"
        sertifikat apache
    else
        situs_nginx "$port"
        sertifikat nginx
    fi
}

olah_bila_ada_ekspor() {
    if cbt_ada; then
        ekspor_cbt
    else
        awas "Aplikasi CBT tidak ada di $CBT_DIR (tanpa artisan) — ekspor & jadwal dilewati. Server terpisah: docs bagian 10, atau ulangi dengan --cbt FOLDER."
    fi
    if [[ -f $(folder_ekspor)/manifest.json ]]; then
        olah_dan_dashboard
    else
        awas "Belum ada ekspor di $(folder_ekspor) — olah & dashboard dilewati."
    fi
    if cbt_ada; then pasang_jadwal; fi
}

ringkasan() {
    langkah "Selesai"
    if [[ $HTTPS_TERTUNDA == 1 ]]; then
        info "Superset berjalan di 127.0.0.1:$(baca_env SUPERSET_HOST_PORT 8088); HTTPS belum dipasang."
        info "Dengan SUPERSET_HTTPS=1 login hanya berhasil lewat HTTPS → selesaikan: sudo bash $APP_DIR/deploy/deploy.sh https"
    else
        info "Buka     : https://$DOMAIN"
    fi
    info "Login    : $(baca_env SUPERSET_ADMIN_USERNAME admin) — kata sandi: sudo grep ^SUPERSET_ADMIN_PASSWORD= $APP_DIR/.env"
    info "Berikutnya: akun per orang (peran Gamma) & akses dashboard — docs/deploy-debian-13.md bagian 7."
}

# ── Perintah ─────────────────────────────────────────────────────────────────────────────────────────────────────

perintah_pasang() {
    cek_root
    kunci
    [[ -n ${ANALITIK_DEPLOY_ULANG:-} ]] || pasang_prasyarat
    ambil_kode
    pakai_skrip_terbaru
    cd "$APP_DIR"
    ingat_cbt
    cek_kapasitas
    pasang_docker
    siapkan_env
    jalankan_stack
    olah_bila_ada_ekspor
    pasang_https
    ringkasan
}

perintah_perbarui() {
    cek_root
    kunci
    [[ -f $APP_DIR/.env ]] || gagal "Belum terpasang ($APP_DIR/.env tidak ada). Jalankan dulu: sudo bash $SKRIP pasang"
    ambil_kode
    pakai_skrip_terbaru
    cd "$APP_DIR"
    ingat_cbt
    periksa_env
    jalankan_stack
    olah_bila_ada_ekspor
    langkah "Selesai"
    info "Versi terpasang: $(git_repo log -1 --format='%h %s' 2> /dev/null || echo 'arsip')"
}

perintah_https() {
    cek_root
    kunci
    [[ -f $APP_DIR/.env ]] || gagal "Belum terpasang. Jalankan dulu: sudo bash $SKRIP pasang"
    cd "$APP_DIR"
    pasang_https
    ringkasan
}

perintah_status() {
    cek_root
    [[ -f $APP_DIR/.env ]] || gagal "Belum terpasang ($APP_DIR/.env tidak ada)."
    cd "$APP_DIR"
    langkah "Kontainer"
    docker compose ps -a
    langkah "Kesehatan Superset"
    if curl -fsS "http://127.0.0.1:$(baca_env SUPERSET_HOST_PORT 8088)/health"; then echo; else awas "Superset tidak menjawab."; fi
    langkah "Arsip CBT lama"
    local arsip
    arsip=$(baca_env ANALITIK_ARSIP_HOST "")
    if [[ -z $arsip ]]; then info "Tidak dipakai (ANALITIK_ARSIP_HOST kosong)."
    elif [[ -f $arsip/manifest.json ]]; then info "$arsip ($(stat -c '%U:%G %a' "$arsip"))"
    else awas "ANALITIK_ARSIP_HOST=$arsip tanpa manifest.json — olah akan gagal; perbaiki path atau kosongkan."; fi
    langkah "Jadwal & proses harian terakhir"
    systemctl list-timers "$UNIT.timer" --no-pager | sed -n 1,2p || true
    journalctl -u "$UNIT.service" -n 15 --no-pager 2> /dev/null || true
}

main() {
    case $PERINTAH in
        pasang|install)  perintah_pasang ;;
        perbarui|update) perintah_perbarui ;;
        https)           perintah_https ;;
        status)          perintah_status ;;
        ''|-h|--help)    pakai ;;
        *)               awas "Perintah tidak dikenal: $PERINTAH"; pakai 2 ;;
    esac
}

# Satu baris: bash sudah membaca seluruh berkas sebelum main jalan, jadi git pull yang mengganti berkas ini aman.
main; exit $?
