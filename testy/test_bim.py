"""Moduł BIM: IFC i IDS. Oczekiwane wartości pochodzą z rachunku ręcznego i z treści zapisanej w tym pliku lub w wzorce_bim/generuj.py.
Uruchomienie w .venv projektu: python -X utf8 -m unittest test_bim (w folderze testy)."""
import json
import os
import re
import socket
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

TU = Path(__file__).resolve().parent
KOD = Path(os.environ.get("RELEASE_FOLDER_WERSJI") or max(TU.parent.glob("Warsztat inżyniera *")))
sys.path.insert(0, str(KOD))

import openpyxl

import main
from bim import silnik, surowy
from rdzen import policz, rejestr
from rdzen.narzedzia import BladCzytnika, odcisk
from rdzen.pytaj import pytaj
from rdzen.zapis import zapisz

W = TU / "wzorce_bim"
WZORCE = {"IFC2X3": W / "dom_ifc2x3.ifc", "IFC4": W / "dom_ifc4.ifc"}
G = "0WzorzecBIM{:011d}".format
S1, S2, OTWOR, DRZWI, SCHODY, BIEG, SALA, LUZEM = (G(n) for n in range(9, 17))
PARTER, PIETRO, TYP = G(4), G(5), G(24)

NAGLOWEK = "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION((''),'2;1');\nFILE_NAME('','',(''),(''),'','','');\nFILE_SCHEMA(('%s'));\nENDSEC;\nDATA;\n"
KONIEC = "ENDSEC;\nEND-ISO-10303-21;\n"
JEDN = "#900=IFCSIUNIT(*,.LENGTHUNIT.,.MILLI.,.METRE.);\n#901=IFCUNITASSIGNMENT((#900));\n#902=IFCPROJECT('0000000000000000000900',$,'P',$,$,$,$,$,#901);\n"


def g(n):
    return f"0{n:021d}"


def sciana(nr, guid=None, nazwa="a"):
    return f"#{nr}=IFCWALL('{guid or g(nr)}',$,'{nazwa}',$,$,$,$,$,$);\n"


def ids_xml(*spec, naglowek=True):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<ids xmlns="http://standards.buildingsmart.org/IDS" xmlns:xs="http://www.w3.org/2001/XMLSchema" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="http://standards.buildingsmart.org/IDS http://standards.buildingsmart.org/IDS/1.0/ids.xsd">'
            f'<info><title>Wymagania</title></info><specifications>{"".join(spec)}</specifications></ids>')


def v(x):
    return f"<simpleValue>{x}</simpleValue>"


def spec(nazwa, klasa, wymagania, wersja="IFC2X3 IFC4", occ='minOccurs="0" maxOccurs="unbounded"', zakres=""):
    return (f'<specification name="{nazwa}" ifcVersion="{wersja}"><applicability {occ}><entity><name>{v(klasa)}</name></entity>{zakres}</applicability>'
            + (f"<requirements>{wymagania}</requirements>" if wymagania else "") + "</specification>")


def wlasc(zestaw, nazwa, wartosc="", typ="", karta="required"):
    return (f'<property {f"dataType={chr(34)}{typ}{chr(34)}" if typ else ""} cardinality="{karta}"><propertySet>{v(zestaw)}</propertySet><baseName>{v(nazwa)}</baseName>'
            + (f"<value>{v(wartosc)}</value>" if wartosc else "") + "</property>")


def atrybut(nazwa, wartosc="", karta="required"):
    return f'<attribute cardinality="{karta}"><name>{v(nazwa)}</name>' + (f"<value>{v(wartosc)}</value>" if wartosc else "") + "</attribute>"


def pset(nr, *wl, el=1, klasa="IFCPROPERTYSET"):
    """Zestaw #nr z właściwościami lub ilościami #nr+1…, przypisany do elementu #el."""
    n = range(nr + 1, nr + 1 + len(wl))
    return "".join(f"#{i}={x};\n" for i, x in zip(n, wl)) + (f"#{nr}={klasa}('{g(nr)}',$,'Z',$,{'$,' if klasa == 'IFCELEMENTQUANTITY' else ''}({','.join(f'#{i}' for i in n)}));\n"
            f"#{nr + 50}=IFCRELDEFINESBYPROPERTIES('{g(nr + 50)}',$,$,$,(#{el}),#{nr});\n")


def wartosc(x, jednostka="$", nazwa="a"):
    return f"IFCPROPERTYSINGLEVALUE('{nazwa}',$,{x},{jednostka})"


def bryla(nr, bok, wys, x=0.):
    """Prostopadłościan bok × bok × wys o środku podstawy w (x, 0), jako rekord #nr+3."""
    return (f"#{nr}=IFCCARTESIANPOINT(({x},0.));\n#{nr + 1}=IFCAXIS2PLACEMENT2D(#{nr},$);\n#{nr + 2}=IFCRECTANGLEPROFILEDEF(.AREA.,$,#{nr + 1},{bok},{bok});\n"
            f"#{nr + 3}=IFCEXTRUDEDAREASOLID(#{nr + 2},#701,#704,{wys});\n")


UKLAD = ("#700=IFCCARTESIANPOINT((0.,0.,0.));\n#701=IFCAXIS2PLACEMENT3D(#700,$,$);\n#702=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,#701,$);\n"
         "#703=IFCLOCALPLACEMENT($,#701);\n#704=IFCDIRECTION((0.,0.,1.));\n")


def z_geometria(nr, *rep, klasa="IFCWALL"):
    """Element z reprezentacjami (nazwa, rekordy brył)."""
    return ("".join(f"#{nr + i}=IFCSHAPEREPRESENTATION(#702,'{n}','SweptSolid',({b}));\n" for i, (n, b) in enumerate(rep, 1))
            + f"#{nr + 9}=IFCPRODUCTDEFINITIONSHAPE($,$,({','.join(f'#{nr + i}' for i in range(1, len(rep) + 1))}));\n#{nr}={klasa}('{g(nr)}',$,'e',$,$,#703,#{nr + 9},$,$);\n")


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)
        l = mock.patch.object(rejestr, "MODULY", ("bim",))
        l.start()
        self.addCleanup(l.stop)

    def plik(self, tresc, nazwa="a.ifc"):
        p = self.t / nazwa
        p.write_bytes(tresc if isinstance(tresc, bytes) else tresc.encode("utf-8"))
        return p

    def ifc(self, tresc, schemat="IFC4", koniec=KONIEC, jedn=JEDN, **k):
        return silnik.przetworz(self.plik(NAGLOWEK % schemat + jedn + tresc + koniec), **k)

    def wpisy(self, w, fragment, kat=None):
        return [p for p in w.dane.problemy if fragment in p.powod and kat in (None, p.kategoria)]

    def ob(self, w, u):
        return next(o for o in w.dane.obiekty if o.uchwyt == u)


class Wzorce(Baza):
    """Te same oczekiwania dla obu schematów; różni się tylko jednostka długości (m i mm)."""
    @classmethod
    def setUpClass(cls):
        cls.w = {s: silnik.przetworz(p) for s, p in WZORCE.items()}

    def kazdy(self):
        for s, w in self.w.items():
            with self.subTest(s):
                yield s, w, w.dane

    def test_liczba_obiektow_i_rekordow(self):
        for s, w, z in self.kazdy():
            tekst = WZORCE[s].read_text("ascii")
            self.assertEqual((z.schemat_ifc, w.format), (s, "IFC"))
            self.assertEqual(len(z.obiekty), 15)  # projekt, działka, budynek, 2 kondygnacje, 2 ściany, otwór, drzwi, schody, bieg, pomieszczenie, proxy, typ, grupa
            self.assertTrue(z.bilans["zgodny"])
            n = len(re.findall(r"(?m)^#\d+=", tekst))
            self.assertEqual(z.bilans["rekordy"], {"w_źródle": n, "w_wyniku": n})
            self.assertEqual((z.bilans["właściwości"]["w_źródle"], z.bilans["ilości"]["w_źródle"]), (10, 5))
            self.assertEqual(sum(r["w_pliku"] for r in z.rekordy), n)
            self.assertEqual(z.program_zrodlowy, "Wzorzec testowy")
            self.assertTrue(w.oryginal_nietkniety)

    def test_jednostki(self):
        for s, _, z in self.kazdy():
            self.assertEqual((z.jednostki["LENGTHUNIT"], z.jednostki["AREAUNIT"], z.jednostki["VOLUMEUNIT"], z.jednostki["MASSUNIT"]),
                             ("m" if s == "IFC2X3" else "mm", "m²", "m³", "kg"))
            self.assertEqual(z.jednostki["THERMALTRANSMITTANCEUNIT"], "W/(m²·K)")

    def test_struktura(self):
        for s, w, z in self.kazdy():
            for u, nazwa, miejsce, z_czego, rodzic in (
                    (S1, "Ściana S1", "Parter", "wprost", PARTER), (S2, "Ściana S2", "Piętro", "wprost", PIETRO),
                    (DRZWI, "Drzwi D1", "Parter", f"z elementu {S1}", OTWOR), (BIEG, "Bieg 1", "Parter", f"z elementu {SCHODY}", SCHODY),
                    (OTWOR, "Otwór", "Parter", f"z elementu {S1}", S1), (SALA, "1.01", "Parter", "", PARTER), (LUZEM, "Bez miejsca", "", "", "")):
                o = self.ob(w, u)
                self.assertEqual((o.tekst, o.miejsce, o.miejsce_z, o.rodzic), (nazwa, miejsce, z_czego, rodzic))
            self.assertEqual(self.ob(w, S1).struktura, ["Dom", "Działka", "Budynek A", "Parter"])
            self.assertEqual([(k["nazwa"], k["rzedna"], k["elementy"]) for k in z.kondygnacje], [("Parter", 0.0, 5), ("Piętro", 2.8 if s == "IFC2X3" else 2800.0, 1)])
            self.assertEqual([p.uchwyt for p in self.wpisy(w, "nie ma miejsca w strukturze")], [LUZEM])

    def test_typ_material_klasyfikacja(self):
        for s, w, _ in self.kazdy():
            o, m = self.ob(w, S1), 1 if s == "IFC2X3" else 1000
            self.assertEqual((o.typ, o.warstwa, o.typ_elementu, o.grupy), ("IfcWallStandardCase", "Ściana 30", TYP, ["Etap I"]))
            self.assertEqual([(x["material"], round(x["grubosc"] / m, 6), x["zestaw"], x["z_typu"]) for x in o.materialy],
                             [("Beton C25/30", .2, "SW1", True), ("Wełna", .1, "SW1", True)])
            self.assertEqual(self.ob(w, DRZWI).materialy, [{"material": "Drewno"}])
            self.assertEqual(o.klasyfikacje, [{"system": "KNR", "kod": "2-02", "nazwa": "Ściany"}])

    def test_wlasciwosci(self):
        for s, w, z in self.kazdy():
            a, b = self.ob(w, S1), self.ob(w, S2)
            p = "Pset_WallCommon."
            self.assertEqual([a.wlasciwosci[p + n] for n in ("IsExternal", "FireRating", "ThermalTransmittance", "Reference", "Status", "Zakres", "Farba/Kolor")],
                             [True, "REI 120", .2, None, ["NEW", "TEMPORARY"], {"od": 2.0, "do": 4.0}, "biały"])
            self.assertEqual(a.z_typu, [p + "FireRating"])  # IsExternal elementu przesłania wartość typu
            self.assertEqual((b.wlasciwosci[p + "IsExternal"], sorted(b.z_typu)), (False, [p + "FireRating", p + "IsExternal"]))
            u = [x for x in z.wlasciwosci if x["nazwa"] == "ThermalTransmittance"]
            self.assertEqual([(x["uchwyt"], x["jednostka"]) for x in u], [(S1, "W/(m²·K)")])
            luzny = [x for x in z.wlasciwosci if x["zestaw"] == "Zestaw luźny"]
            self.assertEqual([(x["wartosc"], x["uchwyt"]) for x in luzny], [("nikogo", G(34))])
            self.assertEqual([p.uchwyt for p in self.wpisy(w, "nie jest przypisany do żadnego obiektu")], [G(34)])

    def test_ilosci_tylko_z_pliku(self):
        for s, w, z in self.kazdy():
            self.assertEqual([(i["uchwyt"], i["nazwa"], i["wartosc"], i["jednostka"], i["zrodlo"]) for i in z.ilosci], [
                (S1, "Length", 4.0 if s == "IFC2X3" else 4000.0, "m" if s == "IFC2X3" else "mm", "plik"), (S1, "GrossVolume", 3.0, "m³", "plik"),
                (S1, "NetVolume", 2.4, "m³", "plik"), (S1, "NetWeight", 6000.0, "kg", "plik"), (SALA, "NetFloorArea", 21.5, "m²", "plik")])
            self.assertEqual({p.uchwyt for p in self.wpisy(w, "nie ma ilości tego elementu")}, {S2, DRZWI, SCHODY, BIEG, LUZEM})
            self.assertIn("bez ilości w pliku: 5 z 7", " ".join(w.wnioski()))
            self.assertTrue(w.do_sprawdzenia())

    def test_ilosci_z_geometrii_na_zyczenie(self):
        for s, p in WZORCE.items():
            with self.subTest(s):
                w = silnik.przetworz(p, licz_ilosci=True)
                il = [i for i in w.dane.ilosci if i["zrodlo"] == "policzone z geometrii"]
                # S2: 4,0 · 0,3 · 2,5 = 3,0 m³; pole 2·(4·0,3 + 4·2,5 + 0,3·2,5) = 23,9 m². S1 ma ilości w pliku, więc nie jest liczona.
                self.assertEqual([(i["uchwyt"], i["jednostka"]) for i in il], [(S2, "m³"), (S2, "m²")])
                self.assertAlmostEqual(il[0]["wartosc"], 3.0, 6)
                self.assertAlmostEqual(il[1]["wartosc"], 23.9, 6)
                self.assertEqual([p.uchwyt for p in self.wpisy(w, "policzone z geometrii", "niepewny")], [S2])
                self.assertEqual({p.uchwyt for p in self.wpisy(w, "element nie ma geometrii")}, {DRZWI, SCHODY, BIEG, LUZEM})
                self.assertFalse(any("bryły" in k for k in self.ob(w, S2).wlasciwosci))

    def test_otwor_odjety_od_bryly(self):
        t = WZORCE["IFC4"].read_text("ascii")
        t = re.sub(r"(?m)^#94=.*\n", "", t)  # bez relacji z ilościami ściana S1 liczona jest z bryły
        w = silnik.przetworz(self.plik(t), licz_ilosci=True)
        v_ = {i["uchwyt"]: i["wartosc"] for i in w.dane.ilosci if i["nazwa"] == "objętość bryły"}
        self.assertAlmostEqual(v_[S1], 3.0 - 1.0 * 0.3 * 2.0, 6)
        self.assertAlmostEqual(v_[S2], 3.0, 6)

    def test_bez_jednostki_nie_liczy(self):
        t = WZORCE["IFC4"].read_text("ascii").replace("((#1,#2,#3,", "((#2,#3,")
        w = silnik.przetworz(self.plik(t), licz_ilosci=True)
        self.assertFalse([i for i in w.dane.ilosci if i["zrodlo"] != "plik"])
        self.assertTrue(self.wpisy(w, "nie policzono ilości z geometrii: plik nie podaje jednostki", "nieodczytany"))
        self.assertTrue(self.wpisy(w, "nie podaje jednostki długości", "niepewny"))
        self.assertEqual([i["jednostka"] for i in w.dane.ilosci if i["nazwa"] == "Length"], ["brak w pliku"])


class Rozpoznawanie(Baza):
    def test_obce_pliki(self):
        for t in ("", "abc", "{}", "<a/>", '<?xml version="1.0"?><ids xmlns="http://standards.buildingsmart.org/IDS"/>', "<project>ifcXML IFC4</project>",
                  "ISO-10303-21;\nHEADER;\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\nENDSEC;", "FILE_SCHEMA(('IFC4'))"):
            self.assertIsNone(silnik.rozpoznaj(self.plik(t)), t)
        for nazwy in (["a.dwg"], ["a.ifc", "opis.pdf"], ["word/document.xml"], []):
            with zipfile.ZipFile(self.t / "x.zip", "w") as z:
                for n in nazwy:
                    z.writestr(n, "x")
            self.assertIsNone(silnik.rozpoznaj(self.t / "x.zip"), nazwy)

    def test_zip(self):
        p = self.t / "a.ifczip"
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(WZORCE["IFC4"], "folder/dom.ifc")
        w = silnik.przetworz(p)
        self.assertEqual((w.format, len(w.dane.obiekty), w.dane.bilans["zgodny"], w.sha256), ("ifcZIP", 15, True, odcisk(p)))
        calosc = p.read_bytes()
        for n in (len(calosc) // 2, len(calosc) - 10):
            u = self.plik(calosc[:n], "u.ifczip")
            self.assertEqual(silnik.rozpoznaj(u), "ifcZIP")
            with self.assertRaisesRegex(BladCzytnika, "uszkodzone"):
                silnik.przetworz(u)
        i = calosc.index(b"dom.ifc") + 200  # przekłamany bajt w środku
        with self.assertRaisesRegex(BladCzytnika, "uszkodzone"):
            silnik.przetworz(self.plik(calosc[:i] + bytes([calosc[i] ^ 255]) + calosc[i + 1:], "z.ifczip"))

    def test_ifcxml_odmowa(self):
        x = '<?xml version="1.0"?><ifcXML xmlns="http://www.buildingsmart-tech.org/ifcXML/IFC4/final"></ifcXML>'
        with self.assertRaisesRegex(BladCzytnika, "ifcXML nie jest obsługiwany"):
            silnik.przetworz(self.plik(x, "a.ifcxml"))
        with zipfile.ZipFile(self.t / "x.ifczip", "w") as z:
            z.writestr("a.ifcxml", x)
        with self.assertRaisesRegex(BladCzytnika, "ifcXML nie jest obsługiwany"):
            silnik.przetworz(self.t / "x.ifczip")

    def test_nieznany_schemat(self):
        with self.assertRaisesRegex(BladCzytnika, "IFC2X2_FINAL nie jest obsługiwany; program czyta: IFC2X3, IFC4"):
            self.ifc(sciana(1), "IFC2X2_FINAL")

    def test_ifc4x3(self):
        w = self.ifc(sciana(1), "IFC4X3_ADD2")
        self.assertEqual((w.dane.schemat_ifc, len(w.dane.obiekty), w.dane.bilans["zgodny"]), ("IFC4X3_ADD2", 2, True))


class RzadszeZapisy(Baza):
    def test_wlasciwosci_innych_rodzajow(self):
        w = self.ifc(
            sciana(1) + sciana(2)
            + "#10=IFCPROPERTYTABLEVALUE('Krzywa',$,(IFCLENGTHMEASURE(1.),IFCLENGTHMEASURE(2.)),(IFCREAL(5.),IFCREAL(6.)),$,$,$,$);\n"
            + "#11=IFCTABLE('T',$,$);\n#12=IFCPROPERTYREFERENCEVALUE('Odn',$,$,#11);\n#13=IFCPROPERTYLISTVALUE('Lista',$,(IFCINTEGER(1),IFCINTEGER(2)),$);\n"
            + "#14=IFCPROPERTYSINGLEVALUE('Logiczna',$,IFCLOGICAL(.U.),$);\n#15=IFCPROPERTYSINGLEVALUE('Stopa',$,IFCLENGTHMEASURE(3.),#30);\n"
            + f"#20=IFCPROPERTYSET('{g(20)}',$,'A',$,(#10,#12,#13));\n#21=IFCPROPERTYSET('{g(21)}',$,'B',$,(#14,#15));\n"
            + f"#22=IFCRELDEFINESBYPROPERTIES('{g(22)}',$,$,$,(#1,#2),IFCPROPERTYSETDEFINITIONSET((#20,#21)));\n"
            + "#30=IFCCONVERSIONBASEDUNIT(#31,.LENGTHUNIT.,'STOPA',#32);\n#31=IFCDIMENSIONALEXPONENTS(1,0,0,0,0,0,0);\n#32=IFCMEASUREWITHUNIT(IFCLENGTHMEASURE(304.8),#900);\n"
            + "#40=IFCMATERIAL('Stal',$,$);\n#41=IFCPROPERTYSINGLEVALUE('Klasa',$,IFCLABEL('S355'),$);\n#42=IFCMATERIALPROPERTIES('Pset_MaterialSteel',$,(#41),#40);\n"
            + f"#50=IFCDOOR('{g(50)}',$,'d',$,$,$,$,$,$,$,$,$,$);\n#51=IFCDOORLININGPROPERTIES('{g(51)}',$,'Oscieznica',$,60.,$,$,$,$,$,$,$,$,$,$,$,$);\n"
            + f"#52=IFCRELDEFINESBYPROPERTIES('{g(52)}',$,$,$,(#50),#51);\n")
        for u in (g(1), g(2)):  # wspólny zestaw trafia do obu ścian
            x = self.ob(w, u).wlasciwosci
            self.assertEqual([x[k] for k in ("A.Krzywa", "A.Lista", "B.Logiczna", "B.Stopa")], [{"argumenty": [1.0, 2.0], "wartości": [5.0, 6.0]}, [1, 2], "UNKNOWN", 3.0])
            self.assertEqual(self.ob(w, u).status, "częściowy")
        self.assertEqual(len(self.wpisy(w, "„Odn” (IfcPropertyReferenceValue) wskazuje inny rekord", "częściowy")), 2)
        j = {x["nazwa"]: (x["jednostka"], x["wartosc"], x["typ"]) for x in w.dane.wlasciwosci}
        self.assertEqual((j["Stopa"][0], j["Krzywa"][0], j["Klasa"], j["LiningDepth"]), ("STOPA", "mm → ", ("", "S355", "IfcMaterial"), ("mm", 60.0, "IfcDoor")))
        self.assertTrue(w.dane.bilans["zgodny"])
        self.assertEqual(w.dane.bilans["właściwości"], {"w_źródle": 6, "w_wyniku": 6})

    def test_dwie_jednostki_i_brak_jednostek(self):
        w = self.ifc(sciana(1), jedn=JEDN.replace("((#900))", "((#900,#903))") + "#903=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);\n")
        self.assertTrue(self.wpisy(w, "dwie różne jednostki LENGTHUNIT: mm i m", "niepewny"))
        w = self.ifc(sciana(1), jedn=JEDN.replace("#901);", "$);"))
        self.assertIsNone(w.dane.jednostki["nazwa"])
        self.assertIn("nie podaje jednostki długości", " ".join(w.wnioski()))
        self.assertIn(("Jednostki", "nie podano"), w.podsumowanie())

    def test_bez_projektu(self):
        w = self.ifc(sciana(1), jedn="")
        self.assertTrue(self.wpisy(w, "plik ma 0 obiektów IfcProject", "niepewny"))

    def test_bryla_otwarta_bez_objetosci(self):
        """Szkielet z jednego trójkąta (3 × 4 m): pole 6 m², objętości nie ma."""
        # z = 5 m: trójkąt nie przechodzi przez początek układu, więc wzór na objętość dałby bez sprawdzenia 10 m³
        w = self.ifc("#1=IFCCARTESIANPOINT((0.,0.,5000.));\n#2=IFCCARTESIANPOINT((3000.,0.,5000.));\n#3=IFCCARTESIANPOINT((0.,4000.,5000.));\n#4=IFCPOLYLOOP((#1,#2,#3));\n"
                     "#5=IFCFACEOUTERBOUND(#4,.T.);\n#6=IFCFACE((#5));\n#7=IFCOPENSHELL((#6));\n#8=IFCSHELLBASEDSURFACEMODEL((#7));\n#9=IFCAXIS2PLACEMENT3D(#1,$,$);\n"
                     "#10=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,#9,$);\n#11=IFCSHAPEREPRESENTATION(#10,'Body','SurfaceModel',(#8));\n"
                     f"#12=IFCPRODUCTDEFINITIONSHAPE($,$,(#11));\n#13=IFCLOCALPLACEMENT($,#9);\n#14=IFCWALL('{g(14)}',$,'w',$,$,#13,#12,$,$);\n", licz_ilosci=True)
        self.assertEqual([(i["nazwa"], round(i["wartosc"], 6)) for i in w.dane.ilosci], [("pole powierzchni bryły", 6.0)])
        self.assertTrue(self.wpisy(w, "bez objętości, bo bryła nie jest zamknięta", "niepewny"))


class BezCichychStrat(Baza):
    """Błędy znalezione przy próbie zepsucia modułu (2026-12-26): każdy dawał złą lub pustą wartość bez wpisu."""
    def test_kody_znakow(self):
        for zapis, tekst, blad in (("\\X2\\D83DDE00\\X0\\", "\U0001F600", False), ("\\X2\\0142D83DDE00\\X0\\", "ł\U0001F600", False), ("\\S\\''z", "§z", False),
                                   ("\\X2\\0142\\X0\\\\X\\B3\\\\", "ł³\\", False), ("\\PB\\\\S\\3", "ł", False), ("C:\\Temp\\x", "C:\\Temp\\x", True),
                                   ("\\X2\\014\\X0\\x", "\\X2\\014\\X0\\x", True), ("\\X2\\D83D\\X0\\x", "\\X2\\D83D\\X0\\x", True)):
            with self.subTest(zapis):
                w = self.ifc(sciana(1, nazwa=zapis))
                self.assertEqual(self.ob(w, g(1)).tekst, tekst)
                self.assertEqual(bool(self.wpisy(w, "błędne kody znaków", "niepewny")), blad)

    def test_miejsce_bledu_w_komunikacie(self):
        with self.assertRaisesRegex(BladCzytnika, "niepoprawny zapis „1.#QNAN” w wierszu 12, rekord #11 IFCPROPERTYSINGLEVALUE"):
            self.ifc(sciana(1) + pset(10, wartosc("IFCREAL(1.#QNAN)")))
        w = self.ifc(sciana(1, nazwa="ł" * 50) + "@@ zepsute ;\n" + sciana(3))  # wiersz jak w oryginale mimo przepisania znaków
        self.assertEqual([p.uchwyt for p in self.wpisy(w, "uszkodzony fragment")], ["wiersz 12"])

    def test_wartosc_z_wadliwego_rekordu(self):
        for x, zostaje in (("IFCREAL(NAN)", None), ("IFCREAL(1,5)", 1), ("IFCBOOLEAN(.X.)", None)):
            with self.subTest(x):
                w = self.ifc(sciana(1) + pset(10, wartosc(x)))
                self.assertEqual((self.ob(w, g(1)).wlasciwosci["Z.a"], self.ob(w, g(1)).status), (zostaje, "częściowy"))
                self.assertEqual([p.uchwyt for p in self.wpisy(w, "„a” pochodzi z rekordu #11", "częściowy")], [g(1)])
        w = self.ifc(sciana(1) + pset(10, "IFCQUANTITYLENGTH('L',$,$,1,5,$)", klasa="IFCELEMENTQUANTITY"))
        self.assertEqual((self.ob(w, g(1)).status, len(self.wpisy(w, "„L” pochodzi z rekordu #11"))), ("częściowy", 1))

    def test_wartosc_bez_typu(self):
        for x in ("5.", "'x'", "IFCBZDURA(3.)"):
            with self.subTest(x):
                w = self.ifc(sciana(1) + pset(10, wartosc(x)))
                self.assertEqual(self.ob(w, g(1)).status, "niepewny")
                self.assertTrue(self.wpisy(w, "„a” ma wartość bez znanego typu danych", "niepewny"))
        w = self.ifc(sciana(1) + pset(10, "IFCPROPERTYLISTVALUE('l',$,(IFCLENGTHMEASURE(1.),IFCMASSMEASURE(2.)),$)"))
        self.assertTrue(self.wpisy(w, "różnych typów (IfcLengthMeasure, IfcMassMeasure)", "niepewny"))

    def test_przewodnosc_bez_jednostki(self):
        w = self.ifc(sciana(1) + pset(10, wartosc("IFCTHERMALCONDUCTIVITYMEASURE(0.04)")))
        self.assertEqual(w.dane.wlasciwosci[0]["jednostka"], "brak w pliku")
        self.assertTrue(self.wpisy(w, "nie podaje jednostki THERMALCONDUCTANCEUNIT"))

    def test_opisy_i_materialy(self):
        w = self.ifc(sciana(1) + sciana(2) + pset(10, "IFCPROPERTYSINGLEVALUE('a','opis a',IFCLABEL('x'),$)") + pset(20, "IFCQUANTITYCOUNT('n','opis n',$,3,$)", klasa="IFCELEMENTQUANTITY")
                     + f"#30=IFCMATERIAL('Beton','C30/37','Konstrukcyjny');\n#31=IFCMATERIALLAYER(#30,200.,.T.,$,$,$,$);\n#32=IFCMATERIALLAYERSET((#31),$,$);\n"
                     f"#33=IFCRELASSOCIATESMATERIAL('{g(33)}',$,$,$,(#1),#32);\n#34=IFCMATERIALLAYERSETUSAGE($,.AXIS2.,.POSITIVE.,0.,$);\n#35=IFCRELASSOCIATESMATERIAL('{g(35)}',$,$,$,(#2),#34);\n")
        self.assertEqual((w.dane.wlasciwosci[0]["opis"], w.dane.ilosci[0]["opis"]), ("opis a", "opis n"))
        self.assertEqual(self.ob(w, g(1)).materialy, [{"material": "Beton", "kategoria": "Konstrukcyjny", "opis": "C30/37", "wentylowana": True, "grubosc": 200.0, "jednostka": "mm"}])
        self.assertEqual([p.uchwyt for p in self.wpisy(w, "nie wskazuje warstw ani profili", "niepewny")], ["#34"])

    def test_adres_i_terminy(self):
        w = self.ifc(f"#1=IFCBUILDING('{g(1)}',$,'B',$,$,$,$,$,$,$,$,#2);\n#2=IFCPOSTALADDRESS($,$,$,$,('Polna 1'),$,'Kielce',$,'25-001',$);\n"
                     f"#3=IFCTASK('{g(3)}',$,'T',$,$,$,$,$,$,.F.,$,#4,$);\n#4=IFCTASKTIME($,$,$,$,'P5D','2026-01-02T08:00:00',$,$,$,$,$,$,$,$,$,$,$,$,$,$);\n")
        self.assertEqual(self.ob(w, g(1)).wlasciwosci["BuildingAddress"], {"rekord": "#2 IfcPostalAddress", "AddressLines": ["Polna 1"], "Town": "Kielce", "PostalCode": "25-001"})
        self.assertEqual(self.ob(w, g(3)).wlasciwosci["TaskTime"], {"rekord": "#4 IfcTaskTime", "ScheduleDuration": "P5D", "ScheduleStart": "2026-01-02T08:00:00"})

    def test_data_i_program_z_naglowka(self):
        n = (NAGLOWEK % "IFC4").replace("FILE_NAME('','',(''),(''),'','','')", "FILE_NAME('a','2026-01-02T03:04:05',(''),(''),'','\\X2\\0141\\X0\\ program','')")
        w = silnik.przetworz(self.plik(n + JEDN + sciana(1) + KONIEC))
        self.assertEqual((w.dane.data_zapisu, w.dane.program_zrodlowy), ("2026-01-02T03:04:05", "Ł program"))


    def test_zgubiony_obiekt_psuje_bilans(self):
        """Spis z tekstu nie może korzystać z czytnika: czytnik, który przemilczy drzwi, ma dać niezgodny bilans."""
        import ifcopenshell
        by_type = ifcopenshell.file.by_type
        with mock.patch.object(ifcopenshell.file, "by_type", lambda s, *a, **k: [e for e in by_type(s, *a, **k) if not e.is_a("IfcDoor")]):
            w = silnik.przetworz(WZORCE["IFC4"])
        self.assertEqual((w.dane.bilans["zgodny"], w.dane.bilans["obiekty"]), (False, {"w_źródle": 15, "w_wyniku": 14}))

    def test_spis_klas_i_nieodczytywane_powiazania(self):
        w = self.ifc(UKLAD + sciana(1) + f"#4=IFCRELASSOCIATESDOCUMENT('{g(4)}',$,$,$,(#1),#5);\n#5=IFCDOCUMENTREFERENCE('a.pdf','1','x',$,$);\n")
        self.assertEqual({r["klasa"]: (r["w_pliku"], r["odczytane"]) for r in w.dane.rekordy if r["klasa"] in ("IfcWall", "IfcCartesianPoint", "IfcRelAssociatesDocument")},
                         {"IfcWall": (1, 1), "IfcCartesianPoint": (1, 0), "IfcRelAssociatesDocument": (1, 0)})
        self.assertEqual([p.typ for p in self.wpisy(w, "powiązania tego rodzaju nie są odczytywane")], ["IfcRelAssociatesDocument"])

    def test_powiazania(self):
        def kond(n):
            return f"#{n}=IFCBUILDINGSTOREY('{g(n)}',$,'K{n}',$,$,$,$,$,$,$);\n"
        w = self.ifc(sciana(1) + sciana(6) + kond(2) + kond(3) + f"#4=IFCRELCONTAINEDINSPATIALSTRUCTURE('{g(4)}',$,$,$,(#1),#2);\n#5=IFCRELREFERENCEDINSPATIALSTRUCTURE('{g(5)}',$,$,$,(#1),#3);\n"
                     f"#7=IFCRELNESTS('{g(7)}',$,$,$,#1,(#6));\n#8=IFCRELDEFINESBYTYPE('{g(1)}',$,$,$,(#1),$);\n")
        self.assertEqual((self.ob(w, g(1)).miejsce, self.ob(w, g(1)).wlasciwosci), ("K2", {"dodatkowe kondygnacje": ["K3"]}))
        self.assertEqual((self.ob(w, g(6)).rodzic, self.ob(w, g(6)).miejsce), (g(1), "K2"))
        self.assertTrue(self.wpisy(w, "relacja nie wskazuje obu stron", "niepewny"))
        self.assertEqual([p.uchwyt for p in self.wpisy(w, "ten sam GUID ma relacja")], [g(1)])

    def test_ilosci_tylko_w_typie_i_wadliwy_zestaw(self):
        w = self.ifc(sciana(1) + f"#2=IFCWALLTYPE('{g(2)}',$,'T',$,$,(#3),$,$,$,.SOLIDWALL.);\n#3=IFCELEMENTQUANTITY('{g(3)}',$,'Q',$,$,(#4));\n#4=IFCQUANTITYCOUNT('n',$,$,1,$);\n"
                     f"#5=IFCRELDEFINESBYTYPE('{g(5)}',$,$,$,(#1),#2);\n#6=IFCPROPERTYSET('{g(6)}',$,'Z',$,(#7),'nadmiar');\n#7={wartosc('IFCREAL(1.)')};\n#8=IFCRELDEFINESBYPROPERTIES('{g(8)}',$,$,$,(#1),#6);\n")
        self.assertEqual([p.uchwyt for p in self.wpisy(w, "ilości podaje tylko jego typ")], [g(1)])
        self.assertEqual([p.uchwyt for p in self.wpisy(w, "„Z” pochodzi z rekordu #6", "częściowy")], [g(1)])

    def test_oryginal_zmieniony_w_trakcie(self):
        p = self.plik(NAGLOWEK % "IFC4" + JEDN + sciana(1) + KONIEC)
        w = silnik.przetworz(p, postep=lambda t: p.write_bytes(p.read_bytes() + b"\n"))
        self.assertFalse(w.oryginal_nietkniety)


class GeometriaNiepelna(Baza):
    """Gdy czytnik przeliczyłby tylko część elementu albo złą jednostkę, wyniku ma nie być, a powód ma być w raporcie."""
    A = bryla(100, "1000.", "1000.")

    def licz(self, tresc, powod=None, kat="niepewny", **k):
        w = self.ifc(UKLAD + tresc, licz_ilosci=True, **k)
        if powod:
            self.assertEqual(w.dane.ilosci, [])
            self.assertTrue(self.wpisy(w, powod, kat), [p.powod for p in w.dane.problemy])
        return [round(i["wartosc"], 6) for i in w.dane.ilosci]

    def test_bryly(self):
        self.assertEqual(self.licz(self.A + z_geometria(1, ("Body", "#103"))), [1.0, 6.0])
        self.assertEqual(self.licz(self.A + bryla(110, "1000.", "2000.", 5000.) + z_geometria(1, ("Body", "#103,#113"))), [3.0, 16.0])
        self.licz(self.A + bryla(110, "1000.", "0.", 5000.) + z_geometria(1, ("Body", "#103,#113")), "części geometrii nie da się przeliczyć")
        self.licz(self.A + z_geometria(1, ("Clearance", "#103")), "tylko reprezentację „Clearance”")
        self.licz(self.A + bryla(110, "1000.", "1000.", 5000.) + z_geometria(1, ("Body", "#103"), ("Body", "#113")), "kilka reprezentacji „Body”")

    def test_otwory(self):
        rel = f"#40=IFCRELVOIDSELEMENT('{g(40)}',$,$,$,#1,#30);\n"
        s = self.A + z_geometria(1, ("Body", "#103")) + rel
        self.assertEqual(self.licz(s + bryla(110, "500.", "1000.") + z_geometria(30, ("Body", "#113"), klasa="IFCOPENINGELEMENT")), [0.75, 7.5])  # 1 − 0,25; 6 − 2·0,25 + 4·0,5
        self.licz(s + bryla(110, "500.", "0.") + z_geometria(30, ("Body", "#113"), klasa="IFCOPENINGELEMENT"), "części geometrii nie da się przeliczyć")
        self.licz(s + f"#30=IFCOPENINGELEMENT('{g(30)}',$,'o',$,$,$,$,$,$);\n", f"otwór {g(30)} nie ma geometrii")

    def test_jednostka(self):
        def j(u):
            return JEDN.replace("#900=IFCSIUNIT(*,.LENGTHUNIT.,.MILLI.,.METRE.)", "#900=" + u) + (
                "#911=IFCDIMENSIONALEXPONENTS(1,0,0,0,0,0,0);\n#912=IFCMEASUREWITHUNIT(IFCLENGTHMEASURE(0.3048),#913);\n#913=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);\n")
        s = bryla(100, "10.", "10.") + z_geometria(1, ("Body", "#103"))
        self.assertEqual(self.licz(s, jedn=j("IFCCONVERSIONBASEDUNIT(#911,.LENGTHUNIT.,'STOPA',#912)")), [28.316847, 55.741824])  # 3,048³ i 6·3,048²
        self.licz(s, "nie mówi, ile metrów ma jednostka długości „KROK”", "nieodczytany", jedn=j("IFCCONTEXTDEPENDENTUNIT(#911,.LENGTHUNIT.,'KROK')"))
        self.licz(s, "plik podaje dwie różne jednostki długości", "nieodczytany", jedn=JEDN.replace("((#900))", "((#900,#903))") + "#903=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);\n")


class Uszkodzone(Baza):
    def test_spis_surowy(self):
        s = surowy.Spis((NAGLOWEK % "IFC4" + "/* #5=IFCWALL(); */ #1 = IfcWall ('a;#6=IFCWALL(''x'');', /* ; */ $);#2=IFCX(\"0F\");\n" + KONIEC).encode())
        self.assertEqual([(r.nr, r.klasa) for r in s.rekordy], [(1, "IFCWALL"), (2, "IFCX")])
        self.assertEqual((s.zakonczony, s.szkody), (True, []))

    def test_urwany(self):
        t = WZORCE["IFC4"].read_bytes()
        for n in (len(t) - 20, len(t) // 2, t.index(b"#33=") + 60):
            with self.subTest(n):
                w = silnik.przetworz(self.plik(t[:n]))
                self.assertFalse(w.dane.bilans["zgodny"])
                self.assertIn("PLIK JEST NIEPEŁNY", " ".join(w.wnioski()))
                self.assertTrue(self.wpisy(w, "plik jest urwany", "nieodczytany"))
        o = self.ob(w, S1)  # rekord ucięty w połowie: biblioteka dopisuje puste pola
        self.assertEqual(o.status, "częściowy")
        self.assertTrue([p for p in self.wpisy(w, "urwany lub uszkodzony", "częściowy") if p.uchwyt == S1])

    def test_smiec_w_srodku(self):
        w = self.ifc(sciana(1) + "@@ zepsute ;;;\n" + sciana(3))
        self.assertEqual({o.uchwyt for o in w.dane.obiekty}, {g(1), g(3), g(900)})
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertTrue(self.wpisy(w, "uszkodzony fragment", "nieodczytany"))

    def test_nieznana_klasa_i_zapis_zlozony(self):
        w = self.ifc(sciana(1) + "#2=IFCZMYSLONA('0000000000000000000abc',$);\n#3=(IFCA()IFCB());\n")
        n = [o for o in w.dane.obiekty if o.status == "nieodczytany"]
        self.assertEqual([(o.uchwyt, o.surowe) for o in n], [("#2", ["#2=IFCZMYSLONA('0000000000000000000abc',$);"]), ("#3", ["#3=(IFCA()IFCB());"])])
        self.assertEqual(w.liczba("nieodczytany"), 2)
        self.assertEqual(w.dane.bilans["rekordy"], {"w_źródle": 6, "w_wyniku": 6})
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_powtorzony_numer_rekordu(self):
        w = self.ifc(sciana(1) + sciana(1, g(7), "druga"))
        self.assertEqual(sorted(o.status for o in w.dane.obiekty), ["nieodczytany", "niepewny", "odczytany"])
        self.assertTrue(self.wpisy(w, f"użyty więcej niż raz; ten zapis pominięto", "nieodczytany"))
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_wiszace_wskazanie(self):
        w = self.ifc(sciana(1) + f"#2=IFCPROPERTYSET('{g(2)}',$,'Z',$,(#77));\n#3=IFCRELDEFINESBYPROPERTIES('{g(3)}',$,$,$,(#1,#88),#2);\n")
        t = " ".join(p.powod for p in w.dane.problemy if p.kategoria == "częściowy")
        self.assertIn("#77", t)
        self.assertIn("#88", t)

    def test_za_malo_atrybutow(self):
        w = self.ifc(f"#1=IFCWALL('{g(1)}',$,'x');\n")
        self.assertEqual(self.ob(w, g(1)).status, "częściowy")
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_guid(self):
        w = self.ifc(sciana(1, g(5)) + f"#2=IFCDOOR('{g(5)}',$,'d',$,$,$,$,$,$,$,$,$,$);\n" + sciana(3, "krotki") + "#4=IFCWALL($,$,'bez',$,$,$,$,$,$);\n")
        self.assertEqual({p.typ for p in self.wpisy(w, "ten sam GUID występuje więcej niż raz", "niepewny")}, {"IfcWall", "IfcDoor"})
        self.assertEqual([p.uchwyt for p in self.wpisy(w, "GUID ma niepoprawną budowę")], ["krotki"])
        self.assertEqual([p.uchwyt for p in self.wpisy(w, "obiekt nie ma GUID")], ["#4"])
        self.assertEqual({o.rekord for o in w.dane.obiekty if o.status == "niepewny"}, {"#1", "#2", "#3", "#4"})
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_znaki_spoza_ascii(self):
        t = NAGLOWEK % "IFC4" + JEDN + sciana(1, nazwa="Ściana żółta") + KONIEC
        w = silnik.przetworz(self.plik(t.encode("utf-8")))
        self.assertEqual(self.ob(w, g(1)).tekst, "Ściana żółta")
        self.assertTrue(self.wpisy(w, "odczytano je jako UTF-8"))
        p = self.plik(t.encode("cp1250"))
        w = silnik.przetworz(p)
        self.assertEqual(("�" in self.ob(w, g(1)).tekst, self.ob(w, g(1)).status), (True, "niepewny"))
        w = silnik.przetworz(p, kodowanie="cp1250")
        self.assertEqual((self.ob(w, g(1)).tekst, self.ob(w, g(1)).status), ("Ściana żółta", "odczytany"))
        self.assertEqual(p.read_bytes(), t.encode("cp1250"))  # oryginał bez zmian
        with self.assertRaisesRegex(BladCzytnika, "nieznane kodowanie"):
            silnik.przetworz(p, kodowanie="cp9999")

    def test_sprzeczne_ilosci(self):
        def q(nr, n, x):
            return f"#{nr}=IFCQUANTITYVOLUME('{n}',$,$,{x},$);\n"
        w = self.ifc(sciana(1) + q(10, "NetVolume", "5.") + q(11, "GrossVolume", "4.") + q(12, "NetVolume", "6.") + q(13, "X", "$") + q(14, "Y", "-1.") + q(15, "Sierota", "9.")
                     + f"#20=IFCELEMENTQUANTITY('{g(20)}',$,'Q',$,$,(#10,#11,#12,#13,#14));\n#21=IFCRELDEFINESBYPROPERTIES('{g(21)}',$,$,$,(#1),#20);\n")
        t = [p.powod for p in w.dane.problemy if p.uchwyt == g(1) and p.kategoria == "niepewny"]
        for x in ("Q.NetVolume = 5.0 jest większe niż wartość brutto 4.0", "z różnymi wartościami: 5.0 i 6.0", "„X” jest pusta", "„Y” ma podejrzaną wartość: -1.0"):
            self.assertTrue(any(x in p for p in t), x)
        self.assertEqual([i["wartosc"] for i in w.dane.ilosci], [5.0, 4.0, 6.0, None, -1.0])
        self.assertEqual([p.uchwyt for p in self.wpisy(w, "nie należy do żadnego zestawu", "nieodczytany")], ["#15"])
        self.assertTrue(self.wpisy(w, "nie podaje jednostki VOLUMEUNIT"))
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_struktura_sprzeczna(self):
        def p(nr, n):
            return f"#{nr}=IFCBUILDINGSTOREY('{g(nr)}',$,'{n}',$,$,$,$,$,$,$);\n"
        w = self.ifc(sciana(1) + p(2, "K") + p(3, "K") + "".join(f"#{n}=IFCRELCONTAINEDINSPATIALSTRUCTURE('{g(n)}',$,$,$,(#1),#{k});\n" for n, k in ((4, 2), (5, 3)))
                     + sciana(6) + sciana(7) + f"#8=IFCRELAGGREGATES('{g(8)}',$,$,$,#6,(#7));\n#9=IFCRELAGGREGATES('{g(9)}',$,$,$,#7,(#6));\n")
        self.assertEqual(self.ob(w, g(1)).miejsce, f"K ({g(2)})")
        self.assertTrue(self.wpisy(w, "więcej niż jedno powiązanie „miejsce w strukturze”", "niepewny"))
        self.assertEqual(len(self.wpisy(w, "kilka kondygnacji ma tę samą nazwę")), 2)
        self.assertEqual({x.uchwyt for x in self.wpisy(w, "zapętla się")}, {g(6), g(7)})
        self.assertIsNone(self.ob(w, g(2)).wlasciwosci.get("Elevation"))

    def test_uszkodzone_losowo_bez_awarii(self):
        """Dowolnie przycięty lub przekłamany plik: wynik z opisem albo czytelny błąd, nigdy wyjątek obcy i nigdy zielony bilans po ucięciu."""
        t = WZORCE["IFC2X3"].read_bytes()
        d = t.index(b"DATA;") + 5
        for i in range(d, len(t) - 25, 211):
            for x in (t[:i], t[:i] + t[i + 7:]):
                try:
                    w = silnik.przetworz(self.plik(x))
                    if x == t[:i]:
                        self.assertFalse(w.dane.bilans["zgodny"], i)
                except BladCzytnika:
                    pass


class Ids(Baza):
    def ids(self, *s, model="IFC4"):
        p = self.plik(ids_xml(*s), "w.ids")
        self.w = silnik.przetworz(WZORCE[model] if isinstance(model, str) else model, ids=p)
        return {(x["uchwyt"], x["status"]) for x in self.w.dane.ids if x["wymaganie"] != "(cała specyfikacja)"}

    def test_wynik_na_element(self):
        for m in WZORCE:
            with self.subTest(m):
                r = self.ids(spec("Ściany", "IFCWALLSTANDARDCASE", wlasc("Pset_WallCommon", "IsExternal", "true", "IFCBOOLEAN")), model=m)
                self.assertEqual(r, {(S1, "spełnia"), (S2, "nie spełnia")})
                zle = [x for x in self.w.dane.ids if x["status"] == "nie spełnia"]
                self.assertEqual([(x["powod"], x["miejsce"]) for x in zle], [("inna wartość: False", "Piętro")])
                poza = {x["uchwyt"] for x in self.w.dane.ids if x["status"] == "nie dotyczy"}
                self.assertEqual(poza, {o.uchwyt for o in self.w.dane.obiekty} - {S1, S2, TYP})
                (s,) = self.w.dane.ids_wymagania
                self.assertEqual((s["status"], s["spełnia"], s["nie spełnia"]), ("nie spełnia", 1, 1))
                self.assertIn("nie spełnia: 1", " ".join(self.w.wnioski()))

    def test_rodzaje_wymagan(self):
        def jeden(w, klasa="IFCWALLSTANDARDCASE"):
            return self.ids(spec("x", klasa, w))
        self.assertEqual(jeden(wlasc("Pset_WallCommon", "FireRating", "REI 120")), {(S1, "spełnia"), (S2, "spełnia")})  # z typu
        self.assertEqual(jeden(wlasc("Brak", "X")), {(S1, "nie spełnia"), (S2, "nie spełnia")})
        self.assertEqual(jeden(atrybut("Tag", "101")), {(S1, "spełnia"), (S2, "nie spełnia")})
        self.assertEqual(jeden(f"<material><value>{v('Wełna')}</value></material>"), {(S1, "spełnia"), (S2, "spełnia")})
        self.assertEqual(jeden(f"<classification><system>{v('KNR')}</system></classification>"), {(S1, "spełnia"), (S2, "nie spełnia")})
        self.assertEqual(jeden(f'<partOf relation="IFCRELCONTAINEDINSPATIALSTRUCTURE"><entity><name>{v("IFCBUILDINGSTOREY")}</name></entity></partOf>'), {(S1, "spełnia"), (S2, "spełnia")})
        self.assertEqual(jeden(wlasc("Qto_WallBaseQuantities", "Length", "4", "IFCLENGTHMEASURE")), {(S1, "spełnia"), (S2, "nie spełnia")})  # 4000 mm = 4 m
        self.assertEqual(jeden(wlasc("Pset_WallCommon", "FireRating", karta="prohibited")), {(S1, "nie spełnia"), (S2, "nie spełnia")})

    def test_opcjonalne_bez_wartosci(self):
        self.assertEqual(self.ids(spec("x", "IFCWALLSTANDARDCASE", atrybut("Description", "x", "optional"))), {(S1, "nie dotyczy"), (S2, "nie dotyczy")})
        self.assertEqual(self.ids(spec("x", "IFCWALLSTANDARDCASE", wlasc("Pset_WallCommon", "ThermalTransmittance", "0.3", karta="optional"))),
                         {(S1, "nie spełnia"), (S2, "nie dotyczy")})

    def test_niepewne_zamiast_blednych(self):
        """Miejsca, w których sam ifctester daje wynik niezgodny z opisem IDS."""
        for wym, klasa, u in ((wlasc("Qto_WallBaseQuantities", "NetWeight", "6000", "IFCMASSMEASURE"), "IFCWALLSTANDARDCASE", S1),
                              (atrybut("OverallHeight", "2"), "IFCDOOR", DRZWI), (wlasc("Pset_WallCommon", "Zakres", "3"), "IFCWALLSTANDARDCASE", S1)):
            with self.subTest(wym):
                self.assertIn((u, "niepewne"), self.ids(spec("x", klasa, wym)))
                self.assertTrue([p for p in self.w.dane.problemy if p.kategoria == "niepewny" and p.uchwyt == u and "IDS" in p.powod])
        self.assertEqual(self.ids(spec("x", "IFCDOOR", atrybut("OverallHeight", "2")), model="IFC2X3"), {(DRZWI, "spełnia")})  # plik w metrach
        self.assertIn((DRZWI, "niepewne"), self.ids(spec("x", "IFCDOOR", atrybut("Name"), zakres=f"<attribute><name>{v('OverallHeight')}</name><value>{v('2')}</value></attribute>")))

    def test_liczebnosc_i_wersja(self):
        def stan(*s):
            self.ids(*s)
            return [(x["status"], x["powod"]) for x in self.w.dane.ids_wymagania]
        self.assertEqual(stan(spec("Muszą być okna", "IFCWINDOW", atrybut("Name"), occ='minOccurs="1" maxOccurs="unbounded"'))[0], ("nie spełnia", "w modelu: 0"))
        self.assertEqual(stan(spec("Muszą być drzwi", "IFCDOOR", atrybut("Name"), occ='minOccurs="1" maxOccurs="unbounded"')), [("spełnia", "w modelu: 1"), ("spełnia", "")])
        self.assertEqual(stan(spec("Bez drzwi", "IFCDOOR", "", occ='minOccurs="0" maxOccurs="0"'))[0][0], "nie spełnia")
        self.assertIn((DRZWI, "nie spełnia"), {(x["uchwyt"], x["status"]) for x in self.w.dane.ids})
        self.assertEqual(stan(spec("Okna", "IFCWINDOW", atrybut("Name")))[0][0], "nie dotyczy")
        s, powod = stan(spec("Inna wersja", "IFCWALL", atrybut("Name"), wersja="IFC4X3_ADD2"))[0]
        self.assertEqual(s, "nie dotyczy")
        self.assertIn("plik ma schemat IFC4", powod)
        self.assertTrue(self.wpisy(self.w, "nie sprawdzono, bo"))

    def test_ograniczenia_wartosci(self):
        def r(*x, baza="xs:string"):
            return "<value><xs:restriction base=\"" + baza + "\">" + "".join(f'<xs:{k} value="{w}"/>' for k, w in x) + "</xs:restriction></value>"

        def w(ogr, nazwa="FireRating", zestaw="Pset_WallCommon"):
            return self.ids(spec("x", "IFCWALLSTANDARDCASE", wlasc(zestaw, nazwa).replace("</property>", ogr + "</property>")))
        self.assertEqual(w(r(("enumeration", "REI 60"), ("enumeration", "REI 120"))), {(S1, "spełnia"), (S2, "spełnia")})
        self.assertEqual(w(r(("pattern", "EI [0-9]+"))), {(S1, "nie spełnia"), (S2, "nie spełnia")})
        self.assertIn("wzorzec EI [0-9]+", self.w.dane.ids_wymagania[0]["wymaganie"])
        self.assertIn((S1, "spełnia"), w(r(("minInclusive", "3.9"), ("maxInclusive", "4.1"), baza="xs:double"), "Length", "Qto_WallBaseQuantities"))
        self.assertIn((S1, "niepewne"), w(r(("enumeration", "NEW"), ("enumeration", "OLD")), "Status"))
        with self.assertRaisesRegex(BladCzytnika, "niezgodny ze schematem"):
            w("<value><xs:restriction base=\"xs:string\"><xs:bzdura value=\"1\"/></xs:restriction></value>")

    def test_pole_w_mm2(self):
        """1 000 000 mm² = 1 m²; IDS podaje wartości w SI."""
        t = NAGLOWEK % "IFC4" + JEDN + sciana(1) + "#2=IFCSIUNIT(*,.AREAUNIT.,.MILLI.,.SQUARE_METRE.);\n#3=IFCQUANTITYAREA('A',$,#2,1000000.,$);\n" + (
            f"#4=IFCELEMENTQUANTITY('{g(4)}',$,'Q',$,$,(#3));\n#5=IFCRELDEFINESBYPROPERTIES('{g(5)}',$,$,$,(#1),#4);\n") + KONIEC
        self.assertEqual(self.ids(spec("x", "IFCWALL", wlasc("Q", "A", "1", "IFCAREAMEASURE")), model=self.plik(t)), {(g(1), "spełnia")})
        self.assertEqual(self.w.dane.ilosci[0]["jednostka"], "mm²")

    def ocena(self, tresc, *wym, **k):
        """Wynik jedynego wymagania dla ściany #1."""
        p = self.plik(NAGLOWEK % "IFC4" + JEDN + sciana(1) + tresc + KONIEC)
        ((u, s),) = self.ids(spec("x", "IFCWALL", *wym, **k), model=p)
        self.assertEqual(u, g(1))
        return s

    def ogr(self, *x, baza="xs:double"):
        r = f'<value><xs:restriction base="{baza}">' + "".join(f'<xs:{k} value="{w}"/>' for k, w in x) + "</xs:restriction></value></property>"
        return wlasc("Z", "a").replace("</property>", r)

    def test_ograniczenia_wedlug_ids(self):
        ei, mm = pset(10, wartosc("IFCLABEL('EI 30')")), pset(10, wartosc("IFCLENGTHMEASURE(2800.)"))  # 2800 · 0,001 = 2,8000000000000003
        self.assertEqual(self.ocena(ei, self.ogr(("pattern", "EI [0-9]+"), ("pattern", "REI [0-9]+"), baza="xs:string")), "spełnia")
        self.assertEqual(self.ocena(ei, self.ogr(("pattern", "E [0-9]+"), ("pattern", "REI [0-9]+"), baza="xs:string")), "nie spełnia")
        self.assertEqual(self.ocena(mm, self.ogr(("enumeration", "2.8"))), "spełnia")
        self.assertEqual(self.ocena(mm, self.ogr(("enumeration", "2.7"), ("enumeration", "2.81"))), "nie spełnia")
        self.assertEqual([self.ocena(mm, self.ogr((k, x))) for k, x in (("maxInclusive", "2.8"), ("minExclusive", "2.8"), ("maxInclusive", "2.79"), ("minInclusive", "2.79"), ("minInclusive", "2.81"))],
                         ["niepewne", "niepewne", "nie spełnia", "spełnia", "nie spełnia"])
        self.assertEqual(self.ocena(mm, self.ogr(("totalDigits", "1"), baza="xs:decimal")), "niepewne")
        self.assertEqual(self.ocena(pset(10, wartosc("IFCREAL(1.E-07)")), wlasc("Z", "a", "0")), "spełnia")  # tolerance.md: 0 ± 1e-6

    def test_jednostki_wedlug_pliku(self):
        def dl(nazwa, ile):
            return pset(10, wartosc("IFCLENGTHMEASURE(10.)", "#910")) + (f"#910=IFCCONVERSIONBASEDUNIT(#911,.LENGTHUNIT.,'{nazwa}',#912);\n#911=IFCDIMENSIONALEXPONENTS(1,0,0,0,0,0,0);\n"
                                                                          f"#912=IFCMEASUREWITHUNIT(IFCLENGTHMEASURE({ile}),#913);\n#913=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);\n")
        self.assertEqual(self.ocena(dl("FOOT", 0.3048), wlasc("Z", "a", "3.048")), "spełnia")
        self.assertEqual(self.ocena(dl("STOPA", 0.3048), wlasc("Z", "a", "10")), "niepewne")
        self.assertEqual(self.ocena(dl("YARD", 0.9144), wlasc("Z", "a", "9.144")), "niepewne")
        c = pset(10, wartosc("IFCTHERMODYNAMICTEMPERATUREMEASURE(20.)", "#910")) + "#910=IFCSIUNIT(*,.THERMODYNAMICTEMPERATUREUNIT.,$,.DEGREE_CELSIUS.);\n"
        self.assertEqual(self.ocena(c, wlasc("Z", "a", "20")), "niepewne")
        self.assertEqual(self.ocena(pset(10, wartosc("IFCMASSMEASURE(5.)", "#910")) + "#910=IFCSIUNIT(*,.MASSUNIT.,.KILO.,.GRAM.);\n", wlasc("Z", "a", "5")), "spełnia")

    def test_wartosc_logiczna(self):
        p = pset(10, wartosc("IFCBOOLEAN(.T.)"))
        self.assertEqual([self.ocena(p, wlasc("Z", "a", x)) for x in ("true", "false", "FALSE")], ["spełnia", "nie spełnia", "niepewne"])

    def test_wlasciwosc_z_typu_przy_wspolnym_zestawie(self):
        t = pset(10, wartosc("IFCLABEL('x')", nazwa="b")) + (f"#2=IFCWALLTYPE('{g(2)}',$,'T',$,$,(#3),$,$,$,.SOLIDWALL.);\n#3=IFCPROPERTYSET('{g(3)}',$,'Z',$,(#4));\n"
                                                               f"#4={wartosc('IFCLENGTHMEASURE(2000.)')};\n#5=IFCRELDEFINESBYTYPE('{g(5)}',$,$,$,(#1),#2);\n")
        self.assertEqual([self.ocena(t, w) for w in (wlasc("Z", "a", "2"), wlasc("Z", "a", "2000"), wlasc("Z", "a", typ="IFCLABEL"), wlasc("Z", "b", "x"))],
                         ["spełnia", "nie spełnia", "nie spełnia", "spełnia"])

    def test_kilka_powiazan(self):
        gr = "".join(f"#{n}={k}('{g(n)}',$,'{k}',$,$);\n#{n + 5}=IFCRELASSIGNSTOGROUP('{g(n + 5)}',$,$,$,(#1),$,#{n});\n" for n, k in ((2, "IFCGROUP"), (3, "IFCSYSTEM")))
        for rel in ('relation="IFCRELASSIGNSTOGROUP"', "", 'cardinality="prohibited"'):
            czesc = f'<partOf {rel}><entity><name>{v("IFCSYSTEM")}</name></entity></partOf>'
            self.assertEqual((self.ocena(gr, czesc), self.ocena("", czesc)), ("niepewne", "spełnia" if "prohibited" in rel else "nie spełnia"))
        kl = "".join(f"#{n}=IFCCLASSIFICATION($,$,$,'{s}',$,$,$);\n#{n + 1}=IFCCLASSIFICATIONREFERENCE($,'{kod}',$,#{n},$,$);\n#{n + 2}=IFCRELASSOCIATESCLASSIFICATION('{g(n + 2)}',$,$,$,(#1),#{n + 1});\n"
                     for n, s, kod in ((2, "KNR", "A1"), (5, "UNI", "B2")))

        def k(system, kod, karta="required"):
            return f'<classification cardinality="{karta}"><value>{v(kod)}</value><system>{v(system)}</system></classification>'
        self.assertEqual([self.ocena(kl, x) for x in (k("KNR", "A1"), k("UNI", "A1"), k("KNR", "C3"), k("ETIM", "A1", "optional"))], ["spełnia", "niepewne", "nie spełnia", "nie dotyczy"])
        m = "".join(f"#{n}=IFCMATERIAL('{x}',$,$);\n#{n + 1}=IFCRELASSOCIATESMATERIAL('{g(n + 1)}',$,$,$,(#1),#{n});\n" for n, x in ((2, "Beton"), (4, "Stal")))
        self.assertEqual(self.ocena(m, f"<material><value>{v('Stal')}</value></material>"), "niepewne")
        x, y = wartosc("IFCLABEL('x')"), wartosc("IFCLABEL('y')")
        self.assertEqual((self.ocena(pset(10, x) + pset(20, y), wlasc("Z", "a", "y")), self.ocena(pset(10, x, y), wlasc("Z", "a", "x"))), ("niepewne", "niepewne"))

    def test_wartosci_bez_przeliczenia(self):
        mm3 = "#910=IFCDERIVEDUNIT((#911,#912),.VOLUMETRICFLOWRATEUNIT.,$);\n#911=IFCDERIVEDUNITELEMENT(#900,3);\n#912=IFCDERIVEDUNITELEMENT(#913,-1);\n#913=IFCSIUNIT(*,.TIMEUNIT.,$,.SECOND.);\n"
        for t, x in ((pset(10, wartosc("IFCVOLUMETRICFLOWRATEMEASURE(5.)", "#910")) + mm3, "5"), (pset(10, wartosc("IFCPOWERMEASURE(5.)")), "5"),
                     (pset(10, "IFCPROPERTYENUMERATEDVALUE('a',$,(IFCLENGTHMEASURE(5.)),$)"), "5")):
            self.assertEqual(self.ocena(t, wlasc("Z", "a", x)), "niepewne")

    def test_wartosc_z_wadliwego_rekordu(self):
        """Wartość, której nie przyjął czytnik, to nie jest brak wartości w modelu."""
        p = pset(10, wartosc("IFCREAL(NAN)"), wartosc("IFCREAL(5.)", nazwa="b"))
        self.assertEqual([self.ocena(p, wlasc("Z", x)) for x in "abc"], ["niepewne", "spełnia", "nie spełnia"])

    def test_wpisy_i_limit_listy(self):
        from bim import kontrola_ids
        with mock.patch.object(kontrola_ids, "MAX_NIE_DOTYCZY", 3):
            self.ids(spec("x", "IFCWALLSTANDARDCASE", wlasc("Pset_WallCommon", "IsExternal", "true")))
        self.assertEqual([p.ile for p in self.wpisy(self.w, "nie spełniono: właściwość „IsExternal”", "ostrzeżenie")], [1])
        self.assertEqual(len(self.w.dane.ids), 3)
        self.assertTrue(self.wpisy(self.w, "IDS: 11 wyników „nie dotyczy”"))  # 14 obiektów bez typu − 2 ściany − 1 wypisany

    def test_nieodczytane_poza_kontrola(self):
        self.ids(spec("x", "IFCWALL", atrybut("Name")), model=self.plik(NAGLOWEK % "IFC4" + JEDN + sciana(1) + "#2=IFCZMYSLONA('x');\n" + KONIEC))
        self.assertTrue(self.wpisy(self.w, "kontrola nie obejmuje 1 obiektów", "niepewny"))

    def test_zly_plik_ids(self):
        for t, blad in (("nie xml", "nie jest poprawnym XML"), ("<a/>", "niezgodny ze schematem IDS"), (ids_xml(), "niezgodny ze schematem IDS")):
            with self.assertRaisesRegex(BladCzytnika, blad):
                silnik.przetworz(WZORCE["IFC4"], ids=self.plik(t, "z.ids"))
        with self.assertRaisesRegex(BladCzytnika, "nie ma pliku IDS"):
            silnik.przetworz(WZORCE["IFC4"], ids=self.t / "brak.ids")

    def test_bez_sieci(self):
        from ifctester import ids
        with mock.patch.object(ids, "schema", None), mock.patch.object(socket, "socket", side_effect=AssertionError("sieć")):
            self.ids(spec("x", "IFCDOOR", atrybut("Name")))

    def test_drugi_plik_bez_pamieci_pierwszego(self):
        s = spec("x", "IFCWALLSTANDARDCASE", wlasc("Pset_WallCommon", "IsExternal", "true"))
        self.assertEqual(self.ids(s), {(S1, "spełnia"), (S2, "nie spełnia")})
        t = WZORCE["IFC4"].read_text("ascii").replace("#80=IFCPROPERTYSINGLEVALUE('IsExternal',$,IFCBOOLEAN(.T.)", "#80=IFCPROPERTYSINGLEVALUE('IsExternal',$,IFCBOOLEAN(.F.)")
        self.assertEqual(self.ids(s, model=self.plik(t)), {(S1, "nie spełnia"), (S2, "nie spełnia")})


class Przebieg(Baza):
    def main(self, *a):
        with mock.patch("builtins.print") as d:
            kod = main.wiersz([*map(str, a), "--wynik", str(self.t / "wy")])
        return kod, " ".join(str(c.args[0]) for c in d.call_args_list)

    def q(self, *a):
        wy = []
        pytaj([str(self.f), *a], wy.append)
        return [json.loads(x) for x in wy if not x.startswith("#")]

    def test_wiersz_zapis_pytaj(self):
        i = self.plik(ids_xml(spec("Ściany", "IFCWALLSTANDARDCASE", wlasc("Pset_WallCommon", "IsExternal", "true"))), "w.ids")
        przed = odcisk(WZORCE["IFC4"])
        kod, t = self.main(WZORCE["IFC4"], "--ids", i, "--licz-ilosci")
        self.assertEqual((kod, odcisk(WZORCE["IFC4"])), (0, przed))
        self.assertIn("Kontrola IDS „w.ids”: wymagań 1, spełnia: 0, nie spełnia: 1", t)
        self.assertIn("Dla 1 z nich ilości policzono z geometrii", t)
        (self.f,) = (self.t / "wy").iterdir()
        d = json.loads((self.f / "dane.json").read_text("utf-8"))
        self.assertEqual((d["modul"], d["format"], d["pola"]["uchwyt"], d["ids"]["tytul"]), ("bim", "IFC", "GUID", "Wymagania"))
        ks = openpyxl.load_workbook(self.f / "tabele.xlsx")
        self.assertEqual(ks.sheetnames, ["Podsumowanie", "Raport", "Obiekty", "Ilości", "Właściwości", "Kondygnacje", "IDS wymagania", "IDS elementy", "Spis rekordów"])
        w = list(ks["Ilości"].iter_rows(min_row=2, values_only=True))
        self.assertEqual([(x[0], x[6], x[9]) for x in w if x[9] != "plik"], [(S2, "objętość bryły", "policzone z geometrii"), (S2, "pole powierzchni bryły", "policzone z geometrii")])
        self.assertIn("Ściana S2", (self.f / "raport.html").read_text("utf-8"))
        self.assertEqual([o["uchwyt"] for o in self.q("elementy", "--miejsce", "piętro")], [S2])
        self.assertEqual({o["uchwyt"] for o in self.q("bez_ilosci")}, {S2, DRZWI, SCHODY, BIEG, LUZEM})
        self.assertEqual({o["uchwyt"]: o.get("ilosci_policzone") for o in self.q("bez_ilosci")}[S2], ["objętość bryły", "pole powierzchni bryły"])
        wy = []
        policz.policz([str(self.f), "ilosci", "--pole", "wartosc", "--nazwa", "NetVolume", "--typ", "IfcWallStandardCase"], wy.append)
        self.assertEqual(json.loads(wy[0])["suma"], "2.4")
        self.assertIn("elementów bez ilości w pliku: 1 ", " ".join(wy))
        self.assertIn("dla 1 z nich ilości policzono z geometrii, są pod nazwami: objętość bryły", " ".join(wy))
        self.assertEqual([x["uchwyt"] for x in self.q("ids", "--status", "nie spełnia")], [S2])
        self.assertEqual([x["wartosc"] for x in self.q("ilosci", "--szukaj", "NetVolume")], [2.4])
        self.assertEqual([o["uchwyt"] for o in self.q("typy")], [TYP])
        self.assertEqual(self.q("obiekty", "--uchwyt", S1.lower()), [])  # GUID rozróżnia wielkość liter
        self.assertEqual(self.q("obiekty", "--uchwyt", S1)[0]["materialy"][0]["material"], "Beton C25/30")
        self.assertEqual(json.loads(self._podsumowanie())["schemat_ifc"], "IFC4")

    def _podsumowanie(self):
        wy = []
        pytaj([str(self.f), "podsumowanie"], wy.append)
        return wy[0]

    def test_brak_ilosci_wskazuje_opcje(self):
        """Próba na agencie 2026-12-26: bez wskazania opcji agent uznał, że objętości nie da się policzyć."""
        _, t = self.main(WZORCE["IFC4"])
        self.assertIn("bez ilości w pliku: 5 z 7", t)
        self.assertIn("--licz-ilosci", t)
        _, t = self.main(WZORCE["IFC4"], "--licz-ilosci")
        self.assertNotIn("--licz-ilosci", t)

    def test_kody_wyjscia(self):
        self.assertEqual(self.main(WZORCE["IFC2X3"])[0], 0)
        self.assertEqual(self.main(self.plik(WZORCE["IFC4"].read_bytes()[:-30]))[0], 1)
        kod, t = self.main(self.plik("cos"))
        self.assertEqual(kod, 2)
        self.assertIn("Ten program czyta: IFC, ifcZIP", t)
        self.assertEqual(self.main(WZORCE["IFC4"], "--ids", self.t / "brak.ids")[0], 2)

    def test_nic_nie_zostaje_w_temp(self):
        with mock.patch.object(tempfile, "tempdir", str(self.t)):
            silnik.przetworz(WZORCE["IFC4"], licz_ilosci=True)
        self.assertEqual(list(self.t.glob("warsztat_*")), [])

    def test_obok_cad(self):
        with mock.patch.object(rejestr, "MODULY", ("cad", "bim")):
            self.assertEqual(rejestr.dla_pliku(WZORCE["IFC4"]).__name__, "bim.silnik")
            self.assertEqual(rejestr.dla_pliku(TU / "wzorce" / "sample_2000.dxf").__name__, "cad.silnik")
            self.assertEqual(self.main(WZORCE["IFC4"], "--kodowanie", "cp1250")[0], 0)


if __name__ == "__main__":
    unittest.main()
