"""Uji alur pembuatan dashboard Superset tanpa server: Klien diganti tiruan yang menyimpan objek di memori."""

import contextlib
import io
import json
import unittest
from collections import Counter
from unittest import mock

from analitik_edukia import superset


class KlienTiruan:
    """Meniru bagian REST API Superset yang dipakai siapkan(): list (q filter eq), POST, PUT."""

    def __init__(self, url):
        self.url = url
        self.objek = {"database": {}, "dataset": {}, "chart": {}, "dashboard": {}}
        self.berikut = 1
        self.log = []
        self.query = []

    def tunggu_siap(self, detik):
        pass

    def masuk(self, pengguna, sandi):
        pass

    def minta(self, metode, path, data=None, q=None):
        self.log.append((metode, path))
        bagian = path.strip("/").split("/")            # api, v1, sumber[, id[, refresh]]
        sumber = bagian[2]
        if path == "/api/v1/chart/data":
            self.query.append(data)
            return {"result": [{"status": "success", "error": None, "rowcount": 1}]}
        if metode == "GET":
            f = q["filters"][0]
            return {"result": [o for o in self.objek[sumber].values() if o.get(f["col"]) == f["value"]]}
        if metode == "POST":
            i, self.berikut = self.berikut, self.berikut + 1
            o = {**data, "id": i}
            if sumber == "dataset":
                o["database"] = {"id": data["database"]}
            self.objek[sumber][i] = o
            return {"id": i}
        if metode == "PUT":
            i = int(bagian[3])
            assert i in self.objek[sumber], f"PUT ke {sumber} #{i} yang tidak ada"
            if len(bagian) == 4:
                self.objek[sumber][i].update(data)
            return {}
        raise AssertionError(metode)

    def cari(self, sumber, kolom, nilai):
        hasil = [o for o in self.objek[sumber].values() if o.get(kolom) == nilai]
        return hasil[0] if hasil else None


class SupersetTest(unittest.TestCase):
    def jalankan(self, klien):
        with mock.patch.object(superset, "Klien", lambda url: klien), contextlib.redirect_stdout(io.StringIO()):
            superset.siapkan("http://superset", "admin", "rahasia", "postgresql://gudang_baca@db/gudang")

    def test_nama_chart_unik(self):
        nama = [i[1] for _, _, baris in superset.DASHBOARD for isi in baris for i in isi if i[0] == "chart"]
        ganda = [n for n, c in Counter(nama).items() if c > 1]
        self.assertEqual(ganda, [], "chart dicari lewat nama: nama ganda saling menimpa")

    def test_lebar_baris_maks_12(self):
        for judul, _, baris in superset.DASHBOARD:
            for isi in baris:
                lebar = sum(i[2] if i[0] == "md" else i[4] for i in isi)
                self.assertLessEqual(lebar, 12, f"{judul}: baris {[i[1] for i in isi]}")

    def test_siapkan_idempoten_dan_tata_letak_merujuk_chart(self):
        k = KlienTiruan("http://superset")
        self.jalankan(k)
        jumlah = {s: len(o) for s, o in k.objek.items()}
        n_chart = sum(1 for _, _, b in superset.DASHBOARD for isi in b for i in isi if i[0] == "chart")
        self.assertEqual(jumlah["database"], 1)
        self.assertEqual(jumlah["dashboard"], len(superset.DASHBOARD))
        self.assertEqual(jumlah["chart"], n_chart)
        self.assertFalse(next(iter(k.objek["database"].values()))["allow_dml"])   # SQL Lab tidak boleh mengubah gudang

        self.jalankan(k)                                   # kedua kali: tidak ada objek baru
        self.assertEqual({s: len(o) for s, o in k.objek.items()}, jumlah)

        for dash in k.objek["dashboard"].values():
            pos = json.loads(dash["position_json"])
            chart_di_tata = [v["meta"]["chartId"] for v in pos.values() if isinstance(v, dict) and v.get("type") == "CHART"]
            self.assertTrue(chart_di_tata)
            for cid in chart_di_tata:
                self.assertIn(cid, k.objek["chart"])
                self.assertIn(dash["id"], k.objek["chart"][cid]["dashboards"])
            for v in pos.values():                         # setiap anak terdaftar sebagai node
                if isinstance(v, dict):
                    for anak in v.get("children", []):
                        self.assertIn(anak, pos)

        for c in k.objek["chart"].values():
            form = json.loads(c["params"])
            self.assertEqual(form["datasource"], f"{c['datasource_id']}__table")
            self.assertEqual(form["viz_type"], c["viz_type"])

        # Setiap chart diperiksa lewat /chart/data pada setiap run (chart di dashboard berfilter native: sekali lagi dengan
        # kolom filternya); filter chart masuk ke WHERE.
        n_berfilter = sum(1 for _, slug, b in superset.DASHBOARD if slug in superset.FILTER_NATIVE
                          for isi in b for i in isi if i[0] == "chart")
        self.assertGreater(n_berfilter, 0)
        self.assertEqual(len(k.query), 2 * (n_chart + n_berfilter))
        for konteks in k.query:
            q = konteks["queries"][0]
            self.assertTrue(q.get("columns") or q.get("metrics"))
            for f in konteks["form_data"]["adhoc_filters"]:
                self.assertIn(f"({f['sqlExpression']})", q["extras"]["where"])
            if konteks["form_data"].get("query_mode") == "aggregate":
                self.assertEqual(q["columns"], konteks["form_data"]["groupby"])
                self.assertEqual(q["metrics"], konteks["form_data"]["metrics"])

    def test_filter_native_merujuk_dataset_dan_chart_dashboardnya(self):
        k = KlienTiruan("http://superset")
        self.jalankan(k)
        dataset = {o["table_name"]: i for i, o in k.objek["dataset"].items()}
        for dash in k.objek["dashboard"].values():
            filter_ = json.loads(dash["json_metadata"])["native_filter_configuration"]
            spek = superset.FILTER_NATIVE.get(dash["slug"], [])
            self.assertEqual([f["name"] for f in filter_], [s[0] for s in spek])
            pos = json.loads(dash["position_json"])
            chart = sorted(v["meta"]["chartId"] for v in pos.values() if isinstance(v, dict) and v.get("type") == "CHART")
            ids = {f["id"] for f in filter_}
            for f, (_, tabel_, kolom, _) in zip(filter_, spek):
                self.assertEqual(f["targets"], [{"datasetId": dataset[tabel_], "column": {"name": kolom}}])
                self.assertEqual(sorted(f["chartsInScope"]), chart)
                self.assertTrue(set(f["cascadeParentIds"]) <= ids)

    def test_galat_query_menggagalkan_siapkan(self):
        k = KlienTiruan("http://superset")
        asli = k.minta

        def minta(metode, path, data=None, q=None):
            if path == "/api/v1/chart/data" and data["form_data"]["viz_type"] == "table":
                raise RuntimeError("HTTP 400: column does not exist")
            return asli(metode, path, data, q)

        k.minta = minta
        with self.assertRaisesRegex(RuntimeError, "Query chart gagal"):
            self.jalankan(k)
        self.assertEqual(len(k.objek["dashboard"]), len(superset.DASHBOARD))   # dashboard tetap dibuat

    def test_kuki_secure_tetap_dikirim_lewat_http_internal(self):
        """SUPERSET_HTTPS=1 → kuki sesi Secure; bootstrap memanggil http://superset:8088 dan tetap harus mengirimnya (CSRF)."""
        import http.cookiejar
        import urllib.request

        k = superset.Klien("http://superset:8088")
        kuki = next(h for h in k.opener.handlers if isinstance(h, urllib.request.HTTPCookieProcessor)).cookiejar
        kuki.set_cookie(http.cookiejar.Cookie(
            0, "session", "abc", None, False, "superset.local", True, False, "/", True, True, None, False, None, None, {}))
        req = urllib.request.Request("http://superset:8088/api/v1/database/1", method="PUT")
        kuki.add_cookie_header(req)
        self.assertEqual(req.get_header("Cookie"), "session=abc")

    def test_rison(self):
        self.assertEqual(superset.rison({"filters": [{"col": "table_name", "opr": "eq", "value": "mart_soal_pg"}], "page_size": 100}),
                         "(filters:!((col:table_name,opr:eq,value:mart_soal_pg)),page_size:100)")
        self.assertEqual(superset.rison("Mutu Soal PG"), "'Mutu Soal PG'")
        self.assertEqual(superset.rison("it's!"), "'it!'s!!'")
        self.assertEqual(superset.rison([True, False, None]), "!(!t,!f,!n)")


if __name__ == "__main__":
    unittest.main()
