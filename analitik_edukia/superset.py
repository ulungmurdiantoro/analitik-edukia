"""Siapkan Superset lewat REST API: koneksi gudang, dataset, chart, dan 6 dashboard. Idempoten — objek dicari lewat
nama lalu diperbarui, jadi aman dijalankan ulang setelah mart berubah. Hanya pustaka standar Python.

Dashboard:
  1. Operasional Sertifikasi    — tahap per sesi, kelulusan, waktu proses, tren snapshot
  2. Mutu Soal PG               — KR-20, kategori soal, pengecoh, DIF
  3. Integritas Ujian           — kemiripan jawaban PG/esai, esai mirip kunci, pola waktu
  4. Penilaian Asesor           — efek keras/lunak, beban per bulan
  5. Prediksi & Resertifikasi   — sertifikat akan habis, ramalan permohonan, validitas FR.APL.03, model risiko
  6. Validasi Durasi Ujian      — formulir "Rekaman Validasi Durasi Ujian Tertulis": menit PG/Esai per peserta & ringkasan
"""

from __future__ import annotations

import http.cookiejar
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

NAMA_DATABASE = "Gudang Analitik Edukia"


# ── Klien REST ───────────────────────────────────────────────────────────────

def rison(v) -> str:
    """Encoder Rison minimal untuk parameter q= API Superset."""
    if v is None:
        return "!n"
    if v is True:
        return "!t"
    if v is False:
        return "!f"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, dict):
        return "(" + ",".join(f"{rison(k)}:{rison(x)}" for k, x in v.items()) + ")"
    if isinstance(v, (list, tuple)):
        return "!(" + ",".join(rison(x) for x in v) + ")"
    s = str(v)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_\-./~]*", s):
        return s
    return "'" + s.replace("!", "!!").replace("'", "!'") + "'"


class KebijakanKuki(http.cookiejar.DefaultCookiePolicy):
    """Di produksi (SUPERSET_HTTPS=1) kuki sesi Superset bertanda Secure, sedangkan klien ini memanggil Superset lewat http di
    jaringan internal Docker (http://superset:8088). Tanpa kebijakan ini kuki tidak dikirim balik dan setiap POST/PUT
    ditolak: "The CSRF session token is missing"."""

    def return_ok_secure(self, cookie, request):
        return True


class Klien:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        kuki = http.cookiejar.CookieJar(policy=KebijakanKuki())
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(kuki))
        self.token: str | None = None
        self.csrf: str | None = None

    def minta(self, metode: str, path: str, data=None, q=None):
        url = self.url + path
        if q is not None:
            url += "?q=" + urllib.parse.quote(rison(q))
        req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, method=metode)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if self.csrf:
            req.add_header("X-CSRFToken", self.csrf)
            req.add_header("Referer", self.url + "/")
        try:
            with self.opener.open(req, timeout=120) as r:
                isi = r.read()
                return json.loads(isi) if isi else {}
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{metode} {path} → HTTP {e.code}: {e.read().decode(errors='replace')[:800]}") from None

    def tunggu_siap(self, detik: int) -> None:
        batas = time.time() + detik
        while True:
            try:
                with self.opener.open(self.url + "/health", timeout=10) as r:
                    if r.status == 200:
                        return
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                pass
            if time.time() > batas:
                raise RuntimeError(f"Superset di {self.url} belum siap setelah {detik} detik.")
            time.sleep(3)

    def masuk(self, pengguna: str, sandi: str) -> None:
        r = self.minta("POST", "/api/v1/security/login", {"username": pengguna, "password": sandi, "provider": "db", "refresh": True})
        self.token = r["access_token"]
        self.csrf = self.minta("GET", "/api/v1/security/csrf_token/")["result"]

    def cari(self, sumber: str, kolom: str, nilai: str) -> dict | None:
        r = self.minta("GET", f"/api/v1/{sumber}/", q={"filters": [{"col": kolom, "opr": "eq", "value": nilai}], "page_size": 100})
        hasil = [x for x in r.get("result", []) if x.get(kolom) == nilai]
        return hasil[0] if hasil else None


# ── Pembentuk form_data chart ────────────────────────────────────────────────

def M(sql: str, label: str) -> dict:
    return {"expressionType": "SQL", "sqlExpression": sql, "label": label}


def F(sql: str) -> dict:
    return {"expressionType": "SQL", "sqlExpression": sql, "clause": "WHERE"}


JUMLAH = M("COUNT(*)", "Jumlah")


def tabel(kolom: list[str], urut: list[tuple[str, bool]] | None = None, filter_: list[str] | None = None, baris: int = 1000) -> dict:
    """Tabel baris mentah (query_mode raw)."""
    return {
        "viz_type": "table", "query_mode": "raw", "all_columns": kolom,
        "order_by_cols": [json.dumps([k, naik]) for k, naik in (urut or [])],
        "adhoc_filters": [F(f) for f in (filter_ or [])], "row_limit": baris, "server_page_length": 25,
        "include_search": True, "table_timestamp_format": "%Y-%m-%d", "time_range": "No filter",
    }


def ringkasan(kelompok: list[str], metrik: list[dict], filter_: list[str] | None = None) -> dict:
    """Tabel agregat (query_mode aggregate): satu baris per kombinasi kolom kelompok; ikut filter dashboard."""
    return {
        "viz_type": "table", "query_mode": "aggregate", "groupby": kelompok, "metrics": metrik, "all_columns": [],
        "adhoc_filters": [F(f) for f in (filter_ or [])], "row_limit": 1000, "server_page_length": 25, "order_desc": True,
        "include_search": True, "table_timestamp_format": "%Y-%m-%d", "time_range": "No filter",
    }


def angka(metrik: dict, filter_: list[str] | None = None, subjudul: str = "") -> dict:
    return {"viz_type": "big_number_total", "metric": metrik, "adhoc_filters": [F(f) for f in (filter_ or [])],
            "subheader": subjudul, "y_axis_format": "SMART_NUMBER", "time_range": "No filter"}


def batang(x: str, metrik: list[dict], kelompok: list[str] | None = None, filter_: list[str] | None = None,
           tumpuk: bool = False, waktu: bool = False, jenis: str = "echarts_timeseries_bar", horizontal: bool = False) -> dict:
    return {
        "viz_type": jenis, "x_axis": x, "metrics": metrik, "groupby": kelompok or [],
        "adhoc_filters": [F(f) for f in (filter_ or [])], "row_limit": 10000, "time_range": "No filter",
        "time_grain_sqla": "P1M" if waktu else None, "stack": "Stack" if tumpuk else None,
        "orientation": "horizontal" if horizontal else "vertical", "show_legend": True, "rich_tooltip": True,
        "x_axis_sort_asc": True, "truncate_metric": True, "y_axis_format": "SMART_NUMBER",
    }


def garis(x: str, metrik: list[dict], kelompok: list[str] | None = None, filter_: list[str] | None = None, waktu: bool = True) -> dict:
    return batang(x, metrik, kelompok, filter_, waktu=waktu, jenis="echarts_timeseries_line")


# ── Validasi durasi ujian ────────────────────────────────────────────────────
# mart_durasi_metode: satu baris per percobaan PG/Esai (durasi.py). Dihitung di SQL supaya ikut filter dashboard.

N_MEMADAI = 20          # data minimal per ujian agar P90 bermakna (P90 dari < 20 data praktis = nilai maksimum)
MENIT_DIPAKAI = "CASE WHEN dipakai = 1 THEN menit END"


def bulat(sql: str, desimal: int = 1) -> str:
    return f"ROUND(CAST({sql} AS NUMERIC), {desimal})"


def persentil(p: float, kolom: str) -> str:
    return f"percentile_cont({p}) WITHIN GROUP (ORDER BY {kolom})"


P90_DIPAKAI = f"CASE WHEN SUM(dipakai) >= {N_MEMADAI} THEN {persentil(0.9, MENIT_DIPAKAI)} END"
PERSEN_HABIS = "100.0 * SUM(dipakai * habis_waktu) / NULLIF(SUM(dipakai), 0)"
METRIK_DURASI = [
    M("SUM(dipakai)", "Jumlah data"),
    M("SUM(1 - dipakai)", "Dipisah"),
    M(bulat(f"MIN({MENIT_DIPAKAI})"), "Min (menit)"),
    M(bulat(persentil(0.5, MENIT_DIPAKAI)), "Median (menit)"),
    M(bulat(P90_DIPAKAI), "P90 (menit)"),
    M(bulat(f"MAX({MENIT_DIPAKAI})"), "Maks (menit)"),
    M(bulat(PERSEN_HABIS), "% habis waktu"),
    M(bulat("AVG(CASE WHEN dipakai = 1 AND habis_waktu = 0 THEN kosong END)", 2), "Soal kosong (normal)"),
    M(bulat("AVG(CASE WHEN dipakai = 1 AND habis_waktu = 1 THEN kosong END)", 2), "Soal kosong (habis waktu)"),
    M(bulat("AVG(CASE WHEN dipakai = 1 AND habis_waktu = 0 THEN nilai END)"), "Nilai (normal)"),
    M(bulat("AVG(CASE WHEN dipakai = 1 AND habis_waktu = 1 THEN nilai END)"), "Nilai (habis waktu)"),
    M(f"CASE WHEN SUM(dipakai) >= {N_MEMADAI} AND SUM(dipakai * habis_waktu) < 0.1 * SUM(dipakai) "
      f"THEN CEIL({persentil(0.9, MENIT_DIPAKAI)} * 1.2 / 5) * 5 END", "Acuan P90 + 20%"),
]
TOTAL_DURASI = [
    M("COUNT(total_efektif)", "Jumlah data"),
    M("MAX(pg_alokasi + esai_alokasi)", "Alokasi PG + Esai"),
    M(bulat("MIN(total_efektif)"), "Min (menit)"),
    M(bulat(persentil(0.5, "total_efektif")), "Median (menit)"),
    M(bulat(f"CASE WHEN COUNT(total_efektif) >= {N_MEMADAI} THEN {persentil(0.9, 'total_efektif')} END"), "P90 (menit)"),
    M(bulat("MAX(total_efektif)"), "Maks (menit)"),
]

MD_DURASI = (
    "### Validasi Durasi Ujian Tertulis\n"
    "Bahan formulir **A. Rekaman Validasi Durasi Ujian Tertulis**. *Sumber rekaman*: log sistem CBT — jam Mulai sampai "
    "diakhiri tiap ujian (jam dinding: waktu offline ikut terhitung; ujian CBT tanpa jeda istirahat). Pilih **Skema / Paket / "
    "Bulan / Sesi** di panel filter kiri; unduh tabel lewat menu ⋮ chart → *Download* → Excel/CSV.\n\n"
    "**Status** — *Normal*. *Habis waktu*: sampai batas waktu; tetap dihitung, tetapi waktu yang sebenarnya dibutuhkan ≥ "
    "alokasi, jadi median/P90 di bawah kebutuhan nyata (jangan dipakai untuk memendekkan durasi). *Dipisah*: melewati "
    "alokasi + 30 menit toleransi koneksi atau ujian diberi ulang — tidak ikut statistik, alasannya tetap tercatat. Data "
    "impor lama (jam seragam satu sesi) tidak dipakai. **P90** hanya bila ≥ 20 data. **Acuan P90 + 20%** (dibulatkan ke "
    "atas per 5 menit) hanya bila data memadai dan < 10% habis waktu — titik awal pertimbangan, bukan keputusan. Soal kosong "
    "Esai Migas (jawaban berkas) tidak terdeteksi.\n\n"
    "**Diisi manual di formulir**: revisi skema/MUK, TUK, pengkaji, akomodasi, gangguan yang hanya dicatat pengawas, "
    "durasi usulan, keputusan & tanda tangan."
)


# ── Spesifikasi dashboard ────────────────────────────────────────────────────
# Setiap dashboard: (judul, slug, baris); baris = daftar item; item = ("md", teks, lebar, tinggi) atau
# ("chart", nama, dataset, form_data, lebar, tinggi). Lebar dalam kolom grid (total ≤ 12 per baris).

TERLACAK = "dilacak = 1"

DASHBOARD = [
    ("Operasional Sertifikasi", "analitik-operasional", [
        [("md", "### Operasional Sertifikasi\nSatu baris per peserta terdaftar per sesi (sama dengan Rekap Hasil). "
                "Sesi ID ≥ 75 = sesi yang dilacak pipeline dashboard admin. *Tahap*: Belum dinilai → Dinilai → "
                "Diverifikasi PK → Diverifikasi MS → Final → Dokumen terkirim.", 12, 14)],
        [("chart", "Peserta terdaftar (sesi dilacak)", "fakta_hasil", angka(JUMLAH, [TERLACAK]), 3, 22),
         ("chart", "Persentase lulus", "fakta_hasil",
          angka(M("100.0 * SUM(lulus) / NULLIF(SUM(sudah_diputuskan), 0)", "% lulus"), ["sudah_diputuskan = 1"], "dari peserta yang sudah diputuskan"), 3, 22),
         ("chart", "Belum dokumen terkirim (sesi dilacak)", "fakta_hasil", angka(JUMLAH, [TERLACAK, "dokumen_tuntas = 0"]), 3, 22),
         ("chart", "Median hari: diajukan → dokumen", "mart_waktu_proses",
          angka(M("percentile_cont(0.5) WITHIN GROUP (ORDER BY hari_total)", "Median hari")), 3, 22)],
        [("chart", "Tahap peserta per sesi", "fakta_hasil", batang("sesi", [JUMLAH], ["tahap"], [TERLACAK], tumpuk=True, horizontal=True), 12, 60)],
        [("chart", "Kelulusan per skema (%)", "fakta_hasil",
          batang("skema", [M("100.0 * SUM(lulus) / NULLIF(COUNT(*), 0)", "% lulus")], filter_=["sudah_diputuskan = 1"]), 6, 50),
         ("chart", "Kelulusan per bulan sesi (%)", "fakta_hasil",
          garis("bulan_sesi", [M("100.0 * SUM(lulus) / NULLIF(COUNT(*), 0)", "% lulus")], filter_=["sudah_diputuskan = 1"]), 6, 50)],
        [("chart", "Median lama tiap tahap per skema (hari)", "mart_waktu_proses",
          batang("skema", [M("percentile_cont(0.5) WITHIN GROUP (ORDER BY hari_menunggu_persetujuan)", "Menunggu persetujuan"),
                           M("percentile_cont(0.5) WITHIN GROUP (ORDER BY hari_ke_ujian)", "Disetujui → ujian"),
                           M("percentile_cont(0.5) WITHIN GROUP (ORDER BY hari_ujian_sampai_final)", "Ujian → Final"),
                           M("percentile_cont(0.5) WITHIN GROUP (ORDER BY hari_final_sampai_dokumen)", "Final → dokumen")], tumpuk=True), 12, 50)],
        [("chart", "Riwayat tahap (snapshot harian)", "snap_hasil", garis("tanggal_snapshot", [JUMLAH], ["tahap"], waktu=False), 12, 50)],
    ]),
    ("Mutu Soal PG", "analitik-mutu-soal", [
        [("md", "### Mutu Soal Pilihan Ganda\n**Kesukaran** = proporsi menjawab benar (0–1). **Daya beda** = korelasi soal dengan "
                "skor sisa (≥ 0,30 baik; < 0,20 rendah; negatif = curigai kunci). **KR-20** = reliabilitas ujian (≥ 0,80 layak untuk "
                "keputusan sertifikasi). **IRT a/b** = daya beda & kesukaran model 2PL (n ≥ 30; < 100 indikatif). Ujian dengan < 20 "
                "peserta: kategori *Sampel kecil* — angka belum stabil. *Terlalu mudah* wajar di ujian kompetensi. Bila arsip CBT "
                "lama dimuat (`--arsip`), jawaban Jan 2025 – Apr 2026 untuk soal yang sama ikut dihitung.", 12, 20)],
        [("chart", "Soal kategori Revisi", "mart_soal_pg", angka(JUMLAH, ["kategori = 'Revisi'"], "daya beda negatif / pengecoh menarik kelompok atas"), 4, 22),
         ("chart", "Soal kategori Tinjau", "mart_soal_pg", angka(JUMLAH, ["kategori = 'Tinjau'"]), 4, 22),
         ("chart", "Rata-rata KR-20 (ujian ≥ 20 peserta)", "mart_ujian_pg", angka(M("AVG(kr20)", "KR-20"), ["n_peserta >= 20"]), 4, 22)],
        [("chart", "Ringkasan per ujian", "mart_ujian_pg",
          tabel(["ujian", "skema", "versi_paket", "n_peserta", "n_soal", "rata_rata", "kr20", "tafsir_kr20", "sem_persen",
                 "soal_baik", "soal_tinjau", "soal_revisi", "keandalan_sampel"], [("n_peserta", False)]), 12, 50)],
        [("chart", "Kategori soal per skema", "mart_soal_pg", batang("skema", [JUMLAH], ["kategori"], tumpuk=True), 12, 50)],
        [("chart", "Soal yang perlu direvisi / ditinjau", "mart_soal_pg",
          tabel(["ujian", "nomor", "cuplikan", "kunci", "kesukaran", "daya_beda", "kelas_daya_beda", "irt_a", "irt_b",
                 "proporsi_kosong", "kategori", "catatan"], [("kategori", True), ("daya_beda", True)],
                ["kategori IN ('Revisi', 'Tinjau')"]), 12, 70)],
        [("chart", "Pengecoh bermasalah", "mart_pengecoh_pg",
          tabel(["ujian", "nomor", "opsi", "proporsi", "proporsi_atas", "proporsi_bawah", "catatan"], [("ujian", True), ("nomor", True)],
                ["adalah_kunci = 0", "catatan <> ''", "catatan IS NOT NULL"]), 7, 60),
         ("chart", "Soal berbias jenis kelamin (DIF B/C)", "mart_dif_pg",
          tabel(["ujian", "nomor", "delta_mh", "p_nilai", "kategori_dif", "menguntungkan"], [("kategori_dif", False)],
                ["kategori_dif IN ('B', 'C')"]), 5, 60)],
    ]),
    ("Integritas Ujian", "analitik-integritas", [
        [("md", "### Integritas Ujian\n**Indikasi untuk ditinjau, bukan bukti.** Cek dengan konteks (pengawas, Verifikasi TUK, "
                "rekaman) sebelum tindakan apa pun. *Kemiripan PG*: jawaban salah identik melebihi kebetulan; p Bonferroni "
                "memperhitungkan banyaknya pasangan di sesi. *Kemiripan esai*: Jaccard shingle 3 kata dari sidik MinHash "
                "(teks jawaban tidak keluar dari aplikasi); ≥ 0,6 sangat mirip. *Sumber*: CBT, Arsip (sistem lama, Jan 2025 – Apr "
                "2026) atau CBT + arsip (pasangan lintas sistem, mis. jawaban baru mirip jawaban lama) — pilih di filter kiri.", 12, 18)],
        [("chart", "Pasangan PG perlu ditinjau", "mart_kemiripan_pg", angka(JUMLAH, ["kategori <> 'Lemah'"]), 4, 22),
         ("chart", "Pasangan esai sangat mirip (≥ 0,6)", "mart_kemiripan_esai", angka(JUMLAH, ["kemiripan >= 0.6"]), 4, 22),
         ("chart", "Esai mirip kunci", "mart_esai_mirip_kunci", angka(JUMLAH), 4, 22)],
        [("chart", "Kemiripan jawaban PG", "mart_kemiripan_pg",
          tabel(["sumber", "sesi", "ujian", "no_peserta_a", "no_peserta_b", "salah_bersama", "salah_identik", "harapan_kebetulan",
                 "p_bonferroni", "nilai_a", "nilai_b", "kategori"], [("p_nilai", True)], ["kategori <> 'Lemah'"]), 12, 50)],
        [("chart", "Kemiripan jawaban esai", "mart_kemiripan_esai",
          tabel(["sumber", "ujian", "nomor", "no_peserta_a", "no_peserta_b", "sesi_sama", "kemiripan", "jumlah_kata_a", "jumlah_kata_b",
                 "skor_a", "skor_b", "kategori"], [("kemiripan", False)]), 7, 50),
         ("chart", "Jawaban esai mirip kunci", "mart_esai_mirip_kunci",
          tabel(["sumber", "sesi", "ujian", "nomor", "no_peserta", "kemiripan_dengan_kunci", "jumlah_kata", "skor"], [("kemiripan_dengan_kunci", False)]), 5, 50)],
        [("chart", "Pola waktu pengerjaan yang perlu dicek", "mart_waktu_ujian",
          tabel(["sumber", "sesi", "ujian", "no_peserta", "tipe", "menit", "durasi_menit", "median_menit_ujian", "nilai", "persentil_nilai", "catatan"],
                [("catatan", False)], ["waktu_nyata = 1", "catatan <> ''", "catatan IS NOT NULL"]), 12, 50)],
    ]),
    ("Penilaian Asesor", "analitik-asesor", [
        [("md", "### Penilaian Asesor\n**Efek keparahan** = rata-rata selisih nilai yang diberi asesor dari perkiraan berdasarkan "
                "nilai PG peserta yang sama (dalam satuan simpangan baku). > +0,5 & t ≥ 2: *cenderung lunak*; < −0,5 & t ≤ −2: "
                "*cenderung keras*. Indikasi untuk kalibrasi asesor, bukan penilaian kinerja. Kesepakatan antar-asesor belum bisa "
                "dihitung (perlu penilaian ganda).", 12, 18)],
        [("chart", "Efek keparahan per asesor", "mart_asesor",
          batang("asesor", [M("AVG(efek_keparahan)", "Efek keparahan")], ["komponen"], ["skema = 'Semua'", "n_dibandingkan >= 5"]), 12, 50)],
        [("chart", "Ringkasan asesor", "mart_asesor",
          tabel(["asesor", "komponen", "n_peserta", "jumlah_sesi", "rata_rata", "simpangan_baku", "persen_90_ke_atas",
                 "efek_keparahan", "t", "kategori", "median_jam_menilai"], [("asesor", True)], ["skema = 'Semua'"]), 12, 50)],
        [("chart", "Asesor per skema", "mart_asesor",
          tabel(["skema", "asesor", "komponen", "n_peserta", "rata_rata", "efek_keparahan", "t", "kategori"],
                [("skema", True), ("asesor", True)], ["skema <> 'Semua'"]), 7, 50),
         ("chart", "Beban asesor per bulan (peserta)", "mart_asesor_beban",
          batang("bulan", [M("SUM(jumlah_peserta)", "Peserta")], ["asesor"], tumpuk=True, waktu=True), 5, 50)],
    ]),
    ("Prediksi & Resertifikasi", "analitik-prediksi", [
        [("md", "### Prediksi & Resertifikasi\n**Resertifikasi**: sertifikat yang akan habis masa berlakunya (peluang pendaftaran "
                "ulang). Sertifikat lama 2024–2025 (sebelum sistem CBT, bila arsip dimuat) dikenali lewat No. Sertifikat, tanpa "
                "nama; tanggal tanpa hari dianggap tanggal 1, dan pendaftaran ulangnya tidak bisa terdeteksi. **Ramalan permohonan**: Holt teredam, pita 80%. **Validitas FR.APL.03**: apakah skor kelayakan awal "
                "memprediksi kelulusan (rentang terbatas karena hanya pemohon layak yang diuji). **Model risiko**: indikatif, "
                "hanya dipakai bila AUC validasi silang ≥ 0,65 — jangan dipakai untuk menolak peserta.", 12, 18)],
        [("chart", "Sertifikat habis ≤ 3 bulan", "mart_resertifikasi", angka(JUMLAH, ["kategori = '≤ 3 bulan'"]), 3, 22),
         ("chart", "Sertifikat habis 3–6 bulan", "mart_resertifikasi", angka(JUMLAH, ["kategori = '3–6 bulan'"]), 3, 22),
         ("chart", "Sudah kedaluwarsa, belum daftar ulang", "mart_resertifikasi",
          angka(JUMLAH, ["kategori = 'Sudah kedaluwarsa'", "sudah_daftar_ulang = 0"]), 3, 22),
         ("chart", "Status model risiko", "mart_model_risiko", tabel(["n_latih", "n_tidak_lulus", "auc_validasi_silang", "status"]), 3, 22)],
        [("chart", "Sertifikat habis per bulan", "mart_resertifikasi", batang("bulan_kedaluwarsa", [JUMLAH], ["skema"], tumpuk=True, waktu=True), 12, 50)],
        [("chart", "Daftar calon resertifikasi (≤ 12 bulan)", "mart_resertifikasi",
          tabel(["sumber", "no_peserta", "no_sertifikat", "institusi", "skema", "berlaku_sampai", "sisa_hari", "kategori",
                 "sudah_daftar_ulang"],
                [("berlaku_sampai", True)], ["sisa_hari <= 365"]), 12, 50)],
        [("chart", "Permohonan per bulan: aktual & ramalan", "mart_permohonan_bulanan",
          garis("bulan", [M("SUM(jumlah)", "Permohonan")], ["jenis"], ["skema = 'Semua'"], waktu=True), 12, 50)],
        [("chart", "Validitas FR.APL.03", "mart_validitas_apl03",
          tabel(["kelompok", "nilai_kelompok", "n", "persen_lulus", "r_skor_nilai_akhir", "rho_spearman", "auc_skor_lulus",
                 "n_tidak_layak", "catatan"]), 7, 45),
         ("chart", "Validitas per kriteria FR.APL.03", "mart_validitas_kriteria",
          tabel(["revisi", "label", "n", "rata_skor", "r_dengan_nilai_akhir", "auc_lulus", "bervariasi"], [("auc_lulus", False)]), 5, 45)],
        [("chart", "Faktor risiko tidak lulus", "mart_faktor_risiko", tabel(["fitur", "koefisien_terstandar", "rasio_odds_per_sd", "arah"]), 5, 45),
         ("chart", "Peserta berisiko tidak lulus (belum diputuskan)", "mart_risiko_peserta",
          tabel(["no_peserta", "skema", "sesi", "skor", "ambang", "risiko_tidak_lulus", "kategori_risiko"], [("risiko_tidak_lulus", False)]), 7, 45)],
    ]),
    ("Validasi Durasi Ujian", "analitik-durasi", [
        [("md", MD_DURASI, 12, 34)],
        [("chart", "Durasi: data PG dipakai", "mart_durasi_metode",
          angka(M("SUM(dipakai)", "Data"), ["metode = 'Pilihan ganda'"], "percobaan dengan waktu nyata"), 3, 22),
         ("chart", "Durasi: data esai dipakai", "mart_durasi_metode",
          angka(M("SUM(dipakai)", "Data"), ["metode = 'Esai'"], "percobaan dengan waktu nyata"), 3, 22),
         ("chart", "Durasi: esai sampai batas waktu (%)", "mart_durasi_metode",
          angka(M(PERSEN_HABIS, "% habis waktu"), ["metode = 'Esai'"], "dari data esai yang dipakai"), 3, 22),
         ("chart", "Durasi: median total PG + Esai (menit)", "mart_durasi_peserta",
          angka(M(persentil(0.5, "total_efektif"), "Median"), subjudul="observasi KAN: 120–150 menit"), 3, 22)],
        [("chart", "Durasi: ringkasan per metode (tabel 3)", "mart_durasi_metode",
          ringkasan(["skema", "paket", "metode", "ujian", "alokasi_menit", "jumlah_soal"], METRIK_DURASI), 12, 60)],
        [("chart", "Durasi: % habis waktu per skema", "mart_durasi_metode",
          batang("skema", [M(PERSEN_HABIS, "% habis waktu")], ["metode"]), 7, 50),
         ("chart", "Durasi: total PG + Esai per skema", "mart_durasi_peserta",
          ringkasan(["skema", "paket"], TOTAL_DURASI), 5, 50)],
        [("chart", "Durasi: data aktual per peserta (tabel 2)", "mart_durasi_peserta",
          tabel(["tanggal_sesi", "sesi", "skema", "paket", "no_peserta", "pg_menit", "esai_menit", "total_efektif", "keterangan"],
                [("tanggal_sesi", True), ("no_peserta", True)], baris=5000), 12, 70)],
        [("chart", "Durasi: kasus yang dipisah dari statistik", "mart_durasi_metode",
          tabel(["tanggal_sesi", "sesi", "skema", "no_peserta", "metode", "menit", "alokasi_menit", "status"],
                [("tanggal_sesi", True)], ["dipakai = 0"]), 12, 40)],
    ]),
]

# Filter native per dashboard (slug → [(nama, tabel target, kolom, kolom filter induk)]). Filter berlaku ke semua chart
# dashboard lewat nama kolom, jadi kolomnya harus ada di setiap tabel yang dipakai dashboard itu (FilterNativeTest).
FILTER_NATIVE = {
    # kolom `sumber` diberi pengolah (beri_sumber di __main__.py) untuk mart modul yang membaca arsip CBT lama
    "analitik-integritas": [
        ("Sumber data", "mart_kemiripan_pg", "sumber", []),
    ],
    "analitik-durasi": [
        ("Skema", "mart_durasi_metode", "skema", []),
        ("Paket", "mart_durasi_metode", "paket", []),
        ("Bulan sesi", "mart_durasi_metode", "bulan", []),
        ("Sesi", "mart_durasi_metode", "sesi", ["skema"]),
    ],
}


def _filter_native(slug: str, ds, chart_ids: list[int]) -> list[dict]:
    def fid(kolom: str) -> str:
        return f"NATIVE_FILTER-{slug}-{kolom}"

    return [{
        "id": fid(kolom), "name": nama, "type": "NATIVE_FILTER", "filterType": "filter_select", "description": "",
        "targets": [{"datasetId": ds(tabel_), "column": {"name": kolom}}],
        "controlValues": {"multiSelect": True, "enableEmptyFilter": False, "defaultToFirstItem": False,
                          "inverseSelection": False, "searchAllOptions": False},
        "defaultDataMask": {"extraFormData": {}, "filterState": {}, "ownState": {}},
        "cascadeParentIds": [fid(k) for k in induk], "scope": {"rootPath": ["ROOT_ID"], "excluded": []},
        "chartsInScope": chart_ids, "tabsInScope": [],
    } for nama, tabel_, kolom, induk in FILTER_NATIVE.get(slug, [])]


def _tata_letak(judul: str, baris: list[list[tuple]]) -> dict:
    pos = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
        "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
        "HEADER_ID": {"id": "HEADER_ID", "type": "HEADER", "meta": {"text": judul}},
    }
    for i, isi in enumerate(baris):
        rid = f"ROW-{i}"
        pos["GRID_ID"]["children"].append(rid)
        pos[rid] = {"type": "ROW", "id": rid, "children": [], "parents": ["ROOT_ID", "GRID_ID"],
                    "meta": {"background": "BACKGROUND_TRANSPARENT"}}
        for j, item in enumerate(isi):
            induk = ["ROOT_ID", "GRID_ID", rid]
            if item[0] == "md":
                _, teks, lebar, tinggi = item
                cid = f"MARKDOWN-{i}-{j}"
                pos[cid] = {"type": "MARKDOWN", "id": cid, "children": [], "parents": induk,
                            "meta": {"width": lebar, "height": tinggi, "code": teks}}
            else:
                _, nama, chart_id, lebar, tinggi = item
                cid = f"CHART-{i}-{j}"
                pos[cid] = {"type": "CHART", "id": cid, "children": [], "parents": induk,
                            "meta": {"chartId": chart_id, "width": lebar, "height": tinggi, "sliceName": nama}}
            pos[rid]["children"].append(cid)
    return pos


def konteks_query(ds_id: int, form: dict, saring: list[str] | None = None) -> dict:
    """Query yang setara dengan chart, untuk POST /api/v1/chart/data: memastikan kolom, metrik & filter SQL valid di gudang.
    Dashboard sendiri menyusun query di browser dari form_data, jadi ini hanya pemeriksaan (tanpa post-processing).
    `saring` = kolom filter native dashboard: ditambahkan sebagai filter IN supaya kolom yang tidak ada ketahuan."""
    where = " AND ".join(f"({f['sqlExpression']})" for f in form.get("adhoc_filters", []))
    jenis = form["viz_type"]
    if jenis == "table" and form.get("query_mode") == "aggregate":
        q = {"columns": form["groupby"], "metrics": form["metrics"], "orderby": [[form["metrics"][0], False]],
             "row_limit": form["row_limit"]}
    elif jenis == "table":
        q = {"columns": form["all_columns"], "orderby": [json.loads(o) for o in form["order_by_cols"]], "row_limit": form["row_limit"]}
    elif jenis == "big_number_total":
        q = {"metrics": [form["metric"]], "row_limit": 1}
    else:
        x = form["x_axis"]
        if form.get("time_grain_sqla"):
            x = {"columnType": "BASE_AXIS", "expressionType": "SQL", "sqlExpression": x, "label": x, "timeGrain": form["time_grain_sqla"]}
        q = {"columns": [x, *form["groupby"]], "metrics": form["metrics"], "orderby": [[form["metrics"][0], False]],
             "row_limit": form["row_limit"]}
    q.update({"filters": [{"col": k, "op": "IN", "val": ["__cek_filter__"]} for k in (saring or [])],
              "extras": {"where": where, "having": ""}, "time_range": "No filter",
              "applied_time_extras": {}, "annotation_layers": []})
    return {"datasource": {"id": ds_id, "type": "table"}, "force": True, "queries": [q],
            "form_data": form, "result_format": "json", "result_type": "full"}


def periksa(k: Klien, chart: list[tuple[str, int, dict, list[str]]]) -> list[str]:
    """Jalankan query setiap chart (dan sekali lagi dengan kolom filter native dashboard-nya); kembalikan daftar galat
    (kosong = semua chart bisa dimuat)."""
    galat, kosong = [], []
    for nama, ds_id, form, saring in chart:
        for kolom in ([None, saring] if saring else [None]):
            label = f"{nama} (filter {', '.join(kolom)})" if kolom else nama
            try:
                r = k.minta("POST", "/api/v1/chart/data", konteks_query(ds_id, form, kolom))
                hasil = r["result"][0]
                if hasil.get("error"):
                    galat.append(f"{label}: {hasil['error']}")
                elif not hasil.get("rowcount") and not kolom:
                    kosong.append(nama)
            except RuntimeError as e:
                galat.append(f"{label}: {e}")
    tanpa_baris = "; tanpa baris (belum ada data): " + ", ".join(kosong) if kosong else ""
    print(f"  Pemeriksaan query: {len(chart) - len(galat)}/{len(chart)} chart berhasil{tanpa_baris}")
    return galat


def siapkan(url: str, pengguna: str, sandi: str, gudang_uri: str, tunggu_detik: int = 180) -> None:
    k = Klien(url)
    k.tunggu_siap(tunggu_detik)
    k.masuk(pengguna, sandi)

    db = k.cari("database", "database_name", NAMA_DATABASE)
    data_db = {"database_name": NAMA_DATABASE, "sqlalchemy_uri": gudang_uri, "expose_in_sqllab": True,
               "allow_dml": False, "allow_run_async": False, "cache_timeout": 3600}
    if db:
        k.minta("PUT", f"/api/v1/database/{db['id']}", data_db)
        db_id = db["id"]
    else:
        db_id = k.minta("POST", "/api/v1/database/", data_db)["id"]
    print(f"  Database '{NAMA_DATABASE}' #{db_id}")

    dataset: dict[str, int] = {}

    def ds(nama_tabel: str) -> int:
        if nama_tabel not in dataset:
            r = k.minta("GET", "/api/v1/dataset/", q={"filters": [{"col": "table_name", "opr": "eq", "value": nama_tabel}], "page_size": 100})
            ada = [x for x in r.get("result", []) if x.get("table_name") == nama_tabel and (x.get("database") or {}).get("id") == db_id]
            if ada:
                dataset[nama_tabel] = ada[0]["id"]
                k.minta("PUT", f"/api/v1/dataset/{ada[0]['id']}/refresh")      # kolom baru di mart
            else:
                dataset[nama_tabel] = k.minta("POST", "/api/v1/dataset/", {"database": db_id, "schema": "public", "table_name": nama_tabel})["id"]
        return dataset[nama_tabel]

    semua_chart: list[tuple[str, int, dict, list[str]]] = []
    for judul, slug, baris in DASHBOARD:
        saring = [kolom for _, _, kolom, _ in FILTER_NATIVE.get(slug, [])]
        dash = k.cari("dashboard", "dashboard_title", judul)
        dash_id = dash["id"] if dash else k.minta("POST", "/api/v1/dashboard/", {"dashboard_title": judul, "slug": slug, "published": True})["id"]
        tata = []
        for isi in baris:
            baris_tata = []
            for item in isi:
                if item[0] == "md":
                    baris_tata.append(item)
                    continue
                _, nama, tabel_, form, lebar, tinggi = item
                ds_id = ds(tabel_)
                form = {**form, "datasource": f"{ds_id}__table"}
                data_chart = {"slice_name": nama, "viz_type": form["viz_type"], "datasource_id": ds_id,
                              "datasource_type": "table", "params": json.dumps(form), "dashboards": [dash_id]}
                ada = k.cari("chart", "slice_name", nama)
                if ada:
                    k.minta("PUT", f"/api/v1/chart/{ada['id']}", data_chart)
                    chart_id = ada["id"]
                else:
                    chart_id = k.minta("POST", "/api/v1/chart/", data_chart)["id"]
                baris_tata.append(("chart", nama, chart_id, lebar, tinggi))
                semua_chart.append((nama, ds_id, form, saring))
            tata.append(baris_tata)
        id_chart = [i[2] for b in tata for i in b if i[0] == "chart"]
        k.minta("PUT", f"/api/v1/dashboard/{dash_id}", {
            "dashboard_title": judul, "slug": slug, "published": True,
            "position_json": json.dumps(_tata_letak(judul, tata)),
            "json_metadata": json.dumps({"native_filter_configuration": _filter_native(slug, ds, id_chart),
                                         "timed_refresh_immune_slices": [],
                                         "expanded_slices": {}, "refresh_frequency": 0, "color_scheme": "supersetColors",
                                         "label_colors": {}, "cross_filters_enabled": True}),
        })
        # Alamat relatif: URL yang dipakai di sini (mis. http://superset:8088 di jaringan Docker) bukan alamat untuk browser.
        print(f"  Dashboard '{judul}' #{dash_id}: {sum(1 for b in tata for i in b if i[0] == 'chart')} chart → /superset/dashboard/{slug}/")

    galat = periksa(k, semua_chart)
    if galat:
        raise RuntimeError("Query chart gagal (dashboard tetap dibuat):\n  " + "\n  ".join(galat))
