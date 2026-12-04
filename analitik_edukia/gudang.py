"""Menulis hasil olahan ke CSV dan/atau gudang SQL.

- Tabel mart (`mart_*`, `fakta_*`) diganti utuh setiap pemuatan.
- Tabel snapshot (`snap_*`) ditambah per tanggal (baris tanggal yang sama diganti), jadi riwayat status tersimpan
  walaupun aplikasi menimpa datanya sendiri (remidi mengosongkan centang PK/MS, hitung ulang nilai, dst.).

URL gudang: `sqlite:///path/gudang.db` (stdlib, untuk uji lokal) atau URL SQLAlchemy lain
(`postgresql+psycopg2://gudang_tulis:...@gudang-db/gudang`, butuh sqlalchemy + psycopg2).
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd


def simpan(
    mart: dict[str, pd.DataFrame],
    snapshot: dict[str, pd.DataFrame],
    tanggal: pd.Timestamp,
    keluaran: Path | None = None,
    url_gudang: str | None = None,
    info: dict | None = None,
) -> None:
    tanggal = pd.Timestamp(tanggal).normalize()
    tanpa_kolom = [nama for nama, df in mart.items() if len(df.columns) == 0]
    if tanpa_kolom:
        print(f"  Peringatan: tabel tanpa kolom tidak dimuat ke gudang: {', '.join(tanpa_kolom)}")
        mart = {nama: df for nama, df in mart.items() if len(df.columns)}
    snap = {nama: df.assign(tanggal_snapshot=tanggal) for nama, df in snapshot.items()}
    pemuatan = pd.DataFrame([{**(info or {}), "dimuat_pada": pd.Timestamp.now().floor("s")}])

    if keluaran:
        keluaran = Path(keluaran)
        (keluaran / "mart").mkdir(parents=True, exist_ok=True)
        folder_snap = keluaran / "snapshot" / tanggal.strftime("%Y-%m-%d")
        folder_snap.mkdir(parents=True, exist_ok=True)
        for nama, df in mart.items():
            df.to_csv(keluaran / "mart" / f"{nama}.csv", index=False)
        for nama, df in snap.items():
            df.to_csv(folder_snap / f"{nama}.csv", index=False)

    if url_gudang:
        if url_gudang.startswith("sqlite:///"):
            _tulis_sqlite(url_gudang[len("sqlite:///") :], mart, snap, tanggal, pemuatan)
        else:
            _tulis_sqlalchemy(url_gudang, mart, snap, tanggal, pemuatan)


def _tulis_sqlite(path: str, mart, snap, tanggal, pemuatan) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as con:
        for nama, df in mart.items():
            _untuk_sql(df).to_sql(nama, con, if_exists="replace", index=False)
        for nama, df in snap.items():
            ada = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nama,)).fetchone()
            if ada:
                con.execute(f'DELETE FROM "{nama}" WHERE tanggal_snapshot = ?', (str(tanggal),))
            _untuk_sql(df).to_sql(nama, con, if_exists="append", index=False)
        pemuatan.to_sql("_pemuatan", con, if_exists="append", index=False)
        con.commit()


def _tulis_sqlalchemy(url: str, mart, snap, tanggal, pemuatan) -> None:
    import sqlalchemy as sa  # hanya dibutuhkan untuk gudang non-SQLite

    mesin = sa.create_engine(url)
    with mesin.begin() as con:
        for nama, df in mart.items():
            _untuk_sql(df).to_sql(nama, con, if_exists="replace", index=False, chunksize=2000)
        for nama, df in snap.items():
            if sa.inspect(con).has_table(nama):
                con.execute(sa.text(f'DELETE FROM "{nama}" WHERE tanggal_snapshot = :t'), {"t": tanggal.to_pydatetime()})
            _untuk_sql(df).to_sql(nama, con, if_exists="append", index=False, chunksize=2000)
        pemuatan.to_sql("_pemuatan", con, if_exists="append", index=False)
    mesin.dispose()


def _untuk_sql(df: pd.DataFrame) -> pd.DataFrame:
    """Int64 nullable → float/objek yang dipahami driver; boolean → 0/1."""
    df = df.copy()
    for kolom in df.columns:
        if str(df[kolom].dtype) == "Int64":
            df[kolom] = df[kolom].astype("float64") if df[kolom].isna().any() else df[kolom].astype("int64")
        elif df[kolom].dtype == bool:
            df[kolom] = df[kolom].astype(int)
    return df
