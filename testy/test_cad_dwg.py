"""Odczyt DWG: 38 testów Interpretera DWG 0.2 (z test_okno), te same oczekiwane wartości. Uruchomienie: py -3.12 -m unittest (w folderze testy)."""
import collections
import copy
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TU = Path(__file__).resolve().parent
KOD = Path(os.environ.get("RELEASE_FOLDER_WERSJI") or max(TU.parent.glob("Warsztat inżyniera *")))
sys.path.insert(0, str(KOD))

import openpyxl

from cad import silnik, zamiana
from cad.czytniki import libredwg, oda
from rdzen.narzedzia import BladCzytnika, odcisk, uruchom
from cad.kontrola import jednostki, porownanie
from cad.model import Obiekt
from cad.odczyt import odczytaj
from cad.odczyt.dokument import szukaj_pliku

W = TU / "wzorce"
WSZYSTKIE = sorted(W.glob("*.dwg"))
CACHE = {}


def wynik(nazwa):
    if nazwa not in CACHE:
        with mock.patch.object(oda, "znajdz", return_value=None):
            CACHE[nazwa] = silnik.przetworz(W / nazwa)
    return CACHE[nazwa]


def powody(w, kat=None):
    return [p.powod for p in w.rysunek.problemy if kat in (None, p.kategoria)]


class Wszystkie(unittest.TestCase):
    def test_bilans_i_oryginal(self):
        for p in WSZYSTKIE:
            with self.subTest(p.name):
                st, h = p.stat().st_mtime_ns, odcisk(p)
                w = wynik(p.name)
                b = w.rysunek.bilans
                self.assertTrue(b["zgodny"])
                self.assertIsNotNone(b["w_dwg"])
                self.assertGreaterEqual(b["w_wyniku"], b["w_dwg"])
                self.assertGreaterEqual(b["w_wyniku"], b["w_dxf"])
                self.assertEqual((st, h), (p.stat().st_mtime_ns, odcisk(p)))
                self.assertIsNone(w.porownanie)
                self.assertTrue(any("bez weryfikacji krzyżowej" in x for x in powody(w)))
                uchwyty = {q.uchwyt for q in w.rysunek.problemy}
                for o in w.rysunek.obiekty:
                    if o.status in ("częściowy", "nieodczytany"):
                        self.assertIn(o.uchwyt, uchwyty)

    def test_wersja_z_dwg(self):
        self.assertIn("AC1012", wynik("example_r13.dwg").rysunek.wersja_dwg)
        self.assertIn("AC1032", wynik("example_2018.dwg").rysunek.wersja_dwg)

    def test_zgodnosc_z_wzorcowym_dxf(self):
        """Wzorcowe DXF nie powstały w tym programie; znane błędy LibreDWG są wypisane (84: patrz PrawdziwyODA)."""
        for r in ("2000", "2004", "2007", "2010", "2013", "2018"):
            with self.subTest(r), tempfile.TemporaryDirectory() as t:
                dxf, *_ = libredwg.konwertuj(W / f"example_{r}.dwg", Path(t))
                a, _ = odczytaj(dxf, "LibreDWG", W)
                b, _ = odczytaj(W / f"example_{r}.dxf", "wzorzec", W)
                n = len(a.problemy)
                s = porownanie.porownaj(a, b)
                self.assertEqual(s["porównane"], 226)
                self.assertEqual({q.uchwyt for q in a.problemy[n:]}, {"84", "430", "894"})

    def test_tabela_bez_gotowego_napisu(self):
        """Plik 2007: komórki mają wartość, a pusty gotowy napis (kod 302)."""
        t = [o for o in wynik("example_2007.dwg").rysunek.obiekty if o.typ == "ACAD_TABLE"]
        self.assertEqual([o.status for o in t], ["odczytany"])
        self.assertEqual([w[0] for w in t[0].geometria["komórki"][:3]], ["test", "test", "xx"])

    def test_pusta_tabela_nie_ginie(self):
        from cad.odczyt import geometria
        with mock.patch.object(geometria, "_komorki", return_value=[[""]]), mock.patch.object(oda, "znajdz", return_value=None):
            t = [p for p in powody(silnik.przetworz(W / "example_2007.dwg"), "częściowy") if "tabeli brakuje" in p]
        self.assertEqual(len(t), 1)
        self.assertIn("test", t[0])

    def test_wymiar_luku_to_dlugosc(self):
        o = next(o for o in wynik("example_2018.dwg").rysunek.obiekty if o.typ == "ARC_DIMENSION")
        self.assertAlmostEqual(o.geometria["zmierzono_z_pliku"], 2675.622564958266)
        self.assertEqual((o.geometria["rodzaj"], o.tekst), ("długość łuku", "2675,62"))

    def test_wysokosc_solid(self):
        for u in ("30", "3A"):  # TRACE i SOLID
            o = next(o for o in wynik("2000_entities-3d.dwg").rysunek.obiekty if o.uchwyt == u)
            self.assertEqual({p[2] for p in o.geometria["narożniki"]}, {2.0})

    def test_blok_dynamiczny(self):
        n = {o.geometria.get("blok_dynamiczny") for o in wynik("2018_Dynblocks.dwg").rysunek.obiekty if o.typ == "INSERT"}
        self.assertIn("Door - Imperial", n)

    def test_obiekty_obcego_programu(self):
        w = wynik("2013_gh109_1.dwg")
        self.assertTrue(any("TCH_WALL" in p for p in powody(w, "częściowy")))


class Syntetyczny(unittest.TestCase):
    def setUp(self):
        self.w = wynik("syntetyczny_2000.dwg")
        self.r = self.w.rysunek

    def ob(self, typ, **k):
        return [o for o in self.r.obiekty if o.typ == typ and all(getattr(o, a) == b for a, b in k.items())]

    def test_warstwy(self):
        s = {x["nazwa"]: (x["wyłączona"], x["zamrożona"], x["zablokowana"]) for x in self.r.warstwy}
        self.assertEqual(s["UKRYTA"], (True, False, False))
        self.assertEqual(s["ZAMROŻONA"], (False, True, False))
        self.assertEqual(s["ZABLOKOWANA"], (False, False, True))
        self.assertEqual(len(self.ob("LINE", warstwa="UKRYTA")), 1)
        self.assertEqual(len(self.ob("CIRCLE", warstwa="ZAMROŻONA")), 1)

    def test_geometria(self):
        g = self.ob("LINE", warstwa="ŚCIANY")[0].geometria
        self.assertEqual((g["początek"], g["koniec"], g["długość"]), ([0, 0, 0], [4000, 3000, 0], 5000))

    def test_uklad_obiektu(self):
        """Okrąg narysowany „od spodu” ma w układzie globalnym odwrócony X."""
        o = [x for x in self.ob("CIRCLE") if x.geometria["promień"] == 3][0]
        self.assertEqual([round(v, 9) for v in o.geometria["środek"]], [-10, 20, 0])

    def test_polskie_teksty(self):
        self.assertIn("Łazienka Ø50 zażółć gęślą jaźń", [o.tekst.replace("⌀", "Ø").replace("ø", "Ø") for o in self.ob("TEXT")])

    def test_atrybuty_i_zagniezdzenia(self):
        n = sorted(o.geometria["atrybuty"]["NUMER"] for o in self.ob("INSERT") if o.geometria["blok"] == "DRZWI")
        self.assertEqual(n, ["D-01", "D-02"])
        k = sorted([round(v, 6) for v in z["punkt"]] for z in self.r.wstawienia_zagniezdzone if z["blok"] == "KLAMKA")
        self.assertEqual(k, [[1000, 80, 0], [2080, 0, 0]])

    def test_wymiar_nadpisany(self):
        d = self.ob("DIMENSION")
        self.assertEqual(sorted(x.geometria["tekst_nadpisany"] for x in d), [False, True])
        for x in d:
            self.assertAlmostEqual(x.geometria["zmierzono_z_geometrii"], 500)
        self.assertTrue(any("wpisany ręcznie" in p and "999" in p and "500" in p for p in powody(self.w)))

    def test_jednostki_nieustawione(self):
        self.assertEqual(self.r.jednostki["nazwa"], "nieustawione")
        self.assertTrue(any("nie są ustawione" in p for p in powody(self.w, "niepewny")))
        self.assertNotIn("rozmiar_modelu_w_metrach", self.r.jednostki)

    def test_rozmiar_modelu(self):
        """Rozmiar służy do oceny jednostki, więc musi objąć promienie, narożniki, wybrzuszenia i wymiary."""
        def ob(typ, **g):
            return Obiekt("1", typ, "0", "Model", geometria=g)

        def zas(o):
            p = list(jednostki._zasieg(o))
            return [round(f(v[i] for v in p), 6) for f in (min, max) for i in (0, 1)]
        self.assertEqual(zas(ob("CIRCLE", środek=[5, 5, 0], promień=2)), [3, 3, 7, 7])
        self.assertEqual(zas(ob("ARC", środek=[0, 0, 0], promień=1, kąt_początkowy=0, kąt_końcowy=180, początek=[1, 0, 0], koniec=[-1, 0, 0])), [-1, 0, 1, 1])
        self.assertEqual(zas(ob("LWPOLYLINE", punkty=[[0, 0, 0], [2, 0, 0]], wybrzuszenia=[1, 0], zamknięta=False)), [0, -1, 2, 0])
        self.assertEqual(zas(ob("ELLIPSE", środek=[0, 0, 0], oś_główna=[0, 4, 0], stosunek_osi=.5)), [-2, -4, 2, 4])
        self.assertAlmostEqual(self.r.jednostki["rozmiar_modelu_w_jednostkach"][1], 3090, delta=60)

    def test_porownanie_lapie_zmiany(self):
        def zmien(f):
            a, b = copy.deepcopy(self.r), copy.deepcopy(self.r)
            a.czytnik, b.czytnik = "A", "B"
            n = len(a.problemy)
            f(b)
            s = porownanie.porownaj(a, b)
            return s, " ".join(p.powod for p in a.problemy[n:])
        self.assertEqual(zmien(lambda b: None)[0]["różnice"], 0)
        linia = lambda b: next(o for o in b.obiekty if o.typ == "LINE")
        self.assertIn("widzi tylko A", zmien(lambda b: b.obiekty.remove(linia(b)))[1])
        self.assertIn("koniec", zmien(lambda b: linia(b).geometria["koniec"].__setitem__(0, linia(b).geometria["koniec"][0] + 2e-6))[1])
        self.assertEqual(zmien(lambda b: linia(b).geometria["koniec"].__setitem__(0, linia(b).geometria["koniec"][0] + 1e-7))[0]["różnice"], 0)
        self.assertIn("tekst", zmien(lambda b: setattr(next(o for o in b.obiekty if o.typ == "TEXT"), "tekst", "inny"))[1])
        self.assertIn("warstwa", zmien(lambda b: setattr(linia(b), "warstwa", "X"))[1])
        self.assertIn("zmierzono", zmien(lambda b: next(o for o in b.obiekty if o.typ == "DIMENSION").geometria.__setitem__("zmierzono_z_geometrii", 1))[1])

    def test_bilans_lapie_zgubiony_obiekt(self):
        """Usuwamy obiekt z DXF po konwersji: spis z DWG musi go wskazać."""
        prawdziwy = libredwg.konwertuj

        def psuj(dwg, kat):
            dxf, spis, kom, uw = prawdziwy(dwg, kat)
            t = dxf.read_bytes()
            i = t.index(b"LINE", t.index(b"ENTITIES"))
            pocz = t.rindex(b"0", 0, i)
            pocz = t.rindex(b"\n", 0, pocz) + 1
            kon = t.index(b"\n  0", i) + 1
            dxf.write_bytes(t[:pocz] + t[kon:])
            return dxf, spis, kom, uw
        with mock.patch.object(libredwg, "konwertuj", psuj), mock.patch.object(oda, "znajdz", return_value=None):
            w = silnik.przetworz(W / "syntetyczny_2000.dwg")
        self.assertEqual([p.typ for p in w.rysunek.problemy if "zginął przy zamianie" in p.powod], ["LINE"])

    def test_blad_jednego_obiektu(self):
        from cad.odczyt import geometria

        def awaria(e):
            raise RuntimeError("test")
        with mock.patch.dict(geometria.FUNKCJE, {"CIRCLE": awaria}), mock.patch.object(oda, "znajdz", return_value=None):
            w = silnik.przetworz(W / "syntetyczny_2000.dwg")
        k = [o for o in w.rysunek.obiekty if o.typ == "CIRCLE"]
        self.assertTrue(k and all(o.status == "nieodczytany" and o.surowe for o in k))
        self.assertTrue(w.rysunek.bilans["zgodny"])


@unittest.skipUnless(oda.znajdz(), "brak ODA File Converter")
class PrawdziwyODA(unittest.TestCase):
    """Prawdziwy program ODA, nie atrapa."""

    def test_zamiana_folderu_w_obie_strony(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "żółty rysunek"
            (f / "pod").mkdir(parents=True)
            shutil.copyfile(W / "syntetyczny_2000.dwg", f / "ściana.dwg")
            shutil.copyfile(W / "sample_2018.dxf", f / "pod" / "b.dxf")
            (f / "uszkodzony.dwg").write_bytes((W / "sample_2000.dwg").read_bytes()[:3000])
            przed = {p: p.read_bytes() for p in f.rglob("*.d*")}
            wy = []
            self.assertEqual(zamiana.main([str(f), "--na", "dxf", "--wersja", "2010", "--podfoldery"], wy.append), 1)
            self.assertEqual({p: p.read_bytes() for p in przed}, przed)
            z = f / "zamienione"
            self.assertEqual({str(p.relative_to(z)) for p in z.rglob("*") if p.is_file()}, {"ściana.dxf", str(Path("pod", "b.dxf"))}, wy)
            self.assertIn("Plików: 3, zamienionych: 2, w tym z zastrzeżeniem: 1, niezamienionych: 1", wy[-1])
            self.assertEqual(zamiana.main([str(z / "ściana.dxf"), "--na", "DWG", "--wersja", "2010"], wy.append), 0)
            dwg = z / "zamienione" / "ściana.dwg"
            self.assertEqual(zamiana.rozpoznaj(dwg), ("DWG", "AC1024"))
            a, b = (collections.Counter(o.typ for o in silnik.przetworz(p).rysunek.obiekty if o.miejsce == "Model") for p in (f / "ściana.dwg", dwg))
            self.assertEqual(a, b)
            self.assertEqual(zamiana.main([str(z / "ściana.dxf"), "--na", "DWG"], wy.append), 1)  # drugi raz nie nadpisuje
            self.assertIn("nie nadpisuję", wy[-2])

    def test_zamiana_kazda_wersja_i_typ(self):
        with tempfile.TemporaryDirectory() as t:
            for wer in oda.WERSJE:
                for typ in oda.TYPY:
                    with self.subTest(f"{wer} {typ}"):
                        cel = Path(t) / f"{wer}{typ}{oda.TYPY[typ]}"
                        zamiana.zamien(W / "sample_2000.dwg", cel, wer, typ, True)
                        self.assertEqual(zamiana.rozpoznaj(cel), (typ, oda.WERSJE[wer]))

    def konwertuj(self, plik, kod):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        return oda.konwertuj(plik, Path(t.name), kod)

    def test_zgodnosc_z_wzorcowym_dxf(self):
        """84: stan rzutni nieaktywnego arkusza; oba czytniki zgodnie podają 1, wzorzec 0."""
        for r, kod in (("2000", "AC1015"), ("2004", "AC1018"), ("2007", "AC1021"), ("2010", "AC1024"), ("2013", "AC1027"), ("2018", "AC1032")):
            with self.subTest(r):
                dxf, _, _, uwagi = self.konwertuj(W / f"example_{r}.dwg", kod)
                self.assertEqual(uwagi, [])
                a, _ = odczytaj(dxf, "ODA", W)
                b, _ = odczytaj(W / f"example_{r}.dxf", "wzorzec", W)
                n = len(a.problemy)
                s = porownanie.porownaj(a, b)
                self.assertEqual((s["porównane"], {q.uchwyt for q in a.problemy[n:]}), (226, {"84"}))

    def test_porownanie_czytnikow(self):
        """Dokładna lista prawdziwych różnic: ani nowych, ani wyciszonych."""
        zwykle = {"430", "894"}
        oczekiwane = {f"example_{r}": zwykle for r in (2000, 2004, 2007, 2010, 2013, 2018)}
        oczekiwane |= {"2000_entities-3d": {"39"}, "2013_gh44-error": {""}}
        for p in WSZYSTKIE:
            if p.stem in ("example_r13", "example_r14"):
                continue
            with self.subTest(p.name):
                st, h = p.stat().st_mtime_ns, odcisk(p)
                w = silnik.przetworz(p)
                self.assertEqual(w.rysunek.czytnik, "LibreDWG" if p.stem == "r14_v" else "ODA")
                self.assertTrue(w.rysunek.bilans["zgodny"])
                self.assertIsNotNone(w.rysunek.bilans["w_dwg"])
                self.assertEqual({q.uchwyt for q in w.rysunek.problemy if q.kategoria == "różnica"}, oczekiwane.get(p.stem, set()))
                self.assertEqual((st, h), (p.stat().st_mtime_ns, odcisk(p)))

    def test_obiekt_zgubiony_przez_oda(self):
        """ODA pomija SHAPE bez pliku kształtów i nic o tym nie mówi: ma to wykryć spis z LibreDWG."""
        w = silnik.przetworz(W / "2000_entities-3d.dwg")
        self.assertEqual([(p.typ, p.uchwyt) for p in w.rysunek.problemy if p.kategoria == "nieodczytany"], [("SHAPE", "39")])
        self.assertEqual(w.liczba("nieodczytany"), 1)

    def test_stare_wersje(self):
        """R13/R14: ODA rozbija wymiar łuku i tabelę na bloki, dlatego główny jest LibreDWG."""
        for n in ("example_r13.dwg", "example_r14.dwg"):
            with self.subTest(n):
                w = silnik.przetworz(W / n)
                self.assertEqual(w.rysunek.czytnik, "LibreDWG")
                self.assertTrue({"399", "4F2"} <= {p.uchwyt for p in w.rysunek.problemy if p.kategoria == "różnica"})
                self.assertGreater(w.porownanie["zgodne"], 200)

    def test_uszkodzony_plik(self):
        dane = (W / "example_2010.dwg").read_bytes()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            p = Path(t) / "x.dwg"
            p.write_bytes(dane[:len(dane) // 2])
            with self.assertRaises(BladCzytnika) as b:
                self.konwertuj(p, "AC1024")
            self.assertNotIn("bez podania powodu", str(b.exception))
            # Uszkodzenie, przy którym ODA odmawia, a LibreDWG czyta: wynik z drugiego czytnika i jawny wpis.
            i = len(dane) * 8 // 10
            p.write_bytes(dane[:i] + b"\xff" * 3000 + dane[i + 3000:])
            w = silnik.przetworz(p)
            self.assertEqual((w.rysunek.czytnik, w.porownanie), ("LibreDWG", None))
            self.assertTrue(any("needs recovery" in x for x in powody(w, "ostrzeżenie")))

    @unittest.skipUnless(sys.platform == "win32", "tylko Windows")
    def test_bez_okna(self):
        import ctypes
        import threading
        from ctypes import wintypes
        u, okna, koniec = ctypes.windll.user32, set(), threading.Event()

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def sprawdz(h, _):
            if u.IsWindowVisible(h):
                b = ctypes.create_unicode_buffer(200)
                u.GetClassNameW(h, b, 200)
                tyt = ctypes.create_unicode_buffer(200)
                u.GetWindowTextW(h, tyt, 200)
                if "ODA" in tyt.value and b.value.startswith("Qt"):
                    okna.add((tyt.value, b.value))
            return True

        def patrz():
            while not koniec.wait(0.005):
                u.EnumWindows(sprawdz, 0)
        w = threading.Thread(target=patrz)
        w.start()
        try:
            self.konwertuj(W / "2018_Dynblocks.dwg", "AC1032")
        finally:
            koniec.set()
            w.join()
        self.assertEqual(okna, set())


class Pliki(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)

    def test_eksport(self):
        p = self.t / "Rzut parteru ąęł.dwg"
        shutil.copyfile(W / "syntetyczny_2000.dwg", p)
        with mock.patch.object(oda, "znajdz", return_value=None):
            w = silnik.przetworz(p)
        a, b = silnik.zapisz(w, p), silnik.zapisz(w, p)
        self.assertNotEqual(a, b)
        d = json.loads((a / "dane.json").read_text("utf-8"))
        self.assertEqual(len(d["dane"]["obiekty"]), len(w.rysunek.obiekty))
        x = openpyxl.load_workbook(a / "tabele.xlsx")
        self.assertEqual(x["Obiekty"].max_row - 1, len(w.rysunek.obiekty))
        self.assertEqual(x["Raport"].max_row - 1, len(w.rysunek.problemy))
        kom = [c for r in x["Teksty"].iter_rows() for c in r if c.value == "=1+1"]
        self.assertTrue(kom and all(c.data_type == "s" for c in kom))
        h = (a / "raport.html").read_text("utf-8")
        self.assertIn("bez weryfikacji krzyżowej", h)

    def test_zle_pliki(self):
        zly = self.t / "zly.dwg"
        zly.write_bytes(b"to nie jest rysunek")
        with self.assertRaises(BladCzytnika):
            silnik.przetworz(zly)
        dane = (W / "example_2010.dwg").read_bytes()
        for n in (100, 5000, len(dane) // 2):
            ur = self.t / f"uciety{n}.dwg"
            ur.write_bytes(dane[:n])
            with self.subTest(n), mock.patch.object(oda, "znajdz", return_value=None):
                try:
                    w = silnik.przetworz(ur)
                except BladCzytnika:
                    continue
                self.assertGreater(w.liczba("nieodczytany", "niepewny"), 0)

    def test_uszkodzona_bryla(self):
        """Jedna zepsuta bryła 3D nie może zablokować odczytu całego rysunku."""
        dane = (W / "example_2010.dwg").read_bytes()
        i = len(dane) * 7 // 10
        p = self.t / "x.dwg"
        p.write_bytes(dane[:i] + b"\xff" * 3000 + dane[i + 3000:])
        with mock.patch.object(oda, "znajdz", return_value=None):
            w = silnik.przetworz(p)
        self.assertGreater(len(w.rysunek.obiekty), 200)
        self.assertTrue(any("bryły jest uszkodzony" in x for x in powody(w, "niepewny")))

    def test_pytaj(self):
        from rdzen.pytaj import pytaj

        def zapytaj(*a):
            wy = []
            self.assertEqual(pytaj([str(f), *a], wy.append), 0)
            return wy
        f = silnik.zapisz(wynik("syntetyczny_2000.dwg"), W / "syntetyczny_2000.dwg", self.t)
        self.assertEqual(json.loads(zapytaj("podsumowanie")[0])["jednostki"]["nazwa"], "nieustawione")
        self.assertIn("D-01", zapytaj("wstawienia", "--szukaj", "D-01")[0])
        self.assertEqual(len(zapytaj("wymiary")), 3)
        n = zapytaj("obiekty", "--miejsce", "Model", "--niewidoczne")
        self.assertEqual(len(n), 3)
        self.assertTrue(any("warstwa wyłączona" in x for x in n) and any("warstwa zamrożona" in x for x in n))
        self.assertIn("pokazano 1 z", zapytaj("obiekty", "--limit", "1")[-1])
        self.assertIn("--od 1", zapytaj("obiekty", "--limit", "1")[-1])
        self.assertTrue(any('"LINE"' in x for x in zapytaj("obiekty", "--policz", "typ")))

    def test_brak_czytnikow(self):
        with mock.patch.object(libredwg, "znajdz", return_value=None), mock.patch.object(oda, "znajdz", return_value=None):
            with self.assertRaises(BladCzytnika):
                silnik.przetworz(W / "sample_2000.dwg")

    def atrapa_oda(self, zmiana):
        """Udaje ODA: ten sam układ parametrów, DXF z LibreDWG z jedną zmianą."""
        kat = libredwg.znajdz()
        (self.t / "a.py").write_text(
            "import subprocess,sys,pathlib\n"
            "we,wy,wer,fmt,rek,audit,filtr=sys.argv[1:]\n"
            "assert (fmt,rek,audit)==('DXF','0','0')\n"
            "o=pathlib.Path(wy)/'rysunek.dxf'\n"
            f"subprocess.run([r'{kat / 'dwg2dxf.exe'}','-y','-o',str(o),str(pathlib.Path(we)/filtr)],check=True,capture_output=True)\n"
            f"o.write_bytes(o.read_bytes().replace({zmiana[0]!r},{zmiana[1]!r}))\n", "utf-8")
        cmd = self.t / "oda.cmd"
        # cmd.exe nie czyta UTF-8, więc ścieżka .venv z polskim znakiem by nie zadziałała
        cmd.write_text(f'@"{sys._base_executable}" "{self.t / "a.py"}" %*\n', "utf-8")
        return mock.patch.object(oda, "znajdz", return_value=cmd)

    def test_dwa_czytniki(self):
        with self.atrapa_oda((b"D-02", b"D-02")):
            w = silnik.przetworz(W / "syntetyczny_2000.dwg")
        self.assertEqual(w.porownanie["różnice"], 0)
        self.assertGreater(w.porownanie["porównane"], 10)
        with self.atrapa_oda((b"D-02", b"D-03")):
            w = silnik.przetworz(W / "syntetyczny_2000.dwg", "ODA")
        self.assertEqual(w.rysunek.czytnik, "ODA")
        self.assertTrue(any("D-03" in p and "D-02" in p for p in powody(w, "różnica")))

    def test_wybor_czytnika(self):
        self.assertEqual([silnik.domyslny(k) for k in ("AC1012", "AC1014", "AC1015", "AC1032")], ["LibreDWG", "LibreDWG", "ODA", "ODA"])
        with self.atrapa_oda((b"D-02", b"D-02")):
            self.assertEqual(silnik.przetworz(W / "syntetyczny_2000.dwg").rysunek.czytnik, "ODA")
        w = wynik("syntetyczny_2000.dwg")  # bez ODA: przejście na drugi czytnik i wpis w raporcie
        self.assertEqual(w.rysunek.czytnik, "LibreDWG")
        self.assertTrue(any("czytnik główny ODA nie zadziałał" in p for p in powody(w, "ostrzeżenie")))

    def test_blad_oda_z_pliku_err(self):
        def bez_wyniku(polecenie, cwd, limit):
            (Path(polecenie[2]) / "rysunek.dxf.err").write_text("plik uszkodzony", "utf-8")
            return 0, ""
        with mock.patch.object(oda, "znajdz", return_value=Path("oda.exe")), mock.patch.object(oda, "uruchom", bez_wyniku):
            with self.assertRaisesRegex(BladCzytnika, "plik uszkodzony"):
                oda.konwertuj(W / "sample_2000.dwg", self.t, "AC1015")

    def zamien(self, *argi):
        wy = []
        return zamiana.main([str(x) for x in argi], wy.append), "\n".join(wy)

    def test_zamiana_sprawdza_przed_startem(self):
        """Na złych argumentach ODA czeka bez końca, więc nie wolno go wtedy uruchomić."""
        (self.t / "p").mkdir()
        zly = self.t / "zly.dwg"
        zly.write_text("to nie rysunek", "utf-8")
        plik = W / "sample_2000.dwg"
        with mock.patch.object(oda, "uruchom", side_effect=AssertionError("ODA uruchomiony")), mock.patch.object(oda, "znajdz", return_value=Path("oda.exe")), mock.patch("sys.stderr", io.StringIO()):
            for argi, kod in (((plik, "--na", "PDF"), 2), ((plik, "--na", "DWG", "--wersja", "2024"), 2), ((self.t / "p", "--na", "DWG"), 2), ((self.t / "nie ma.dwg", "--na", "DXF"), 2),
                              ((zly, "--na", "DXF"), 1), ((plik,), 2)):
                self.assertEqual(self.zamien(*argi)[0], kod, argi)
            for wer, typ in (("ACAD11", "DXF"), ("ACAD9", "DWG"), ("ACAD2018", "PDF")):
                with self.assertRaises(BladCzytnika):
                    oda.przeksztalc(plik, self.t / "r", wer, typ)

    def test_zamiana_nie_wierzy_kodowi_zero(self):
        def zla(polecenie, cwd, limit):
            (Path(polecenie[2]) / "rysunek.dxf").write_bytes(tresc)
            return 0, ""
        dobry = (W / "sample_2000.dxf").read_bytes()
        with mock.patch.object(oda, "znajdz", return_value=Path("oda.exe")), mock.patch.object(oda, "uruchom", zla):
            for tresc, slowo in ((b"", "nie utworzył"), (b"cos", "nieznany plik"), (dobry, "AC1015 zamiast DXF AC1032"), (dobry[:-20], "niepełny")):
                wer = "2000" if slowo == "niepełny" else "2018"
                kod, t = self.zamien(W / "sample_2000.dwg", "--na", "DXF", "--wersja", wer, "--wynik", self.t / "w")
                self.assertEqual(kod, 1)
                self.assertIn(slowo, t)
                self.assertFalse(list((self.t / "w").glob("*")) if (self.t / "w").exists() else [])

    def test_limit_czasu_zamyka_potomkow(self):
        znak = self.t / "zyje.txt"
        (self.t / "d.py").write_text(f"import time\ntime.sleep(8)\nopen(r'{znak}','w').close()\n", "utf-8")
        (self.t / "r.py").write_text(f"import subprocess,sys\nsubprocess.run([sys.executable, r'{self.t / 'd.py'}'])\n", "utf-8")
        t = time.time()
        with self.assertRaisesRegex(BladCzytnika, "limit czasu 3 s"):
            uruchom([sys._base_executable, self.t / "r.py"], self.t, limit=3)
        self.assertLess(time.time() - t, 8)
        time.sleep(9)
        self.assertFalse(znak.exists())

    def test_przenumerowane_uchwyty(self):
        a, b = (copy.deepcopy(wynik("syntetyczny_2000.dwg").rysunek) for _ in range(2))
        a.czytnik, b.czytnik = "A", "B"
        o = next(o for o in b.obiekty if o.typ == "LINE")
        o.uchwyt = "FFFF"
        s = porownanie.porownaj(a, b)
        self.assertEqual(s["różnice"], 0)
        self.assertTrue(any("inny uchwyt" in p.powod for p in a.problemy))
        o.geometria["koniec"][0] += 1  # inna treść = prawdziwa różnica
        self.assertGreater(porownanie.porownaj(a, b)["różnice"], 0)

    def test_xref(self):
        (self.t / "podklad.dwg").write_bytes(b"x")
        self.assertTrue(szukaj_pliku("podklad.dwg", self.t))
        self.assertTrue(szukaj_pliku(r"X:\\projekty\\podklad.dwg", self.t))
        self.assertIsNone(szukaj_pliku("inny.dwg", self.t))
        self.assertIsNone(szukaj_pliku(r"\\\\serwer\\x\\inny.dwg", self.t))
        import ezdxf
        doc = ezdxf.new("R2010")
        doc.add_xref_def("podklad.dwg", "PODKLAD")
        doc.add_xref_def("brakujacy.dwg", "BRAK")
        doc.saveas(self.t / "x.dxf")
        r, _ = odczytaj(self.t / "x.dxf", "test", self.t)
        self.assertEqual({x["nazwa"]: x["stan"] for x in r.xref}, {"PODKLAD": "znaleziony", "BRAK": "BRAK"})
        self.assertTrue(any("brakujacy.dwg" in p.powod and p.kategoria == "ostrzeżenie" for p in r.problemy))


if __name__ == "__main__":
    unittest.main()
