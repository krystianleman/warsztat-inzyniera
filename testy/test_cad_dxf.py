"""Bezpośredni odczyt DXF: zgodność z odczytem DWG, wersje, binarny DXF, uchwyty, kodowanie, uszkodzenia."""
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ezdxf

from test_cad_dwg import W, powody
from cad import silnik
from cad.czytniki import libredwg, oda
from cad.formaty import rozpoznaj
from cad.kontrola import porownanie
from cad.odczyt import odczytaj
from rdzen import rejestr
from rdzen.narzedzia import BladCzytnika, odcisk

DXF = sorted(W.glob("*.dxf"))


def bez_oda():
    return mock.patch.object(oda, "znajdz", return_value=None)


def rysunek(wersja="R2010", strona=None):
    d = ezdxf.new(wersja)
    if strona:
        d.encoding = strona
    m = d.modelspace()
    m.add_line((0, 0), (3000, 4000), dxfattribs={"layer": "OSIE"})
    m.add_text("Łazienka żółć", dxfattribs={"height": 10}).set_placement((1, 2))
    b = d.blocks.new("OKNO")
    b.add_line((0, 0), (90, 0))
    b.add_attdef("NR", (0, 0))
    m.add_blockref("OKNO", (100, 200)).add_auto_attribs({"NR": "O-1"})
    m.add_polyline2d([(0, 0), (1, 0), (1, 1)])
    m.add_circle((5, 5), 2.5)
    return d


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)

    def plik(self, doc, nazwa="x.dxf", **k):
        doc.saveas(self.t / nazwa, **k)
        return self.t / nazwa

    def tekst(self, doc):
        s = io.StringIO()
        doc.write(s)
        return s.getvalue()

    def czytaj(self, p, **k):
        with bez_oda():
            return silnik.przetworz(p, **k)

    def ob(self, w, typ):
        return [o for o in w.rysunek.obiekty if o.typ == typ]


class Wzorce(Baza):
    def test_wszystkie_wersje(self):
        """Bilans, oryginał nietknięty i żadnych nieodczytanych; liczba obiektów policzona osobno z tekstu pliku."""
        for p in DXF:
            with self.subTest(p.name):
                st, h = p.stat().st_mtime_ns, odcisk(p)
                w = self.czytaj(p)
                self.assertEqual((w.format, w.rysunek.czytnik), ("DXF", "ezdxf"))
                self.assertTrue(w.rysunek.bilans["zgodny"])
                self.assertEqual(w.liczba("nieodczytany"), 0, powody(w, "nieodczytany")[:3])
                t = p.read_bytes().replace(b"\r", b"").decode("latin-1")
                n = 0
                for s in ("BLOCKS", "ENTITIES"):
                    cz = re.search(rf"(?m)^ *2\n{s}\n(.*?)^ *0\nENDSEC$", t, re.S | re.M)[1].split("\n")
                    n += sum(1 for i in range(0, len(cz) - 1, 2) if cz[i].strip() == "0")
                self.assertEqual(w.rysunek.bilans["w_wyniku"], n)
                self.assertEqual((st, h), (p.stat().st_mtime_ns, odcisk(p)))

    def test_zgodnosc_z_dwg(self):
        """Ten sam rysunek z DWG (przez LibreDWG) i wprost z DXF: tylko znane błędy LibreDWG i znany stan rzutni 84."""
        for r in ("2000", "2004", "2007", "2010", "2013", "2018"):
            with self.subTest(r):
                a = self.czytaj(W / f"example_{r}.dxf").rysunek
                t = self.t / r
                t.mkdir()
                b, _ = odczytaj(libredwg.konwertuj(W / f"example_{r}.dwg", t)[0], "LibreDWG", W)
                n = len(a.problemy)
                self.assertEqual(porownanie.porownaj(a, b)["porównane"], 226)
                self.assertEqual({q.uchwyt for q in a.problemy[n:]}, {"84", "430", "894"})

    @unittest.skipUnless(oda.znajdz(), "brak ODA File Converter")
    def test_weryfikacja_krzyzowa_oda(self):
        for n, roz in (("example_2018.dxf", {"84"}), ("example_2000.dxf", {"84"}), ("example_r14.dxf", set()), ("sample_2010.dxf", set())):
            with self.subTest(n):
                w = silnik.przetworz(W / n)
                self.assertEqual(w.porownanie["czytniki"], "ezdxf / ODA")
                self.assertEqual({q.uchwyt for q in w.rysunek.problemy if q.kategoria == "różnica"}, roz)
        w = silnik.przetworz(W / "example_r12.dxf")
        self.assertIsNone(w.porownanie)
        self.assertTrue(any("nie byłoby miarodajne" in p for p in powody(w, "ostrzeżenie")))


class Formaty(Baza):
    def test_rozpoznanie_po_tresci(self):
        shutil.copyfile(W / "sample_2000.dwg", self.t / "a.dxf")
        shutil.copyfile(W / "sample_2000.dxf", self.t / "b.dwg")
        self.assertEqual((rozpoznaj(self.t / "a.dxf"), rozpoznaj(self.t / "b.dwg")), ("DWG", "DXF"))
        self.assertEqual(self.czytaj(self.t / "a.dxf").format, "DWG")
        self.assertEqual(self.czytaj(self.t / "b.dwg").format, "DXF")
        for i, d in enumerate((b"", b"0\n", b"%PDF-1.7\n", b"zwykly tekst", b"0\nSECTIONS\n")):
            (self.t / f"z{i}").write_bytes(d)
            self.assertIsNone(rozpoznaj(self.t / f"z{i}"))
            if d.startswith(b"%PDF"):  # czyta go inny moduł
                self.assertEqual(rejestr.dla_pliku(self.t / f"z{i}").__name__, "dokumenty.silnik")
                continue
            with self.assertRaises(BladCzytnika):
                rejestr.dla_pliku(self.t / f"z{i}")
        with self.assertRaises(BladCzytnika):
            rejestr.dla_pliku(self.t / "nie_ma.dxf")

    def test_komentarze_i_bom(self):
        t = self.tekst(rysunek()).encode("utf-8")
        for i, d in enumerate((b"999\nkomentarz\n999\n\n" + t, b"\xef\xbb\xbf" + t, b"\r\n\r\n" + t, t.replace(b"\n", b"\r"))):
            with self.subTest(i):
                p = self.t / f"{i}.dxf"
                p.write_bytes(d)
                w = self.czytaj(p)
                self.assertTrue(w.rysunek.bilans["zgodny"])
                self.assertEqual(self.ob(w, "TEXT")[0].tekst, "Łazienka żółć")

    def test_binarny(self):
        """Binarny i tekstowy zapis tego samego rysunku dają te same obiekty."""
        for wer in ("R12", "R2000", "R2018"):
            with self.subTest(wer):
                d = rysunek(wer, "cp1250")
                a, b = self.czytaj(self.plik(d, "a.dxf")), self.czytaj(self.plik(d, "b.dxf", fmt="bin"))
                self.assertEqual([vars(o) for o in a.rysunek.obiekty], [vars(o) for o in b.rysunek.obiekty])
                self.assertEqual(b.liczba("nieodczytany", "niepewny"), a.liczba("nieodczytany", "niepewny"))
                self.assertTrue(b.rysunek.bilans["zgodny"])

    def test_binarny_wzorce(self):
        for n in ("example_2000.dxf", "example_2018.dxf"):
            with self.subTest(n):
                doc = ezdxf.readfile(W / n)
                a, b = self.czytaj(self.plik(doc, "a.dxf")), self.czytaj(self.plik(doc, "b.dxf", fmt="bin"))
                self.assertGreater(len(a.rysunek.obiekty), 200)
                self.assertEqual([(o.uchwyt, o.typ, o.warstwa, o.miejsce, o.status, o.tekst, o.geometria) for o in a.rysunek.obiekty],
                                 [(o.uchwyt, o.typ, o.warstwa, o.miejsce, o.status, o.tekst, o.geometria) for o in b.rysunek.obiekty])

    def test_wiersz_polecen(self):
        import main
        p = self.plik(rysunek())
        with bez_oda(), mock.patch("builtins.print"):
            self.assertEqual(main.wiersz([str(p), "--wynik", str(self.t / "wy")]), 0)
            self.assertEqual(main.wiersz([str(p), "--wynik", str(self.t / "wy2"), "--kodowanie", "utf-8"]), 0)
            self.assertEqual(main.wiersz([str(p), "--glowny", "ODA"]), 2)
            self.assertEqual(main.wiersz([str(self.t / "brak.dxf")]), 2)
        d = json.loads(next((self.t / "wy").glob("*/dane.json")).read_text("utf-8"))
        self.assertEqual((d["modul"], d["format"], d["schemat"]), ("cad", "DXF", 1))


class Uchwyty(Baza):
    def bez_uchwytow(self):
        """R12 bez uchwytów, jak z prostych eksporterów: usuwamy pary 5 / wartość z bloków i obiektów."""
        L = self.tekst(rysunek("R12", "cp1250")).split("\n")
        wy, sek = [], ""
        for i in range(0, len(L) - 1, 2):
            if L[i].strip() == "2" and L[i - 1] == "SECTION":
                sek = L[i + 1]
            if not (L[i].strip() == "5" and sek in ("BLOCKS", "ENTITIES")):
                wy += L[i:i + 2]
        p = self.t / "bez.dxf"
        p.write_bytes("\n".join(wy + [""]).encode("cp1250"))
        return p

    def test_brak_uchwytow(self):
        w = self.czytaj(self.bez_uchwytow())
        self.assertEqual(w.liczba("nieodczytany"), 0, powody(w, "nieodczytany"))
        self.assertTrue(w.rysunek.bilans["zgodny"])
        self.assertTrue(any("nie ma w pliku uchwytu" in p for p in powody(w, "ostrzeżenie")))
        self.assertEqual(self.ob(w, "INSERT")[0].geometria["atrybuty"], {"NR": "O-1"})
        self.assertEqual(self.ob(w, "LINE")[-1].geometria["długość"], 5000)
        self.assertEqual(len({o.uchwyt for o in w.rysunek.obiekty}), len(w.rysunek.obiekty))
        self.assertEqual(self.ob(w, "POLYLINE")[0].geometria["punkty"], [[0, 0, 0], [1, 0, 0], [1, 1, 0]])

    def test_powtorzony_uchwyt(self):
        """Dwa obiekty pod jednym uchwytem: oba odczytane z własną treścią, powtórka zgłoszona."""
        d = rysunek()
        m = d.modelspace()
        a, b = m.add_circle((1, 1), 11), m.add_circle((2, 2), 22)
        t = self.tekst(d).replace(f"  5\n{b.dxf.handle}\n", f"  5\n{a.dxf.handle}\n")
        p = self.t / "p.dxf"
        p.write_text(t, "utf-8")
        w = self.czytaj(p)
        self.assertEqual(sorted(o.geometria["promień"] for o in self.ob(w, "CIRCLE")), [2.5, 11, 22])
        self.assertTrue(any("powtórzony" in x and a.dxf.handle in x for x in powody(w, "niepewny")))


class Kodowanie(Baza):
    def zapisz(self, bajty_z, strona, usun=False):
        t = self.tekst(rysunek("R2000", "cp1250"))
        t = t.replace("\nANSI_1250\n", f"\n{strona}\n")
        if usun:
            t = re.sub(r"  9\n\$DWGCODEPAGE\n  3\n.*\n", "", t)
        p = self.t / "k.dxf"
        p.write_bytes(t.encode(bajty_z))
        return p

    def test_poprawne(self):
        w = self.czytaj(self.zapisz("cp1250", "ANSI_1250"))
        self.assertEqual(self.ob(w, "TEXT")[0].tekst, "Łazienka żółć")
        self.assertFalse([x for x in powody(w) if "kodow" in x])

    def test_niepewne_zgloszone_a_wskazane_poprawia(self):
        for bajty, usun, slowo in (("cp1250", True, "nie podaje strony kodowej"), ("cp852", True, "nie podaje strony kodowej"), ("utf-8", False, "wyglądają na UTF-8")):
            with self.subTest(bajty):
                p = self.zapisz(bajty, "ANSI_1250", usun)
                w = self.czytaj(p)
                self.assertNotEqual(self.ob(w, "TEXT")[0].tekst, "Łazienka żółć")
                self.assertTrue(any(slowo in x for x in powody(w, "niepewny")))
                w = self.czytaj(p, kodowanie=bajty)
                self.assertEqual(self.ob(w, "TEXT")[0].tekst, "Łazienka żółć")
                self.assertTrue(any("wskazanym przez użytkownika" in x for x in powody(w)))

    def test_bajty_spoza_kodowania(self):
        t = self.tekst(rysunek("R2010")).encode("utf-8").replace("żółć".encode(), "żółć".encode("cp1250"))
        p = self.t / "k.dxf"
        p.write_bytes(t)
        w = self.czytaj(p)
        self.assertIn("TEXT", [q.typ for q in w.rysunek.problemy if "spoza kodowania" in q.powod])
        silnik.zapisz(w, p, self.t / "wy")
        with self.assertRaisesRegex(BladCzytnika, "nie da się odczytać"):  # dwa kodowania naraz: odmowa, nie zgadywanie
            self.czytaj(p, kodowanie="cp1250")
        p.write_bytes(self.tekst(rysunek("R2010")).encode("cp1250"))
        self.assertEqual(self.ob(self.czytaj(p, kodowanie="cp1250"), "TEXT")[0].tekst, "Łazienka żółć")

    def test_zle_opcje(self):
        p = self.plik(rysunek())
        with self.assertRaisesRegex(BladCzytnika, "nieznane kodowanie"):
            self.czytaj(p, kodowanie="cp99999")
        with self.assertRaises(BladCzytnika):
            self.czytaj(W / "sample_2000.dwg", kodowanie="cp1250")


def surowy(*obiekty, naglowek="", bloki=""):
    """Minimalny R12: każdy obiekt to napis „TYP kod=wartość …”."""
    def rek(o):
        typ, *pary = o.split(" ")
        return f"0\n{typ}\n" + "".join(x.replace("=", "\n", 1) + "\n" for x in pary)
    s = f"0\nSECTION\n2\nHEADER\n{naglowek}0\nENDSEC\n" if naglowek else ""
    s += "0\nSECTION\n2\nBLOCKS\n" + "".join(map(rek, bloki)) + "0\nENDSEC\n" if bloki else ""
    return s + "0\nSECTION\n2\nENTITIES\n" + "".join(map(rek, obiekty)) + "0\nENDSEC\n0\nEOF\n"


class NicZmyslonego(Baza):
    """Wartości domyślne biblioteki nie mogą udawać treści pliku."""

    def r(self, *a, kod="utf-8", opcje={}, **k):
        p = self.t / "s.dxf"
        p.write_bytes(surowy(*a, **k).encode(kod))
        return self.czytaj(p, **opcje)

    def test_bez_naglowka(self):
        w = self.r("LINE 8=A 10=1 20=2 11=5 21=6")
        self.assertEqual((w.rysunek.jednostki["kod"], w.rysunek.jednostki["nazwa"], w.rysunek.naglowek), (None, "brak w pliku", {}))
        self.assertTrue(any("nie są ustawione" in x for x in powody(w, "niepewny")))
        self.assertEqual(self.ob(w, "LINE")[0].geometria["koniec"], [5, 6, 0])

    def test_daty_z_pliku_a_nie_z_chwili_odczytu(self):
        d = rysunek()
        t = re.sub(r"(\$TDCREATE\n *40\n)[^\n]+", r"\g<1>2451545.5", self.tekst(d))
        t = re.sub(r"(\$FINGERPRINTGUID\n *2\n)[^\n]+", r"\g<1>{ABC}", t)
        p = self.t / "d.dxf"
        p.write_text(t, "utf-8")
        n = self.czytaj(p).rysunek.naglowek
        self.assertEqual((n["$TDCREATE"], n["$FINGERPRINTGUID"]), (2451545.5, "{ABC}"))

    def test_jednostki_z_pliku(self):
        d = rysunek()
        d.header["$INSUNITS"] = 4
        self.assertEqual(self.czytaj(self.plik(d)).rysunek.jednostki["nazwa"], "milimetry")

    def test_brak_obowiazkowych_danych(self):
        for o, brak in (("CIRCLE 8=A 10=1 20=2", "radius"), ("TEXT 8=A 10=1 20=2 1=abc", "height"), ("LINE 8=A 10=1 20=2", "end"),
                        ("ARC 8=A 10=0 20=0 40=5", "start_angle, end_angle"), ("POINT 8=A", "location"), ("INSERT 8=A 2=B", "insert")):
            with self.subTest(o):
                w = self.r(o)
                x = w.rysunek.obiekty[0]
                self.assertEqual((x.status, x.geometria.keys() - {"atrybuty", "blok_dynamiczny"}), ("częściowy", set()))
                self.assertTrue(x.surowe)
                self.assertTrue(any(f"({brak})" in q for q in powody(w, "częściowy")))
                silnik.zapisz(w, self.t / "s.dxf", self.t / "wy")
                if "TEXT" in o:
                    self.assertEqual(x.tekst, "abc")

    def test_polilinia_wygladzona(self):
        v = "VERTEX 8=A 10={} 20={} 70={}"
        w = self.r("POLYLINE 8=A 66=1 70=4 75=6", v.format(0, 0, 16), v.format(5, 9, 16), v.format(0, 0, 8), v.format(2, 3, 8), "SEQEND")
        g = self.ob(w, "POLYLINE")[0].geometria
        self.assertEqual((g["punkty"], g["punkty_ramki"]), ([[0, 0, 0], [2, 3, 0]], [[0, 0, 0], [5, 9, 0]]))

    def test_brak_seqend(self):
        for a, n in ((["POLYLINE 8=A 66=1 70=0", "VERTEX 8=A 10=0 20=0", "VERTEX 8=A 10=1 20=1", "CIRCLE 8=A 10=1 20=1 40=3"], "POLYLINE"),
                     (["INSERT 8=A 2=B 10=0 20=0 66=1", "CIRCLE 8=A 10=1 20=1 40=3"], "INSERT"),
                     (["CIRCLE 8=A 10=1 20=1 40=3", "INSERT 8=A 2=B 10=0 20=0 66=1", "ATTRIB 8=A 10=0 20=0 40=1 1=x 2=NR"], "INSERT")):
            with self.subTest(n):
                w = self.r(*a, bloki=["BLOCK 8=0 2=B 10=0 20=0 70=0", "ENDBLK 8=0"])
                self.assertEqual(self.ob(w, "CIRCLE")[0].geometria["promień"], 3)
                self.assertEqual(sum(f"obiekt {n}" in x and "SEQEND" in x for x in powody(w, "niepewny")), 1)

    def test_blok_zdefiniowany_dwa_razy(self):
        b = ["BLOCK 8=0 2=B 10=0 20=0 70=0", "LINE 8=0 10=0 20=0 11=1 21=1", "ENDBLK 8=0"]
        w = self.r("INSERT 8=0 2=B 10=0 20=0", bloki=b + b)
        self.assertTrue(any("zdefiniowany 2 razy" in x for x in powody(w, "niepewny")))

    def test_powtorzona_etykieta(self):
        a = "ATTRIB 8=0 10=0 20=0 40=1 2=NR 1="
        w = self.r("INSERT 8=0 2=B 10=0 20=0 66=1", a + "v1", a + "v2", "SEQEND 8=0", bloki=["BLOCK 8=0 2=B 10=0 20=0 70=0", "ENDBLK 8=0"])
        self.assertEqual(self.ob(w, "INSERT")[0].geometria["atrybuty"], {"NR": "v1", "NR (2)": "v2"})
        self.assertTrue(any("kilka atrybutów" in x for x in powody(w, "ostrzeżenie")))

    def test_kody_znakow(self):
        w = self.r("TEXT 8=0 10=0 20=0 40=1 1=%%177x%%d%%999")
        self.assertEqual(self.ob(w, "TEXT")[0].tekst, "±x°%%999")
        self.assertTrue(any("%%999" in x for x in powody(w, "niepewny")))

    def test_strony_kodowe_dos(self):
        t = "TEXT 8=Ściana 10=0 20=0 40=1 1=żółć"
        nag = "9\n$ACADVER\n1\nAC1009\n9\n$DWGCODEPAGE\n3\n{}\n"
        for strona, kod in (("dos852", "cp852"), ("DOS852", "cp852"), ("iso8859-2", "iso8859_2"), ("ANSI_1250", "cp1250")):
            with self.subTest(strona):
                w = self.r(t, naglowek=nag.format(strona), kod=kod)
                self.assertEqual((self.ob(w, "TEXT")[0].tekst, self.ob(w, "TEXT")[0].warstwa), ("żółć", "Ściana"))
        w = self.r(t, naglowek=nag.format("ascii"), kod="cp1250")
        self.assertTrue(any("strona kodowa „ascii”" in x for x in powody(w, "niepewny")))

    def test_znaki_spoza_cp1250(self):
        w = self.r("TEXT 8=Ω 10=0 20=0 40=1 1=żЖ", opcje={"kodowanie": "utf-8"})
        self.assertEqual((self.ob(w, "TEXT")[0].tekst, self.ob(w, "TEXT")[0].warstwa), ("żЖ", "Ω"))

    def test_kodowanie_gdy_naglowek_dalej(self):
        t = surowy("TEXT 8=0 10=0 20=0 40=1 1=żółć")
        p = self.t / "n.dxf"
        p.write_bytes(("0\nSECTION\n2\nTABLES\n0\nENDSEC\n0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n9\n$DWGCODEPAGE\n3\nANSI_1252\n0\nENDSEC\n" + t).encode("cp852"))
        self.assertEqual(self.ob(self.czytaj(p, kodowanie="cp852"), "TEXT")[0].tekst, "żółć")
        p.write_bytes(p.read_bytes().decode("cp852").replace("ANSI_1252", "ANSI_1250").encode("cp1250"))
        self.assertEqual(self.ob(self.czytaj(p), "TEXT")[0].tekst, "żółć")

    def test_podwojne_konce_wierszy(self):
        p = self.t / "c.dxf"
        p.write_bytes(self.tekst(rysunek()).encode("utf-8").replace(b"\n", b"\r\r\n"))
        self.assertEqual(self.ob(self.czytaj(p), "TEXT")[0].tekst, "Łazienka żółć")

    def test_uchwyty_inaczej_zapisane(self):
        d = ezdxf.new("R2000")
        b = d.blocks.new("K")
        b.add_attdef("NR", (0, 0))
        for i in range(20):
            d.modelspace().add_blockref("K", (i, 0)).add_auto_attribs({"NR": f"n{i}"})
        d.modelspace().add_blockref("NIEMA", (0, 0))
        for zmien in (lambda u: "0" + u, str.lower):
            L = self.tekst(d).split("\n")
            for i in range(0, len(L) - 1, 2):
                if L[i].strip() in ("5", "105", "330", "340", "350", "360") and re.fullmatch("[0-9A-F]+", L[i + 1]) and L[i + 1] != "0":
                    L[i + 1] = zmien(L[i + 1])
            p = self.t / "u.dxf"
            p.write_text("\n".join(L), "utf-8")
            w = self.czytaj(p)
            self.assertEqual([o.geometria.get("atrybuty") for o in self.ob(w, "INSERT")], [{"NR": f"n{i}"} for i in range(20)] + [{}])
            self.assertTrue(any("NIEMA" in x and "definicji nie ma" in x for x in powody(w, "nieodczytany")))

    def test_nazwy_zapisane_kodami(self):
        d = ezdxf.new("R2000")
        d.layers.add("ŚCIANY")
        b = d.blocks.new("Żłób")
        b.add_line((0, 0), (1, 1), dxfattribs={"layer": "ŚCIANY"})
        d.modelspace().add_blockref("Żłób", (0, 0))
        p = self.t / "k.dxf"
        p.write_text(re.sub(r"[^\x00-\x7f]", lambda m: f"\\U+{ord(m[0]):04X}", self.tekst(d)), "ascii")
        w = self.czytaj(p)
        self.assertEqual((self.ob(w, "LINE")[0].miejsce, self.ob(w, "INSERT")[0].geometria["blok"]), ("blok: Żłób", "Żłób"))
        self.assertFalse([x for x in powody(w) if "nie ma jej na liście" in x])

    def test_papier_w_r12(self):
        w = self.r("LINE 8=0 10=0 20=0 11=1 21=1 67=1", "LINE 8=0 10=0 20=0 11=2 21=2")
        m = [o.miejsce for o in self.ob(w, "LINE")]
        self.assertEqual(m[1], "Model")
        self.assertNotEqual(m[0], "Model")

    def test_oryginal_zmieniony_w_trakcie(self):
        p = self.plik(rysunek())
        with mock.patch.object(silnik, "odcisk", return_value="inny"):
            w = self.czytaj(p)
        self.assertIn("oryginalny plik zmienił się", " ".join(w.wnioski()))

    def test_uwagi_drugiego_czytnika_zostaja(self):
        from cad.model import Rysunek
        a, b = Rysunek("ezdxf"), Rysunek("ODA")
        for r in (a, b):
            r.zglos("ostrzeżenie", "wspólna")
        b.zglos("niepewny", "tylko drugi")
        silnik._scal(a, b)
        self.assertEqual([(p.powod, p.zrodlo) for p in a.problemy], [("wspólna", "ezdxf, ODA"), ("tylko drugi", "ODA")])


class Uszkodzone(Baza):
    def test_urwany(self):
        """Urwany plik nigdy nie może wyglądać na pełny: błąd albo wpis o urwaniu."""
        dane = (W / "example_2010.dxf").read_bytes()
        d = rysunek()
        self.plik(d, "b.dxf", fmt="bin")
        bn, bledy = (self.t / "b.dxf").read_bytes(), 0
        for nr, (b, ile) in enumerate([(dane, .3), (dane, .6), (dane, .9), (dane, .999), (bn, .5), (bn, .9)]):
            with self.subTest(nr):
                p = self.t / f"u{nr}.dxf"
                p.write_bytes(b[:int(len(b) * ile)])
                try:
                    w = self.czytaj(p)
                except BladCzytnika:
                    bledy += 1
                    continue
                self.assertTrue(any("urwany" in x for x in powody(w, "nieodczytany")))
                self.assertFalse(w.rysunek.bilans["zgodny"])
                self.assertIn("PLIK JEST NIEPEŁNY", " ".join(w.wnioski()))
        self.assertLessEqual(bledy, 2)

    def test_zla_struktura(self):
        """Śmieć w środku pliku: reszta nie znika po cichu."""
        t = self.tekst(rysunek())
        i = t.index("CIRCLE", t.index("ENTITIES"))
        p = self.t / "s.dxf"
        p.write_text(t[:i] + "CIRCLE\nto nie jest kod\n" + t[i + 7:], "utf-8")
        with self.assertRaisesRegex(BladCzytnika, "group code"):
            self.czytaj(p)
        from cad.odczyt import dokument
        prawdziwy = dokument.SurowyDXF

        def uszkodzony(*a, **k):
            s = prawdziwy(*a, **k)
            s.uwagi.append("uszkodzona struktura DXF w wierszu 7")
            return s
        with mock.patch.object(dokument, "SurowyDXF", uszkodzony):
            w = self.czytaj(self.plik(rysunek()))
        self.assertTrue(any("w wierszu 7" in x for x in powody(w, "nieodczytany")))
        self.assertFalse(w.rysunek.bilans["zgodny"])

    def test_nieodczytana_polilinia_nie_zatrzymuje(self):
        """Obiekt bez geometrii w obszarze modelu wywracał ocenę jednostek (błąd z 0.2)."""
        from cad.odczyt import geometria

        def awaria(e):
            raise RuntimeError("test")
        d = rysunek()
        d.modelspace().add_lwpolyline([(0, 0), (1, 1)])
        with mock.patch.dict(geometria.FUNKCJE, {"LWPOLYLINE": awaria}):
            w = self.czytaj(self.plik(d))
        self.assertEqual([o.status for o in self.ob(w, "LWPOLYLINE")], ["nieodczytany"])
        self.assertTrue(w.rysunek.bilans["zgodny"])

    def test_obiekt_nieznany(self):
        t = self.tekst(rysunek())
        i = t.index("  0\nCIRCLE", t.index("ENTITIES"))
        p = self.t / "n.dxf"
        p.write_text(t[:i] + "  0\nTCH_WALL\n  5\nFFF1\n  8\nOSIE\n 10\n1.0\n" + t[i:], "utf-8")
        w = self.czytaj(p)
        o = self.ob(w, "TCH_WALL")
        self.assertEqual([x.status in ("częściowy", "nieodczytany") for x in o], [True])
        self.assertIn([10, "1.0"], o[0].surowe)
        self.assertIn("FFF1", {q.uchwyt for q in w.rysunek.problemy})


if __name__ == "__main__":
    unittest.main()
