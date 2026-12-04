"""Keadilan & beban penilaian asesor.

Kecenderungan keras/lunak (efek keparahan): di setiap ujian esai / skema wawancara / skema praktik, nilai komponen
peserta diregresikan pada nilai PG peserta yang sama (PG dinilai mesin, jadi netral terhadap asesor). Sisa yang
distandarkan = seberapa jauh nilai yang diberi asesor di atas (+) atau di bawah (−) perkiraan. Efek asesor = rata-rata
sisa peserta yang dinilainya. Ini indikasi, bukan vonis: asesor yang kebetulan mendapat peserta lebih kuat di lisan
akan tampak "lunak". Kesepakatan antar-asesor (ICC/Kappa) butuh penilaian ganda — belum ada datanya.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .muat import Ekspor

MIN_KELOMPOK = 10     # peserta per ujian/skema untuk regresi
MIN_ASESOR = 5        # peserta per asesor untuk diberi kategori


def _nilai_komponen(eks: Ekspor) -> pd.DataFrame:
    """Baris per (sesi, peserta, komponen): nilai, asesor, kelompok pembanding, nilai PG peserta di sesi itu."""
    sesi = eks["sesi"][["sesi_id", "skema_id", "ujian_pg_id", "ujian_esai_id"]]
    nilai = eks["nilai_ujian"].dropna(subset=["selesai"])
    pg = sesi.merge(nilai, left_on=["sesi_id", "ujian_pg_id"], right_on=["sesi_id", "ujian_id"])[["sesi_id", "peserta_id", "nilai"]]
    pg = pg.rename(columns={"nilai": "nilai_pg"})
    selesai_esai = sesi.merge(nilai, left_on=["sesi_id", "ujian_esai_id"], right_on=["sesi_id", "ujian_id"])[["sesi_id", "peserta_id", "selesai"]]

    esai = eks["jawaban_esai"].dropna(subset=["skor"])
    esai = esai.merge(selesai_esai, on=["sesi_id", "peserta_id"], how="left")
    esai["jam_menilai"] = (esai["dinilai_pada"] - esai["selesai"]).dt.total_seconds() / 3600
    per_esai = esai.groupby(["sesi_id", "peserta_id", "ujian_id"]).agg(
        nilai=("skor", "mean"),
        asesor_id=("asesor_id", lambda s: s.mode().iloc[0] if s.notna().any() else pd.NA),
        jam_menilai=("jam_menilai", "median"),
    ).reset_index()
    per_esai["komponen"] = "Esai"
    per_esai["kelompok"] = "ujian-" + per_esai["ujian_id"].astype(str)

    wawancara = eks["wawancara"].dropna(subset=["total"]).rename(columns={"total": "nilai"})
    wawancara["komponen"] = "Wawancara"

    praktik = eks["praktik"].dropna(subset=["skor"]).rename(columns={"skor": "nilai"})
    praktik["komponen"] = "Praktik"

    lain = pd.concat([wawancara, praktik], ignore_index=True)
    lain = lain.merge(sesi[["sesi_id", "skema_id"]], on="sesi_id", how="left")
    lain["kelompok"] = lain["komponen"] + "-skema-" + lain["skema_id"].astype(str)
    lain["jam_menilai"] = np.nan

    df = pd.concat([per_esai[["sesi_id", "peserta_id", "komponen", "kelompok", "nilai", "asesor_id", "jam_menilai"]],
                    lain[["sesi_id", "peserta_id", "komponen", "kelompok", "nilai", "asesor_id", "jam_menilai"]]], ignore_index=True)
    df = df.merge(pg, on=["sesi_id", "peserta_id"], how="left")
    return df.merge(sesi[["sesi_id", "skema_id"]], on="sesi_id", how="left")


def _sisa_terstandar(df: pd.DataFrame) -> pd.Series:
    """Sisa regresi nilai ~ nilai_pg per kelompok, dibagi simpangan baku sisa."""
    hasil = pd.Series(np.nan, index=df.index)
    for _, d in df.dropna(subset=["nilai", "nilai_pg"]).groupby("kelompok"):
        if len(d) < MIN_KELOMPOK or d["nilai_pg"].std() == 0:
            continue
        x, y = d["nilai_pg"].to_numpy(float), d["nilai"].to_numpy(float)
        kemiringan, intersep = np.polyfit(x, y, 1)
        sisa = y - (intersep + kemiringan * x)
        sd = sisa.std(ddof=2) if len(d) > 2 else 0
        if sd > 0:
            hasil.loc[d.index] = sisa / sd
    return hasil


def _kategori(efek: float, t: float, n: int) -> str:
    if n < MIN_ASESOR or np.isnan(efek):
        return "Data belum cukup"
    if efek >= 0.5 and t >= 2:
        return "Cenderung lunak"
    if efek <= -0.5 and t <= -2:
        return "Cenderung keras"
    return "Sejalan"


def kalibrasi(eks: Ekspor) -> pd.DataFrame:
    df = _nilai_komponen(eks)
    df = df[df["asesor_id"].notna()].copy()
    df["sisa"] = _sisa_terstandar(df)
    skema = eks["skema"][["skema_id", "kode"]].rename(columns={"kode": "skema"})
    df = df.merge(skema, on="skema_id", how="left")
    staf = eks["staf"][["staf_id", "nama"]].rename(columns={"staf_id": "asesor_id", "nama": "asesor"})

    baris = []
    for kunci, d in list(df.groupby(["asesor_id", "komponen"])) + list(df.groupby(["asesor_id", "komponen", "skema"])):
        asesor_id, komponen = kunci[0], kunci[1]
        s = d["sisa"].dropna()
        n = len(s)
        efek = float(s.mean()) if n else float("nan")
        se = float(s.std(ddof=1) / np.sqrt(n)) if n >= 2 else float("nan")
        t = efek / se if se and not np.isnan(se) and se > 0 else float("nan")
        baris.append({
            "asesor_id": int(asesor_id), "komponen": komponen, "skema": kunci[2] if len(kunci) == 3 else "Semua",
            "n_peserta": int(len(d)), "jumlah_sesi": int(d["sesi_id"].nunique()),
            "rata_rata": round(float(d["nilai"].mean()), 2), "simpangan_baku": round(float(d["nilai"].std()), 2) if len(d) > 1 else None,
            "persen_nol": round(float((d["nilai"] == 0).mean() * 100), 1),
            "persen_90_ke_atas": round(float((d["nilai"] >= 90).mean() * 100), 1),
            "n_dibandingkan": n, "efek_keparahan": round(efek, 3) if n else None,
            "galat_baku": round(se, 3) if not np.isnan(se) else None, "t": round(t, 2) if not np.isnan(t) else None,
            "kategori": _kategori(efek, t if not np.isnan(t) else 0.0, n),
            "median_jam_menilai": round(float(d["jam_menilai"].median()), 1) if d["jam_menilai"].notna().any() else None,
        })
    hasil = pd.DataFrame(baris, columns=[
        "asesor_id", "komponen", "skema", "n_peserta", "jumlah_sesi", "rata_rata", "simpangan_baku", "persen_nol",
        "persen_90_ke_atas", "n_dibandingkan", "efek_keparahan", "galat_baku", "t", "kategori", "median_jam_menilai",
    ])
    return staf.merge(hasil, on="asesor_id", how="right")


def beban(eks: Ekspor) -> pd.DataFrame:
    tugas = eks["penugasan_asesor"].merge(eks["sesi"][["sesi_id", "mulai", "skema_id"]], on="sesi_id", how="left")
    tugas["bulan"] = tugas["mulai"].dt.to_period("M").dt.to_timestamp()
    df = tugas.groupby(["asesor_id", "bulan"]).agg(jumlah_peserta=("peserta_id", "nunique"), jumlah_sesi=("sesi_id", "nunique")).reset_index()
    staf = eks["staf"][["staf_id", "nama"]].rename(columns={"staf_id": "asesor_id", "nama": "asesor"})
    return staf.merge(df, on="asesor_id", how="right")


def jalankan(eks: Ekspor) -> dict[str, pd.DataFrame]:
    return {"mart_asesor": kalibrasi(eks), "mart_asesor_beban": beban(eks)}
