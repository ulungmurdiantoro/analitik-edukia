"""Fakta operasional: satu baris per peserta per sesi (tahap, nilai, keputusan), waktu proses per tahap, snapshot."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .muat import Ekspor

TAHAP_URUT = ["Belum dinilai", "Dinilai", "Diverifikasi PK", "Diverifikasi MS", "Final", "Dokumen terkirim"]


def dimensi_peserta(eks: Ekspor) -> pd.DataFrame:
    """peserta + kode/judul skema; kolom nama hanya bila ekspor --dengan-nama."""
    peserta = eks["peserta"]
    skema = eks["skema"][["skema_id", "kode", "judul"]].rename(columns={"kode": "skema", "judul": "skema_judul"})
    return peserta.merge(skema, on="skema_id", how="left")


def dimensi_sesi(eks: Ekspor) -> pd.DataFrame:
    sesi = eks["sesi"]
    skema = eks["skema"][["skema_id", "kode", "judul"]].rename(columns={"kode": "skema", "judul": "skema_judul"})
    sesi = sesi.merge(skema, on="skema_id", how="left")
    sesi["bulan_sesi"] = sesi["mulai"].dt.to_period("M").dt.to_timestamp()
    return sesi


def fakta_hasil(eks: Ekspor) -> pd.DataFrame:
    """Peserta terdaftar (exam_groups, akun aktif) kiri-gabung hasil — sama dengan baris Rekap Hasil aplikasi."""
    terdaftar = eks["peserta_sesi"]
    hasil = eks["hasil"]
    hasil = hasil[hasil["terdaftar"] == 1].drop(columns=["terdaftar"])
    df = terdaftar.merge(hasil, on=["sesi_id", "peserta_id"], how="left")

    sesi = dimensi_sesi(eks)[["sesi_id", "judul", "mulai", "selesai", "bulan_sesi", "kode_batch", "skema", "skema_judul", "dilacak", "nilai_lulus"]]
    sesi = sesi.rename(columns={"judul": "sesi", "mulai": "sesi_mulai", "selesai": "sesi_selesai"})
    kolom_peserta = ["peserta_id", "no_peserta", "institusi", "jenis_kelamin", "pendidikan", "kelompok_usia"]
    if eks.dengan_nama:
        kolom_peserta.append("nama")
    df = df.merge(sesi, on="sesi_id", how="left").merge(eks["peserta"][kolom_peserta], on="peserta_id", how="left")

    df["tahap"] = np.select(
        [
            df["dokumen_tuntas"] == 1,
            df["final"] == 1,
            df["ms_verifikasi_pada"].notna(),
            df["pk_verifikasi_pada"].notna(),
            df["keputusan"].notna(),
        ],
        TAHAP_URUT[:0:-1],
        default=TAHAP_URUT[0],
    )
    df["tahap_urut"] = df["tahap"].map({t: i for i, t in enumerate(TAHAP_URUT)})
    df["lulus"] = (df["keputusan"] == "LULUS").astype(int)
    df["sudah_diputuskan"] = df["keputusan"].notna().astype(int)
    for kolom in ["final", "dokumen_tuntas", "punya_sertifikat", "dengan_kan", "fr_ak_14_ditandatangani"]:
        df[kolom] = df[kolom].fillna(0).astype(int)
    return df


def waktu_proses(eks: Ekspor, fakta: pd.DataFrame) -> pd.DataFrame:
    """Lama tiap tahap (hari) per peserta: diajukan → disetujui → ujian → Final → dokumen terkirim.
    Nilai negatif/janggal (data lama, sesi dipindah) dikosongkan."""
    permohonan = eks["permohonan"]
    permohonan = permohonan[permohonan["peserta_id"].notna()]
    permohonan = permohonan.sort_values("permohonan_id").drop_duplicates(["peserta_id", "sesi_id"], keep="last")

    nilai = eks["nilai_ujian"]
    ujian = (
        nilai.dropna(subset=["mulai"])
        .groupby(["sesi_id", "peserta_id"])
        .agg(ujian_mulai=("mulai", "min"), ujian_selesai=("selesai", "max"))
        .reset_index()
    )

    df = fakta[["sesi_id", "peserta_id", "no_peserta", "skema", "sesi", "bulan_sesi", "dilacak", "keputusan",
                "final_pada", "sk_terkirim_pada", "sp_terkirim_pada", "dokumen_tuntas"]]
    df = df.merge(permohonan[["peserta_id", "sesi_id", "diajukan_pada", "disetujui_pada"]], on=["peserta_id", "sesi_id"], how="left")
    df = df.merge(ujian, on=["sesi_id", "peserta_id"], how="left")
    df["dokumen_terkirim_pada"] = df["sk_terkirim_pada"].where(df["keputusan"] == "LULUS", df["sp_terkirim_pada"])
    df.loc[df["dokumen_tuntas"] != 1, "dokumen_terkirim_pada"] = pd.NaT

    def hari(akhir: str, awal: str) -> pd.Series:
        d = (df[akhir] - df[awal]).dt.total_seconds() / 86400.0
        return d.where(d >= 0).round(2)

    df["hari_menunggu_persetujuan"] = hari("disetujui_pada", "diajukan_pada")
    df["hari_ke_ujian"] = hari("ujian_mulai", "disetujui_pada")
    df["hari_ujian_sampai_final"] = hari("final_pada", "ujian_selesai")
    df["hari_final_sampai_dokumen"] = hari("dokumen_terkirim_pada", "final_pada")
    df["hari_total"] = hari("dokumen_terkirim_pada", "diajukan_pada")
    return df.drop(columns=["sk_terkirim_pada", "sp_terkirim_pada"])


def snapshot(eks: Ekspor, fakta: pd.DataFrame) -> dict[str, pd.DataFrame]:
    snap_hasil = fakta[["sesi_id", "peserta_id", "skema", "tahap", "keputusan", "nilai_akhir", "final", "dokumen_tuntas"]].copy()
    snap_permohonan = eks["permohonan"][["permohonan_id", "skema_id", "sesi_id", "status", "materai_status"]].copy()
    return {"snap_hasil": snap_hasil, "snap_permohonan": snap_permohonan}


def jalankan(eks: Ekspor) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    fakta = fakta_hasil(eks)
    mart = {
        "fakta_hasil": fakta,
        "mart_waktu_proses": waktu_proses(eks, fakta),
        "dim_sesi": dimensi_sesi(eks),
    }
    return mart, snapshot(eks, fakta)
