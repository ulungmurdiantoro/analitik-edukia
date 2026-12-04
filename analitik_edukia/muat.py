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
