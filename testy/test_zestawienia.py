"""Zestawienia: rewizje, przedmiar, zgodność. Wartości oczekiwane policzono ręcznie z wymiarów wpisanych w teście."""
import collections
import json
import math
import re
import sys
import unittest
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

import ezdxf
import openpyxl
import xlsxwriter

import test_cad_dwg  # noqa: F401 – ustawia ścieżkę do kodu
from test_cad_dxf import Baza as BazaCad
from test_cad_dxf import bez_oda
from rdzen import rejestr
from rdzen.narzedzia import odcisk
from rdzen.zapis import nowy_folder, zapisz_json
from zestawienia import geometria, polecenie

TU = Path(__file__).resolve().parent
IFC = (TU / "wzorce_bim" / "dom_ifc4.ifc").read_text("ascii")
G = "0WzorzecBIM000000000"
NAG = ["Lp.", "Podstawa", "Opis robót", "J.m.", "Ilość", "Cena jedn. [zł]", "Wartość [zł]"]


class Baza(BazaCad):
    def uruchom(self, *argi, kod=None):
        """(kod, tekst odpowiedzi, dane.json z folderu wyniku)."""
        w = []
        with bez_oda():
            k = polecenie.main([*map(str, argi), *([] if "--wzor-mapy" in argi or "--wynik" in argi else ["--wynik", str(self.t / "wy")])], w.append)
        t = "\n".join(w)
        if kod is not None:
            self.assertEqual(k, kod, t)
        m = re.search(r"Wyniki: (.+)", t)
        self.folder = Path(m[1]) if m else None
        return k, t, json.loads((self.folder / "dane.json").read_text("utf-8")) if m else None

    def arkusz(self, plik, nazwa):
        ks = openpyxl.load_workbook(self.folder / plik)
        w = [list(r) for r in ks[nazwa].iter_rows(values_only=True)]
        ks.close()
        return [dict(zip(w[0], x)) for x in w[1:]]

    def zapisz_tekst(self, t, nazwa):
        (self.t / nazwa).write_text(t, "utf-8")
        return self.t / nazwa

    def xlsx(self, wiersze, nazwa="k.xlsx", tytul="KOSZTORYS OFERTOWY"):
        ks = xlsxwriter.Workbook(self.t / nazwa)
        a = ks.add_worksheet("Arkusz1")
        for i, w in enumerate([[tytul], NAG, *wiersze]):
            for j, v in enumerate(w):
                if isinstance(v, str) and v.startswith("="):
                    a.write_formula(i, j, v, None, w[4] * w[5])
                elif v is not None:
                    a.write(i, j, v)
        ks.close()
        return self.t / nazwa

    def folder_wyniku(self, plik, **opcje):
        with bez_oda():
            w = rejestr.odczytaj(plik, **opcje)
        cel = nowy_folder(self.t, Path(plik).stem + "_odczyt")
        zapisz_json(w, cel / "dane.json")
        return cel


def zmiany(d, rodzaj=None):
    return [o for o in d["dane"]["obiekty"] if rodzaj in (None, o["rodzaj"])]


def pola(o):
    return {z["pole"]: (z["bylo"], z["jest"]) for z in o["zmiany"]}


def rysunek(wersja="R2010", jednostka=4, odwrotnie=False, zmien=lambda m, d: None):
    """Rysunek z obiektami w stałej treści; odwrotnie: te same obiekty zapisane w innej kolejności, więc z innymi uchwytami."""
    d = ezdxf.new(wersja)
    d.header["$INSUNITS"] = jednostka
    d.layers.add("SCIANY")
    d.layers.add("OPISY")
    b = d.blocks.new("OKNO")
    b.add_line((0, 0), (90, 0))
    b.add_attdef("NR", (0, 0))
    m = d.modelspace()
    kroki = [lambda: m.add_line((0, 0), (3000, 4000), dxfattribs={"layer": "SCIANY"}), lambda: m.add_line((0, 0), (1000, 0), dxfattribs={"layer": "SCIANY"}),
             lambda: m.add_circle((500, 500), 100, dxfattribs={"layer": "SCIANY"}), lambda: m.add_text("Kuchnia", dxfattribs={"height": 10, "layer": "OPISY"}).set_placement((10, 20)),
             lambda: m.add_text("Salon", dxfattribs={"height": 10, "layer": "OPISY"}).set_placement((900, 20)),
             lambda: m.add_lwpolyline([(0, 0), (2000, 0), (2000, 1000), (0, 1000)], close=True, dxfattribs={"layer": "SCIANY"}),
             lambda: m.add_blockref("OKNO", (100, 200)).add_auto_attribs({"NR": "O-1"}), lambda: m.add_blockref("OKNO", (700, 200)).add_auto_attribs({"NR": "O-2"})]
    for k in reversed(kroki) if odwrotnie else kroki:
        k()
    zmien(m, d)
    return d


class RewizjeCad(Baza):
    def pary(self, a, b, *opcje, kod=None):
        return self.uruchom("rewizje", self.plik(a, "a.dxf"), self.plik(b, "b.dxf"), *opcje, kod=kod)

    def test_identyczne(self):
        p = self.plik(rysunek(), "a.dxf")
        (self.t / "b.dxf").write_bytes(p.read_bytes())
        k, t, d = self.uruchom("rewizje", p, self.t / "b.dxf", kod=0)
        self.assertEqual(zmiany(d), [])
        self.assertIn("Nie znaleziono różnic", t)
        self.assertTrue(d["dane"]["bilans"]["zgodny"])

    def test_wzorce_identyczne(self):
        """Prawdziwe pliki porównane ze sobą: zero różnic także przy blokach dynamicznych, tabelach i powtórzonych obiektach."""
        for n in ("wzorce/example_2018.dxf", "wzorce/example_r14.dxf", "wzorce_bim/dom_ifc4.ifc", "wzorce_kosztorys/przyklad.ath", "wzorce_harmonogram/budowa.xer", "wzorce_harmonogram/garaz.xml", "wzorce_obliczenia/belki_i_ramy.json"):
            with self.subTest(n):
                _, t, d = self.uruchom("rewizje", TU / n, TU / n)
                self.assertEqual(zmiany(d), [], t)
                # $TDCREATE: odczyt CAD podaje dziś chwilę odczytu zamiast daty z pliku (błąd zgłoszony osobno).
                self.assertEqual([x["pole"] for x in d["dane"]["zmiany_zapisu"] if x["pole"] != "naglowek.$TDCREATE"], [])
                for tryb in ("adres", "tresc"):
                    self.assertEqual(zmiany(self.uruchom("rewizje", TU / n, TU / n, "--dopasuj", tryb)[2]), [])

    def test_rozny_zapis_nie_zaslania_tresci(self):
        """Inny format lub wersja daje dziesiątki różnic zapisu; zmieniony tekst ma być na początku, a nie wśród nich."""
        a = self.plik(rysunek("R2000"), "a.dxf")
        b = self.plik(rysunek("R2018", zmien=lambda m, d: setattr(m.query("TEXT")[0].dxf, "text", "Kuchnia C35/45")), "b.dxf")
        _, t, d = self.uruchom("rewizje", a, b)
        ob = d["dane"]["obiekty"]
        tresc = [o for o in ob if o["kategoria"] == "treść"]
        self.assertEqual([(o["rodzaj"], o["zmiany"][0]["jest"]) for o in tresc], [("zmieniono", "Kuchnia C35/45")], t)
        self.assertGreater(len(ob), 1)
        self.assertEqual(ob[0]["kategoria"], "treść")
        # ten sam format i czytnik: pole dodane w jednym pliku jest zmianą projektu
        c = self.plik(rysunek("R2000", zmien=lambda m, d: setattr(m.query("LINE")[0].dxf, "color", 1)), "c.dxf")
        self.assertEqual([o["kategoria"] for o in self.uruchom("rewizje", a, c)[2]["dane"]["obiekty"]], ["treść"])

    def test_wprowadzone_zmiany(self):
        """Ten sam plik zmieniony w miejscu: przesunięty koniec linii, tekst, atrybut, warstwa; jeden obiekt usunięty, jeden dodany."""
        a = self.plik(rysunek(), "a.dxf")
        d = ezdxf.readfile(a)
        m = d.modelspace()
        linie, teksty, okna = list(m.query("LINE")), list(m.query("TEXT")), list(m.query("INSERT"))
        linie[0].dxf.end = (3000, 4500)
        teksty[0].dxf.text = "Kuchnia z jadalnią"
        okna[1].attribs[0].dxf.text = "O-9"
        m.query("LWPOLYLINE")[0].dxf.layer = "OPISY"
        ub = m.query("CIRCLE")[0]
        h_kola = ub.dxf.handle
        m.delete_entity(ub)
        nowa = m.add_line((5, 5), (6, 6))
        h = {k: v.dxf.handle for k, v in (("l", linie[0]), ("t", teksty[0]), ("i", okna[1]), ("p", m.query("LWPOLYLINE")[0]), ("n", nowa))}
        _, _, w = self.uruchom("rewizje", a, self.plik(d, "b.dxf"), kod=1)
        zm = {o["adres_a"]: pola(o) for o in zmiany(w, "zmieniono") if o["lista"] == "obiekty"}
        self.assertEqual(set(zm), {h["l"], h["t"], h["i"], h["p"]})
        self.assertEqual(zm[h["l"]], {"geometria.koniec[1]": (4000.0, 4500.0), "geometria.długość": (5000.0, math.sqrt(3000 ** 2 + 4500 ** 2))})
        self.assertEqual(zm[h["t"]]["tekst"], ("Kuchnia", "Kuchnia z jadalnią"))
        self.assertEqual(zm[h["i"]], {"geometria.atrybuty.NR": ("O-2", "O-9")})
        self.assertEqual(zm[h["p"]], {"warstwa": ("SCIANY", "OPISY")})
        self.assertEqual([(o["adres_a"], o["typ"]) for o in zmiany(w, "usunięto")], [(h_kola, "CIRCLE")])
        self.assertEqual([(o["adres_b"], o["typ"]) for o in zmiany(w, "dodano")], [(h["n"], "LINE")])
        self.assertTrue(w["dane"]["bilans"]["zgodny"])
        self.assertEqual({x["Pole"]: x["Różnica"] for x in self.arkusz("rewizje.xlsx", "Zmienione pola")}["geometria.koniec[1]"], 500)

    def test_zapisane_od_nowa(self):
        """Inne uchwyty, ta sama treść: zero zmian; jedna przesunięta linia: jedna para usunięto/dodano, a zmieniony atrybut nie wybrany po cichu."""
        k, t, d = self.pary(rysunek(), rysunek(odwrotnie=True), kod=0)
        self.assertEqual(zmiany(d), [], t)
        self.assertIn("po treści", d["parametry"]["dopasowanie"])

        def zmien(m, d):
            m.query("TEXT")[0].dxf.text = "Pralnia"
            m.add_point((7, 7))
        _, _, d = self.pary(rysunek(), rysunek(odwrotnie=True, zmien=zmien), kod=1)
        z = zmiany(d)
        self.assertEqual([(o["rodzaj"], o["typ"]) for o in z], [("zmieniono", "TEXT"), ("dodano", "POINT")])
        self.assertEqual((pola(z[0])["tekst"], z[0]["dopasowanie"]), (("Salon", "Pralnia"), "geometria"))

    def test_niejednoznaczne(self):
        """Z trzech identycznych linii ubyła jedna, a plik zapisano od nowa: różnica jest, ale bez wskazania której."""
        def trzy(n):
            return lambda m, d: [m.add_line((1, 1), (2, 2)) for _ in range(n)]
        _, t, d = self.pary(rysunek(zmien=trzy(3)), rysunek(odwrotnie=True, zmien=trzy(2)), "--dopasuj", "tresc", kod=1)
        z = zmiany(d)
        self.assertEqual([(o["rodzaj"], o["typ"], o["status"]) for o in z], [("usunięto", "LINE", "niepewny")])
        self.assertIn("w tej wersji 3 obiektów o identycznej treści, w drugiej 2", z[0]["uwagi"][0])
        self.assertIn("Niejednoznacznych dopasowań: 1", t)
        # Dwa jednakowe teksty przesunięte: który jest który, nie wiadomo.

        def napisy(x):
            return lambda m, d: [m.add_text("A", dxfattribs={"height": 1}).set_placement((x + i, 0)) for i in (0, 50)]
        _, _, d = self.pary(rysunek(zmien=napisy(0)), rysunek(odwrotnie=True, zmien=napisy(7)), kod=1)
        self.assertEqual(sorted(o["rodzaj"] for o in zmiany(d)), ["dodano"] * 2 + ["usunięto"] * 2)
        self.assertTrue(all("pasuje 2" in " ".join(o["uwagi"]) for o in zmiany(d)))

    def test_tolerancja(self):
        def linia(x):
            return lambda m, d: m.add_line((0, 7), (x, 7))
        for a, b, tol, ile in ((10, 10.0000005, None, 0), (10, 10.01, None, 1), (10, 10.01, "0,01", 0), (10, 10.02, "0,01", 1), (0.4999995, 0.5000004, None, 0)):
            for odw in (False, True):
                with self.subTest((b, tol, odw)):
                    _, _, d = self.pary(rysunek(zmien=linia(a)), rysunek(odwrotnie=odw, zmien=linia(b)), *(["--tolerancja", tol] if tol else []))
                    self.assertEqual(len({(o["typ"]) for o in zmiany(d)}), ile)
                    self.assertEqual(d["parametry"]["tolerancja"], (tol or "0.000001").replace(",", "."))

    def test_jednostki_i_format(self):
        _, t, d = self.pary(rysunek(), rysunek("R2018", jednostka=6))
        self.assertIn("RÓŻNE JEDNOSTKI", t)
        self.assertLess(t.index("RÓŻNE JEDNOSTKI"), t.index("zmieniono"))
        self.assertIn("wersja formatu", t)
        self.assertIn("ustawienia i metadane", {o["lista"] for o in zmiany(d)})   # $INSUNITS
        k, t, _ = self.uruchom("rewizje", self.t / "a.dxf", TU / "wzorce_bim" / "dom_ifc4.ifc", kod=2)
        self.assertIn("nie do porównania", t)

    def test_warstwa(self):
        def wylacz(m, d):
            d.layers.get("SCIANY").off()
        _, _, d = self.pary(rysunek(), rysunek(zmien=wylacz), kod=1)
        self.assertEqual([(o["lista"], o["adres_a"], pola(o)) for o in zmiany(d)], [("warstwy", "SCIANY", {"wyłączona": (False, True)})])

    def test_wartosc_domyslna(self):
        """Program pominął przy zapisie atrybut równy domyślnemu (DXF: kod 72 i 73 MTEXT = 1): to nie jest zmiana. Inna wartość jest."""
        def tekst(**k):
            return lambda m, d: m.add_mtext("Opis", dxfattribs={"insert": (0, 0), "char_height": 5, **k})
        a = self.folder_wyniku(self.plik(rysunek(zmien=tekst()), "a.dxf"))
        for w, ile in ((1, 0), (3, 1)):
            d = json.loads((a / "dane.json").read_text("utf-8"))
            next(o for o in d["dane"]["obiekty"] if o["typ"] == "MTEXT")["wlasciwosci"]["flow_direction"] = w
            _, _, r = self.uruchom("rewizje", a, self.zapisz_tekst(json.dumps(d), "b.json"), kod=ile)
            self.assertEqual(len(zmiany(r)), ile)

    def test_uszkodzony_wynik(self):
        f = self.folder_wyniku(self.plik(rysunek(), "a.dxf"))
        for t in ("{", "{}", '{"schemat": 1, "modul": "cad", "format": "DXF", "dane": {"obiekty": [{}], "problemy": []}}', '{"schemat": 99, "dane": {"obiekty": [], "problemy": []}}'):
            (f / "dane.json").write_text(t, "utf-8")
            self.assertIn("BŁĄD", self.uruchom("rewizje", f, f, kod=2)[1])
            self.uruchom("przedmiar", f, kod=2)

    def test_foldery_i_oryginal(self):
        a, b = self.folder_wyniku(self.plik(rysunek(), "a.dxf")), self.folder_wyniku(self.plik(rysunek(zmien=lambda m, d: m.add_point((1, 1))), "b.dxf"))
        h = [odcisk(x / "dane.json") for x in (a, b)]
        _, _, d = self.uruchom("rewizje", a, b, kod=1)
        self.assertEqual([(o["rodzaj"], o["typ"]) for o in zmiany(d)], [("dodano", "POINT")])
        self.assertEqual(h, [odcisk(x / "dane.json") for x in (a, b)])


class RewizjeInne(Baza):
    def test_ifc(self):
        """Zmieniona ilość, usunięty element, nowa właściwość; numery rekordów przesunięte o 1000."""
        b = IFC.replace("IFCQUANTITYVOLUME('NetVolume',$,$,2.4,$)", "IFCQUANTITYVOLUME('NetVolume',$,$,2.7,$)")
        b = re.sub(r"#60=.*?;\n", "", b).replace("(#33,#60),$,#103", "(#33),$,#103").replace("IFCLABEL('REI 120')", "IFCLABEL('REI 60')")
        b = re.sub(r"#(\d+)", lambda m: f"#{int(m[1]) + 1000}", b)
        _, t, d = self.uruchom("rewizje", self.zapisz_tekst(IFC, "a.ifc"), self.zapisz_tekst(b, "b.ifc"), kod=1)
        z = {(o["rodzaj"], o["adres_a"]): pola(o) for o in zmiany(d)}
        self.assertEqual(z, {("zmieniono", G + "09"): {"ilosci.Qto_WallBaseQuantities.NetVolume.wartosc": (2.4, 2.7)}, ("zmieniono", G + "24"): {"zestawy.Pset_WallCommon.FireRating.wartosc": ("REI 120", "REI 60")},
                             ("usunięto", G + "16"): {}})
        self.assertTrue(all("#" in x["bylo"] or "#" in x["jest"] for x in d["dane"]["zmiany_zapisu"]))

    def test_ifc_nowe_guidy(self):
        """Eksport od nowa z innymi GUID: zero zmian, a zmieniona nazwa typu nie jest dopasowana na siłę."""
        b = IFC.replace("0WzorzecBIM", "1InneNumery")
        a = self.zapisz_tekst(IFC, "a.ifc")
        _, t, d = self.uruchom("rewizje", a, self.zapisz_tekst(b, "b.ifc"))
        self.assertEqual(zmiany(d), [], t)
        self.assertIn("po treści", d["parametry"]["dopasowanie"])
        _, _, d = self.uruchom("rewizje", a, self.zapisz_tekst(b.replace("ciana 30'", "ciana 25'"), "c.ifc"))
        # Ściany rozpoznane po nazwie. Typ stracił i GUID, i nazwę, więc jest tylko wskazany jako możliwy odpowiednik.
        self.assertEqual(sorted((o["rodzaj"], o["typ"]) for o in zmiany(d)), [("dodano", "IfcWallType"), ("usunięto", "IfcWallType"), *[("zmieniono", "IfcWallStandardCase")] * 2])
        self.assertTrue(all("możliwy odpowiednik" in o["uwagi"][0] for o in zmiany(d) if o["typ"] == "IfcWallType"))

    def test_ifc_przesuniety(self):
        """Położenie i kształt: przy plikach .ifc wykryte, przy folderach wyniku jest zastrzeżenie, że ich nie porównano."""
        b = IFC.replace("#34=IFCCARTESIANPOINT((0.,0.,0.))", "#34=IFCCARTESIANPOINT((500.,0.,0.))").replace("#49=IFCRECTANGLEPROFILEDEF(.AREA.,$,#48,1000.,300.)", "#49=IFCRECTANGLEPROFILEDEF(.AREA.,$,#48,900.,300.)")
        pa, pb = self.zapisz_tekst(IFC, "a.ifc"), self.zapisz_tekst(b, "b.ifc")
        _, _, d = self.uruchom("rewizje", pa, pb, kod=1)
        z = {o["adres_a"]: set(pola(o)) for o in zmiany(d)}
        # #35 jest też położeniem profilu ściany S2, więc zmienia się i kształt.
        self.assertEqual(z, {G + "10": {"geometria.położenie[3]", "geometria.odcisk_kształtu"}, G + "11": {"geometria.odcisk_kształtu"}})
        _, t, d = self.uruchom("rewizje", self.folder_wyniku(pa), self.folder_wyniku(pb), kod=1)
        self.assertEqual(zmiany(d), [])
        self.assertIn("NIE porównano", t)

    def test_ifc_jednostka_ilosci(self):
        b = IFC.replace("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)", "IFCSIUNIT(*,.VOLUMEUNIT.,.DECI.,.CUBIC_METRE.)")
        _, t, d = self.uruchom("rewizje", self.zapisz_tekst(IFC, "a.ifc"), self.zapisz_tekst(b, "b.ifc"), kod=1)
        self.assertIn("RÓŻNE JEDNOSTKI", t)
        self.assertIn("ilosci.Qto_WallBaseQuantities.NetVolume.jednostka", pola(zmiany(d)[0]))

    W = [[1, "KNR 2-01 0101-01", "Wykopy ręczne", "m3", 10.5, 20, "=E3*F3"], [2, "KNR 2-02 0201-01", "Ławy fundamentowe", "m3", 4, 300, "=E4*F4"], [3, "KNR 2-02 0301-01", "Ściany parteru", "m2", 50, 80, "=E5*F5"]]

    def test_kosztorys(self):
        """Wstawiona na początku pozycja przesuwa wiersze; zmiana ilości pozycji 3 z 50 na 55 ma być jedyną zmianą pozostałych."""
        b = [[None, "KNR 4-01 0001-01", "Rozbiórka ogrodzenia", "m", 7, 5, "=E3*F3"], *([*w[:6], w[6].replace(str(i + 3), str(i + 4))] for i, w in enumerate(self.W))]
        b[3][4] = 55
        _, t, d = self.uruchom("rewizje", self.xlsx(self.W, "a.xlsx"), self.xlsx(b, "b.xlsx"), kod=1)
        z = [o for o in zmiany(d) if o["lista"] == "obiekty"]
        self.assertEqual([(o["rodzaj"], o["tekst"]) for o in z], [("zmieniono", "Ściany parteru"), ("dodano", "Rozbiórka ogrodzenia")], t)
        self.assertEqual((z[0]["adres_a"], z[0]["adres_b"], pola(z[0])["pozycje.ilosc"], pola(z[0])["pozycje.wartosc"]), ("Arkusz1!5", "Arkusz1!6", ("50", "55"), ("4000", "4400")))
        self.assertEqual(len(zmiany(d)), 2)

    def test_xer(self):
        p = (TU / "wzorce_harmonogram" / "budowa.xer").read_bytes()
        nazwa = re.search(rb"Przy\xb3\xb9cze[^\t]*", p)[0]
        (self.t / "b.xer").write_bytes(p.replace(nazwa, b"Kanalizacja"))
        _, _, d = self.uruchom("rewizje", TU / "wzorce_harmonogram" / "budowa.xer", self.t / "b.xer", kod=1)
        z = zmiany(d)
        self.assertEqual([(o["rodzaj"], o["adres_a"]) for o in z], [("zmieniono", "TASK:1003")])
        self.assertEqual(pola(z[0])["tekst"][1], "Kanalizacja")

    def test_punkty(self):
        t = "1 5500000.00 7500000.00 100.00\n2 5500010.00 7500000.00 101.00\n3 5500020.00 7500000.00 102.00\n"
        a = self.zapisz_tekst(t, "a.txt")
        b = self.zapisz_tekst("9 5500005.00 7500000.00 99.00\n" + t.replace("101.00", "101.50"), "b.txt")
        fa, fb = (self.folder_wyniku(p, kolumny_punktow="nr,n,e,h", uklad_epsg=2178) for p in (a, b))
        _, tt, d = self.uruchom("rewizje", fa, fb, kod=1)
        z = [(o["rodzaj"], o["typ"], o["tekst"]) for o in zmiany(d) if o["typ"] == "PUNKT"]
        self.assertEqual(sorted(z), [("dodano", "PUNKT", "9"), ("zmieniono", "PUNKT", "2")], tt)

    def test_pdf(self):
        """Ten sam opis z dopisanym wierszem na początku i zmienionym betonem: reszta wierszy bez zmian mimo innych adresów."""
        sys.path.insert(0, str(TU / "wzorce_dokumenty"))
        import wzorce_pdf
        for n, w in (("a", ["Opis techniczny", "Beton C30/37", "Otulina 35 mm"]), ("b", ["Opis techniczny", "Beton C25/30", "Otulina 35 mm", "Zmiana A"])):
            c = wzorce_pdf._plotno(self.t / f"{n}.pdf")
            c.setFont("Arial", 11)
            for i, t in enumerate(w):
                c.drawString(60, 700 + 20 * i, t)
            c.save()
        _, t, d = self.uruchom("rewizje", self.t / "a.pdf", self.t / "a.pdf")
        self.assertEqual(zmiany(d), [], t)
        _, t, d = self.uruchom("rewizje", self.t / "a.pdf", self.t / "b.pdf", kod=1)
        teksty = [(o["rodzaj"], o["tekst"], [z["bylo"] for z in o["zmiany"] if z["pole"] == "tekst"]) for o in zmiany(d) if o["typ"] == "TEKST"]
        self.assertEqual(teksty, [("zmieniono", "Beton C25/30", ["Beton C30/37"]), ("dodano", "Zmiana A", [])], t)


class Geometria(unittest.TestCase):
    def ob(self, typ, geo, **wl):
        return {"typ": typ, "geometria": geo, "wlasciwosci": wl}

    def lw(self, pkt, wyb=None, zamk=True, **wl):
        return geometria.zmierz(self.ob("LWPOLYLINE", {"punkty": [[*p, 0.0] for p in pkt], "wybrzuszenia": wyb or [0.0] * len(pkt), "zamknięta": zamk}, **wl))

    def test_ksztalty(self):
        m = self.lw([(0, 0), (4, 0), (4, 3), (0, 3)])
        self.assertEqual((m.dlugosc, m.pole), (14, 12))
        m = self.lw([(0, 0), (2, 0)], [1.0, 1.0])     # dwa półkola: koło o promieniu 1
        self.assertAlmostEqual(float(m.dlugosc), 2 * math.pi, 12)
        self.assertAlmostEqual(float(m.pole), math.pi, 12)
        m = self.lw([(0, 0), (4, 0), (4, 2), (0, 2)], [0, 1.0, 0, 0])   # prostokąt 4×2 z półkolem o promieniu 1 na zewnątrz
        self.assertAlmostEqual(float(m.pole), 8 + math.pi / 2, 12)
        self.assertAlmostEqual(float(m.dlugosc), 10 + math.pi, 12)
        m = self.lw([(0, 0), (4, 0), (4, 2), (0, 2)], [0, -1.0, 0, 0])  # wcięte
        self.assertAlmostEqual(float(m.pole), 8 - math.pi / 2, 12)
        m = self.lw([(0, 0), (4, 0), (4, 2), (0, 2)], [0, -1.0, 0, 0], extrusion=[0, 0, -1])  # od spodu znak łuku jest odwrotny
        self.assertAlmostEqual(float(m.pole), 8 + math.pi / 2, 12)

    def test_daleko_od_zera(self):
        """Współrzędne geodezyjne: 10 × 10 m przy 5,5 i 7,5 mln."""
        x, y = 7512345.67, 5512345.89
        m = self.lw([(x, y), (x + 10, y), (x + 10, y + 10), (x, y + 10)])
        self.assertAlmostEqual(float(m.pole), 100, 6)

    def test_obrys_bledny(self):
        for pkt, powod in (([(0, 0), (2, 2), (2, 0), (0, 2)], "przecina"), ([(0, 0), (2, 0), (1, 1), (2, 2), (0, 2), (1, 1)], "styka"), ([(0, 0), (4, 0), (2, 0), (2, 2)], "cofa"), ([(0, 0), (1, 0)], "nie zamyka")):
            m = self.lw(pkt)
            self.assertIsNone(m.pole)
            self.assertIn(powod, m.braki[0][1])
            self.assertIsNotNone(m.dlugosc)
        self.assertIn("nie jest oznaczona jako zamknięta", self.lw([(0, 0), (1, 0), (1, 1), (0, 0)], zamk=False).braki[0][1])
        self.assertIsNone(self.lw([(0, 0), (1, 0), (1, 1)], extrusion=[1, 0, 0]).pole)

    def test_luk_elipsa(self):
        m = geometria.zmierz(self.ob("ARC", {"środek": [0, 0, 0], "promień": 2.0, "kąt_początkowy": 350.0, "kąt_końcowy": 80.0, "początek": [2 * math.cos(math.radians(350)), 2 * math.sin(math.radians(350)), 0], "koniec": [0, 2, 0]}))
        self.assertAlmostEqual(float(m.dlugosc), math.pi, 12)   # ćwiartka okręgu o promieniu 2
        e = {"środek": [0, 0, 0], "oś_główna": [3, 0, 0], "stosunek_osi": 0.5, "parametr_początkowy": 0.0, "parametr_końcowy": 2 * math.pi}
        m = geometria.zmierz(self.ob("ELLIPSE", e))
        self.assertAlmostEqual(float(m.pole), 4.5 * math.pi, 12)
        self.assertIsNone(m.dlugosc)
        self.assertIsInstance(geometria.zmierz(self.ob("ELLIPSE", {**e, "parametr_końcowy": 1.0})), str)

    def test_nalozone(self):
        def odc(*p):
            return [geometria.Odc((*a, 0.0), (*b, 0.0)) for a, b in p]
        w, _ = geometria.nalozone([(0, odc(((0, 0), (10, 0)))), (1, odc(((14, 0), (6, 0)))), (2, odc(((0, 0.5), (10, 0.5)))), (3, odc(((5, -5), (5, 5)))), (4, odc(((20, 20), (30, 30.0001)))), (5, odc(((22, 22), (25, 25))))], 0.001)
        self.assertEqual({k: round(v, 2) for k, v in w.items()}, {(0, 1): 4.0, (4, 5): 4.24})
        import random
        import time
        r, t = random.Random(1), time.perf_counter()
        pr = [(i, odc(((x := r.random() * 1e5, y := i * 0.5), (x + 3000, y)))) for i in range(20000)]
        w, _ = geometria.nalozone([*pr, (99999, pr[777][1])], 0.001)
        self.assertEqual(list(w), [(777, 99999)])
        self.assertLess(time.perf_counter() - t, 20)
        # kierunek tuż przy 180° i tuż przy 0° to ta sama prosta
        w, _ = geometria.nalozone([(0, odc(((0, 0), (10, 0.0001)))), (1, odc(((0, 0), (10, -0.0001))))], 0.001)
        self.assertEqual(list(w), [(0, 1)])


class PrzedmiarCad(Baza):
    def poz(self, d):
        return {(o["wielkosc"], o["nazwa"], o["warstwa"], o["typ"]): (D(o["ilosc"]).quantize(D("0.000001")).normalize(), o["jednostka"], o["obiektow"]) for o in d["dane"]["obiekty"]}

    def policz(self, doc, *opcje, kod=None):
        return self.uruchom("przedmiar", self.plik(doc), *opcje, kod=kod)

    def test_podstawowy(self):
        """Rysunek w mm: odcinki 5000 i 1000, koło r = 100, prostokąt 2000 × 1000, dwa okna."""
        _, t, d = self.policz(rysunek())
        p = self.poz(d)
        self.assertEqual(p[("długość", "", "SCIANY", "LINE")], (D(6), "m", 2))
        self.assertEqual(p[("długość", "", "SCIANY", "LWPOLYLINE")], (D(6), "m", 1))
        self.assertEqual(p[("pole", "", "SCIANY", "LWPOLYLINE")], (D(2), "m2", 1))
        self.assertEqual(p[("pole", "", "SCIANY", "CIRCLE")][0], D("0.031416"))      # π · 0,1²
        self.assertEqual(p[("długość", "", "SCIANY", "CIRCLE")][0], D("0.628319"))    # 2π · 0,1
        self.assertEqual(p[("sztuki", "OKNO", "0", "INSERT")], (D(2), "szt", 2))
        self.assertEqual(len(p), 6)
        self.assertIn("milimetry (z pliku", t)
        k = d["dane"]["bilans"]["Obiekty w układzie „Model”"]
        # Niezależny spis: 2 linie, koło, 2 teksty, polilinia, 2 wstawienia i 2 atrybuty
        self.assertEqual((k["w_źródle"], k["w_wyniku"], d["dane"]["bilans"]["zgodny"]), (10, 10, True))
        self.assertEqual([(x["Blok"], x["Atrybuty"], x["Sztuk"]) for x in self.arkusz("przedmiar.xlsx", "Bloki i atrybuty")], [("OKNO", "NR = O-1", 1), ("OKNO", "NR = O-2", 1)])
        uchwyty = {e.dxf.handle for e in ezdxf.readfile(self.t / "x.dxf").modelspace().query("LINE")}
        w = next(x for x in self.arkusz("przedmiar.xlsx", "Przedmiar") if x["Typ obiektu"] == "LINE")
        self.assertEqual((set(w["Numery obiektów źródłowych"].split(", ")), w["Ilość"]), (uchwyty, 6))
        # Odcinek 1000 leży na boku polilinii: zgłoszone, a nie odjęte.
        n = self.arkusz("przedmiar.xlsx", "Możliwe podwójne")
        self.assertEqual([x["Wspólna długość lub wartość"] for x in n], [1])
        self.assertIn("długości i pola obiektów wewnątrz bloków nie są liczone", json.dumps(d["dane"]["problemy"], ensure_ascii=False))

    def test_jednostka(self):
        k, t, _ = self.policz(rysunek(jednostka=0), kod=2)
        self.assertIn("--jednostka", t)
        _, t, d = self.policz(rysunek(jednostka=0), "--jednostka", "cm")
        self.assertEqual(self.poz(d)[("długość", "", "SCIANY", "LINE")][0], D(60))
        self.assertEqual(self.poz(d)[("pole", "", "SCIANY", "LWPOLYLINE")][0], D(200))
        self.assertIn("podał użytkownik", d["parametry"]["jednostka"])
        _, t, d = self.policz(rysunek(), "--jednostka", "cm", kod=1)
        self.assertIn("inna niż zapisana w pliku", json.dumps(d["dane"]["problemy"], ensure_ascii=False))
        self.assertEqual(self.policz(rysunek(), "--jednostka", "kg")[0], 2)
        _, _, d = self.policz(rysunek(), "--skala", "2")
        self.assertEqual((self.poz(d)[("długość", "", "SCIANY", "LINE")][0], self.poz(d)[("pole", "", "SCIANY", "LWPOLYLINE")][0]), (D(12), D(8)))

    def test_ukryte(self):
        def zmien(m, d):
            d.layers.add("STARE").off()
            d.layers.add("ZAMR").freeze()
            m.add_line((0, 0), (0, 7000), dxfattribs={"layer": "STARE"})
            m.add_line((0, 0), (0, 5000), dxfattribs={"layer": "ZAMR"})
            m.add_line((9000, 0), (9000, 3000), dxfattribs={"layer": "SCIANY", "invisible": 1})
        _, _, d = self.policz(rysunek(zmien=zmien))
        self.assertEqual(self.poz(d)[("długość", "", "SCIANY", "LINE")], (D(6), "m", 2))
        self.assertEqual(sorted(x["powod"] for x in d["dane"]["pominiete"] if "niewidoczny" in x["powod"]), ["niewidoczny (obiekt ukryty)", "niewidoczny (warstwa wyłączona: STARE)", "niewidoczny (warstwa zamrożona: ZAMR)"])
        _, _, d = self.policz(rysunek(zmien=zmien), "--z-ukrytymi")
        p = self.poz(d)
        self.assertEqual((p[("długość", "", "SCIANY", "LINE")][0], p[("długość", "", "STARE", "LINE")][0], p[("długość", "", "ZAMR", "LINE")][0]), (D(9), D(7), D(5)))

    def test_bloki(self):
        """Zestaw ma 2 klamki, wstawiony raz i w szyku 2 × 3: 7 zestawów, 14 klamek; do tego klamka wstawiona wprost."""
        def zmien(m, d):
            d.blocks.new("KLAMKA").add_line((0, 0), (1, 0))
            b = d.blocks.new("ZESTAW")
            b.add_blockref("KLAMKA", (0, 0))
            b.add_blockref("KLAMKA", (5, 0))
            m.add_blockref("ZESTAW", (0, 0))
            m.add_blockref("ZESTAW", (100, 100), dxfattribs={"row_count": 2, "column_count": 3, "row_spacing": 10, "column_spacing": 10})
            m.add_blockref("KLAMKA", (900, 900))
            m.add_blockref("KLAMKA", (900, 900))
        _, _, d = self.policz(rysunek(zmien=zmien))
        p = {(k[0], k[1]): v[0] for k, v in self.poz(d).items() if k[1]}
        self.assertEqual(p, {("sztuki", "OKNO"): 2, ("sztuki", "ZESTAW"): 7, ("sztuki", "KLAMKA"): 2, ("sztuki w innych blokach", "KLAMKA"): 14})
        z = [x["uchwyt"] for x in d["dane"]["zrodla"] if x["wielkosc"] == "sztuki w innych blokach"]
        self.assertTrue(len(z) == 4 and all(" > " in x for x in z))
        self.assertIn("w tym samym punkcie", " ".join(x["powod"] for x in d["dane"]["podwojne"]))
        self.assertEqual(dict(d["dane"]["kontrola"])["Te same wstawienia według listy czytnika"], 14)

    def test_bloki_ukryte(self):
        """Obiekt na warstwie 0 w bloku przejmuje warstwę wstawienia; plik zewnętrzny i blok na zamrożonej warstwie są wypisane, nie policzone."""
        def zmien(m, d):
            d.layers.add("ZAMR").freeze()
            d.blocks.new("KLAMKA")
            b = d.blocks.new("ZESTAW")
            b.add_blockref("KLAMKA", (0, 0))
            b.add_blockref("KLAMKA", (5, 0), dxfattribs={"layer": "ZAMR"})
            m.add_blockref("ZESTAW", (0, 0), dxfattribs={"layer": "SCIANY"})
            m.add_blockref("ZESTAW", (9, 0), dxfattribs={"layer": "ZAMR"})
            d.add_xref_def("obcy.dwg", "OBCY")
            m.add_blockref("OBCY", (0, 0))
        _, _, d = self.policz(rysunek(zmien=zmien))
        p = {(k[0], k[1], k[2]): v[0] for k, v in self.poz(d).items() if k[1] and k[1] != "OKNO"}
        self.assertEqual(p, {("sztuki", "ZESTAW", "SCIANY"): 1, ("sztuki w innych blokach", "KLAMKA", "SCIANY"): 1})
        self.assertEqual(sum(x["wielkosc"] == "sztuki w innych blokach" for x in d["dane"]["pominiete"]), 3)
        self.assertEqual(sum("xref" in x["powod"] for x in d["dane"]["pominiete"]), 1)

    def test_wzorce_wobec_ezdxf(self):
        """Długości i pola z prawdziwych plików wobec gęstego łamania krzywych w ezdxf (niezależny rachunek, przybliżony)."""
        from ezdxf import path
        from ezdxf.math import area
        n = 0
        for f in ("example_2018.dxf", "example_r14.dxf", "sample_2018.dxf"):
            _, _, d = self.uruchom("przedmiar", TU / "wzorce" / f, "--jednostka", "m")
            baza = ezdxf.readfile(TU / "wzorce" / f).entitydb
            for z in d["dane"]["zrodla"]:
                if z["wielkosc"] not in ("długość", "pole") or z["typ"] == "HATCH":
                    continue
                p = list(path.make_path(baza[z["uchwyt"]]).flattening(1e-4, segments=64))
                w = sum(a.distance(b) for a, b in zip(p, p[1:])) if z["wielkosc"] == "długość" else area(p)
                with self.subTest((f, z["uchwyt"], z["typ"], z["wielkosc"])):
                    self.assertAlmostEqual(float(z["w_pliku"]) / w, 1, 3)
                n += 1
        self.assertGreater(n, 30)

    def test_blok_dynamiczny(self):
        """Nazwa źródłowa zamiast *U…; liczby według spisu bloków z czytnika."""
        _, _, d = self.uruchom("przedmiar", TU / "wzorce" / "2018_Dynblocks.dwg", "--jednostka", "mm")
        with bez_oda():
            r = rejestr.odczytaj(TU / "wzorce" / "2018_Dynblocks.dwg").rysunek
        dyn = [o for o in r.obiekty if o.typ == "INSERT" and o.miejsce == "Model" and o.geometria.get("blok_dynamiczny")]
        self.assertTrue(dyn)
        for n in {o.geometria["blok_dynamiczny"] for o in dyn}:
            ile = sum(D(o["ilosc"]) for o in d["dane"]["obiekty"] if o["nazwa"] == n and o["wielkosc"] == "sztuki")
            self.assertEqual(ile, len([o for o in dyn if o.geometria["blok_dynamiczny"] == n and not self.pominiety(d, o)]))
        self.assertTrue(d["dane"]["bilans"]["zgodny"])

    def pominiety(self, d, o):
        return any(x["uchwyt"] == o.uchwyt for x in d["dane"]["pominiete"])

    def test_kreskowanie(self):
        """Pokój 5 × 4 m z wyspą 1 × 1 m; drugi z granicą z krawędzi 2 × 1 m i półkolem r = 0,5 m; trzeci z krzywą."""
        def zmien(m, d):
            h = m.add_hatch(dxfattribs={"layer": "POSADZKI", "hatch_style": 0})
            h.paths.add_polyline_path([(10000, 0), (15000, 0), (15000, 4000), (10000, 4000)], flags=1)
            h.paths.add_polyline_path([(11000, 1000), (12000, 1000), (12000, 2000), (11000, 2000)], flags=0)
            h = m.add_hatch(dxfattribs={"layer": "KRAWEDZIE"})
            e = h.paths.add_edge_path()
            e.add_line((20000, 0), (22000, 0))
            e.add_arc((22000, 500), 500, 270, 90, ccw=True)
            e.add_line((22000, 1000), (20000, 1000))
            e.add_line((20000, 1000), (20000, 0))
            h = m.add_hatch(dxfattribs={"layer": "KRZYWA"})
            h.paths.add_edge_path().add_ellipse((0, 0), (1000, 0), 0.5)
        _, _, d = self.policz(rysunek(zmien=zmien))
        p = self.poz(d)
        self.assertEqual(p[("pole", "", "POSADZKI", "HATCH")][0], D(19))
        self.assertAlmostEqual(float(p[("pole", "", "KRAWEDZIE", "HATCH")][0]), 2 + math.pi * 0.125, 6)
        self.assertEqual([x["warstwa"] for x in d["dane"]["pominiete"] if "krzywą" in x["powod"]], ["KRZYWA"])

    def test_nakladanie_pol(self):
        def zmien(m, d):
            for w in ("A", "B"):
                m.add_lwpolyline([(8000, 0), (9000, 0), (9000, 1000), (8000, 1000)], close=True, dxfattribs={"layer": w})
        _, t, d = self.policz(rysunek(zmien=zmien), kod=1)
        w = {x["jednostka"]: x["wspolne"] for x in d["dane"]["podwojne"] if "„A”" in x["powod"]}
        self.assertEqual(w, {"m": 4.0, "m2": 1.0})
        self.assertIn("Niczego nie odjęto", t)

    def test_uklad(self):
        def zmien(m, d):
            d.layout("Layout1").add_line((0, 0), (100, 0))
        self.assertIn("--skala", self.policz(rysunek(zmien=zmien), "--uklad", "Layout1", kod=2)[1])
        _, _, d = self.policz(rysunek(zmien=zmien), "--uklad", "layout1", "--skala", "50")
        self.assertEqual(self.poz(d), {("długość", "", "0", "LINE"): (D(5), "m", 1)})
        self.assertIn("nie ma układu", self.policz(rysunek(), "--uklad", "X", kod=2)[1])

    def test_pytaj_i_policz(self):
        """Wynik przedmiaru czytają zwykłe polecenia rdzenia."""
        from rdzen import policz
        self.policz(rysunek())
        w = []
        policz.policz([str(self.folder), "obiekty", "--pole", "ilosc", "--warstwa", "SCIANY", "--typ", "LINE"], w.append)
        self.assertEqual(json.loads(w[0])["suma"], "6")

    def test_zly_plik(self):
        self.assertIn("przedmiar robi się z rysunku", self.uruchom("przedmiar", TU / "wzorce_kosztorys" / "przyklad.ath", kod=2)[1])
        self.assertEqual(self.uruchom("przedmiar", self.zapisz_tekst("nic", "x.bin"), kod=2)[2], None)
        self.uruchom("przedmiar", self.t / "brak.dxf", kod=2)
        self.uruchom("przedmiar", kod=2)
        self.uruchom("inne", kod=2)
        p = self.plik(rysunek(), "u.dxf")
        t = p.read_bytes()
        p.write_bytes(t[:t.index(b"Salon")])   # urwany
        _, t, d = self.uruchom("przedmiar", p, "--jednostka", "mm")
        self.assertTrue(d is None or any("niepełny" in x["powod"] for x in d["dane"]["problemy"]))


class PrzedmiarIfc(Baza):
    def test_ilosci(self):
        _, t, d = self.uruchom("przedmiar", TU / "wzorce_bim" / "dom_ifc4.ifc", kod=1)
        p = {(o["wielkosc"], o["nazwa"], o["typ"], o["warstwa"], o["miejsce"]): (D(o["ilosc"]), o["jednostka"], o["zrodla"]) for o in d["dane"]["obiekty"]}
        s = ("IfcWallStandardCase", "Ściana 30", "Parter")
        self.assertEqual(p[("długość", "Length", *s)], (D(4), "m", [G + "09"]))      # 4000 mm
        self.assertEqual(p[("objętość", "GrossVolume", *s)][:2], (D(3), "m3"))
        self.assertEqual(p[("objętość", "NetVolume", *s)][:2], (D("2.4"), "m3"))
        self.assertEqual(p[("masa", "NetWeight", *s)][:2], (D(6000), "kg"))
        self.assertEqual(p[("pole", "NetFloorArea", "IfcSpace", "", "Parter")][:2], (D("21.5"), "m2"))
        self.assertEqual({k[2:]: v[0] for k, v in p.items() if k[0] == "sztuki"}, {s: 1, ("IfcWallStandardCase", "Ściana 30", "Piętro"): 1, ("IfcDoor", "", "Parter"): 1, ("IfcStair", "", "Parter"): 1,
                                                                                ("IfcStairFlight", "", "Parter"): 1, ("IfcSpace", "", "Parter"): 1, ("IfcBuildingElementProxy", "", ""): 1})
        # Bez ilości w pliku: ściana S2, drzwi, schody, bieg i element bez miejsca.
        self.assertEqual({x["uchwyt"] for x in d["dane"]["pominiete"] if "nie podaje ilości" in x["powod"]}, {G + n for n in ("10", "12", "13", "14", "16")})
        self.assertTrue(d["dane"]["bilans"]["zgodny"])

    def test_bez_jednostki(self):
        p = self.zapisz_tekst(IFC.replace("(#1,#2,#3,#4,#5,#6,#10)", "(#2,#3,#4,#5,#6,#10)"), "a.ifc")
        self.assertIn("--jednostka długość", self.uruchom("przedmiar", p, kod=2)[1])
        _, t, d = self.uruchom("przedmiar", p, "--jednostka", "długość=cm")
        o = next(o for o in d["dane"]["obiekty"] if o["wielkosc"] == "długość")
        self.assertEqual((D(o["ilosc"]), o["jednostka"]), (D(40), "m"))
        self.assertIn("podana przez użytkownika", o["metoda"])
        self.assertIn("podane przez użytkownika: długość=cm", t)
        self.assertIn("nie byłaby użyta", self.uruchom("przedmiar", TU / "wzorce_bim" / "dom_ifc4.ifc", "--jednostka", "długość=mm", kod=2)[1])

    def test_podwojne(self):
        """Ta sama ilość przy schodach i ich biegu; druga ilość o tej samej nazwie w zestawie ściany."""
        dod = ("#200=IFCQUANTITYVOLUME('NetVolume',$,$,1.,$);\n#201=IFCELEMENTQUANTITY('0WzorzecBIM00000000050',$,'Q',$,$,(#200));\n"
               "#202=IFCRELDEFINESBYPROPERTIES('0WzorzecBIM00000000051',$,$,$,(#57,#58),#201);\n")
        t = IFC.replace("ENDSEC;\nEND-ISO", dod + "ENDSEC;\nEND-ISO").replace("(#89,#90,#91,#92)", "(#89,#90,#91,#92,#203)").replace("#200=", "#203=IFCQUANTITYVOLUME('NetVolume',$,$,2.4,$);\n#200=")
        _, _, d = self.uruchom("przedmiar", self.zapisz_tekst(t, "a.ifc"), kod=1)
        self.assertEqual({(x["a"], x["b"]) for x in d["dane"]["podwojne"]}, {(G + "13", G + "14"), (G + "09", G + "09")})


class Zgodnosc(Baza):
    """Rysunek: ściany 6 m, posadzka 5 × 4 m, 2 okna, 1 słup. Kosztorys poniżej."""
    K = [[1, "KNR 0-19 1", "Okna PCV", "szt.", 2, 1, None], [2, "KNR 2-02 1", "Ściany z cegły", "m2", 15, 1, None], [3, "KNR 2-02 2", "Posadzki z płytek", "m2", 22, 1, None],
         [4, "KNR 2-02 3", "Malowanie", "kpl", 1, 1, None], [5, "KNR 0-19 2", "Drzwi", "szt", 3, 1, None], [6, "kalk. własna", "Sprzątanie", "m2", 20, 1, None]]

    def setUp(self):
        super().setUp()

        d = ezdxf.new("R2010")
        d.header["$INSUNITS"] = 6
        m = d.modelspace()
        m.add_line((0, 0), (0, 6), dxfattribs={"layer": "SCIANY"})
        m.add_lwpolyline([(1, 0), (6, 0), (6, 4), (1, 4)], close=True, dxfattribs={"layer": "POSADZKI"})
        for b, xy in (("OKNO", (1, 9)), ("OKNO", (2, 9)), ("SLUP", (3, 9))):
            if b not in d.blocks:
                d.blocks.new(b)
            m.add_blockref(b, xy)
        self.rys = self.plik(d, "r.dxf")
        self.kosz = self.xlsx(self.K)
        self.mapa = TU / "wzorce_zestawienia" / "mapa.json"

    def wyniki(self, d):
        return {o["lp"]: (o["wynik"], o["przedmiar"] and D(o["przedmiar"]).normalize(), o["roznica"] and D(o["roznica"]).normalize(), o["procent"] and D(o["procent"])) for o in d["dane"]["obiekty"] if o["adres"][:1] != "P"}

    def test_porownanie(self):
        _, t, d = self.uruchom("zgodnosc", self.rys, self.kosz, "--mapa", self.mapa, kod=1)
        w = self.wyniki(d)
        self.assertEqual(w["1"][:2], ("zgodne", 2))
        self.assertEqual(w["2"][:2], ("zgodne", 15))                      # 6 m × 2,5 m
        self.assertEqual(w["3"], ("różnica", 20, 2, D("10.00")))          # 22 wobec 20
        self.assertEqual(w["4"][0], "nie do porównania")                  # kpl i m
        self.assertEqual(w["5"][0], "brak w przedmiarze")
        self.assertEqual(w["6"][0], "bez powiązania w mapie")
        self.assertEqual(w["99"][0], "brak w kosztorysie")
        reszta = {(o["tekst"], D(o["przedmiar"])) for o in d["dane"]["obiekty"] if o["adres"][:1] == "P"}
        self.assertEqual(reszta, {("sztuki / SLUP / 0 / INSERT", 1), ("długość / POSADZKI / LWPOLYLINE", 18)})
        self.assertTrue(d["dane"]["bilans"]["zgodny"])
        self.assertIn("podany przez użytkownika", t + json.dumps(d, ensure_ascii=False))
        a = {x["Lp."]: x for x in self.arkusz("zgodnosc.xlsx", "Zgodność")}
        self.assertEqual((a["3"]["Różnica (kosztorys − przedmiar)"], a["3"]["Różnica % przedmiaru"]), (2, 10))
        self.assertEqual(len(a["1"]["Numery obiektów źródłowych"].split(", ")), 2)
        self.assertEqual(self.wyniki(self.uruchom("zgodnosc", self.rys, self.kosz, "--mapa", self.mapa, "--tolerancja", "10")[2])["3"][0], "zgodne")

    def test_z_folderu_przedmiaru(self):
        self.uruchom("przedmiar", self.rys)
        f = self.folder
        _, _, d = self.uruchom("zgodnosc", f, self.kosz, "--mapa", self.mapa, kod=1)
        self.assertEqual(self.wyniki(d)["3"], ("różnica", 20, 2, D("10.00")))
        self.assertIn("już policzony", self.uruchom("zgodnosc", f, self.kosz, "--skala", "2", kod=2)[1])

    def test_bez_mapy(self):
        _, t, d = self.uruchom("zgodnosc", self.rys, self.kosz, kod=1)
        self.assertEqual({v[0] for v in self.wyniki(d).values()}, {"bez powiązania w mapie"})
        p = [(x["lp"], x["nazwa"] or x["warstwa"]) for x in d["dane"]["propozycje"]]
        self.assertIn(("1", "OKNO"), p)            # ta sama ilość
        self.assertIn(("3", "POSADZKI"), p)        # wspólny początek słowa
        self.assertIn("NIE są użyte", t)
        self.assertTrue(all("niepotwierdzona" in x["Status"] for x in self.arkusz("zgodnosc.xlsx", "Propozycje (niepewne)")))

    def test_wzor_mapy(self):
        for n in ("mapa.xlsx", "mapa.json"):
            with self.subTest(n):
                m = self.t / n
                self.uruchom("zgodnosc", self.rys, self.kosz, "--wzor-mapy", str(m), kod=0)
                self.assertIn("nie nadpisuję", self.uruchom("zgodnosc", self.rys, self.kosz, "--wzor-mapy", str(m), kod=2)[1])
                # Pusty wzór niczego nie łączy; uzupełniony wiersz działa.
                self.assertEqual({v[0] for v in self.wyniki(self.uruchom("zgodnosc", self.rys, self.kosz, "--mapa", m, kod=1)[2]).values()}, {"bez powiązania w mapie"})
                if n.endswith("json"):
                    t = json.loads(m.read_text("utf-8"))
                    self.assertEqual([w["lp"] for w in t["powiazania"]], ["1", "2", "3", "4", "5", "6"])
                    t["powiazania"][2].update(wielkosc="pole", warstwa="posadzki")
                    m.write_text(json.dumps(t), "utf-8")
                else:
                    ks = openpyxl.load_workbook(m)
                    a = ks["Mapa"]
                    kol = {c.value: c.column for c in a[1]}
                    a.cell(4, kol["Wielkość"]).value, a.cell(4, kol["Warstwa lub typ elementu"]).value = "pole", "POSADZKI"
                    ks.save(m)
                self.assertEqual(self.wyniki(self.uruchom("zgodnosc", self.rys, self.kosz, "--mapa", m)[2])["3"][:2], ("różnica", 20))

    def mapa_z(self, *w):
        return self.zapisz_tekst(json.dumps({"powiazania": list(w)}), "m.json")

    def test_bledy_mapy(self):
        for w, frag in (({"lp": "1", "wielkosc": "sztuki"}, "brak warunku"), ({"lp": "1", "nazwa": "OKNO"}, "brak wielkości"), ({"lp": "1", "wielkosc": "metry", "nazwa": "OKNO"}, "nie ma wielkości"), ({"wielkosc": "pole", "typ": "X"}, "brak pozycji"),
                        ({"lp": "1", "wielkosc": "pole", "typ": "X", "mnoznik": "2"}, "podaj jednostkę"), ({"lp": "1", "co": "x"}, "nieznane pola")):
            self.assertIn(frag, self.uruchom("zgodnosc", self.rys, self.kosz, "--mapa", self.mapa_z(w), kod=2)[1])
        self.assertIn("nie da się odczytać", self.uruchom("zgodnosc", self.rys, self.kosz, "--mapa", self.zapisz_tekst("{", "z.json"), kod=2)[1])
        self.assertIn("nie da się odczytać", self.uruchom("zgodnosc", self.rys, self.kosz, "--mapa", self.zapisz_tekst("PK", "z.xlsx"), kod=2)[1])

    def test_nieaktualna_i_podwojna(self):
        """Adres wiersza wskazuje dziś inną pozycję; obiekt trafiony dwoma wpisami nie jest dodany dwa razy."""
        _, _, d = self.uruchom("zgodnosc", self.rys, self.kosz, "--mapa", self.mapa_z({"pozycja": "Arkusz1!3", "opis": "Drzwi", "wielkosc": "sztuki", "nazwa": "OKNO"}), kod=1)
        o = d["dane"]["obiekty"][0]
        self.assertEqual(o["wynik"], "nie do porównania")
        self.assertIn("inną pozycję", o["uwagi"][0])
        _, _, d = self.uruchom("zgodnosc", self.rys, self.kosz, "--mapa", self.mapa_z({"lp": "1", "wielkosc": "sztuki", "nazwa": "OKNO"}, {"lp": "1", "wielkosc": "sztuki", "typ": "INSERT"}), kod=1)
        self.assertEqual(d["dane"]["obiekty"][0]["wynik"], "nie do porównania")

    def test_zle_wejscia(self):
        self.assertIn("nie jest kosztorys", self.uruchom("zgodnosc", self.rys, self.rys, kod=2)[1])


class Przeglad(Baza):
    """Ciche błędy znalezione przy próbach zepsucia. Oczekiwane wartości wynikają z tego, co test sam zmienia."""
    def para(self, f, zmien, *opcje, kod=None):
        """Plik i jego kopia zmieniona w miejscu (te same uchwyty)."""
        a = self.plik(rysunek(zmien=f), "a.dxf")
        d = ezdxf.readfile(a)
        zmien(d.modelspace(), d)
        return self.uruchom("rewizje", a, self.plik(d, "b.dxf"), *opcje, kod=kod)

    def test_tekst_podobny_do_odwolania(self):
        """„#12” to średnica pręta, a „*D5” tekst człowieka; oba wyglądają jak numery rekordów."""
        for x, y in (("#12 co 15 cm", "#16 co 15 cm"), ("#12", "#16"), ("*D5", "*D6")):
            with self.subTest(x):
                _, t, d = self.para(lambda m, d: m.add_text(x, dxfattribs={"height": 5}), lambda m, d: setattr(m.query("TEXT")[-1].dxf, "text", y), kod=1)
                self.assertEqual([pola(o)["tekst"] for o in zmiany(d)], [(x, y)], t)

    def test_atrybut_o_nazwie_technicznej(self):
        """Atrybut bloku nazwany jak pole modelu albo metadana pliku jest treścią rysunku."""
        for n in ("id", "rekord", "Creator"):
            with self.subTest(n):
                def f(m, d):
                    d.blocks.new("DRZWI").add_attdef(n, (0, 0))
                    m.add_blockref("DRZWI", (5, 5)).add_auto_attribs({n: "D1"})
                _, _, d = self.para(f, lambda m, d: setattr(m.query("INSERT")[-1].attribs[0].dxf, "text", "D2"), kod=1)
                self.assertEqual([pola(o) for o in zmiany(d)], [{f"geometria.atrybuty.{n}": ("D1", "D2")}])

    def test_ifc_srednica_we_wlasciwosci(self):
        a = IFC.replace("IFCLABEL('REI 120')", "IFCLABEL('#12')")
        _, _, d = self.uruchom("rewizje", self.zapisz_tekst(a, "a.ifc"), self.zapisz_tekst(a.replace("'#12'", "'#16'"), "b.ifc"), kod=1)
        self.assertEqual([pola(o) for o in zmiany(d)], [{"zestawy.Pset_WallCommon.FireRating.wartosc": ("#12", "#16")}])

    def test_ifc_inny_typ_przy_nowych_guid(self):
        """Druga ściana przechodzi na inny typ o tej samej nazwie, a eksport nadaje nowe GUID: zmiana ma być widoczna."""
        typ2 = "#300=IFCWALLTYPE('0WzorzecBIM00000000099',$,'\\X2\\015A\\X0\\ciana 30',$,$,$,$,$,$,.SOLIDWALL.);\n"
        a = IFC.replace("ENDSEC;\nEND-ISO", typ2 + "ENDSEC;\nEND-ISO")
        b = a.replace("(#33,#44),#70);", "(#33),#70);").replace("ENDSEC;\nEND-ISO", "#301=IFCRELDEFINESBYTYPE('0WzorzecBIM00000000098',$,$,$,(#44),#300);\nENDSEC;\nEND-ISO")
        _, t, d = self.uruchom("rewizje", self.zapisz_tekst(a, "a.ifc"), self.zapisz_tekst(b.replace("0WzorzecBIM", "1InneNumery"), "b.ifc"), kod=1)
        self.assertEqual([(o["adres_a"], pola(o)["typ_elementu"]) for o in zmiany(d)], [(G + "10", (G + "24", "1InneNumery00000000099"))], t)

    def test_chmura_i_raster(self):
        """Jeden punkt lub piksel zmieniony wewnątrz zakresu: odczyt daje te same liczby, więc zero różnic musi mieć zastrzeżenie."""
        import laspy
        import numpy as np
        import rasterio
        from rasterio.transform import from_origin
        for n, z7, a in (("a", 5.0, 0), ("b", 9.0, 1)):
            h = laspy.LasHeader(point_format=3, version="1.2")
            h.scales, h.offsets = [0.01] * 3, [7500000, 5500000, 0]
            p = laspy.LasData(h)
            z = np.arange(20.0)
            z[7] = z7
            p.x, p.y, p.z = 7500000 + np.arange(20.0), 5500000 + np.arange(20.0), z
            p.write(self.t / f"{n}.las")
            r = np.arange(1024.0, dtype="float32").reshape(32, 32)
            if a:
                r[3, 3], r[20, 20] = r[20, 20], r[3, 3]
            with rasterio.open(self.t / f"{n}.tif", "w", driver="GTiff", height=32, width=32, count=1, dtype="float32", crs="EPSG:2178", transform=from_origin(7500000, 5500000, 1, 1)) as d:
                d.write(r, 1)
        for r, frag in (("las", "nie porównano punkt po punkcie"), ("tif", "nie porównano piksel po pikselu")):
            with self.subTest(r):
                _, t, d = self.uruchom("rewizje", self.t / f"a.{r}", self.t / f"b.{r}", kod=1)
                self.assertEqual(zmiany(d), [])
                self.assertIn(frag, t)
                self.assertIn("NIE są identyczne", t)
                self.assertIn("identyczne co do bajtu", self.uruchom("rewizje", self.t / f"a.{r}", self.t / f"a.{r}")[1])

    def test_pdf_zmieniona_linia(self):
        """Na stronie 2 wydłużona linia: liczba linii ta sama, zmienia się tylko wygląd strony."""
        sys.path.insert(0, str(TU / "wzorce_dokumenty"))
        import wzorce_pdf
        for n, x in (("a", 300), ("b", 340), ("c", 300)):
            c = wzorce_pdf._plotno(self.t / f"{n}.pdf")
            for k in (300, x):
                c.setFont("Arial", 11)
                c.drawString(60, 700, "Rzut parteru" + (" " if n == "c" and k == x else ""))
                c.line(100, 100, k, 100)
                c.showPage()
            c.save()
        _, t, _ = self.uruchom("rewizje", self.t / "a.pdf", self.t / "b.pdf", kod=1)
        self.assertIn("RÓŻNI SIĘ na 1 z 2: 2 ", t)
        self.assertIn("linii rysunku w PDF nie porównano", t)
        self.assertIn("jednakowy na wszystkich 2", self.uruchom("rewizje", self.t / "a.pdf", self.t / "c.pdf")[1])

    def test_xer_nowe_numery(self):
        """Eksport z innej bazy: zadania 1001–1005 mają numery 2001–2005. Bez zmian w projekcie nie ma różnic, a zmieniony poprzednik jest jedną."""
        a = TU / "wzorce_harmonogram" / "budowa.xer"
        b = re.sub(rb"(?<=\t)100(\d)(?=[\t\r\n])", rb"200\1", a.read_bytes())
        self.assertEqual(b.count(b"\t200"), 16)
        (self.t / "b.xer").write_bytes(b)
        _, t, d = self.uruchom("rewizje", a, self.t / "b.xer", kod=0)
        self.assertEqual(zmiany(d), [], t)
        self.assertIn(b"\t2005\t2004\t7", b)
        (self.t / "c.xer").write_bytes(b.replace(b"\t2005\t2004\t7", b"\t2005\t2003\t7"))
        _, _, d = self.uruchom("rewizje", a, self.t / "c.xer", kod=1)
        self.assertEqual([pola(o)["plan.poprzednik"] for o in zmiany(d) if o["typ"] == "Powiązanie"], [("TASK:1004", "TASK:2003")])

    def test_rewizje_zestawien(self):
        self.uruchom("przedmiar", self.plik(rysunek()))
        self.assertIn("nie mają stałych numerów", self.uruchom("rewizje", self.folder, self.folder, kod=2)[1])

    def test_wstawienie_na_wylaczonej_warstwie(self):
        """Wyłączona warstwa wstawienia chowa z bloku tylko obiekty z warstwy 0; zamrożona chowa wszystko."""
        def f(m, d):
            d.layers.add("WYL").off()
            d.layers.add("ZAMR").freeze()
            d.layers.add("WID")
            d.blocks.new("KLAMKA")
            b = d.blocks.new("ZESTAW")
            b.add_blockref("KLAMKA", (0, 0), dxfattribs={"layer": "WID"})
            b.add_blockref("KLAMKA", (5, 0))
            d.blocks.new("SZAFA").add_blockref("ZESTAW", (0, 0), dxfattribs={"layer": "WYL"})   # to samo piętro niżej
            m.add_blockref("SZAFA", (0, 0), dxfattribs={"layer": "WID"})
            for w in ("WYL", "ZAMR"):
                m.add_blockref("ZESTAW", (0, 0), dxfattribs={"layer": w})
        _, _, d = self.uruchom("przedmiar", self.plik(rysunek(zmien=f)))
        self.assertEqual([(o["nazwa"], o["warstwa"], D(o["ilosc"])) for o in d["dane"]["obiekty"] if o["wielkosc"] == "sztuki w innych blokach"], [("KLAMKA", "WID", 2)])
        self.assertEqual(sorted((x["Blok"], x["Warstwa lub typ elementu"]) for x in self.arkusz("przedmiar.xlsx", "Pominięte") if "niewidoczn" in x["Powód"]),
                         [("KLAMKA", "WID"), ("KLAMKA", "WYL"), ("KLAMKA", "WYL"), ("KLAMKA", "ZAMR"), ("ZESTAW", "WYL"), ("ZESTAW", "WYL"), ("ZESTAW", "ZAMR")])

    def zg(self, rys, pozycje, wpisy, *opcje, kod=1):
        k = self.xlsx([[i, f"KNR {i}", f"Pozycja {i}", jm, il, 1, None] for i, (jm, il) in enumerate(pozycje, 1)])
        _, t, d = self.uruchom("zgodnosc", rys, k, "--mapa", self.zapisz_tekst(json.dumps({"powiazania": wpisy}), "m.json"), *opcje, kod=kod)
        return t, d and {o["lp"]: o for o in d["dane"]["obiekty"] if o["lp"]}

    def test_zgodne_tylko_pozornie(self):
        """Obrys i kreskowanie tego samego pola 5 × 4 (40 zamiast 20), obrys przecięty pominięty w sumie, martwy wpis mapy, blok na wyłączonej warstwie."""
        def f(m, d):
            d.header["$INSUNITS"] = 6
            for w, x in (("POS", 100), ("PLY", 200)):
                m.add_lwpolyline([(x, 0), (x + 5, 0), (x + 5, 4), (x, 4)], close=True, dxfattribs={"layer": w})
            m.add_hatch(dxfattribs={"layer": "POS"}).paths.add_polyline_path([(100, 0), (105, 0), (105, 4), (100, 4)])
            m.add_lwpolyline([(300, 0), (305, 4), (305, 0), (300, 4)], close=True, dxfattribs={"layer": "PLY"})
            d.layers.add("WYL").off()
            m.add_blockref("OKNO", (0, 50), dxfattribs={"layer": "WYL"})
        r = self.plik(rysunek(zmien=f))
        wpisy = [{"lp": "1", "wielkosc": "pole", "warstwa": "POS"}, {"lp": "2", "wielkosc": "pole", "warstwa": "PLY"}, {"lp": "3", "wielkosc": "sztuki", "nazwa": "OKNO"},
                 {"lp": "4", "wielkosc": "pole", "typ": "HATCH"}, {"lp": "4", "wielkosc": "pole", "warstwa": "NIEMA"}, {"lp": "5", "wielkosc": "pole", "typ": "HATCH"}]
        poz = [("m2", 40), ("m2", 20), ("szt", 2), ("m2", 20), ("m2", 20)]
        self.uruchom("przedmiar", r)
        for wej in (r, self.folder):
            t, w = self.zg(wej, poz, wpisy)
            self.assertEqual({k: (o["wynik"], o["status"]) for k, o in w.items()}, {**{str(i): ("zgodne", "niepewny") for i in range(1, 5)}, "5": ("zgodne", "odczytany")})
            for lp, frag in (("1", "możliwe podwójne policzenie wśród sumowanych obiektów: 1"), ("2", "pominiętych w przedmiarze, a pasujących do wpisu mapy 2: 1"), ("3", "wpisu mapy 3: 1"), ("4", "wpis mapy 5 nie pasuje")):
                self.assertIn(frag, " ".join(w[lp]["uwagi"]))
            self.assertIn("wśród zgodnych jest 4 z zastrzeżeniem", t)

    def test_brutto_i_netto(self):
        """Warunek bez nazwy ilości trafia w GrossVolume 3,0 i NetVolume 2,4 tej samej ściany; 5,4 m3 nie istnieje. Druga ściana ilości nie ma."""
        s = {"wielkosc": "objętość", "typ": "IfcWallStandardCase"}
        _, w = self.zg(TU / "wzorce_bim" / "dom_ifc4.ifc", [("m3", 5.4), ("m³", 2.4)], [{"lp": "1", **s}, {"lp": "2", **s, "nazwa": "NetVolume"}])
        self.assertEqual((w["1"]["wynik"], w["1"]["przedmiar"]), ("nie do porównania", None))
        self.assertIn("GrossVolume, Qto_WallBaseQuantities / NetVolume", " ".join(w["1"]["uwagi"]))
        self.assertEqual((w["2"]["wynik"], D(w["2"]["przedmiar"])), ("zgodne", D("2.4")))
        self.assertIn("nie obejmuje obiektów pominiętych", " ".join(w["2"]["uwagi"]))

    def test_mapa_bez_pol_w_rysunku(self):
        """Rysunek bez żadnego pola: to wynik „brak w przedmiarze”, a nie błąd mapy. Sprzeczna jednostka bez mnożnika jest błędem."""
        d = ezdxf.new("R2010")
        d.header["$INSUNITS"] = 6
        d.modelspace().add_line((0, 0), (3, 0))
        r = self.plik(d)
        self.assertEqual(self.zg(r, [("m2", 1)], [{"lp": "1", "wielkosc": "pole", "warstwa": "0"}])[1]["1"]["wynik"], "brak w przedmiarze")
        self.assertIn("nie pasuje do wielkości", self.zg(r, [("m", 3)], [{"lp": "1", "wielkosc": "długość", "warstwa": "0", "jednostka": "kg"}], kod=2)[0])


class PrzegladLuki(Baza):
    """Zachowania, których wyłączenie w kodzie nie psuło wcześniejszych testów."""
    zg = Przeglad.zg

    def wynik_json(self, plik, zmien, nazwa="z.json"):
        """dane.json odczytu ze zmianą wpisaną przez test."""
        d = json.loads((self.folder_wyniku(plik) / "dane.json").read_text("utf-8"))
        zmien(d["dane"])
        return self.zapisz_tekst(json.dumps(d, ensure_ascii=False), nazwa)

    def test_nalozone_luki(self):
        """Dolne półkole polilinii (wybrzuszenie 1 od (0,0) do (2,0)) i łuk 180–360° to ten sam łuk o długości π; górny łuk i łuk na innej wysokości nie."""
        def f(m, d):
            d.header["$INSUNITS"] = 6
            m.add_lwpolyline([(100, 0, 1), (102, 0, 0)], format="xyb", dxfattribs={"layer": "A"})
            m.add_arc((101, 0), 1, 180, 360, dxfattribs={"layer": "DOL"})
            m.add_arc((101, 0), 1, 0, 180, dxfattribs={"layer": "GORA"})
            m.add_arc((101, 0, 5), 1, 180, 360, dxfattribs={"layer": "WYZEJ"})
        _, _, d = self.uruchom("przedmiar", self.plik(rysunek(zmien=f)))
        w = [(x["wspolne"], x["powod"]) for x in d["dane"]["podwojne"] if "„A”" in x["powod"] or "„DOL”" in x["powod"]]
        self.assertEqual([x[0] for x in w], [3.141593])
        self.assertTrue("„A”" in w[0][1] and "„DOL”" in w[0][1])

    def test_style_wysp(self):
        """Kwadraty 10, 6 i 2 jeden w drugim: styl 0 daje 100 − 36 + 4, styl 1 (zewnętrzny) 100 − 36, styl 2 (bez wysp) 100. Ramka tekstu nie ma pola."""
        def f(m, d):
            d.header["$INSUNITS"] = 6
            for s in (0, 1, 2, 3):
                h = m.add_hatch(dxfattribs={"layer": f"S{s}", "hatch_style": s % 3})
                for n, a in enumerate((10, 6, 2)):
                    x, y = 100 * (s + 1) - a / 2, -a / 2
                    h.paths.add_polyline_path([(x, y), (x + a, y), (x + a, y + a), (x, y + a)], flags=(1 if n == 0 else 0) | (8 if s == 3 and n == 2 else 0))
        _, _, d = self.uruchom("przedmiar", self.plik(rysunek(zmien=f)))
        self.assertEqual({o["warstwa"]: D(o["ilosc"]) for o in d["dane"]["obiekty"] if o["typ"] == "HATCH"}, {"S0": 68, "S1": 64, "S2": 100})
        self.assertEqual([x["warstwa"] for x in d["dane"]["pominiete"] if "ramki tekstu" in x["powod"]], ["S3"])

    def test_szyk_w_bloku_i_limit(self):
        """W zestawie klamki w szyku 2 × 2, zestaw w szyku 1 × 3: 12 klamek. Przerwane liczenie jest zgłoszone."""
        def f(m, d):
            d.blocks.new("KLAMKA")
            d.blocks.new("ZESTAW").add_blockref("KLAMKA", (0, 0), dxfattribs={"row_count": 2, "column_count": 2, "row_spacing": 1, "column_spacing": 1})
            m.add_blockref("ZESTAW", (0, 0), dxfattribs={"column_count": 3, "column_spacing": 9})
        p = self.plik(rysunek(zmien=f))
        _, _, d = self.uruchom("przedmiar", p)
        self.assertEqual([D(o["ilosc"]) for o in d["dane"]["obiekty"] if o["nazwa"] == "KLAMKA"], [12])
        from zestawienia import przedmiar
        with mock.patch.object(przedmiar, "LIMIT_ZAGN", 5):
            _, _, d = self.uruchom("przedmiar", p, kod=1)
        self.assertIn("przerwano po 5", json.dumps(d["dane"]["problemy"], ensure_ascii=False))

        def zgub(r):
            r["wstawienia_zagniezdzone"].pop()
        self.assertIn("różni się od listy czytnika", json.dumps(self.uruchom("przedmiar", self.wynik_json(p, zgub), kod=1)[2]["dane"]["problemy"], ensure_ascii=False))

    def test_status_w_pozycji(self):
        """Obiekt odczytany niepewnie: uwaga przy pozycji przedmiaru i niepewny wynik zgodności."""
        def f(r):
            next(o for o in r["obiekty"] if o["typ"] == "CIRCLE")["status"] = "niepewny"
        p = self.wynik_json(self.plik(rysunek()), f)
        _, _, d = self.uruchom("przedmiar", p)
        self.assertEqual({o["typ"] for o in d["dane"]["obiekty"] if "niepewny: 1" in " ".join(o["uwagi"])}, {"CIRCLE"})
        _, w = self.zg(p, [("m2", 0.03), (None, 6)], [{"lp": "1", "wielkosc": "pole", "typ": "CIRCLE"}, {"lp": "2", "wielkosc": "długość", "typ": "LINE"}])
        self.assertEqual((w["1"]["wynik"], w["1"]["status"], w["2"]["wynik"]), ("zgodne", "niepewny", "nie do porównania"))

    def test_limit_par(self):
        """30 kół i 30 wstawień w jednym miejscu to po 435 par; szukanie kończy się zaraz po limicie i jest to zgłoszone, a sumy są pełne."""
        def f(m, d):
            for _ in range(30):
                m.add_circle((9000, 9000), 1000, dxfattribs={"layer": "K"})
                m.add_blockref("OKNO", (9000, 9000))
        from zestawienia import przedmiar
        p = self.plik(rysunek(zmien=f))
        self.assertEqual(collections.Counter(x["jednostka"] for x in self.uruchom("przedmiar", p)[2]["dane"]["podwojne"]), {"m": 436, "": 435, "m2": 435})   # i odcinek na boku polilinii
        with mock.patch.object(przedmiar, "LIMIT_PAR", 50), mock.patch.object(geometria, "LIMIT_PAR", 50):
            _, _, d = self.uruchom("przedmiar", p, kod=1)
        self.assertLess(len(d["dane"]["podwojne"]), 3 * 85)
        self.assertEqual(sum("przerwano" in x["powod"] for x in d["dane"]["problemy"]), 3)
        self.assertEqual({o["wielkosc"]: o["obiektow"] for o in d["dane"]["obiekty"] if o["warstwa"] == "K"}, {"długość": 30, "pole": 30})

    def test_ifc_zle_ilosci(self):
        """Ilość ujemna i ilość przy otworze nie wchodzą do sumy; powtórzony GUID jest zgłoszony."""
        t = IFC.replace("'NetVolume',$,$,2.4,$)", "'NetVolume',$,$,-2.4,$)").replace("ENDSEC;\nEND-ISO", "#200=IFCQUANTITYVOLUME('Otw',$,$,1.,$);\n#201=IFCELEMENTQUANTITY('0WzorzecBIM00000000050',$,'Q',$,$,(#200));\n"
                        "#202=IFCRELDEFINESBYPROPERTIES('0WzorzecBIM00000000051',$,$,$,(#55),#201);\nENDSEC;\nEND-ISO").replace("'" + G + "14'", "'" + G + "13'")
        _, _, d = self.uruchom("przedmiar", self.zapisz_tekst(t, "a.ifc"), kod=1)
        self.assertEqual({o["nazwa"] for o in d["dane"]["obiekty"] if o["wielkosc"] == "objętość"}, {"GrossVolume"})
        self.assertEqual({(x["uchwyt"], x["wielkosc"]) for x in d["dane"]["pominiete"] if x["wielkosc"] in ("NetVolume", "Otw")}, {(G + "09", "NetVolume"), (G + "11", "Otw")})
        self.assertIn((G + "13", 2), [(x["a"], x["wspolne"]) for x in d["dane"]["podwojne"]])

    def test_zastrzezenia_rewizji(self):
        """Niepełny odczyt, obiekt częściowy, inny format i inny układ: samo „brak różnic” nie wystarcza. Uchwyt użyty dla innego typu to nie ten sam obiekt."""
        p = self.plik(rysunek())
        a = self.folder_wyniku(p)

        def czesc(r):
            r["bilans"]["zgodny"] = False
            r["obiekty"][-1]["status"] = "częściowy"
        _, t, _ = self.uruchom("rewizje", a, self.wynik_json(p, czesc), kod=1)
        self.assertIn("odczyt wersji B jest niepełny", t)
        self.assertIn("częściowy: 1", t)

        def typ(r):
            o = next(o for o in r["obiekty"] if o["typ"] == "CIRCLE")
            o.update(typ="ELLIPSE", geometria={"środek": [1, 1, 0]})
        _, _, d = self.uruchom("rewizje", a, self.wynik_json(p, typ), kod=1)
        self.assertEqual([(o["rodzaj"], o["typ"]) for o in zmiany(d)], [("usunięto", "CIRCLE"), ("dodano", "ELLIPSE")])
        self.assertIn("różne formaty: A to DWG", self.uruchom("rewizje", TU / "wzorce" / "example_2000.dwg", TU / "wzorce" / "example_2000.dxf", kod=1)[1])
        k = self.zapisz_tekst("1 5500000.00 7500000.00 100.00\n2 5500010.00 7500000.00 101.00\n3 5500020.00 7500000.00 102.00\n", "a.txt")
        self.assertIn("RÓŻNE UKŁADY", self.uruchom("rewizje", *(self.folder_wyniku(k, kolumny_punktow="nr,n,e,h", uklad_epsg=e) for e in (2178, 2177)), kod=1)[1])

    def test_zgodnosc_warunki(self):
        """Atrybut, „mb”, brak ilości w kosztorysie, ten sam numer dwa razy, te same obiekty w dwóch pozycjach."""
        r = self.plik(rysunek())
        lin, okno = {"wielkosc": "długość", "typ": "LINE"}, {"wielkosc": "sztuki", "nazwa": "OKNO"}
        _, w = self.zg(r, [("szt", 1), ("mb", 6), ("m", "brak"), ("m", 6)], [{"lp": "1", **okno, "atrybut": "nr=o-2"}, {"lp": "2", **lin}, {"lp": "3", **lin}, {"lp": "4", **lin}])
        self.assertEqual({k: o["wynik"] for k, o in w.items()}, {"1": "zgodne", "2": "zgodne", "3": "nie do porównania", "4": "zgodne"})
        self.assertIn("kosztorys nie podaje ilości", w["3"]["uwagi"])
        d = json.loads((self.folder / "dane.json").read_text("utf-8"))
        self.assertIn("użyte w kilku pozycjach kosztorysu: 2 i 3 i 4", json.dumps(d["dane"]["problemy"], ensure_ascii=False))
        self.assertIn("przedmiar ma zastrzeżenia", json.dumps(d["dane"]["problemy"], ensure_ascii=False))
        k = self.xlsx([[1, "KNR 1", "Okna", "szt", 2, 1, None], [1, "KNR 2", "Drzwi", "szt", 2, 1, None]])
        self.assertIn("ma 2 pozycji", self.uruchom("zgodnosc", r, k, "--mapa", self.zapisz_tekst(json.dumps({"powiazania": [{"lp": "1", **okno}]}), "m.json"), kod=2)[1])

        def niepewna(x):
            x["pozycje"][0]["status"], x["bilans"]["zgodny"] = "niepewny", False
        k = self.wynik_json(self.xlsx([[1, "KNR 1", "Okna", "szt", 2, 1, None]]), niepewna, "k.json")
        _, _, d = self.uruchom("zgodnosc", r, k, "--mapa", self.zapisz_tekst(json.dumps({"powiazania": [{"lp": "1", **okno}]}), "m.json"), kod=1)
        self.assertIn("status odczytu: niepewny", " ".join(d["dane"]["obiekty"][0]["uwagi"]))
        self.assertIn("odczyt kosztorysu jest niepełny", json.dumps(d["dane"]["problemy"], ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
