"""Indikasi kecurangan untuk DITINJAU manusia — bukan bukti. Setiap tanda perlu dicek dengan konteks (pengawas,
verifikasi TUK, rekaman) sebelum tindakan apa pun.

1. Kemiripan jawaban PG: pasangan peserta di sesi & ujian yang sama dengan jawaban SALAH yang identik lebih banyak
   dari kebetulan. Peluang dua peserta memilih pengecoh yang sama di soal i = Σ_k π_ik² (π = sebaran pengecoh di
   antara jawaban salah ujian itu); jumlah kecocokan ~ Poisson-binomial → nilai p tepat, lalu koreksi Bonferroni
   per sesi (banyak pasangan diuji sekaligus).
2. Kemiripan esai: perkiraan Jaccard shingle 3 kata dari sidik MinHash (teks jawaban tidak pernah keluar dari aplikasi);
   juga kemiripan jawaban dengan kunci (kemungkinan kunci bocor).
3. Waktu: selesai jauh lebih cepat dari rekan seujian tetapi nilainya tinggi.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .muat import Ekspor
from .psikometri import data_percobaan
from .statistik import poisson_binomial_sf

MIN_KATA_ESAI = 15        # jawaban lebih pendek mudah mirip secara alami
AMBANG_ESAI = 0.40        # Jaccard shingle 3 kata ≥ 0,4 sudah jarang terjadi tanpa saling menyalin
MIN_IDENTIK_PG = 4


def _kategori_pg(p_bonf: float, p: float) -> str:
    """p_bonferroni sudah memperhitungkan banyaknya pasangan di sesi itu (sesi besar = lebih banyak kebetulan)."""
    if p_bonf < 0.01:
        return "Sangat mencurigakan"
    if p_bonf < 0.05 or p < 0.001:
        return "Perlu ditinjau"
    return "Lemah"


def kemiripan_pg(data: pd.DataFrame) -> pd.DataFrame:
    """data: hasil psikometri.data_percobaan (jawaban percobaan selesai + kunci)."""
    salah = data[(data["pilihan"] > 0) & (data["benar"] == 0)]
    # q_i = peluang dua jawaban salah independen sama, dari sebaran pengecoh seluruh peserta ujian itu.
    sebaran = salah.groupby(["soal_id", "pilihan"]).size()
    q = (sebaran / sebaran.groupby(level=0).transform("sum")).pow(2).groupby(level=0).sum()

    baris = []
    for (sesi_id, ujian_id), d in data.groupby(["sesi_id", "ujian_id"]):
        soal = np.sort(d["soal_id"].unique())
        pil = d.pivot_table(index="peserta_id", columns="soal_id", values="pilihan", aggfunc="max").reindex(columns=soal).fillna(0).to_numpy(int)
        bnr = d.pivot_table(index="peserta_id", columns="soal_id", values="benar", aggfunc="max").reindex(columns=soal).fillna(0).to_numpy(int)
        peserta = d.pivot_table(index="peserta_id", columns="soal_id", values="pilihan", aggfunc="max").index.to_numpy()
        n = len(peserta)
        if n < 3:
            continue
        W = np.where((pil > 0) & (bnr == 0), pil, 0)                          # pengecoh yang dipilih, 0 = benar/kosong
        qv = q.reindex(soal).fillna(1.0).to_numpy()
        nilai = bnr.mean(axis=1) * 100
        jumlah_pasangan = n * (n - 1) // 2
        for i in range(n - 1):
            sama_salah = (W[i] > 0) & (W[i + 1 :] > 0)                         # (n−i−1) × soal
            identik = sama_salah & (W[i] == W[i + 1 :])
            obs = identik.sum(axis=1)
            mu = sama_salah @ qv
            var = sama_salah @ (qv * (1 - qv))
            z = np.where(var > 0, (obs - mu - 0.5) / np.sqrt(np.maximum(var, 1e-12)), 0.0)
            for jj in np.flatnonzero((obs >= MIN_IDENTIK_PG) & (z > 2.0)):
                j = i + 1 + jj
                p = poisson_binomial_sf(qv[sama_salah[jj]], int(obs[jj]))
                if p >= 0.01:
                    continue
                p_bonf = min(1.0, p * jumlah_pasangan)
                baris.append({
                    "sesi_id": int(sesi_id), "ujian_id": int(ujian_id),
                    "peserta_a": int(peserta[i]), "peserta_b": int(peserta[j]),
                    "salah_bersama": int(sama_salah[jj].sum()), "salah_identik": int(obs[jj]),
                    "harapan_kebetulan": round(float(mu[jj]), 2),
                    "p_nilai": p, "p_bonferroni": p_bonf,
                    "nilai_a": round(float(nilai[i]), 1), "nilai_b": round(float(nilai[j]), 1),
                    "peserta_di_sesi": n, "kategori": _kategori_pg(p_bonf, p),
                })
    return pd.DataFrame(baris, columns=[
        "sesi_id", "ujian_id", "peserta_a", "peserta_b", "salah_bersama", "salah_identik", "harapan_kebetulan",
        "p_nilai", "p_bonferroni", "nilai_a", "nilai_b", "peserta_di_sesi", "kategori",
    ])


def _matriks_sidik(sidik: pd.Series) -> np.ndarray:
    return np.vstack([np.frombuffer(bytes.fromhex(s), dtype=">u4") for s in sidik])


def _kategori_esai(sim: float) -> str:
    if sim >= 0.8:
        return "Hampir identik"
    if sim >= 0.6:
        return "Sangat mirip"
    return "Mirip"


def kemiripan_esai(eks: Ekspor) -> tuple[pd.DataFrame, pd.DataFrame]:
    jawaban = eks["jawaban_esai"]
    jawaban = jawaban[jawaban["sidik"].notna() & (jawaban["jumlah_kata"] >= MIN_KATA_ESAI)]
    soal = eks["soal_esai"].set_index("soal_id")

    pasangan, kunci = [], []
    for soal_id, d in jawaban.groupby("soal_id"):
        d = d.reset_index(drop=True)
        S = _matriks_sidik(d["sidik"])
        info = soal.loc[soal_id] if soal_id in soal.index else None
        if info is not None and isinstance(info["kunci_sidik"], str) and info["kunci_jumlah_kata"] >= MIN_KATA_ESAI:
            K = np.frombuffer(bytes.fromhex(info["kunci_sidik"]), dtype=">u4")
            sim_kunci = (S == K).mean(axis=1)
            for i in np.flatnonzero(sim_kunci >= AMBANG_ESAI):
                kunci.append({
                    "soal_id": int(soal_id), "ujian_id": int(d.at[i, "ujian_id"]), "nomor": int(info["nomor"]),
                    "sesi_id": int(d.at[i, "sesi_id"]), "peserta_id": int(d.at[i, "peserta_id"]),
                    "kemiripan_dengan_kunci": round(float(sim_kunci[i]), 3), "jumlah_kata": int(d.at[i, "jumlah_kata"]),
                    "skor": d.at[i, "skor"], "kategori": _kategori_esai(float(sim_kunci[i])),
                })
        if len(d) < 2:
            continue
        for i in range(len(d) - 1):
            sim = (S[i + 1 :] == S[i]).mean(axis=1)
            for jj in np.flatnonzero(sim >= AMBANG_ESAI):
                j = i + 1 + jj
                pasangan.append({
                    "soal_id": int(soal_id), "ujian_id": int(d.at[i, "ujian_id"]),
                    "nomor": int(info["nomor"]) if info is not None else None,
                    "sesi_a": int(d.at[i, "sesi_id"]), "peserta_a": int(d.at[i, "peserta_id"]),
                    "sesi_b": int(d.at[j, "sesi_id"]), "peserta_b": int(d.at[j, "peserta_id"]),
                    "sesi_sama": int(d.at[i, "sesi_id"] == d.at[j, "sesi_id"]),
                    "kemiripan": round(float(sim[jj]), 3),
                    "jumlah_kata_a": int(d.at[i, "jumlah_kata"]), "jumlah_kata_b": int(d.at[j, "jumlah_kata"]),
                    "skor_a": d.at[i, "skor"], "skor_b": d.at[j, "skor"],
                    "kategori": _kategori_esai(float(sim[jj])),
                })
    kolom_p = ["soal_id", "ujian_id", "nomor", "sesi_a", "peserta_a", "sesi_b", "peserta_b", "sesi_sama", "kemiripan",
               "jumlah_kata_a", "jumlah_kata_b", "skor_a", "skor_b", "kategori"]
    kolom_k = ["soal_id", "ujian_id", "nomor", "sesi_id", "peserta_id", "kemiripan_dengan_kunci", "jumlah_kata", "skor", "kategori"]
    return pd.DataFrame(pasangan, columns=kolom_p), pd.DataFrame(kunci, columns=kolom_k)


# config lsp.toleransi_koneksi_menit di aplikasi CBT (bawaan 30; tidak ikut ekspor): batas jam dinding ujian PG/Esai
# = mulai + durasi + toleransi.
TOLERANSI_KONEKSI_MENIT = 30


def waktu_ujian(eks: Ekspor) -> pd.DataFrame:
    """Lama pengerjaan PG/Esai per peserta, dibanding median ujian yang sama."""
    nilai = eks["nilai_ujian"].dropna(subset=["mulai", "selesai"])
    ujian = eks["ujian"][["ujian_id", "tipe", "durasi_menit"]]
    df = nilai.merge(ujian, on="ujian_id", how="left")
    df["menit"] = ((df["selesai"] - df["mulai"]).dt.total_seconds() / 60).round(1)
    df = df[df["menit"] >= 0].copy()

    # Nilai hasil impor (sesi lama): semua peserta sesi punya jam mulai & selesai yang persis sama — bukan waktu nyata.
    kelompok = df.groupby(["sesi_id", "ujian_id"])
    seragam = (kelompok["mulai"].transform("nunique") == 1) & (kelompok["selesai"].transform("nunique") == 1) \
        & (kelompok["peserta_id"].transform("count") >= 3)
    df["waktu_nyata"] = (~seragam).astype(int)

    nyata = df["waktu_nyata"] == 1
    df["median_menit_ujian"] = df[nyata].groupby("ujian_id")["menit"].transform("median")
    df["rasio_median"] = (df["menit"] / df["median_menit_ujian"].replace(0, np.nan)).round(3)
    df["persentil_nilai"] = df[nyata].groupby("ujian_id")["nilai"].rank(pct=True).round(3)
    n_ujian = df[nyata].groupby("ujian_id")["peserta_id"].transform("count").reindex(df.index).fillna(0)

    catatan = np.full(len(df), "", dtype=object)
    catatan[(~nyata).to_numpy()] = "Waktu tidak tercatat per peserta (data impor)"
    cepat_tinggi = nyata & (df["rasio_median"] <= 0.35) & (df["persentil_nilai"] >= 0.8) & (df["tipe"] == "Pilihan Ganda") & (n_ujian >= 5)
    catatan[cepat_tinggi.to_numpy()] = "Sangat cepat dengan nilai tinggi"
    melewati = nyata & (df["menit"] > df["durasi_menit"] + TOLERANSI_KONEKSI_MENIT)
    catatan[(melewati & (catatan == "")).to_numpy()] = "Melewati durasi + toleransi koneksi (cek kendala/ujian ulang)"
    df["catatan"] = catatan
    return df[["sesi_id", "ujian_id", "peserta_id", "tipe", "mulai", "menit", "durasi_menit", "median_menit_ujian",
               "rasio_median", "nilai", "persentil_nilai", "waktu_nyata", "catatan"]]


def jalankan(eks: Ekspor) -> dict[str, pd.DataFrame]:
    peserta = eks["peserta"][["peserta_id", "no_peserta"] + (["nama"] if eks.dengan_nama else [])]
    ujian = eks["ujian"][["ujian_id", "judul"]].rename(columns={"judul": "ujian"})
    sesi = eks["sesi"][["sesi_id", "judul"]].rename(columns={"judul": "sesi"})

    def beri_nomor(df: pd.DataFrame, kolom: str, akhiran: str) -> pd.DataFrame:
        p = peserta.rename(columns={"peserta_id": kolom, "no_peserta": f"no_peserta{akhiran}", "nama": f"nama{akhiran}"})
        return df.merge(p, on=kolom, how="left")

    pg = kemiripan_pg(data_percobaan(eks))
    pg = beri_nomor(beri_nomor(pg, "peserta_a", "_a"), "peserta_b", "_b").merge(ujian, on="ujian_id", how="left").merge(sesi, on="sesi_id", how="left")
    esai, kunci = kemiripan_esai(eks)
    esai = beri_nomor(beri_nomor(esai, "peserta_a", "_a"), "peserta_b", "_b").merge(ujian, on="ujian_id", how="left")
    kunci = beri_nomor(kunci, "peserta_id", "").merge(ujian, on="ujian_id", how="left").merge(sesi, on="sesi_id", how="left")
    waktu = beri_nomor(waktu_ujian(eks), "peserta_id", "").merge(ujian, on="ujian_id", how="left").merge(sesi, on="sesi_id", how="left")
    return {
        "mart_kemiripan_pg": pg.sort_values("p_nilai") if not pg.empty else pg,
        "mart_kemiripan_esai": esai.sort_values("kemiripan", ascending=False) if not esai.empty else esai,
        "mart_esai_mirip_kunci": kunci.sort_values("kemiripan_dengan_kunci", ascending=False) if not kunci.empty else kunci,
        "mart_waktu_ujian": waktu,
    }
