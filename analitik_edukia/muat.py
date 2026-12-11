"""Membaca folder hasil `php artisan analitik:ekspor` (CSV + manifest.json)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from . import kontrak
from .kontrak import MINHASH_VERSI, VERSI_FORMAT

# Kolom yang dibaca sebagai teks apa adanya (kode batch "002", No. Peserta, sidik hex, dst.).
KOLOM_TEKS = {
    "judul", "kode", "kode_skema", "kode_batch", "no_peserta", "institusi", "jenis_kelamin", "pendidikan",
    "kelompok_usia", "nama", "peran", "tipe", "versi_paket", "cuplikan", "keputusan", "status", "tujuan_asesmen",
    "konteks_asesmen", "rekomendasi_asesor", "materai_status", "revisi", "kriteria", "label", "lokasi",
    "kesimpulan_awal", "kesimpulan_ulang", "kesimpulan_akhir", "hasil_pemantauan", "sidik", "kunci_sidik",
    "no_sertifikat",
}
KOLOM_WAKTU_LAIN = {"mulai", "selesai", "berlaku_sampai"}


class EksporTidakValid(RuntimeError):
    pass


def _jenis(kolom: str) -> str:
    if kolom in KOLOM_TEKS:
        return "teks"
    if kolom.endswith("_pada") or kolom in KOLOM_WAKTU_LAIN:
        return "waktu"
    if kolom.endswith("_id"):
        return "id"
    return "angka"


class Ekspor:
    """Akses tabel ekspor sebagai DataFrame bertipe: ekspor["hasil"], ekspor.manifest, ekspor.dibuat_pada."""

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        manifest = self.folder / "manifest.json"
        if not manifest.exists():
            raise EksporTidakValid(
                f"{manifest} tidak ada — ekspor belum selesai atau folder salah (jalankan php artisan analitik:ekspor)."
            )
        self.manifest = json.loads(manifest.read_text(encoding="utf-8"))
        if self.manifest.get("versi_format") != VERSI_FORMAT:
            raise EksporTidakValid(
                f"Versi format ekspor {self.manifest.get('versi_format')} tidak didukung (diharapkan {VERSI_FORMAT})."
            )
        if self.manifest.get("minhash_versi") != MINHASH_VERSI:
            raise EksporTidakValid("Versi MinHash berbeda — sidik esai tidak bisa dibandingkan.")
        masalah = kontrak.selisih(self._kolom_ekspor())
        if masalah:
            raise EksporTidakValid(
                "Ekspor tidak cocok dengan pengolah ini: " + "; ".join(masalah) + ". Samakan versi pengolah dengan "
                "aplikasi CBT (kolom ekspor diubah tanpa menaikkan VERSI_FORMAT?)."
            )
        self.dibuat_pada = pd.Timestamp(self.manifest["dibuat_pada"])
        self.dengan_nama = bool(self.manifest.get("dengan_nama"))
        self._cache: dict[str, pd.DataFrame] = {}

    def _kolom_ekspor(self) -> dict[str, list[str]]:
        """Kolom per file dari manifest; ekspor lama tanpa daftar kolom → baca baris judul CSV."""
        if isinstance(self.manifest.get("kolom"), dict):
            return self.manifest["kolom"]
        kolom = {}
        for f in self.folder.glob("*.csv"):
            with f.open(encoding="utf-8") as h:
                kolom[f.stem] = h.readline().strip().split(",")
        return kolom

    def __getitem__(self, nama: str) -> pd.DataFrame:
        if nama not in self._cache:
            self._cache[nama] = baca_csv(self.folder / f"{nama}.csv")
        return self._cache[nama].copy()

    def __contains__(self, nama: str) -> bool:
        return (self.folder / f"{nama}.csv").exists()


SUMBER_CBT = "CBT"
SUMBER_ARSIP = "Arsip (sistem lama)"
SUMBER_CAMPURAN = "CBT + arsip"
SUMBER_SERTIFIKAT_LAMA = "Sertifikat lama (2024–2025)"

# Berkas tambahan arsip (analitik:ekspor-arsip --sertifikat); arsip lama tanpa berkas ini = kosong.
KOLOM_SERTIFIKAT_LAMA = ["sertifikat_id", "no_sertifikat", "skema_id", "batch", "terbit_pada", "berlaku_sampai"]

# Dimensi bersama: ID sama di arsip & CBT (bank soal sistem sekarang berasal dari database lama) → versi CBT dipakai,
# arsip hanya menambah ID yang sudah tidak ada di CBT (mis. ujian lama yang dihapus).
KUNCI_DIMENSI = {"skema": "skema_id", "ujian": "ujian_id", "soal_pg": "soal_id", "soal_esai": "soal_id", "staf": "staf_id"}


class EksporGabungan:
    """Ekspor CBT + satu atau lebih ekspor arsip (`php artisan analitik:ekspor-arsip`: database CBT Edukia lama).

    Antarmukanya sama dengan Ekspor. Tabel fakta = gabungan baris; dimensi = versi CBT, ditambah ID yang hanya ada di
    arsip. ID sesi & peserta arsip sudah digeser oleh aplikasi (sumber × 1.000.000 + id lama) — diperiksa tidak beririsan.
    manifest, dibuat_pada & dengan_nama mengikuti ekspor CBT (snapshot harian tetap bertanggal ekspor CBT).
    """

    def __init__(self, utama: Ekspor, arsip: list[Ekspor]):
        self.utama = utama
        self.arsip = arsip
        self.folder = utama.folder
        self.manifest = utama.manifest
        self.dibuat_pada = utama.dibuat_pada
        self.dengan_nama = utama.dengan_nama
        self._cache: dict[str, pd.DataFrame] = {}
        for a in arsip:
            if a.manifest.get("jenis") != "arsip":
                raise EksporTidakValid(f"{a.folder} bukan ekspor arsip (manifest tanpa \"jenis\": \"arsip\").")
        for tabel, kolom in [("sesi", "sesi_id"), ("peserta", "peserta_id")]:
            semua = [utama[tabel][kolom]] + [a[tabel][kolom] for a in arsip]
            gabung = pd.concat(semua, ignore_index=True).dropna()
            if gabung.duplicated().any():
                contoh = gabung[gabung.duplicated()].head(3).tolist()
                raise EksporTidakValid(f"{kolom} arsip bentrok dengan ekspor lain (mis. {contoh}) — ID arsip harus digeser.")
        self.sesi_arsip = set(pd.concat([a["sesi"]["sesi_id"] for a in arsip]).dropna().astype(int)) if arsip else set()

    def __getitem__(self, nama: str) -> pd.DataFrame:
        if nama not in self._cache:
            bagian = [self.utama[nama]] + [a[nama] for a in self.arsip if nama in a]
            bagian = [b for b in bagian if not b.empty] or bagian[:1]
            df = pd.concat(bagian, ignore_index=True) if len(bagian) > 1 else bagian[0]
            if nama in KUNCI_DIMENSI:
                df = df.drop_duplicates(KUNCI_DIMENSI[nama], keep="first").reset_index(drop=True)
            if not self.dengan_nama and "nama" in df.columns and nama == "peserta":
                df = df.drop(columns=["nama"])
            self._cache[nama] = df
        return self._cache[nama].copy()

    def __contains__(self, nama: str) -> bool:
        return nama in self.utama

    def sertifikat_lama(self) -> pd.DataFrame:
        """Sertifikat sistem lama (database verifikasi-sertifikat, tanpa nama & tanpa tautan ke peserta)."""
        bagian = [a["sertifikat_lama"] for a in self.arsip if "sertifikat_lama" in a]
        bagian = [b for b in bagian if not b.empty]
        if not bagian:
            return pd.DataFrame(columns=KOLOM_SERTIFIKAT_LAMA)
        hilang = [k for k in KOLOM_SERTIFIKAT_LAMA if any(k not in b.columns for b in bagian)]
        if hilang:
            raise EksporTidakValid(f"sertifikat_lama.csv arsip tanpa kolom {', '.join(hilang)}.")
        return pd.concat(bagian, ignore_index=True).drop_duplicates("no_sertifikat").reset_index(drop=True)

    def sumber(self, sesi_id: pd.Series) -> pd.Series:
        """Label sumber per baris dari sesi_id."""
        return pd.Series(sesi_id).map(lambda s: SUMBER_ARSIP if pd.notna(s) and int(s) in self.sesi_arsip else SUMBER_CBT)


def baca_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
    for kolom in df.columns:
        jenis = _jenis(kolom)
        if jenis == "waktu":
            df[kolom] = pd.to_datetime(df[kolom], errors="coerce")
        elif jenis == "id":
            df[kolom] = pd.to_numeric(df[kolom], errors="coerce").astype("Int64")
        elif jenis == "angka":
            df[kolom] = pd.to_numeric(df[kolom], errors="coerce")
    return df
