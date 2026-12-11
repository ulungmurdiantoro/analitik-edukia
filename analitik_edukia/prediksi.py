"""Prediksi & perencanaan.

1. Validitas FR.APL.03: apakah skor kelayakan awal memprediksi kelulusan? (skor total & per kriteria). Catatan:
   permohonan hanya disetujui bila layak, jadi rentang skor terbatas — korelasi cenderung rendah walau rubriknya baik.
2. Model risiko tidak lulus (regresi logistik ridge, fitur dari pendaftaran saja) — dinilai dengan validasi silang;
   dipakai untuk peserta yang sudah disetujui tetapi belum diputuskan. Indikatif; jangan dipakai untuk menolak peserta.
3. Peramalan permohonan per bulan (Holt teredam) untuk merencanakan sesi, asesor, kuota e-meterai.
4. Resertifikasi: sertifikat yang akan/telah habis masa berlakunya + apakah pemegangnya sudah mendaftar ulang.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .muat import SUMBER_CBT, SUMBER_SERTIFIKAT_LAMA, Ekspor
from .statistik import auc, auc_validasi_silang, holt_teredam, korelasi, logistik_ridge, prediksi_logistik, spearman

PENDIDIKAN = {"SD": 1, "SMP": 2, "SMA": 3, "D3": 4, "S1": 5, "S2": 6, "S3": 7}
USIA = {"< 25": 1, "25-34": 2, "35-44": 3, "45-54": 4, "55+": 5}
MIN_LATIH = 60
MIN_KELAS = 10
BULAN_RAMALAN = 6


def _hasil_final(eks: Ekspor) -> pd.DataFrame:
    hasil = eks["hasil"]
    return hasil[(hasil["terdaftar"] == 1) & hasil["keputusan"].notna()][["sesi_id", "peserta_id", "keputusan", "nilai_akhir"]]


def _permohonan_dengan_penilaian(eks: Ekspor) -> pd.DataFrame:
    permohonan = eks["permohonan"][["permohonan_id", "pemohon_id", "peserta_id", "sesi_id", "skema_id", "status", "tujuan_asesmen"]]
    penilaian = eks["penilaian_awal"][["permohonan_id", "revisi", "skor", "ambang", "layak"]]
    return permohonan.merge(penilaian, on="permohonan_id", how="inner")


def validitas_apl03(eks: Ekspor) -> tuple[pd.DataFrame, pd.DataFrame]:
    skema = eks["skema"][["skema_id", "kode"]].rename(columns={"kode": "skema"})
    df = _permohonan_dengan_penilaian(eks).merge(_hasil_final(eks), on=["peserta_id", "sesi_id"], how="inner").merge(skema, on="skema_id", how="left")
    df["lulus"] = (df["keputusan"] == "LULUS").astype(int)
    df["rasio_skor"] = df["skor"] / df["ambang"].replace(0, np.nan)

    def ringkas(nama_kelompok: str, nilai: str, d: pd.DataFrame) -> dict:
        layak = d[d["layak"] == 1]
        tidak = d[d["layak"] == 0]
        catatan = ""
        if len(tidak) <= max(2, 0.05 * len(d)):
            catatan = "Rentang terbatas: hampir semua pemohon layak, korelasi cenderung kecil"
        return {
            "kelompok": nama_kelompok, "nilai_kelompok": nilai, "n": len(d), "n_lulus": int(d["lulus"].sum()),
            "persen_lulus": round(float(d["lulus"].mean() * 100), 1) if len(d) else None,
            "r_skor_nilai_akhir": _bulat(korelasi(d["rasio_skor"], d["nilai_akhir"])),
            "rho_spearman": _bulat(spearman(d["rasio_skor"], d["nilai_akhir"])),
            "auc_skor_lulus": _bulat(auc(d["lulus"], d["rasio_skor"])),
            "persen_lulus_layak": round(float(layak["lulus"].mean() * 100), 1) if len(layak) else None,
            "n_tidak_layak": len(tidak),
            "persen_lulus_tidak_layak": round(float(tidak["lulus"].mean() * 100), 1) if len(tidak) else None,
            "catatan": catatan,
        }

    baris = [ringkas("Semua", "Semua", df)]
    baris += [ringkas("Revisi", r, d) for r, d in df.groupby("revisi")]
    baris += [ringkas("Skema", s, d) for s, d in df.groupby("skema") if len(d) >= 10]
    validitas = pd.DataFrame(baris)

    kriteria = eks["penilaian_awal_kriteria"].merge(df[["permohonan_id", "lulus", "nilai_akhir"]], on="permohonan_id", how="inner")
    baris_k = []
    for (revisi, kunci, label), d in kriteria.groupby(["revisi", "kriteria", "label"]):
        if len(d) < 10:
            continue
        baris_k.append({
            "revisi": revisi, "kriteria": kunci, "label": label, "n": len(d),
            "rata_skor": round(float(d["skor"].mean()), 2), "rata_skor_maks": round(float(d["skor_maks"].mean()), 2),
            "r_dengan_nilai_akhir": _bulat(korelasi(d["skor"], d["nilai_akhir"])),
            "auc_lulus": _bulat(auc(d["lulus"], d["skor"])),
            "bervariasi": int(d["skor"].nunique() > 1),
        })
    return validitas, pd.DataFrame(baris_k, columns=["revisi", "kriteria", "label", "n", "rata_skor", "rata_skor_maks",
                                                      "r_dengan_nilai_akhir", "auc_lulus", "bervariasi"])


def _fitur(df: pd.DataFrame, skema_dikenal: list[str]) -> tuple[np.ndarray, list[str]]:
    kolom, nama = [], []
    kolom.append(df["rasio_skor"].fillna(df["rasio_skor"].median()).to_numpy(float)); nama.append("Skor FR.APL.03 / ambang")
    pend = df["pendidikan"].map(PENDIDIKAN)
    kolom.append(pend.fillna(pend.median() if pend.notna().any() else 5).to_numpy(float)); nama.append("Pendidikan (SD=1 … S3=7)")
    kolom.append(pend.isna().astype(float).to_numpy()); nama.append("Pendidikan tidak diisi")
    usia = df["kelompok_usia"].map(USIA)
    kolom.append(usia.fillna(usia.median() if usia.notna().any() else 2).to_numpy(float)); nama.append("Kelompok usia")
    kolom.append((df["tujuan_asesmen"] == "Sertifikasi Ulang").astype(float).to_numpy()); nama.append("Sertifikasi ulang")
    for s in skema_dikenal:
        kolom.append((df["skema"] == s).astype(float).to_numpy()); nama.append(f"Skema {s}")
    return np.column_stack(kolom), nama


def model_risiko(eks: Ekspor) -> dict[str, pd.DataFrame]:
    skema = eks["skema"][["skema_id", "kode"]].rename(columns={"kode": "skema"})
    peserta = eks["peserta"][["peserta_id", "no_peserta", "pendidikan", "kelompok_usia"] + (["nama"] if eks.dengan_nama else [])]
    dasar = _permohonan_dengan_penilaian(eks).merge(skema, on="skema_id", how="left").merge(peserta, on="peserta_id", how="left")
    dasar["rasio_skor"] = dasar["skor"] / dasar["ambang"].replace(0, np.nan)

    latih = dasar.merge(_hasil_final(eks), on=["peserta_id", "sesi_id"], how="inner")
    latih["tidak_lulus"] = (latih["keputusan"] != "LULUS").astype(int)
    n_pos = int(latih["tidak_lulus"].sum())
    n_neg = len(latih) - n_pos
    info = {"n_latih": len(latih), "n_tidak_lulus": n_pos, "dilatih_pada": pd.Timestamp.now().floor("s")}

    kolom_calon = ["permohonan_id", "peserta_id", "no_peserta"] + (["nama"] if eks.dengan_nama else []) + [
        "skema", "sesi_id", "sesi", "sesi_mulai", "skor", "ambang", "pendidikan", "kelompok_usia", "risiko_tidak_lulus", "kategori_risiko"]
    kolom_faktor = ["fitur", "koefisien_terstandar", "rasio_odds_per_sd", "arah"]

    if len(latih) < MIN_LATIH or n_pos < MIN_KELAS or n_neg < MIN_KELAS:
        info.update({"auc_validasi_silang": None, "status": f"Data belum cukup (butuh ≥ {MIN_LATIH} peserta dan ≥ {MIN_KELAS} per kelas)"})
        return {"mart_model_risiko": pd.DataFrame([info]), "mart_faktor_risiko": pd.DataFrame(columns=kolom_faktor),
                "mart_risiko_peserta": pd.DataFrame(columns=kolom_calon)}

    skema_dikenal = [s for s, n in latih["skema"].value_counts().items() if n >= 10]
    X, nama = _fitur(latih, skema_dikenal)
    y = latih["tidak_lulus"].to_numpy()
    nilai_auc = auc_validasi_silang(X, y, lipatan=5, lam=2.0)
    mu, sd = X.mean(axis=0), X.std(axis=0)
    sd[sd == 0] = 1.0
    beta = logistik_ridge((X - mu) / sd, y, lam=2.0)
    info.update({
        "auc_validasi_silang": round(nilai_auc, 3),
        "status": "Bisa dipakai sebagai indikasi" if nilai_auc >= 0.65 else "Daya prediksi lemah — jangan dipakai untuk keputusan",
    })
    faktor = pd.DataFrame({"fitur": nama, "koefisien_terstandar": np.round(beta[1:], 3), "rasio_odds_per_sd": np.round(np.exp(beta[1:]), 3)})
    faktor["arah"] = np.where(faktor["koefisien_terstandar"] > 0, "Menaikkan risiko", "Menurunkan risiko")

    # Peserta disetujui yang belum diputuskan.
    sudah = _hasil_final(eks)[["peserta_id", "sesi_id"]].assign(_sudah=1)
    calon = dasar[(dasar["status"] == "approved") & dasar["peserta_id"].notna()].merge(sudah, on=["peserta_id", "sesi_id"], how="left")
    calon = calon[calon["_sudah"].isna()].drop(columns="_sudah")
    if not calon.empty:
        Xc, _ = _fitur(calon, skema_dikenal)
        calon["risiko_tidak_lulus"] = np.round(prediksi_logistik(beta, (Xc - mu) / sd), 3)
        calon["kategori_risiko"] = pd.cut(calon["risiko_tidak_lulus"], [-0.01, 0.2, 0.4, 1.0], labels=["Rendah", "Sedang", "Tinggi"]).astype(str)
        sesi = eks["sesi"][["sesi_id", "judul", "mulai"]].rename(columns={"judul": "sesi", "mulai": "sesi_mulai"})
        calon = calon.merge(sesi, on="sesi_id", how="left")
        calon = calon[kolom_calon].sort_values("risiko_tidak_lulus", ascending=False)
    else:
        calon = pd.DataFrame(columns=kolom_calon)
    return {"mart_model_risiko": pd.DataFrame([info]), "mart_faktor_risiko": faktor, "mart_risiko_peserta": calon}


def ramalan_permohonan(eks: Ekspor) -> pd.DataFrame:
    p = eks["permohonan"]
    p = p[p["status"] != "draft"].copy()
    skema = eks["skema"][["skema_id", "kode"]].rename(columns={"kode": "skema"})
    p = p.merge(skema, on="skema_id", how="left")
    p["bulan"] = p["diajukan_pada"].fillna(p["dibuat_pada"]).dt.to_period("M")
    p = p.dropna(subset=["bulan"])
    if p.empty:
        return pd.DataFrame(columns=["bulan", "skema", "jumlah", "jenis", "batas_bawah", "batas_atas"])

    sekarang = pd.Timestamp(eks.dibuat_pada).to_period("M")
    semua_bulan = pd.period_range(p["bulan"].min(), sekarang, freq="M")
    baris = []
    kelompok = [("Semua", p)] + [(s, d) for s, d in p.groupby("skema")]
    for nama, d in kelompok:
        deret = d.groupby("bulan").size().reindex(semua_bulan, fill_value=0)
        for bulan, n in deret.items():
            baris.append({"bulan": bulan, "skema": nama, "jumlah": int(n),
                          "jenis": "Bulan berjalan" if bulan == sekarang else "Aktual", "batas_bawah": None, "batas_atas": None})
        historis = deret[deret.index < sekarang]
        aktif = historis[historis.cumsum() > 0]                  # mulai dari bulan pertama yang ada permohonan
        if len(aktif) < 6 or aktif.sum() < 12:
            continue
        ramalan, galat = holt_teredam(aktif.to_numpy(float), BULAN_RAMALAN)
        for i, (r, g) in enumerate(zip(ramalan, galat), start=1):
            # Langkah 1 = bulan berjalan (perkiraan sebulan penuh), lalu bulan-bulan berikutnya.
            baris.append({"bulan": sekarang + (i - 1), "skema": nama, "jumlah": round(float(r), 1),
                          "jenis": "Perkiraan", "batas_bawah": round(max(0.0, float(r - 1.28 * g)), 1),
                          "batas_atas": round(float(r + 1.28 * g), 1)})
    df = pd.DataFrame(baris)
    df["bulan"] = df["bulan"].dt.to_timestamp()
    return df


def resertifikasi(eks: Ekspor) -> pd.DataFrame:
    hasil = eks["hasil"]
    df = hasil[(hasil["terdaftar"] == 1) & (hasil["keputusan"] == "LULUS") & hasil["sk_terkirim_pada"].notna()
               & hasil["berlaku_sampai"].notna()][["sesi_id", "peserta_id", "berlaku_sampai", "dengan_kan", "sk_terkirim_pada"]]
    kolom_peserta = ["peserta_id", "pemohon_id", "no_peserta", "institusi", "skema_id"] + (["nama"] if eks.dengan_nama else [])
    df = df.merge(eks["peserta"][kolom_peserta], on="peserta_id", how="left")
    skema = eks["skema"][["skema_id", "kode", "judul"]].rename(columns={"kode": "skema", "judul": "skema_judul"})
    df = df.merge(skema, on="skema_id", how="left")

    df = _masa_berlaku(df, pd.Timestamp(eks.dibuat_pada).normalize())

    # Sudah mendaftar ulang: permohonan skema yang sama oleh pemohon yang sama setelah sertifikat terbit.
    ulang = eks["permohonan"][["pemohon_id", "skema_id", "dibuat_pada"]].dropna(subset=["pemohon_id"])
    gabung = df[["peserta_id", "pemohon_id", "skema_id", "sk_terkirim_pada"]].merge(ulang, on=["pemohon_id", "skema_id"], how="inner")
    sudah = set(gabung.loc[gabung["dibuat_pada"] > gabung["sk_terkirim_pada"], "peserta_id"])
    df["sudah_daftar_ulang"] = df["peserta_id"].isin(sudah).astype(int)
    df["no_sertifikat"] = None          # CBT: dikenali lewat No. Peserta; sertifikat lama lewat No. Sertifikat
    df["sumber"] = SUMBER_CBT
    return df.drop(columns=["skema_id", "pemohon_id"]).sort_values("berlaku_sampai")


def _masa_berlaku(df: pd.DataFrame, hari_ini: pd.Timestamp) -> pd.DataFrame:
    df = df.copy()
    df["sisa_hari"] = (df["berlaku_sampai"].dt.normalize() - hari_ini).dt.days
    df["bulan_kedaluwarsa"] = df["berlaku_sampai"].dt.to_period("M").dt.to_timestamp()
    df["kategori"] = pd.cut(df["sisa_hari"], [-10**6, -1, 90, 180, 365, 10**6],
                            labels=["Sudah kedaluwarsa", "≤ 3 bulan", "3–6 bulan", "6–12 bulan", "> 12 bulan"]).astype(str)
    return df


def tambah_sertifikat_lama(mart: pd.DataFrame, eks) -> pd.DataFrame:
    """mart_resertifikasi + sertifikat sistem lama dari arsip (EksporGabungan.sertifikat_lama). Tidak tertaut ke peserta
    atau permohonan, jadi `sudah_daftar_ulang` tidak bisa dideteksi (selalu 0) dan baris dikenali lewat No. Sertifikat."""
    lama = eks.sertifikat_lama().dropna(subset=["berlaku_sampai"])
    if lama.empty:
        return mart
    mart = mart.copy()
    skema = eks["skema"][["skema_id", "kode", "judul"]].rename(columns={"kode": "skema", "judul": "skema_judul"})
    lama = lama.merge(skema, on="skema_id", how="left")
    lama = _masa_berlaku(lama, pd.Timestamp(eks.dibuat_pada).normalize())
    lama = lama.rename(columns={"terbit_pada": "sk_terkirim_pada"}).assign(sudah_daftar_ulang=0, sumber=SUMBER_SERTIFIKAT_LAMA)
    lama = lama.reindex(columns=mart.columns)
    # Kolom yang kosong seluruhnya (no_peserta di sertifikat lama, no_sertifikat di CBT) disamakan tipenya dulu supaya
    # concat tidak bergantung pada aturan dtype kolom kosong pandas (FutureWarning).
    for kolom in mart.columns:
        kosong_lama, kosong_cbt = lama[kolom].isna().all(), mart[kolom].isna().all()
        if kosong_lama or kosong_cbt:
            tipe = mart[kolom].dtype if kosong_lama and not kosong_cbt else lama[kolom].dtype if kosong_cbt and not kosong_lama else object
            sasaran = lama if kosong_lama else mart
            try:
                sasaran[kolom] = sasaran[kolom].astype(tipe)
            except (TypeError, ValueError):
                sasaran[kolom] = sasaran[kolom].astype(object)
    gabung = pd.concat([b for b in (mart, lama) if not b.empty], ignore_index=True)
    return gabung.sort_values("berlaku_sampai", kind="stable").reset_index(drop=True)


def _bulat(x: float, n: int = 3):
    return None if x is None or np.isnan(x) else round(float(x), n)


def jalankan(eks: Ekspor) -> dict[str, pd.DataFrame]:
    validitas, kriteria = validitas_apl03(eks)
    return {
        "mart_validitas_apl03": validitas,
        "mart_validitas_kriteria": kriteria,
        **model_risiko(eks),
        "mart_permohonan_bulanan": ramalan_permohonan(eks),
        "mart_resertifikasi": resertifikasi(eks),
    }
