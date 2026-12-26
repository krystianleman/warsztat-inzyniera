"""Rdzeń wspólny na obcym formacie („proba”), bez CAD: bilans, wnioski, zapis, pytaj, rejestr, wiersz poleceń."""
import datetime
import decimal
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import openpyxl

import test_cad_dwg  # noqa: F401 – ustawia ścieżkę do kodu
import main
from rdzen import bilans, policz, rejestr, zapis
from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, Obiekt, Zbior
from rdzen.narzedzia import BladCzytnika
from rdzen.pytaj import pytaj
from rdzen.wynik import Wynik


class WynikProby(Wynik):
    MODUL = "proba"
    ADRES, MIEJSCE = "GUID", "Kondygnacja"


def zbior(*ob):
    return Zbior("proba", "1", obiekty=list(ob))


def sciana(u="0xAa", status="odczytany", **k):
    return Obiekt(u, "IfcWall", "Ściany", "Parter", status, **k)


def wynik(z):
    return WynikProby("a.ifc", "2026-12-26", "0" * 64, z, "PROBA")


def modul_proba():
    s = types.ModuleType("proba.silnik")
    s.FORMATY = {"PROBA": "*.prb"}
    s.rozpoznaj = lambda p: "PROBA" if Path(p).read_bytes().startswith(b"PROBA") else None

    def przetworz(plik, postep=None, ocr=False, kodowanie=None):
        z = zbior(sciana(tekst=f"ocr={ocr} kod={kodowanie}"))
        bilans.zamknij(z, {"spis": 5 if b"zgubione" in Path(plik).read_bytes() else 1})
        return wynik(z)
    s.przetworz = przetworz
    s.parametry = lambda a: a.add_argument("--ocr", action="store_true")
    p = types.ModuleType("proba")
    p.__path__ = []
    p.silnik = s
    return {"proba": p, "proba.silnik": s}


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)


class Bilans(Baza):
    def test_bez_opisu(self):
        for st in (CZESCIOWY, NIEODCZYTANY, NIEPEWNY):
            with self.subTest(st):
                z = zbior(sciana(status=st), sciana("0xBb"))
                bilans.zamknij(z, {"spis": 2})
                self.assertEqual((z.bilans["zgodny"], z.bilans["bez_śladu"]), (False, 1))
                self.assertIn("NIE ZGADZA", z.problemy[-1].powod)
                z = zbior(sciana(status=st))
                z.zglos("nieodczytany", "powód", z.obiekty[0])
                bilans.zamknij(z, {"spis": 1})
                self.assertTrue(z.bilans["zgodny"])

    def test_ubytek(self):
        z = zbior(sciana())
        bilans.zamknij(z, {"a": 3, "b": None})
        self.assertEqual((z.bilans["zgodny"], z.bilans["bez_śladu"]), (False, 2))

    def test_spis_czesci_obiektow(self):
        z = zbior(sciana("a"), sciana("b"), Obiekt("c", "IfcProject", "", ""))
        bilans.zamknij(z, {"ściany": (3, 2)})
        self.assertFalse(z.bilans["zgodny"])
        z = zbior(sciana("a"), sciana("b"))
        bilans.zamknij(z, {"elementy": 2, "relacje": (500, 500)})
        self.assertTrue(z.bilans["zgodny"])
        self.assertEqual(z.bilans["relacje"], {"w_źródle": 500, "w_wyniku": 500})

    def test_brak_spisu_nie_jest_zielony(self):
        for spis in ({}, {"w_ifc": None}):
            z = zbior(sciana())
            bilans.zamknij(z, spis)
            self.assertTrue(any("nie sprawdzono, czy odczyt jest kompletny" in p.powod for p in z.problemy))
            self.assertTrue(wynik(z).do_sprawdzenia())

    def test_slabszy_wpis_nie_rozlicza(self):
        for kat, zgodny in (("informacja", False), ("ostrzeżenie", False), ("niepewny", False), ("nieodczytany", True)):
            with self.subTest(kat):
                z = zbior(sciana(status=NIEODCZYTANY))
                z.zglos(kat, "x", z.obiekty[0])
                bilans.zamknij(z, {"spis": 1})
                self.assertEqual(z.bilans["zgodny"], zgodny)

    def test_wpis_grupowy(self):
        z = zbior(*(sciana(str(i), NIEODCZYTANY) for i in range(1, 121)))
        z.zglos("nieodczytany", "brak bryły", typ="IfcWall", warstwa="Ściany", ile=120)
        bilans.zamknij(z, {"spis": 120})
        self.assertTrue(z.bilans["zgodny"])
        self.assertIn("nieodczytanych: 120.", " ".join(wynik(z).wnioski()))

    def test_powtorzony_adres(self):
        z = zbior(sciana("G", NIEODCZYTANY), Obiekt("G", "IfcDoor", "", "", NIEODCZYTANY))
        z.zglos("nieodczytany", "x", z.obiekty[0])
        bilans.zamknij(z, {"spis": 2})
        self.assertEqual(z.bilans["bez_śladu"], 1)
        self.assertEqual(sum("więcej niż raz" in p.powod for p in z.problemy), 1)

    def test_niepelny_plik(self):
        z = zbior(sciana())
        bilans.zamknij(z, {"spis": 1}, niepelny="urwany")
        w = wynik(z)
        self.assertFalse(z.bilans["zgodny"])
        self.assertIn("PLIK JEST NIEPEŁNY (urwany)", w.wnioski()[0])


class Zapis(Baza):
    def test_typy(self):
        d = datetime.date(2026, 1, 2)
        self.assertEqual([zapis.komorka(x) for x in (decimal.Decimal("12.50"), np.int64(5), np.float64(1.5), d, True, None)], [12.5, 5, 1.5, d, "tak", ""])
        z = zbior(sciana(geometria={"punkty": np.arange(3000.).reshape(1000, 3), "cena": decimal.Decimal("1.10"), "d": d, "x": float("nan")}))
        bilans.zamknij(z, {"spis": 1})
        zapis.zapisz_json(wynik(z), self.t / "d.json")
        g = json.loads((self.t / "d.json").read_text("utf-8"))["dane"]["obiekty"][0]["geometria"]
        self.assertEqual((len(g["punkty"]), g["punkty"][999][2], g["cena"], g["d"], g["x"]), (1000, 2999.0, "1.10", "2026-01-02", "nan"))
        with self.assertRaises(TypeError):
            zapis.do_json({"a": object()})
        zapis.zapisz_arkusze([zapis.Arkusz("A", ["d", "k"], [[d, decimal.Decimal("2.5")], [datetime.datetime(2026, 1, 2, 3, 4), 1]], [12, 12])], self.t / "a.xlsx")
        w = list(openpyxl.load_workbook(self.t / "a.xlsx")["A"].iter_rows(min_row=2, values_only=True))
        self.assertEqual(w, [(datetime.datetime(2026, 1, 2), 2.5), (datetime.datetime(2026, 1, 2, 3, 4), 1)])

    def test_domyslny_arkusz(self):
        z = zbior(sciana(wlasciwosci={"NetVolume": 2.5}))
        bilans.zamknij(z, {"spis": 1})
        f = zapis.zapisz(wynik(z), self.t / "a.ifc")
        w = list(openpyxl.load_workbook(f / "tabele.xlsx")["Obiekty"].iter_rows(values_only=True))
        self.assertEqual((w[0][0], w[0][3], w[1][0]), ("GUID", "Kondygnacja", "0xAa"))
        self.assertIn("NetVolume", w[1][7])

    def test_folder_ktory_jest_plikiem(self):
        p = self.t / "plik.txt"
        p.write_text("x")
        with self.assertRaisesRegex(BladCzytnika, "to nie jest folder"):
            zapis.nowy_folder(p, "x")
        with self.assertRaises(BladCzytnika):
            zapis.nowy_folder(p / "nizej", "x")


class Pytaj(Baza):
    def setUp(self):
        super().setUp()
        z = zbior(sciana("0xS3BCa", tekst='rura 1/2" stal', wlasciwosci={"NetVolume": 2.5}), sciana("0xS3BCA", status=NIEODCZYTANY),
                  *(Obiekt(f"s{i}", "Strona", "", f"strona {i}") for i in range(45)))
        z.zglos("nieodczytany", "brak", z.obiekty[1])
        bilans.zamknij(z, {"spis": 47})
        self.f = zapis.zapisz(wynik(z), self.t / "a.ifc")
        l = mock.patch.object(rejestr, "MODULY", ("proba",))
        l.start()
        self.addCleanup(l.stop)
        self.pyt = types.ModuleType("proba.pytania")
        self.jest = mock.patch.object(rejestr, "jest", return_value=True)
        self.jest.start()
        self.addCleanup(mock.patch.stopall)

    def q(self, *a, pyt=None):
        wy = []
        with mock.patch.object(rejestr, "pytania", return_value=pyt):
            pytaj([str(self.f), *a], wy.append)
        return wy

    def zle(self, *a):
        with mock.patch("sys.stderr") as e, self.assertRaises(SystemExit) as s:
            self.q(*a)
        self.assertEqual(s.exception.code, 2)
        return "".join(str(c.args[0]) for c in e.write.call_args_list)

    def test_guid_dokladnie(self):
        self.assertIn("z 1 trafień", self.q("obiekty", "--uchwyt", "0xS3BCa")[-1])

    def test_szukaj_w_wartosciach(self):
        self.assertEqual(len(self.q("teksty", "--szukaj", '1/2"')), 2)
        for slowo, n in (("geometria", 0), ("wlasciwosci", 0), ("netvolume", 1), ("2.5", 1)):
            self.assertIn(f"z {n} trafień", self.q("obiekty", "--szukaj", slowo)[-1])

    def test_nieistniejace_pole(self):
        self.assertIn("nie ma pola: kategoria", self.zle("obiekty", "--kategoria", "nieodczytany"))
        self.assertIn("nie ma pola: warstwaa", self.zle("obiekty", "--policz", "warstwaa"))
        self.assertIn("nie ma pola: niewidoczny", self.zle("raport", "--niewidoczne"))
        self.zle("obiekty", "--od", "-3")
        self.assertIn("raport", self.zle("bzdura"))

    def test_raport_wedlug_miejsca_i_ilosci(self):
        self.assertIn("z 1 trafień", self.q("raport", "--miejsce", "parter")[-1])
        self.assertTrue(any('"NetVolume": "2.5"' in x for x in self.q("obiekty", "--policz", "typ,NetVolume")))

    def test_podsumowanie_i_wlasciwosci(self):
        d = json.loads(self.q("podsumowanie")[0])
        self.assertEqual((d["liczba_miejsc"], len(d["obiekty_wg_miejsca"])), (46, 40))
        self.assertIn("NetVolume", self.q("obiekty")[0])

    def test_niepelne_pytania_modulu(self):
        self.pyt.LISTY = {"sciany": ("obiekty", lambda o: o["typ"] == "IfcWall")}
        self.assertIn("z 2 trafień", self.q("sciany", pyt=self.pyt)[-1])
        self.q("podsumowanie", pyt=self.pyt)
        self.q("obiekty", "--limit", "1", pyt=types.ModuleType("pusty"))

    def test_brak_modulu(self):
        with mock.patch.object(rejestr, "jest", return_value=False):
            self.assertIn("nie ma modułu „proba”", self.q("obiekty")[0])

    def test_obcy_json(self):
        for t in ("[1]", '{"dane":null}', '{"dane":{}}', "x", '{"schemat":99,"dane":{"obiekty":[],"problemy":[]}}'):
            p = self.t / "x.json"
            p.write_text(t, "utf-8")
            self.f = p
            self.assertIn("to nie jest wynik", self.zle("podsumowanie"))


class WierszPolecen(Baza):
    def setUp(self):
        super().setUp()
        self.p = self.t / "a.prb"
        self.p.write_bytes(b"PROBA")
        l = [mock.patch.dict(sys.modules, modul_proba()), mock.patch.object(rejestr, "MODULY", ("cad", "proba"))]
        for x in l:
            x.start()
            self.addCleanup(x.stop)

    def w(self, *a):
        with mock.patch("builtins.print") as d:
            kod = main.wiersz([*map(str, a), "--wynik", str(self.t / "wy")])
        return kod, " ".join(str(c.args[0]) for c in d.call_args_list)

    def tekst(self):
        return json.loads(max((self.t / "wy").glob("*/dane.json")).read_text("utf-8"))["dane"]["obiekty"][0]["tekst"]

    def test_opcje_modulow(self):
        self.assertEqual(self.w(self.p, "--ocr", "--kodowanie", "cp1250")[0], 0)
        self.assertEqual(self.tekst(), "ocr=True kod=cp1250")
        self.assertEqual(self.w(test_cad_dwg.W / "sample_2000.dxf")[0], 0)  # opcja --ocr obcego modułu nie przeszkadza
        kod, t = self.w(self.p, "--glowny", "ODA")
        self.assertEqual(kod, 2)
        self.assertIn("--glowny nie dotyczy formatu PROBA", t)

    def test_kod_wyjscia(self):
        self.assertEqual(self.w(self.p)[0], 0)
        self.p.write_bytes(b"PROBA zgubione")
        self.assertEqual(self.w(self.p)[0], 1)
        self.p.write_bytes(b"cos")
        kod, t = self.w(self.p)
        self.assertEqual(kod, 2)
        self.assertIn("DWG, DXF, PROBA", t)

    def test_wynik_nie_folder(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as s:
            main.wiersz([str(self.p), "--wynik", str(self.p)])
        self.assertEqual(s.exception.code, 2)


class Rachunki(Baza):
    """Liczy skrypt, nie model: wyniki sprawdzone z rachunkiem ręcznym wpisanym w teście."""

    def setUp(self):
        super().setUp()
        z = zbior(*(sciana(str(i), wlasciwosci={"pole": v, "kl": k}) for i, (v, k) in enumerate(
            [(decimal.Decimal("0.1"), "A"), (0.2, "A"), ("1,5", "B"), ("1.234,5", "B"), (True, "B"), (None, "B")])), sciana("n", NIEPEWNY, wlasciwosci={"pole": 1, "kl": "A"}))
        bilans.zamknij(z, {"spis": 9})
        self.f = zapis.zapisz(wynik(z), self.t / "r.ifc")

    def u(self, f, *a):
        wy = []
        with mock.patch.object(rejestr, "pytania", return_value=None):
            f(list(a), wy.append)
        return wy

    def blad(self, f, *a):
        with mock.patch("sys.stderr") as e, self.assertRaises(SystemExit) as s:
            self.u(f, *a)
        self.assertEqual(s.exception.code, 2)
        return "".join(str(c.args[0]) for c in e.write.call_args_list)

    def test_suma(self):
        w = self.u(policz.policz, str(self.f), "obiekty", "--pole", "pole", "--miejsca", "1")
        d = json.loads(w[0])
        self.assertEqual((d["pozycji"], d["suma"], d["min"], d["max"], d["średnia"], d["suma_zaokrąglona"], d["jednostka"]), (4, "2.8", "0.1", "1.5", "0.700000000", "2.8", "nieustalona"))
        t = " ".join(w[1:])
        for x in ("3 trafień nie ma liczby", "3, 4, 5", "niepewny: 1", "bilans pliku nie zgadza się"):
            self.assertIn(x, t)

    def test_grupy_i_jednostki(self):
        w = self.u(policz.policz, str(self.f), "obiekty", "--pole", "wlasciwosci.pole", "--wg", "kl", "--z", "m²", "--na", "cm2")
        self.assertEqual([(d["kl"], d["suma"]) for d in map(json.loads, w[:2])], [("A", "13000"), ("B", "15000")])
        self.assertIn("podana przez użytkownika", w[0])
        self.assertIn("podaj ją jawnie", self.blad(policz.policz, str(self.f), "obiekty", "--pole", "pole", "--na", "m2"))
        self.assertIn("nie ma pola: polee", self.blad(policz.policz, str(self.f), "obiekty", "--pole", "polee"))

    def test_roznych_jednostek_nie_sumuje(self):
        d = json.loads((self.f / "dane.json").read_text("utf-8"))
        for i, o in enumerate(d["dane"]["obiekty"]):
            o["jednostka"] = "m" if i % 2 else "szt."
        (self.f / "dane.json").write_text(json.dumps(d), "utf-8")
        w = self.u(policz.policz, str(self.f), "obiekty", "--pole", "pole")
        self.assertEqual({json.loads(x)["jednostka"] for x in w[:2]}, {"m", "szt."})
        self.assertIn("przeczy jednostce", self.blad(policz.policz, str(self.f), "obiekty", "--pole", "pole", "--typ", "IfcWall", "--z", "kg"))

    def dane(self, zmien):
        d = json.loads((self.f / "dane.json").read_text("utf-8"))
        zmien(d)
        (self.f / "dane.json").write_text(json.dumps(d), "utf-8")

    def test_jm_dotyczy_tylko_ilosci(self):
        def zmien(d):
            d["modul"], d["dane"]["jednostki"] = "kosztorys", {"nazwa": "PLN"}
            for o, jm in zip(d["dane"]["obiekty"], ("m2", "szt.")):
                o.update(jm=jm, ilosc="2", wartosc="10.50")
        self.dane(zmien)
        d = [json.loads(x) for x in self.u(policz.policz, str(self.f), "obiekty", "--pole", "wartosc") if x.startswith("{")]
        self.assertEqual([(x["suma"], x["jednostka"]) for x in d[:-1]], [("21", "PLN")])
        d = [json.loads(x) for x in self.u(policz.policz, str(self.f), "obiekty", "--pole", "ilosc") if x.startswith("{")]
        self.assertEqual({x["jednostka"] for x in d[:-1]}, {"m2", "szt."})

    def test_netto_i_brutto_osobno(self):
        def zmien(d):
            for o, (n, w, j) in zip(d["dane"]["obiekty"], (("Net", 2, "m3"), ("Gross", 3, "m3"), ("Net", 500, "dm3"))):
                o.update(zestaw="Qto", nazwa=n, wartosc=w, jednostka=j)
        self.dane(zmien)
        d = [json.loads(x) for x in self.u(policz.policz, str(self.f), "obiekty", "--pole", "wartosc", "--na", "m3") if x.startswith("{")]
        self.assertEqual({x["nazwa"]: x["suma"] for x in d[:-1]}, {"Net": "2.5", "Gross": "3"})  # mm i m po przeliczeniu w jednej sumie

    def test_ukryte_i_bloki(self):
        def zmien(d):
            d["dane"]["obiekty"][0].update(ukryty=True, miejsce="blok: A")
        self.dane(zmien)
        t = " ".join(self.u(policz.policz, str(self.f), "obiekty", "--pole", "pole"))
        self.assertIn("ukryte lub niewidoczne: 1", t)
        self.assertIn("definicji bloków, a nie z rysunku: 1", t)

    def test_licz(self):
        for wz, dane, w in (("a*b+2", ("a=0,1", "b=3"), "2.3"), ("0.1+0.2", (), "0.3"), ("-(2**10)/4", (), "-256"), ("sqrt(x)", ("x=6.25",), "2.5"),
                            ("1/3", (), "0.333333333333"), ("max(1,2)-min(3,4)", (), "-1"), ("pi*r**2", ("r=2",), "12.566370614359")):
            self.assertEqual(json.loads(self.u(policz.licz, "--", wz, *dane)[0])["wynik"], w, wz)
        self.assertEqual(json.loads(self.u(policz.licz, "a/2", "a=0,25", "--miejsca", "2")[0])["zaokrąglony"], "0.13")
        for wz, dane, t in (("a+1", (), "brak wartości"), ("1/0", (), "zero"), ("a", ("a=1", "b=2"), "nieużyte"), ("__import__('os')", (), "niedozwolony"),
                            ("a", ("a=1.234,5",), "nieczytelna"), ("2**1000", (), "niedozwolony"), ("2 3", (), "nieczytelny"), ("2*3#4", (), "niedozwolony")):
            self.assertIn(t, self.blad(policz.licz, wz, *dane), wz)

    def test_przelicz(self):
        for v, z, na, w in (("12,5", "m", "mm", "12500"), ("1", "ha", "m²", "10000"), ("1", "in", "mm", "25.4"), ("30", "MPa", "kN/m2", "30000"), ("100", "gon", "deg", "90")):
            self.assertEqual(json.loads(self.u(policz.przelicz, v, z, na)[0])["wynik"], w)
        self.assertIn("różne wielkości", self.blad(policz.przelicz, "1", "m", "m2"))
        self.assertIn("nieznana jednostka: łokieć", self.blad(policz.przelicz, "1", "łokieć", "m"))

    def test_dni(self):
        d = json.loads(self.u(policz.dni, "2028-02-28", "2028-03-01")[0])  # rok przestępny
        self.assertEqual((d["różnica_dni"], d["dni_łącznie_z_pierwszym_i_ostatnim"]), (2, 3))


class BrakBiblioteki(Baza):
    def test_modul_bez_biblioteki(self):
        def bez(n, *a):
            if n == "cad.silnik":
                raise ModuleNotFoundError("x", name="ezdxf")
            return prawdziwy(n, *a)
        prawdziwy = rejestr.importlib.import_module
        p = self.t / "a.dwg"
        p.write_bytes(b"AC1032")
        with mock.patch.object(rejestr, "MODULY", ("cad",)), mock.patch.object(rejestr.importlib, "import_module", bez):
            with self.assertRaisesRegex(BladCzytnika, "brakuje biblioteki ezdxf; doinstaluj: warsztat.py przygotuj cad"):
                rejestr.dla_pliku(p)
        rejestr.BRAKI.clear()

    def test_wlasny_blad_nie_jest_brakiem_biblioteki(self):
        with mock.patch.object(rejestr.importlib, "import_module", side_effect=ModuleNotFoundError("x", name="rdzen.literowka")):
            with self.assertRaises(ModuleNotFoundError):
                list(rejestr.silniki())

    def test_kazdy_modul_rozpoznaje_tylko_swoje(self):
        """Na prawdziwym spisie modułów: jeden wzorzec = dokładnie jeden moduł."""
        T = Path(__file__).parent
        oczek = {"wzorce": "cad", "wzorce_bim": "bim", "wzorce_harmonogram": "harmonogram", "wzorce_kosztorys": "kosztorys", "wzorce_obliczenia": "obliczenia"}
        n = 0
        for folder, m in oczek.items():
            for f in (T / folder).iterdir():
                if f.suffix.lower() in (".dwg", ".dxf", ".ifc", ".xer", ".xml", ".ath", ".json") and f.name != "wzorzec.json":
                    traf = [k for k, s in rejestr.silniki() if s.rozpoznaj(f)]
                    if traf or folder != "wzorce":
                        self.assertEqual(traf, [m], f.name)
                        n += 1
        self.assertGreater(n, 30)


if __name__ == "__main__":
    unittest.main()
