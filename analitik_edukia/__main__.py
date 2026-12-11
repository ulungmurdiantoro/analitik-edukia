"""CLI: python -m analitik_edukia jalankan | superset

  jalankan  Olah folder ekspor Laravel → mart analitik → CSV (--keluaran) dan/atau gudang SQL (--gudang).
  superset  Siapkan koneksi gudang, dataset, chart & dashboard di Superset lewat REST API (idempoten).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import pandas as pd

from . import __version__, asesor, durasi, gudang, integritas, operasional, prediksi, psikometri
from .muat import SUMBER_CAMPURAN, Ekspor, EksporGabungan

# (nama, modul, pakai arsip). Arsip CBT Edukia lama (analitik:ekspor-arsip) hanya berisi peserta, nilai & jawaban PG/Esai —
# tanpa permohonan, keputusan, asesor, nilai esai — dan durasi ujian lamanya bisa berbeda dari sekarang (ujian 5: 100 → 120
# menit), jadi hanya dipakai modul yang membaca jawaban: Psikometri PG & Integritas.
MODUL = [
    ("Operasional", operasional, False),
    ("Psikometri PG", psikometri, True),
    ("Integritas ujian", integritas, True),
    ("Asesor", asesor, False),
    ("Prediksi & resertifikasi", prediksi, False),
    ("Validasi durasi ujian", durasi, False),
]


def beri_sumber(df: pd.DataFrame, gabungan: EksporGabungan) -> pd.DataFrame:
    """Kolom `sumber` (CBT / Arsip / CBT + arsip) untuk mart berbaris sesi — dipakai tabel & filter dashboard."""
    if "sesi_id" in df.columns:
        df = df.assign(sumber=gabungan.sumber(df["sesi_id"]).to_numpy())
    elif {"sesi_a", "sesi_b"} <= set(df.columns):
        a = gabungan.sumber(df["sesi_a"]).to_numpy()
        b = gabungan.sumber(df["sesi_b"]).to_numpy()
        df = df.assign(sumber=[x if x == y else SUMBER_CAMPURAN for x, y in zip(a, b)])
    return df


def olah(eks: Ekspor, arsip: list[Ekspor] | None = None) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    mart: dict[str, pd.DataFrame] = {}
    snapshot: dict[str, pd.DataFrame] = {}
    gabungan = EksporGabungan(eks, arsip or [])
    for nama, modul, pakai_arsip in MODUL:
        mulai = time.perf_counter()
        hasil = modul.jalankan(gabungan if pakai_arsip and arsip else eks)
        if isinstance(hasil, tuple):
            hasil, snap = hasil
            snapshot.update(snap)
        if pakai_arsip:
            hasil = {k: beri_sumber(v, gabungan) for k, v in hasil.items()}
        mart.update(hasil)
        ringkas = ", ".join(f"{k} {len(v)}" for k, v in hasil.items())
        print(f"  {nama:<26} {time.perf_counter() - mulai:5.1f} dtk  ({ringkas})", flush=True)
    if arsip:
        # Sertifikat lama (arsip --sertifikat) hanya ke Resertifikasi; modul Prediksi lain tetap dari CBT saja.
        sebelum = len(mart["mart_resertifikasi"])
        mart["mart_resertifikasi"] = prediksi.tambah_sertifikat_lama(mart["mart_resertifikasi"], gabungan)
        print(f"  {'+ sertifikat lama':<26}            (mart_resertifikasi +{len(mart['mart_resertifikasi']) - sebelum})", flush=True)
    return mart, snapshot


def perintah_jalankan(args: argparse.Namespace) -> int:
    if not args.keluaran and not args.gudang:
        print("Beri --keluaran dan/atau --gudang (atau env ANALITIK_KELUARAN / GUDANG_URL).", file=sys.stderr)
        return 2
    eks = Ekspor(args.ekspor)
    print(f"Ekspor {eks.folder} dibuat {eks.dibuat_pada} ({eks.manifest.get('zona_waktu')})"
          f"{' — dengan nama peserta' if eks.dengan_nama else ''}", flush=True)
    arsip = [Ekspor(f) for f in args.arsip]
    for a in arsip:
        print(f"Arsip {a.folder} dibuat {a.dibuat_pada}: {a.manifest.get('tabel', {}).get('sesi', '?')} sesi, "
              f"{a.manifest.get('tabel', {}).get('peserta', '?')} peserta", flush=True)
    mart, snapshot = olah(eks, arsip)
    tanggal = pd.Timestamp(args.tanggal) if args.tanggal else eks.dibuat_pada
    gudang.simpan(
        mart, snapshot, tanggal,
        keluaran=Path(args.keluaran) if args.keluaran else None,
        url_gudang=args.gudang,
        info={"versi_pengolah": __version__, "ekspor_dibuat_pada": eks.dibuat_pada, "dengan_nama": int(eks.dengan_nama),
              "jumlah_arsip": len(arsip)},
    )
    tujuan = " dan ".join(t for t in [args.keluaran and f"CSV {args.keluaran}", args.gudang and "gudang SQL"] if t)
    print(f"Selesai: {len(mart)} tabel mart + {len(snapshot)} snapshot ({tanggal:%Y-%m-%d}) → {tujuan}.")
    return 0


def perintah_superset(args: argparse.Namespace) -> int:
    from . import superset

    sandi = os.environ.get(args.sandi_env)
    if not sandi:
        print(f"Kata sandi admin Superset tidak ada di env {args.sandi_env}.", file=sys.stderr)
        return 2
    if not args.gudang_uri:
        print("Beri --gudang-uri (atau env GUDANG_SUPERSET_URI): URI SQLAlchemy gudang dengan user baca-saja.", file=sys.stderr)
        return 2
    superset.siapkan(args.url, args.pengguna, sandi, args.gudang_uri, tunggu_detik=args.tunggu)
    return 0


def perintah_siapkan_env(args: argparse.Namespace) -> int:
    """Buat .env dari .env.example dengan kata sandi & kunci acak (nilai tidak dicetak)."""
    import secrets

    tujuan = Path(args.tujuan)
    if tujuan.exists() and not args.timpa:
        print(f"{tujuan} sudah ada — tidak diubah (pakai --timpa untuk membuat ulang; kata sandi database lama jadi tidak cocok).")
        return 1
    baris = []
    for b in Path(args.contoh).read_text(encoding="utf-8").splitlines():
        kunci, _, nilai = b.partition("=")
        if not b.startswith("#") and nilai.startswith("ganti-"):
            nilai = secrets.token_urlsafe(48 if kunci == "SUPERSET_SECRET_KEY" else 18)
            b = f"{kunci}={nilai}"
        baris.append(b)
    tujuan.write_text("\n".join(baris) + "\n", encoding="utf-8", newline="\n")   # LF juga di Windows (dibaca Docker)
    print(f"{tujuan} dibuat dengan kata sandi acak. Kata sandi admin Superset ada di SUPERSET_ADMIN_PASSWORD.")
    return 0


def main(argv: list[str] | None = None) -> int:
    for aliran in (sys.stdout, sys.stderr):        # konsol Windows (cp1252) tidak bisa menulis "→", "≥", dst.
        if hasattr(aliran, "reconfigure"):
            aliran.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m analitik_edukia", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="perintah", required=True)

    j = sub.add_parser("jalankan", help="olah ekspor → mart → CSV/gudang")
    j.add_argument("--ekspor", default=os.environ.get("ANALITIK_EKSPOR"), required=os.environ.get("ANALITIK_EKSPOR") is None,
                   help="folder hasil php artisan analitik:ekspor (env ANALITIK_EKSPOR)")
    j.add_argument("--arsip", action="append",
                   default=[f for f in os.environ.get("ANALITIK_ARSIP", "").split(os.pathsep) if f],
                   help="folder hasil php artisan analitik:ekspor-arsip (data CBT lama; boleh diulang; env ANALITIK_ARSIP, "
                        "dipisah ':' / ';' di Windows) — hanya untuk Psikometri PG & Integritas")
    j.add_argument("--keluaran", default=os.environ.get("ANALITIK_KELUARAN"), help="folder CSV mart & snapshot")
    j.add_argument("--gudang", default=os.environ.get("GUDANG_URL"),
                   help="sqlite:///gudang.db atau URL SQLAlchemy Postgres (env GUDANG_URL)")
    j.add_argument("--tanggal", help="tanggal snapshot (bawaan: tanggal ekspor)")
    j.set_defaults(fungsi=perintah_jalankan)

    s = sub.add_parser("superset", help="siapkan dataset, chart & dashboard di Superset")
    s.add_argument("--url", default=os.environ.get("SUPERSET_URL", "http://localhost:8088"))
    s.add_argument("--pengguna", default=os.environ.get("SUPERSET_ADMIN_USERNAME", "admin"))
    s.add_argument("--sandi-env", default="SUPERSET_ADMIN_PASSWORD", help="nama env berisi kata sandi admin Superset")
    s.add_argument("--gudang-uri", default=os.environ.get("GUDANG_SUPERSET_URI"),
                   help="URI SQLAlchemy gudang yang dipakai Superset (user baca-saja)")
    s.add_argument("--tunggu", type=int, default=180, help="detik menunggu Superset siap")
    s.set_defaults(fungsi=perintah_superset)

    e = sub.add_parser("siapkan-env", help="buat .env berisi kata sandi acak dari .env.example")
    e.add_argument("--contoh", default=".env.example")
    e.add_argument("--tujuan", default=".env")
    e.add_argument("--timpa", action="store_true")
    e.set_defaults(fungsi=perintah_siapkan_env)

    args = parser.parse_args(argv)
    return args.fungsi(args)


if __name__ == "__main__":
    sys.exit(main())
