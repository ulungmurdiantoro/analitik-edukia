"""Mutu soal Pilihan Ganda: teori tes klasik, analisis pengecoh, IRT 2PL dan DIF (bias butir).

Data: jawaban_pg = satu baris per soal yang dibagikan (dibuat saat peserta mulai), pilihan 0 = tidak dijawab
(dihitung salah, seperti nilai aplikasi). Hanya percobaan yang sudah diakhiri (nilai_ujian.selesai terisi) dan
menjawab minimal satu soal yang dianalisis. Semua peserta mendapat semua soal ujiannya (tidak ada subset acak).
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .muat import Ekspor
from .statistik import korelasi, mantel_haenszel, sigmoid

HURUF = {0: "Kosong", 1: "A", 2: "B", 3: "C", 4: "D", 5: "E"}
MIN_PESERTA = 5          # di bawah ini ujian tidak dianalisis
MIN_PESERTA_IRT = 30     # IRT 2PL butuh sampel; dengan prior tetap stabil, tetapi < 100 hanya indikatif
MIN_KELOMPOK_DIF = 20    # minimal peserta per kelompok (L/P) untuk DIF
MIN_PESERTA_KATEGORI = 20  # di bawah ini daya beda per soal terlalu acak untuk dijadikan dasar revisi

KOLOM_UJIAN = ["n_peserta", "n_soal", "rata_rata", "simpangan_baku", "kr20", "sem_persen", "rata_kesukaran", "rata_daya_beda",
               "soal_baik", "soal_tinjau", "soal_revisi", "irt", "keandalan_sampel", "tafsir_kr20", "jumlah_sesi"]
KOLOM_SOAL = ["soal_id", "nomor", "cuplikan", "kunci", "n_peserta", "kesukaran", "daya_beda", "indeks_d", "kelas_daya_beda",
              "proporsi_kosong", "proporsi_ragu", "irt_a", "irt_b", "kategori", "catatan"]
KOLOM_PENGECOH = ["soal_id", "nomor", "opsi", "adalah_kunci", "proporsi", "proporsi_atas", "proporsi_bawah", "indeks_beda", "catatan"]
KOLOM_DIF = ["soal_id", "nomor", "n_l", "n_p", "alpha_mh", "delta_mh", "p_nilai", "kategori_dif", "menguntungkan"]


def _keandalan_sampel(n: int) -> str:
    if n >= 200:
        return "Andal (n ≥ 200)"
    if n >= 100:
        return "Cukup (n 100–199)"
    if n >= MIN_PESERTA_IRT:
        return "Indikatif (n 30–99)"
    return "Sangat terbatas (n < 30)"


def data_percobaan(eks: Ekspor) -> pd.DataFrame:
    """Jawaban PG dari percobaan yang sudah selesai, plus nomor/kunci/jumlah opsi soal."""
    jawaban = eks["jawaban_pg"]
    selesai = eks["nilai_ujian"].dropna(subset=["selesai"])[["sesi_id", "ujian_id", "peserta_id"]]
    jawaban = jawaban.merge(selesai, on=["sesi_id", "ujian_id", "peserta_id"], how="inner")
    dijawab = jawaban.groupby(["sesi_id", "ujian_id", "peserta_id"])["pilihan"].transform(lambda s: (s > 0).sum())
    jawaban = jawaban[dijawab > 0]
    soal = eks["soal_pg"][["soal_id", "nomor", "kunci", "jumlah_opsi", "cuplikan"]]
    return jawaban.merge(soal, on="soal_id", how="inner")


def irt_2pl(X: np.ndarray, titik: int = 21, maks_iter: int = 300, toleransi: float = 1e-4) -> dict:
    """Kalibrasi IRT 2PL, P(benar) = σ(a·θ + d), b = −d/a, dengan EM marginal (kuadratur Gauss–Hermite pada θ ~ N(0,1))
    dan prior lemah a ~ N(1; 0,5²), d ~ N(0; 3²) (estimasi modal Bayes) supaya sampel kecil tidak meledak.
    X: matriks 0/1 (peserta × soal) tanpa nilai kosong. Mengembalikan a, b, theta (EAP), se_theta."""
    X = np.asarray(X, dtype=float)
    n, k = X.shape
    node = np.linspace(-4, 4, titik)
    bobot = np.exp(-0.5 * node**2)
    bobot /= bobot.sum()
    a = np.ones(k)
    d = np.zeros(k)
    p = np.clip(X.mean(axis=0), 0.02, 0.98)
    d = np.log(p / (1 - p))

    for _ in range(maks_iter):
        P = np.clip(sigmoid(np.outer(node, a) + d), 1e-9, 1 - 1e-9)                # titik × soal
        log_l = X @ np.log(P).T + (1 - X) @ np.log(1 - P).T                       # peserta × titik
        log_l += np.log(bobot)
        log_l -= log_l.max(axis=1, keepdims=True)
        post = np.exp(log_l)
        post /= post.sum(axis=1, keepdims=True)
        n_q = post.sum(axis=0)                                                    # titik
        r_q = post.T @ X                                                          # titik × soal

        a_lama, d_lama = a.copy(), d.copy()
        for _ in range(5):                                                       # langkah Newton per soal (vektor)
            P = sigmoid(np.outer(node, a) + d)
            sisa = r_q - n_q[:, None] * P
            w = n_q[:, None] * P * (1 - P)
            ga = (sisa * node[:, None]).sum(axis=0) - (a - 1) / 0.25
            gd = sisa.sum(axis=0) - d / 9.0
            haa = -(w * node[:, None] ** 2).sum(axis=0) - 1 / 0.25
            had = -(w * node[:, None]).sum(axis=0)
            hdd = -w.sum(axis=0) - 1 / 9.0
            det = haa * hdd - had**2
            da = (hdd * ga - had * gd) / det
            dd = (haa * gd - had * ga) / det
            a = np.clip(a - da, 0.05, 5.0)
            d = np.clip(d - dd, -15, 15)
        if max(np.max(np.abs(a - a_lama)), np.max(np.abs(d - d_lama))) < toleransi:
            break

    theta = post @ node
    se_theta = np.sqrt(np.maximum(post @ node**2 - theta**2, 0))
    return {"a": a, "b": -d / a, "theta": theta, "se_theta": se_theta}


def _ebel(d: float) -> str:
    if np.isnan(d):
        return "-"
    if d >= 0.40:
        return "Sangat baik"
    if d >= 0.30:
        return "Baik"
    if d >= 0.20:
        return "Cukup"
    return "Buruk"


def analisis_ujian(df_ujian: pd.DataFrame) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """Analisis satu ujian. df_ujian: baris jawaban satu ujian_id (semua sesi). → (ringkasan, soal, pengecoh)."""
    soal = df_ujian.drop_duplicates("soal_id").sort_values("nomor").set_index("soal_id")
    kunci_peserta = ["sesi_id", "peserta_id"]
    benar = df_ujian.pivot_table(index=kunci_peserta, columns="soal_id", values="benar", aggfunc="max").reindex(columns=soal.index).fillna(0)
    pilihan = df_ujian.pivot_table(index=kunci_peserta, columns="soal_id", values="pilihan", aggfunc="max").reindex(columns=soal.index).fillna(0)
    X = benar.to_numpy(dtype=float)
    C = pilihan.to_numpy(dtype=int)
    n, k = X.shape

    total = X.sum(axis=1)
    p = X.mean(axis=0)
    varians_total = total.var()
    kr20 = (k / (k - 1)) * (1 - (p * (1 - p)).sum() / varians_total) if k > 1 and varians_total > 0 else float("nan")
    r_it = np.array([korelasi(X[:, j], total - X[:, j]) for j in range(k)])

    g = max(1, int(math.ceil(0.27 * n)))
    urut = np.argsort(total, kind="stable")
    bawah, atas = urut[:g], urut[-g:]
    indeks_d = X[atas].mean(axis=0) - X[bawah].mean(axis=0)

    irt = irt_2pl(X) if n >= MIN_PESERTA_IRT and k >= 5 else None

    baris_soal, baris_pengecoh = [], []
    for j, (soal_id, s) in enumerate(soal.iterrows()):
        kunci = int(s["kunci"]) if not pd.isna(s["kunci"]) else 0
        opsi = list(range(1, int(s["jumlah_opsi"] if not pd.isna(s["jumlah_opsi"]) else 5) + 1))
        prop_kunci_atas = float((C[atas, j] == kunci).mean())
        catatan_soal = []
        for o in [0] + opsi:
            prop = float((C[:, j] == o).mean())
            prop_atas = float((C[atas, j] == o).mean())
            prop_bawah = float((C[bawah, j] == o).mean())
            catatan = ""
            if o not in (0, kunci):
                if prop < 0.05:
                    catatan = "Pengecoh tidak berfungsi (< 5% memilih)"
                elif prop_atas > prop_kunci_atas and prop_atas >= 0.10:
                    catatan = "Lebih banyak dipilih kelompok atas daripada kunci — periksa kunci/opsi"
                    catatan_soal.append(f"Pengecoh {HURUF.get(o, o)} menarik kelompok atas")
                elif prop_atas > prop_bawah:
                    catatan = "Dipilih lebih banyak oleh kelompok atas"
            baris_pengecoh.append({
                "soal_id": soal_id, "nomor": int(s["nomor"]), "opsi": HURUF.get(o, str(o)), "adalah_kunci": int(o == kunci),
                "proporsi": round(prop, 4), "proporsi_atas": round(prop_atas, 4), "proporsi_bawah": round(prop_bawah, 4),
                "indeks_beda": round(prop_atas - prop_bawah, 4), "catatan": catatan,
            })

        kosong = float((C[:, j] == 0).mean())
        if p[j] >= 0.90:
            catatan_soal.insert(0, "Terlalu mudah")
        elif p[j] <= 0.20:
            catatan_soal.insert(0, "Terlalu sulit")
        if not np.isnan(r_it[j]):
            if r_it[j] < 0:
                catatan_soal.append("Daya beda negatif — periksa kunci")
            elif r_it[j] < 0.20:
                catatan_soal.append("Daya beda rendah")
        if kosong >= 0.10:
            catatan_soal.append("Banyak dikosongkan")
        perlu_revisi = (not np.isnan(r_it[j]) and r_it[j] < 0) or any("menarik kelompok atas" in c for c in catatan_soal)
        # "Terlalu mudah" wajar di ujian kompetensi (penguasaan): hanya catatan, tidak memicu Tinjau sendirian.
        perlu_tinjau = any(c != "Terlalu mudah" for c in catatan_soal)
        if n < MIN_PESERTA_KATEGORI:
            kategori = "Sampel kecil"
        else:
            kategori = "Revisi" if perlu_revisi else ("Tinjau" if perlu_tinjau else "Baik")

        baris_soal.append({
            "soal_id": soal_id, "nomor": int(s["nomor"]), "cuplikan": s["cuplikan"], "kunci": HURUF.get(kunci, "-"),
            "n_peserta": n, "kesukaran": round(float(p[j]), 4), "daya_beda": round(float(r_it[j]), 4) if not np.isnan(r_it[j]) else np.nan,
            "indeks_d": round(float(indeks_d[j]), 4), "kelas_daya_beda": _ebel(float(indeks_d[j])),
            "proporsi_kosong": round(kosong, 4),
            "proporsi_ragu": round(float(df_ujian.loc[df_ujian["soal_id"] == soal_id, "ragu"].mean()), 4),
            "irt_a": round(float(irt["a"][j]), 3) if irt else np.nan,
            "irt_b": round(float(irt["b"][j]), 3) if irt else np.nan,
            "kategori": kategori, "catatan": "; ".join(catatan_soal),
        })

    soal_df = pd.DataFrame(baris_soal)
    ringkasan = {
        "n_peserta": n, "n_soal": k,
        "rata_rata": round(float(total.mean() / k * 100), 2) if k else None,
        "simpangan_baku": round(float(total.std() / k * 100), 2) if k else None,
        "kr20": round(float(kr20), 4) if not np.isnan(kr20) else None,
        "sem_persen": round(float(total.std() * math.sqrt(max(0.0, 1 - kr20)) / k * 100), 2) if k and not np.isnan(kr20) else None,
        "rata_kesukaran": round(float(p.mean()), 4),
        "rata_daya_beda": round(float(np.nanmean(r_it)), 4) if np.any(~np.isnan(r_it)) else None,
        "soal_baik": int((soal_df["kategori"] == "Baik").sum()),
        "soal_tinjau": int((soal_df["kategori"] == "Tinjau").sum()),
        "soal_revisi": int((soal_df["kategori"] == "Revisi").sum()),
        "irt": "2PL" if irt else "-",
        "keandalan_sampel": _keandalan_sampel(n),
    }
    return ringkasan, soal_df, pd.DataFrame(baris_pengecoh)


def _tafsir_kr20(nilai) -> str:
    if nilai is None or (isinstance(nilai, float) and np.isnan(nilai)):
        return "-"
    if nilai >= 0.90:
        return "Sangat tinggi"
    if nilai >= 0.80:
        return "Baik (layak untuk keputusan sertifikasi)"
    if nilai >= 0.70:
        return "Cukup"
    return "Rendah — skor kurang konsisten"


def dif_jenis_kelamin(df_ujian: pd.DataFrame, peserta: pd.DataFrame) -> pd.DataFrame:
    """DIF Mantel-Haenszel per soal, acuan L vs fokus P, distratifikasi skor total. Kategori ETS:
    A = diabaikan, B = sedang (|Δ| ≥ 1 & p < 0,05), C = besar (|Δ| ≥ 1,5 & p < 0,05) — butir C perlu ditelaah ahli."""
    df = df_ujian.merge(peserta[["peserta_id", "jenis_kelamin"]], on="peserta_id", how="left")
    df = df[df["jenis_kelamin"].isin(["L", "P"])]
    per_peserta = df.groupby(["sesi_id", "peserta_id"]).agg(total=("benar", "sum"), jk=("jenis_kelamin", "first")).reset_index()
    n_l = int((per_peserta["jk"] == "L").sum())
    n_p = int((per_peserta["jk"] == "P").sum())
    if n_l < MIN_KELOMPOK_DIF or n_p < MIN_KELOMPOK_DIF:
        return pd.DataFrame()
    df = df.merge(per_peserta[["sesi_id", "peserta_id", "total"]], on=["sesi_id", "peserta_id"])
    baris = []
    for (soal_id, nomor), d in df.groupby(["soal_id", "nomor"]):
        mh = mantel_haenszel(d["benar"].to_numpy(), (d["jenis_kelamin"] == "P").to_numpy(), d["total"].to_numpy())
        delta, p = mh["delta"], mh["p"]
        if np.isnan(delta):
            kategori, untung = "-", "-"
        else:
            kategori = "C" if abs(delta) >= 1.5 and p < 0.05 else ("B" if abs(delta) >= 1.0 and p < 0.05 else "A")
            untung = "-" if kategori == "A" else ("L" if delta < 0 else "P")
        baris.append({
            "soal_id": soal_id, "nomor": int(nomor), "n_l": n_l, "n_p": n_p,
            "alpha_mh": round(mh["alpha"], 4) if not np.isnan(mh["alpha"]) else None,
            "delta_mh": round(delta, 3) if not np.isnan(delta) else None,
            "p_nilai": round(p, 4) if not np.isnan(p) else None,
            "kategori_dif": kategori, "menguntungkan": untung,
        })
    return pd.DataFrame(baris)


def jalankan(eks: Ekspor) -> dict[str, pd.DataFrame]:
    data = data_percobaan(eks)
    ujian = eks["ujian"]
    skema = eks["skema"][["skema_id", "kode"]].rename(columns={"kode": "skema"})
    ujian = ujian.merge(skema, on="skema_id", how="left")
    peserta = eks["peserta"]

    ringkas, soal, pengecoh, dif = [], [], [], []
    for ujian_id, d in data.groupby("ujian_id"):
        if d[["sesi_id", "peserta_id"]].drop_duplicates().shape[0] < MIN_PESERTA:
            continue
        info = ujian[ujian["ujian_id"] == ujian_id].iloc[0]
        r, s, pc = analisis_ujian(d)
        dasar = {"ujian_id": int(ujian_id), "ujian": info["judul"], "skema": info["skema"], "versi_paket": info["versi_paket"]}
        ringkas.append({**dasar, **r, "tafsir_kr20": _tafsir_kr20(r["kr20"]),
                        "jumlah_sesi": int(d["sesi_id"].nunique())})
        soal.append(s.assign(**dasar))
        pengecoh.append(pc.assign(**dasar))
        dd = dif_jenis_kelamin(d, peserta)
        if not dd.empty:
            dif.append(dd.assign(**dasar))

    def gabung(bagian: list[pd.DataFrame], kolom: list[str]) -> pd.DataFrame:
        """Gabung per ujian; kolom selalu lengkap walau kosong (chart Superset merujuk nama kolom)."""
        bagian = [b for b in bagian if not b.empty]
        if not bagian:
            return pd.DataFrame(columns=kolom)
        df = pd.concat(bagian, ignore_index=True)
        return df[kolom + [c for c in df.columns if c not in kolom]]

    awal = ["ujian_id", "ujian", "skema", "versi_paket"]
    return {
        "mart_ujian_pg": gabung([pd.DataFrame([r]) for r in ringkas], awal + KOLOM_UJIAN),
        "mart_soal_pg": gabung(soal, awal + KOLOM_SOAL),
        "mart_pengecoh_pg": gabung(pengecoh, awal + KOLOM_PENGECOH),
        "mart_dif_pg": gabung(dif, awal + KOLOM_DIF),
    }
