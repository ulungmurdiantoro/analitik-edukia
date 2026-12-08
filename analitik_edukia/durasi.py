"""Validasi durasi ujian tertulis (PG & Esai): bahan formulir "A. Rekaman Validasi Durasi Ujian Tertulis"
(Paket Tindak Lanjut Observasi KAN — durasi & pengarahan).

Sumber rekaman = log sistem CBT: jam Mulai → diakhiri per ujian (grades.start_time/end_time). Itu jam dinding, jadi waktu
offline ikut terhitung; ujian CBT tidak punya jeda istirahat. Data impor lama (jam seragam satu sesi, lihat
integritas.waktu_ujian) bukan waktu nyata dan tidak dipakai.

Status tiap percobaan (`dipakai` = ikut statistik di dashboard):
- Normal                               selesai sebelum batas waktu.
- Habis waktu                          menit ≥ alokasi − 1. Tetap dipakai, tetapi datanya terpotong: waktu yang
                                       sebenarnya dibutuhkan ≥ alokasi, jadi median/P90 berada di bawah kebutuhan nyata.
- Dipisah: melewati toleransi koneksi  menit > alokasi + toleransi koneksi (koneksi putus / diakhiri belakangan).
- Dipisah: diberi ulang                ujian diberi ulang (ujian:beri-ulang): jam yang tersimpan milik percobaan kedua.
Kasus yang dipisah tidak dibuang — tetap tampil dengan alasannya (formulir: jangan hapus kasus lambat tanpa alasan).
Soal kosong: PG = soal yang dibagikan tanpa pilihan; Esai = soal tanpa jawaban teks. Esai Migas menjawab dengan berkas,
jadi soal kosongnya tidak terdeteksi (dikosongkan).
Nilai (pembanding kualitas jawaban): PG = nilai ujian; Esai = rata-rata skor asesor per jawaban yang sudah dinilai (sama
dengan Total Nilai asesor) — grades.grade esai sesi lama banyak bernilai 0 walau jawabannya sudah dinilai.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .integritas import TOLERANSI_KONEKSI_MENIT, waktu_ujian
from .muat import Ekspor
from .operasional import dimensi_sesi

METODE = {"Pilihan Ganda": "Pilihan ganda", "Essay": "Esai", "Essay Migas": "Esai"}
AWALAN = {"Pilihan ganda": "pg", "Esai": "esai"}

KOLOM_METODE = ["sesi_id", "sesi", "tanggal_sesi", "bulan", "skema", "skema_judul", "paket", "ujian_id", "ujian", "metode",
                "alokasi_menit", "jumlah_soal", "peserta_id", "no_peserta", "mulai", "menit", "status", "dipakai",
                "habis_waktu", "kosong", "nilai"]
KOLOM_PESERTA = ["sesi_id", "sesi", "tanggal_sesi", "bulan", "skema", "skema_judul", "paket", "peserta_id", "no_peserta",
                 "pg_menit", "pg_alokasi", "pg_status", "pg_kosong", "esai_menit", "esai_alokasi", "esai_status",
                 "esai_kosong", "total_efektif", "keterangan"]

KUNCI = ["sesi_id", "ujian_id", "peserta_id"]


def _kosong(eks: Ekspor, w: pd.DataFrame, jumlah_soal: pd.Series) -> pd.Series:
    jpg = eks["jawaban_pg"]
    pg = jpg.assign(kosong=(jpg["pilihan"].fillna(0) == 0).astype(int)).groupby(KUNCI)["kosong"].sum()
    jes = eks["jawaban_esai"]
    terisi = jes[jes["jumlah_kata"].fillna(0) > 0].groupby(KUNCI)["soal_id"].nunique().rename("terisi")

    w = w.merge(pg.rename("kosong_pg").reset_index(), on=KUNCI, how="left").merge(terisi.reset_index(), on=KUNCI, how="left")
    esai = (w["ujian_id"].map(jumlah_soal) - w["terisi"].fillna(0)).clip(lower=0)
    return pd.Series(np.select([w["tipe"] == "Pilihan Ganda", w["tipe"] == "Essay"], [w["kosong_pg"], esai], default=np.nan),
                     index=w.index)


def durasi_metode(eks: Ekspor) -> pd.DataFrame:
    """Satu baris per sesi × peserta × ujian PG/Esai yang dikerjakan (waktu nyata)."""
    w = waktu_ujian(eks)
    w = w[(w["waktu_nyata"] == 1) & w["tipe"].isin(list(METODE))].reset_index(drop=True)

    jumlah_soal = pd.concat([eks["soal_pg"].groupby("ujian_id").size(), eks["soal_esai"].groupby("ujian_id").size()])
    w["metode"] = w["tipe"].map(METODE)
    w["alokasi_menit"] = w["durasi_menit"].where(w["durasi_menit"] > 0)      # 0 = tanpa batas waktu
    w["jumlah_soal"] = w["ujian_id"].map(jumlah_soal)
    w["kosong"] = _kosong(eks, w, jumlah_soal)
    skor = eks["jawaban_esai"].dropna(subset=["skor"]).groupby(KUNCI)["skor"].mean().rename("skor_esai").reset_index()
    w = w.merge(skor, on=KUNCI, how="left")
    w["nilai"] = w["nilai"].where(w["tipe"] == "Pilihan Ganda", w["skor_esai"]).round(2)

    ulang = eks["kerjakan_ulang"][KUNCI].drop_duplicates().assign(diberi_ulang=1)
    w = w.merge(ulang, on=KUNCI, how="left")
    w["status"] = pd.Series(np.select(
        [w["diberi_ulang"] == 1, w["menit"] > w["alokasi_menit"] + TOLERANSI_KONEKSI_MENIT, w["menit"] >= w["alokasi_menit"] - 1],
        ["Dipisah: diberi ulang", "Dipisah: melewati toleransi koneksi", "Habis waktu"],
        default="Normal",
    ), index=w.index, dtype=object)
    w["dipakai"] = (~w["status"].str.startswith("Dipisah")).astype(int)
    w["habis_waktu"] = (w["status"] == "Habis waktu").astype(int)

    sesi = dimensi_sesi(eks)[["sesi_id", "judul", "mulai", "skema", "skema_judul"]].rename(columns={"judul": "sesi", "mulai": "sesi_mulai"})
    sesi["tanggal_sesi"] = sesi["sesi_mulai"].dt.normalize()
    sesi["bulan"] = sesi["sesi_mulai"].dt.strftime("%Y-%m")
    ujian = eks["ujian"][["ujian_id", "judul", "versi_paket"]].rename(columns={"judul": "ujian", "versi_paket": "paket"})
    kolom_peserta = ["peserta_id", "no_peserta"] + (["nama"] if eks.dengan_nama else [])
    w = (w.merge(sesi.drop(columns="sesi_mulai"), on="sesi_id", how="left")
          .merge(ujian, on="ujian_id", how="left")
          .merge(eks["peserta"][kolom_peserta], on="peserta_id", how="left"))
    kolom = KOLOM_METODE + (["nama"] if eks.dengan_nama else [])
    return w.reindex(columns=kolom).sort_values(["sesi_id", "metode", "no_peserta"]).reset_index(drop=True)


def _keterangan(r) -> str:
    bagian = []
    for awalan, label in (("pg", "PG"), ("esai", "Esai")):
        if pd.notna(r[f"{awalan}_kosong"]) and r[f"{awalan}_kosong"] > 0:
            bagian.append(f"{label} kosong {int(r[f'{awalan}_kosong'])}")
        if isinstance(r[f"{awalan}_status"], str) and r[f"{awalan}_status"] != "Normal":
            bagian.append(f"{label} {r[f'{awalan}_status'][0].lower()}{r[f'{awalan}_status'][1:]}")
    if r["tuk_pemantauan"] == "ada":
        bagian.append("Pemantauan TUK: ada temuan")
    if pd.notna(r["tuk_tidak_sesuai"]) and r["tuk_tidak_sesuai"] > 0:
        bagian.append(f"TUK: {int(r['tuk_tidak_sesuai'])} butir tidak sesuai")
    return "; ".join(bagian)


def durasi_peserta(eks: Ekspor, metode: pd.DataFrame) -> pd.DataFrame:
    """Satu baris per sesi × peserta: menit PG, menit Esai, total efektif dan keterangan (tabel 2 formulir)."""
    kunci = ["sesi_id", "peserta_id"]
    tambahan = ["nama"] if eks.dengan_nama else []
    df = metode.drop_duplicates(kunci)[["sesi_id", "sesi", "tanggal_sesi", "bulan", "skema", "skema_judul", "peserta_id",
                                        "no_peserta"] + tambahan]
    paket = {}
    for nama_metode, a in AWALAN.items():
        d = metode[metode["metode"] == nama_metode].sort_values("mulai").drop_duplicates(kunci, keep="last")
        d = d[kunci + ["menit", "alokasi_menit", "status", "kosong", "paket", "dipakai"]].rename(columns={
            "menit": f"{a}_menit", "alokasi_menit": f"{a}_alokasi", "status": f"{a}_status", "kosong": f"{a}_kosong",
            "paket": f"_{a}_paket", "dipakai": f"_{a}_dipakai"})
        df = df.merge(d, on=kunci, how="left")
        paket[a] = df[f"_{a}_paket"]

    sama = paket["pg"].isna() | paket["esai"].isna() | (paket["pg"] == paket["esai"])
    df["paket"] = paket["pg"].fillna(paket["esai"]).where(sama, paket["pg"] + " / " + paket["esai"])
    lengkap = (df["_pg_dipakai"] == 1) & (df["_esai_dipakai"] == 1)
    df["total_efektif"] = (df["pg_menit"] + df["esai_menit"]).where(lengkap).round(1)

    tuk = eks["tuk"].sort_values("diverifikasi_pada").drop_duplicates(kunci, keep="last")
    tuk = tuk[kunci + ["hasil_pemantauan", "jumlah_tidak_sesuai"]].rename(
        columns={"hasil_pemantauan": "tuk_pemantauan", "jumlah_tidak_sesuai": "tuk_tidak_sesuai"})
    df = df.merge(tuk, on=kunci, how="left")
    df["keterangan"] = [_keterangan(r) for _, r in df.iterrows()] if len(df) else pd.Series(dtype=object)
    return df.reindex(columns=KOLOM_PESERTA + tambahan).sort_values(["sesi_id", "no_peserta"]).reset_index(drop=True)


def jalankan(eks: Ekspor) -> dict[str, pd.DataFrame]:
    metode = durasi_metode(eks)
    return {"mart_durasi_metode": metode, "mart_durasi_peserta": durasi_peserta(eks, metode)}
