"""Moduł geo: układy, GML, punkty, LAS, GeoTIFF, masy ziemne. Pliki LAS i TIFF tworzy sam test, bajt po bajcie."""
import json
import math
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import openpyxl

sys.path.insert(0, os.environ.get("RELEASE_FOLDER_WERSJI") or str(max(Path(__file__).resolve().parent.parent.glob("Warsztat inżyniera *"))))
import main
from geo import gml, las, masy, silnik, tiff, uklady
from rdzen import rejestr
from rdzen.narzedzia import BladCzytnika, odcisk
from rdzen.pytaj import pytaj

A, F = 6378137.0, 1 / 298.257222101  # GRS80


def gk(lat, lon, lon0, m0, fe, fn):
    """Odwzorowanie Gaussa-Krügera szeregami Krügera do n^4 (Karney 2011, wzory 7–11 i 35); bez pyproj. Zwraca (x północ, y wschód)."""
    n = F / (2 - F)
    e = math.sqrt(F * (2 - F))
    b, l = math.radians(lat), math.radians(lon - lon0)
    t = math.tan(b)
    s = math.sinh(e * math.atanh(e * t / math.hypot(1, t)))
    tp = t * math.hypot(1, s) - s * math.hypot(1, t)
    xi, eta = math.atan2(tp, math.cos(l)), math.asinh(math.sin(l) / math.hypot(tp, math.cos(l)))
    r = A / (1 + n) * (1 + n**2 / 4 + n**4 / 64)
    alfa = (n / 2 - 2 * n**2 / 3 + 5 * n**3 / 16 + 41 * n**4 / 180, 13 * n**2 / 48 - 3 * n**3 / 5 + 557 * n**4 / 1440,
            61 * n**3 / 240 - 103 * n**4 / 140, 49561 * n**4 / 161280)
    x = xi + sum(a * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, a in enumerate(alfa, 1))
    y = eta + sum(a * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, a in enumerate(alfa, 1))
    return m0 * r * x + fn, m0 * r * y + fe


def pl2000(lat, lon, strefa):
    return gk(lat, lon, 3 * strefa, 0.999923, strefa * 1e6 + 5e5, 0)


def pl1992(lat, lon):
    return gk(lat, lon, 19, 0.9993, 5e5, -5.3e6)


def las_plik(pkt, epsg=None, pion=None, wersja=2, klasy=None, ile=None, wycofane=(), zakres=None):
    """LAS 1.2, format punktu 0, skala 0,01."""
    vlr, ile_vlr = b"", 0
    if epsg:
        k = [(1024, 0, 1, 1), (3072, 0, 1, epsg)] + ([(4096, 0, 1, pion)] if pion else [])
        d = struct.pack("<4H", 1, 1, 0, len(k)) + b"".join(struct.pack("<4H", *x) for x in k)
        vlr, ile_vlr = struct.pack("<H16sHH32s", 0, b"LASF_Projection", 34735, len(d), b"") + d, 1
    p = np.array(pkt, float)
    of = np.floor(p.min(0))
    od = 227 + len(vlr)
    lo, hi = p.min(0), p.max(0)
    z = zakres or (hi[0], lo[0], hi[1], lo[1], hi[2], lo[2])
    g = (b"LASF" + struct.pack("<HHIHH8s", 0, 0, 0, 0, 0, b"") + bytes([1, wersja]) + struct.pack("<32s32sHHH", b"test", b"test", 1, 2026, 227)
         + struct.pack("<IIBHI", od, ile_vlr, 0, 20, len(p) if ile is None else ile) + struct.pack("<5I", len(p), 0, 0, 0, 0)
         + struct.pack("<3d3d6d", .01, .01, .01, *of, *z))
    assert len(g) == 227
    kl = klasy or [2] * len(p)
    c = b"".join(struct.pack("<3iHBBbBH", *(int(round(v)) for v in (q - of) / .01), 0, 0b1001, k | (128 if i in wycofane else 0), 0, 0, 0)
                 for i, (q, k) in enumerate(zip(p, kl)))
    return g + vlr + c


def tif_plik(a, x0, y0, px, epsg=None, pion=None, nodata=None, polozenie=True, druga=False):
    """TIFF float32, jeden wiersz = jeden pasek, bez kompresji."""
    a = np.asarray(a, "<f4")
    h, w = a.shape
    zn, dane = [], b""

    def dodaj(nr, typ, war):
        nonlocal dane
        b = war if typ == 2 else struct.pack(f"<{len(war)}{ {3: 'H', 4: 'I', 12: 'd'}[typ]}", *war)
        zn.append((nr, typ, len(war), b))
    dodaj(256, 4, [w]), dodaj(257, 4, [h]), dodaj(258, 3, [32]), dodaj(259, 3, [1]), dodaj(262, 3, [1])
    dodaj(273, 4, [0] * h), dodaj(277, 3, [1]), dodaj(278, 4, [1]), dodaj(279, 4, [w * 4] * h), dodaj(339, 3, [3])
    if polozenie:
        dodaj(33550, 12, [px, px, 0]), dodaj(33922, 12, [0, 0, 0, x0, y0, 0])
    k = [(1024, 0, 1, 1), (1025, 0, 1, 1)] + ([(3072, 0, 1, epsg)] if epsg else []) + ([(4096, 0, 1, pion)] if pion else [])
    dodaj(34735, 3, [1, 1, 0, len(k), *sum(k, ())])
    if nodata is not None:
        dodaj(42113, 2, nodata.encode() + b"\0")
    dl = 2 + 12 * len(zn) + 4
    poz = 8 + dl
    reszta, miejsca = b"", {}
    for nr, _, _, b in zn:
        if len(b) > 4:
            miejsca[nr] = poz + len(reszta)
            reszta += b + b"\0" * (len(b) % 2)
    start = poz + len(reszta)
    paski = struct.pack(f"<{h}I", *(start + i * w * 4 for i in range(h)))
    if h > 1:
        i = miejsca[273] - poz
        reszta = reszta[:i] + paski + reszta[i + len(paski):]
    wpisy = b"".join(struct.pack("<HHI", nr, t, n) + (struct.pack("<I", miejsca[nr]) if nr in miejsca else (paski if nr == 273 else b).ljust(4, b"\0"))
                     for nr, t, n, b in zn)
    nast = 0
    ogon = a.tobytes()
    if druga:  # druga strona wskazuje te same dane
        nast = start + len(ogon)
        ogon += struct.pack("<H", len(zn)) + wpisy + struct.pack("<I", 0)
    return b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", len(zn)) + wpisy + struct.pack("<I", nast) + reszta + ogon


def gml_plik(czlonki, reszta=""):
    return (f"""<?xml version="1.0" encoding="UTF-8"?>
<gml:FeatureCollection xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:e="urn:proba" xmlns:xlink="http://www.w3.org/1999/xlink">
{reszta}{"".join(f"<gml:featureMember>{c}</gml:featureMember>" for c in czlonki)}</gml:FeatureCollection>""").encode()


def punkt(i, wsp, srs='srsName="urn:ogc:def:crs:EPSG::2178"', wiecej=""):
    return f'<e:Punkt gml:id="P{i}"><e:nr>{i}</e:nr>{wiecej}<e:geometria><gml:Point gml:id="g{i}" {srs}><gml:pos>{wsp}</gml:pos></gml:Point></e:geometria></e:Punkt>'


X, Y = pl2000(52.2, 21.0, 7)          # punkt w Warszawie na południku osiowym strefy 7
PIRAMIDA = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (5, 5, 3)]


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)

    def plik(self, tresc, nazwa="a.dat"):
        p = self.t / nazwa
        p.write_bytes(tresc if isinstance(tresc, bytes) else tresc.encode())
        return p

    def czytaj(self, tresc, nazwa="a.dat", **k):
        p = self.plik(tresc, nazwa)
        przed = odcisk(p)
        w = silnik.przetworz(p, **k)
        self.assertEqual(odcisk(p), przed)
        return w

    def powody(self, w, kat=None):
        return " | ".join(p.powod for p in w.dane.problemy if kat in (None, p.kategoria))

    def masy(self, w):
        return next(o for o in w.dane.obiekty if o.typ == "MASY ZIEMNE")


class Uklady(Baza):
    def test_wzor_na_poludniku(self):
        """Sprawdzenie samego wzoru: na południku osiowym x = m0 × długość łuku południka (całka numeryczna)."""
        e2 = F * (2 - F)
        fi = np.linspace(0, math.radians(52), 200_001)
        f = A * (1 - e2) / (1 - e2 * np.sin(fi) ** 2) ** 1.5
        luk = float((f[0] + f[-1] + 4 * f[1:-1:2].sum() + 2 * f[2:-1:2].sum()) * (fi[1] - fi[0]) / 3)
        x, y = pl2000(52, 18, 6)
        self.assertAlmostEqual(x, 0.999923 * luk, 4)
        self.assertEqual(y, 6_500_000)

    def test_przeliczenie_z_wlasnym_wzorem(self):
        for lat, lon, s in ((52.2, 21.0, 7), (50.06, 19.94, 7), (54.35, 18.65, 6), (53.43, 14.55, 5), (50.04, 22.9, 8), (49.3, 19.6, 7)):
            with self.subTest((lat, lon)):
                zr = uklady.podany(2171 + s)
                p = np.array([pl2000(lat, lon, s)])
                t = uklady.Przelicznik(zr, uklady.docelowy(2180), "NE", p)
                np.testing.assert_allclose(t(p)[0], pl1992(lat, lon), atol=2e-4)
                g = uklady.Przelicznik(zr, uklady.docelowy(4258), "NE", p)(p)[0]
                np.testing.assert_allclose(g, (lat, lon), atol=2e-9)
                # odwrócone osie wejścia dają to samo
                np.testing.assert_allclose(uklady.Przelicznik(zr, uklady.docelowy(2180), "EN", p[:, ::-1])(p[:, ::-1])[0], pl1992(lat, lon), atol=2e-4)

    def test_zapisy_srsname(self):
        for t, pewne in (("urn:ogc:def:crs:EPSG::2178", True), ("urn:ogc:def:crs:EPSG:9.8:2178", True), ("urn:x-ogc:def:crs:EPSG:2178", True),
                         ("http://www.opengis.net/def/crs/EPSG/0/2178", True), ("EPSG:2178", False), ("http://www.opengis.net/gml/srs/epsg.xml#2178", False)):
            u = uklady.z_srsname(t)
            self.assertEqual((uklady.kod(u.poziomy), u.pionowy, u.osie_pewne), (2178, None, pewne), t)
        u = uklady.z_srsname("urn:ogc:def:crs,crs:EPSG::2178,crs:EPSG::9651")
        self.assertEqual((uklady.kod(u.poziomy), uklady.kod(u.pionowy)), (2178, 9651))
        self.assertIn("nieznany kod", uklady.z_srsname("EPSG:99999").uwaga)
        self.assertIn("nierozpoznany", uklady.z_srsname("lokalny").uwaga)

    def test_opis_slowny(self):
        u = uklady.z_opisu("# układ PL-2000 strefa 7, wysokości PL-EVRF2007-NH")
        self.assertEqual((uklady.kod(u.poziomy), uklady.kod(u.pionowy)), (2178, 9651))
        self.assertIn("bez numeru strefy", uklady.z_opisu("PL-2000").uwaga)
        self.assertIn("dwa różne", uklady.z_opisu("PL-1992, EPSG:2178").uwaga)
        self.assertIn("dwa różne", uklady.z_opisu("PL-KRON86-NH / PL-EVRF2007-NH").uwaga)

    def test_cel_wysokosciowy_odrzucony(self):
        for k in (9651, 9657, 12345678):
            with self.assertRaises(BladCzytnika):
                uklady.docelowy(k)


class Gml(Baza):
    def test_punkt_i_przeliczenie(self):
        w = self.czytaj(gml_plik([punkt(1, f"{X:.2f} {Y:.2f}")]), na_epsg=2180)
        o = w.dane.obiekty[0]
        self.assertEqual((o.uchwyt, o.typ, o.warstwa, o.geometria["punkt"], o.wlasciwosci["nr"]), ("P1", "Punkt", "Point", [round(X, 2), round(Y, 2)], "1"))
        np.testing.assert_allclose(o.geometria["geometrie"][0]["przeliczone"], pl1992(52.2, 21.0), atol=.011)
        self.assertEqual(w.dane.uklady[0]["osie"], "północ, wschód")
        self.assertTrue(w.dane.bilans["zgodny"])
        self.assertIn("policzone, a nie odczytane", self.powody(w))
        self.assertNotIn("układu wysokości", self.powody(w))  # dane 2D

    def test_osie(self):
        # zapis urn, ale współrzędne w odwrotnej kolejności: zgłoszone, nie zamienione
        w = self.czytaj(gml_plik([punkt(1, f"{Y} {X}"), punkt(2, f"{X} {Y}")]), na_epsg=2180)
        self.assertEqual([o.status for o in w.dane.obiekty], ["niepewny", "odczytany"])
        self.assertIn("odwrotnej kolejności osi", self.powody(w, "niepewny"))
        self.assertNotIn("przeliczone", w.dane.obiekty[0].geometria["geometrie"][0])
        self.assertIn("przeliczone", w.dane.obiekty[1].geometria["geometrie"][0])
        # „EPSG:2178” nie mówi o osiach, ale położenie w Polsce tak
        w = self.czytaj(gml_plik([punkt(1, f"{Y} {X}", 'srsName="EPSG:2178"')]))
        self.assertEqual(w.dane.uklady[0]["osie"], "wschód, północ")
        # PL-1992: obie kolejności leżą w Polsce, więc bez rozstrzygnięcia i bez przeliczenia
        w = self.czytaj(gml_plik([punkt(1, "600000 400000", 'srsName="EPSG:2180"')]), na_epsg=2178)
        self.assertEqual(w.dane.uklady[0]["osie"], "nieustalona")
        self.assertIn("pasują do obu", self.powody(w, "niepewny"))
        self.assertIn("nie przeliczono", self.powody(w, "niepewny"))

    def test_zla_strefa(self):
        x, y = pl2000(52.2, 18.2, 6)
        w = self.czytaj(gml_plik([punkt(1, f"{x} {y}")]))
        self.assertIn("(6) wskazuje inną strefę", self.powody(w, "niepewny"))

    def test_brak_ukladu(self):
        t = gml_plik([punkt(1, f"{X} {Y} 100", "")])
        w = self.czytaj(t)
        self.assertIsNone(w.dane.uklady[0]["poziomy"])
        for s in ("nie podano układu współrzędnych", "nie podano układu wysokości", "bez układu nie wiadomo"):
            self.assertIn(s, self.powody(w, "niepewny"))
        w = self.czytaj(t, uklad_epsg=2178, uklad_wysokosci="KRON86")
        self.assertIn("PL-KRON86-NH", w.dane.uklady[0]["wysokości"])
        w = self.czytaj(gml_plik([punkt(1, f"{X} {Y}")]), uklad_epsg=2177)
        self.assertIn("inny niż podany przez użytkownika", self.powody(w, "różnica"))
        self.assertIn("2178", w.dane.uklady[0]["poziomy"])

    def test_dziedziczenie_i_rozne_uklady(self):
        ob = ('<gml:boundedBy><gml:Envelope srsName="urn:ogc:def:crs,crs:EPSG::2178,crs:EPSG::9650" srsDimension="3"><gml:lowerCorner>0 0 0</gml:lowerCorner>'
              '<gml:upperCorner>1 1 1</gml:upperCorner></gml:Envelope></gml:boundedBy>')
        w = self.czytaj(gml_plik([punkt(1, f"{X} {Y} 100", ""), punkt(2, f"{X} {Y} 100", 'srsName="urn:ogc:def:crs,crs:EPSG::2178,crs:EPSG::9651"')], ob))
        self.assertEqual({u["wysokości"] for u in w.dane.uklady}, {"EPSG:9650 (PL-KRON86-NH)", "EPSG:9651 (PL-EVRF2007-NH)"})
        self.assertIn("różnych układach wysokości", self.powody(w, "różnica"))
        self.assertIn("PL-KRON86-NH", w.dane.obiekty[0].miejsce)

    def test_wielokat_i_krzywe(self):
        def pl(*p):
            return " ".join(f"{X + a} {Y + b}" for a, b in p)
        g = ('<e:Dzialka gml:id="D1"><e:nic/><e:geom><gml:Polygon gml:id="q" srsName="urn:ogc:def:crs:EPSG::2178">'
             f'<gml:exterior><gml:LinearRing><gml:posList>{pl((0, 0), (0, 9), (9, 9), (0, 0))}</gml:posList></gml:LinearRing></gml:exterior>'
             '<gml:interior><gml:Ring><gml:curveMember><gml:Curve gml:id="c"><gml:segments><gml:Arc>'
             f'<gml:posList>{pl((1, 2), (2, 3), (1, 2.5))}</gml:posList></gml:Arc><gml:Clothoid><gml:posList>{pl((1, 2.5), (1, 2))}</gml:posList></gml:Clothoid>'
             '</gml:segments></gml:Curve></gml:curveMember><gml:curveMember xlink:href="#inna"/></gml:Ring></gml:interior></gml:Polygon></e:geom></e:Dzialka>')
        w = self.czytaj(gml_plik([g]))
        o = w.dane.obiekty[0]
        cz = o.geometria["geometrie"][0]["części"]
        self.assertEqual([c["rola"] for c in cz], ["zewnętrzny", "wewnętrzny"])
        self.assertEqual(len(cz[0]["punkty"]), 4)
        self.assertEqual([c["typ"] for c in cz[1]["części"][0]["części"]], ["Arc", "Clothoid"])
        self.assertEqual((o.status, o.wlasciwosci["nic"]), ("częściowy", ""))
        self.assertIn("Clothoid", self.powody(w, "częściowy"))
        self.assertIn("#inna", self.powody(w, "częściowy"))
        self.assertEqual(w.dane.bilans["liczby współrzędnych"], {"w_źródle": 18, "w_wyniku": 18})

    def test_stary_zapis_i_zle_liczby(self):
        g = ('<e:L><e:g><gml:LineString srsName="urn:ogc:def:crs:EPSG::2178"><gml:coordinates>'
             f'{X},{Y} {X + 1},{Y + 1}</gml:coordinates></gml:LineString></e:g></e:L>')
        zly = '<e:L gml:id="z"><e:g><gml:LineString srsName="urn:ogc:def:crs:EPSG::2178"><gml:posList>1 2 3</gml:posList></gml:LineString></e:g></e:L>'
        w = self.czytaj(gml_plik([g, zly]))
        self.assertEqual(w.dane.obiekty[0].geometria["geometrie"][0]["punkty"], [[X, Y], [X + 1, Y + 1]])
        self.assertTrue(w.dane.obiekty[0].uchwyt.startswith("w. "))
        self.assertEqual(w.dane.obiekty[1].geometria["geometrie"][0]["liczby"], [[1, 2, 3]])
        self.assertIn("nie pasuje do wymiaru", self.powody(w, "częściowy"))

    def test_urwany(self):
        t = gml_plik([punkt(i, f"{X} {Y}") for i in range(1, 4)])
        w = self.czytaj(t[:t.rindex(b"<gml:pos>") + 12])
        self.assertEqual([o.status for o in w.dane.obiekty], ["odczytany", "odczytany", "nieodczytany"])
        self.assertEqual(w.dane.obiekty[2].uchwyt, "P3")
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertIn("NIEPEŁNY", " ".join(w.wnioski()))

    def test_spis_wykrywa_zgubiony_obiekt(self):
        stary = gml._Czytnik.obiekt

        def gubi(s, el):
            if el.get("{http://www.opengis.net/gml/3.2}id") != "P2":
                stary(s, el)
        with mock.patch.object(gml._Czytnik, "obiekt", gubi):
            w = self.czytaj(gml_plik([punkt(i, f"{X} {Y}") for i in (1, 2, 3)]))
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertEqual(w.dane.bilans["obiekty"], {"w_źródle": 3, "w_wyniku": 2})

    def test_doctype_odrzucony(self):
        sekret = self.plik("TAJNE", "sekret.txt")
        t = gml_plik([punkt(1, f"{X} {Y}", wiecej="<e:o>&x;</e:o>")])
        for dtd in (f'<!DOCTYPE a [<!ENTITY x SYSTEM "{sekret.as_uri()}">]>', '<!DOCTYPE a [<!ENTITY x "abc">]>'):
            with self.assertRaisesRegex(BladCzytnika, "DOCTYPE"):
                self.czytaj(t.replace(b"?>\n", b"?>\n" + dtd.encode(), 1), "b.gml")

    def test_obce_pliki(self):
        g = b'xmlns:gml="http://www.opengis.net/gml/3.2"'
        for i, t in enumerate((b'<ifc xmlns="x"/>', b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" ' + g + b'/>', b'<gmd:MD_Metadata xmlns:gmd="http://www.isotc211.org/2005/gmd" ' + g + b'/>',
                               b"<FeatureCollection/>", b'{"type":"FeatureCollection"}', b"PK\3\4aaaa", b"", b"zwykly tekst\ni drugi wiersz\n", b"a;b;c\n1;2;3\n4;5;6\n",
                               b"x;y\n1;2\n3;4\n", b"poz;ilosc;cena\n1;2,50;300000,00\n2;5,10;120000,50\n", b"II*\0\x08\0\0\0\0\0", b"0\nSECTION\n2\nHEADER\n")):
            self.assertIsNone(silnik.rozpoznaj(self.plik(t, f"o{i}")), t)


class Punkty(Baza):
    def test_naglowek_i_uklad(self):
        t = f"# EPSG:2178, PL-EVRF2007-NH\nnr;x;y;h;kod\n1;{X:.2f};{Y:.2f};101,25;studnia\n2;{X + 5:.2f};{Y:.2f};;słup\n".replace(".", ",")
        w = self.czytaj(t, na_epsg=2180)
        a, b = w.dane.obiekty
        self.assertEqual((a.uchwyt, a.tekst, a.warstwa, a.geometria["punkt"]), ("w. 3", "1", "studnia", [round(X, 2), round(Y, 2), 101.25]))
        np.testing.assert_allclose(a.geometria["przeliczone"][:2], pl1992(52.2, 21), atol=.011)
        self.assertEqual(a.geometria["przeliczone"][2], 101.25)
        self.assertEqual((b.status, len(b.geometria["punkt"])), ("częściowy", 2))
        self.assertTrue(w.dane.bilans["zgodny"])
        self.assertIn("ustalono ją z położenia", self.powody(w, "informacja"))

    def test_bez_naglowka(self):
        t = f"1 {X:.2f} {Y:.2f} 101.25 studnia stara\n2 {X:.2f} {Y + 3:.2f} 101.50\n"
        with self.assertRaisesRegex(BladCzytnika, "--kolumny-punktow"):
            self.czytaj(t)
        w = self.czytaj(t, kolumny_punktow="nr,n,e,h,kod", uklad_epsg=2178, uklad_wysokosci="KRON86")
        self.assertEqual([o.warstwa for o in w.dane.obiekty], ["studnia stara", ""])
        self.assertEqual(w.dane.obiekty[1].geometria["punkt"], [round(X, 2), round(Y + 3, 2), 101.5])
        with self.assertRaises(BladCzytnika):
            self.czytaj(t, kolumny_punktow="nr,x,y")
        w = self.czytaj(t, kolumny_punktow="nr,e,n,h,kod", uklad_epsg=2178)  # błędny opis użytkownika
        self.assertIn("odwrotnej kolejności", self.powody(w, "niepewny"))

    def test_zle_wiersze(self):
        t = "nr;n;e;h\n1;5.5;6.5;1\n2;brak;6.5;1\n3;1.5;2.5;0\n3;1.5;2.5;-9999\n4;1.5\n"
        w = self.czytaj(t)
        self.assertEqual([o.status for o in w.dane.obiekty].count("nieodczytany"), 2)
        self.assertEqual(w.dane.bilans["wiersze danych"], {"w_źródle": 5, "w_wyniku": 5})
        for s in ("numer punktu 3", "wysokość dokładnie 0", "-9999", "nie podano układu współrzędnych"):
            self.assertIn(s, self.powody(w, "niepewny"))

    def test_przecinek_dwuznaczny(self):
        with self.assertRaisesRegex(BladCzytnika, "znakiem dziesiętnym"):
            self.czytaj("nr,n,e,h\n1,5800000,12,7500000\n2,5800001,55,7500000\n")

    def test_kodowanie(self):
        t = f"nr;n;e;kod\n1;{X};{Y};żółć\n".encode("cp1250")
        w = self.czytaj(t)
        self.assertEqual(w.dane.obiekty[0].warstwa, "żółć")
        self.assertIn("przyjęto cp1250", self.powody(w, "niepewny"))
        with self.assertRaises(BladCzytnika):
            self.czytaj(gml_plik([]), kodowanie="cp1250")

    def test_duza_chmura(self):
        with mock.patch("geo.punkty.LIMIT_OBIEKTOW", 10):
            w = self.czytaj("n;e;h\n" + "".join(f"{X + i};{Y};{i}\n" for i in range(1, 21)), uklad_epsg=2178, na_epsg=2180)
        self.assertEqual([(o.typ, o.wlasciwosci["punkty"]) for o in w.dane.obiekty], [("CHMURA PUNKTÓW", 20)])
        self.assertEqual(w.dane.obiekty[0].geometria["wysokość_max"], 20)
        self.assertEqual(w.dane.bilans["wiersze danych"], {"w_źródle": 20, "w_wyniku": 20})


class Las(Baza):
    P = [(Y + a, X + b, h) for a, b, h in PIRAMIDA]

    def test_klasy(self):
        w = self.czytaj(las_plik(self.P, 2178, 9651, klasy=[2, 2, 2, 2, 5]), na_epsg=2180)
        k = {o.uchwyt: (o.wlasciwosci["punkty"], o.tekst) for o in w.dane.obiekty if o.typ == "KLASA"}
        self.assertEqual(k, {"klasa 2": (4, "grunt"), "klasa 5": (1, "wysoka roślinność")})
        ch = w.dane.obiekty[0]
        np.testing.assert_allclose(ch.geometria["min"], (Y, X), atol=.006)
        self.assertEqual(ch.geometria["wysokość_max"], 3)
        np.testing.assert_allclose(ch.geometria["narożniki_przeliczone"]["punkty"][0], pl1992(52.2, 21), atol=.011)
        self.assertEqual(w.dane.uklady[0]["wysokości"], "EPSG:9651 (PL-EVRF2007-NH)")
        self.assertTrue(w.dane.bilans["zgodny"])
        self.assertEqual(w.dane.bilans["punkty klasy 2"], {"w_źródle": 4, "w_wyniku": 4})

    def test_bez_ukladu_i_zly_zakres(self):
        w = self.czytaj(las_plik(self.P, zakres=(1, 0, 1, 0, 1, 0)))
        self.assertIn("nie podano układu współrzędnych", self.powody(w))
        self.assertIn("zakres współrzędnych w nagłówku", self.powody(w, "różnica"))

    def test_zamienione_osie(self):
        w = self.czytaj(las_plik([(b, a, h) for a, b, h in self.P], 2178))
        self.assertIn("odwrotnej kolejności", self.powody(w, "niepewny"))

    def test_urwany(self):
        t = las_plik(self.P, 2178)
        w = self.czytaj(t[:-30])
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertEqual(w.dane.bilans["punkty"], {"w_źródle": 5, "w_wyniku": 3})
        self.assertIn("urwany", w.dane.bilans["niepełny_plik"])
        for n in (100, 230, 250):
            with self.assertRaises(BladCzytnika):
                self.czytaj(t[:n] if n > 227 else t[:200])

    def test_nadmiar(self):
        w = self.czytaj(las_plik(self.P, 2178, ile=3))
        self.assertIn("miejsce na 2 kolejnych", self.powody(w, "niepewny"))

    def test_laz(self):
        t = bytearray(las_plik(self.P, 2178))
        t[104] |= 0x80
        p = self.plik(bytes(t))
        self.assertEqual(silnik.rozpoznaj(p), "LAZ")
        if las.laspy.LazBackend.detect_available():
            self.skipTest("jest dekoder LAZ")
        with self.assertRaisesRegex(BladCzytnika, "nie ma dekodera"):
            silnik.przetworz(p)

    def test_las_14(self):
        """Wersja 1.4, format 6 i układ w WKT; plik zapisuje laspy, liczby są wpisane w teście."""
        import laspy
        import pyproj
        h = laspy.LasHeader(point_format=6, version="1.4")
        h.scales, h.offsets = [.01] * 3, [7.5e6, 5.7e6, 0]
        h.add_crs(pyproj.CRS("EPSG:2178+9650"))
        d = laspy.LasData(h)
        d.x, d.y, d.z = np.array(self.P).T
        d.classification = [2, 2, 64, 17, 200]
        d.write(self.t / "n.las")
        w = silnik.przetworz(self.t / "n.las")
        self.assertEqual({o.tekst for o in w.dane.obiekty if o.typ == "KLASA"}, {"grunt", "pomost mostu", "zdefiniowana przez użytkownika"})
        self.assertEqual((w.dane.uklady[0]["poziomy"], w.dane.uklady[0]["wysokości"]), ("EPSG:2178 (PL-2000 strefa 7)", "EPSG:9650 (PL-KRON86-NH)"))
        self.assertTrue(w.dane.bilans["zgodny"])
        # ten sam układ zapisany raz jako WKT, raz jako kod: powierzchnie wolno porównać
        c = self.plik(Masy.csv(None, PIRAMIDA, "# EPSG:2178, PL-KRON86-NH\nn;e;h\n"), "b.csv")
        w = silnik.przetworz(c, powierzchnia=str(self.t / "n.las"), klasy_terenu="2,64,17,200")
        self.assertAlmostEqual(self.masy(w).wlasciwosci["wykop"], 0, 0)
        self.assertNotIn("różnych układach", self.powody(w))

    def test_uszkodzony_licznik(self):
        t = bytearray(las_plik(self.P, 2178))
        t[103] = 0xFF  # miliardy rekordów VLR
        with self.assertRaisesRegex(BladCzytnika, "uszkodzony"):
            self.czytaj(bytes(t))


class Tiff(Baza):
    A = [[1, 2, 3], [4, 5, -1]]

    def test_statystyka(self):
        w = self.czytaj(tif_plik(self.A, Y, X, 2, 2178, 9651, "-1"), na_epsg=2180)
        r, p = w.dane.obiekty
        self.assertEqual((r.wlasciwosci["szerokość_px"], r.wlasciwosci["wysokość_px"]), (3, 2))
        self.assertEqual((p.wlasciwosci["min"], p.wlasciwosci["max"], p.wlasciwosci["średnia"], p.wlasciwosci["bez_wartości"]), (1, 5, 3, 1))
        np.testing.assert_allclose(r.geometria["narożniki"][2], (Y + 6, X - 4))
        np.testing.assert_allclose(r.geometria["narożniki_przeliczone"]["punkty"][0], pl1992(52.2, 21), atol=2e-3)
        self.assertEqual(w.dane.bilans["piksele pasma 1"], {"w_źródle": 6, "w_wyniku": 6})
        self.assertTrue(w.dane.bilans["zgodny"])
        self.assertIn("9651", w.dane.uklady[0]["wysokości"])

    def test_braki(self):
        w = self.czytaj(tif_plik([[1, -9999]], Y, X, 2))
        for s in ("nie podano układu współrzędnych", "nie podano układu wysokości", "-9999"):
            self.assertIn(s, self.powody(w, "niepewny"))
        w = self.czytaj(tif_plik(self.A, 0, 0, 1, 2178, polozenie=False))
        self.assertEqual(w.dane.obiekty[0].status, "częściowy")
        self.assertNotIn("narożniki", w.dane.obiekty[0].geometria)

    def test_urwany(self):
        t = tif_plik(np.arange(40.).reshape(10, 4), Y, X, 2, 2178)
        w = self.czytaj(t[:-40])
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertIn("poza końcem pliku", w.dane.bilans["niepełny_plik"])
        with self.assertRaises(BladCzytnika):
            silnik.przetworz(self.plik(t[:60]))

    def test_brak_danych_zaokraglony(self):
        """-9999.9 w float32 to inna liczba niż w zapisie tekstowym; nie może wejść do statystyki ani do mas."""
        w = self.czytaj(tif_plik([[2, -9999.9]], Y, X, 1, 2178, 9651, "-9999.9"), rzedna=1)
        self.assertEqual((w.dane.obiekty[1].wlasciwosci["min"], self.masy(w).wlasciwosci["nasyp"], self.masy(w).wlasciwosci["wykop"]), (2, 0, 1))

    def test_uszkodzony_rozmiar(self):
        t = bytearray(tif_plik(self.A, Y, X, 2, 2178))
        struct.pack_into("<I", t, 10 + 12 + 8, 2_000_000_000)  # wysokość rastra
        with self.assertRaisesRegex(BladCzytnika, "nie zgadza się|nie udało się"):
            self.czytaj(bytes(t))

    def test_druga_strona(self):
        w = self.czytaj(tif_plik(self.A, Y, X, 2, 2178, druga=True))
        self.assertEqual([o.uchwyt for o in w.dane.obiekty if o.status == "nieodczytany"], ["strona 2"])

    def test_zwykly_tiff(self):
        t = tif_plik(self.A, 0, 0, 1, polozenie=False).replace(struct.pack("<H", 34735), struct.pack("<H", 40000))
        self.assertIsNone(tiff.rozpoznaj(self.plik(t)))


class Masy(Baza):
    CSV = "# PL-2000 strefa 7, PL-EVRF2007-NH\nn;e;h\n"

    def csv(self, p, glowa=CSV):
        return glowa + "".join(f"{X + b:.3f};{Y + a:.3f};{h}\n" for a, b, h in p)

    def test_ostroslup(self):
        # pole podstawy 100, wysokość 3: V = 100; ponad rzędną 1 zostaje ostrosłup o skali 2/3
        w, _ = masy.do_rzednej(np.array(PIRAMIDA, float), 0)
        self.assertAlmostEqual(w["wykop"], 100)
        self.assertAlmostEqual(w["nasyp"], 0)
        w, _ = masy.do_rzednej(np.array(PIRAMIDA, float), 1)
        self.assertAlmostEqual(w["wykop"], 100 * 8 / 27)
        self.assertAlmostEqual(w["nasyp"], 100 * 8 / 27)  # bryła razem 100, prostopadłościan 100

    def test_dwie_siatki(self):
        """Płaszczyzna 0,1x i poziom 0,5 na losowych, różnych punktach: po 12,5 z każdej strony osi x = 5."""
        los = np.random.default_rng(1)
        rogi = np.array([(0, 0), (10, 0), (10, 10), (0, 10)], float)
        a, b = (np.vstack((rogi, los.uniform(0, 10, (n, 2)))) for n in (150, 230))
        w, _ = masy.miedzy_tin(np.column_stack((a, a[:, 0] * .1)), np.column_stack((b, np.full(len(b), .5))))
        self.assertAlmostEqual(w["wykop"], 12.5, 7)
        self.assertAlmostEqual(w["nasyp"], 12.5, 7)
        self.assertAlmostEqual(w["pole"], 100, 7)

    def test_wspolny_obszar(self):
        w, _ = masy.miedzy_tin(np.array([(0, 0, 2), (10, 0, 2), (10, 10, 2), (0, 10, 2)], float), np.array([(5, 0, 0), (15, 0, 0), (15, 10, 0), (5, 10, 0)], float))
        self.assertAlmostEqual(w["wykop"], 100)
        self.assertAlmostEqual(w["pole_terenu"] - w["pole"], 50)

    def test_punkty_do_rzednej(self):
        w = self.czytaj(self.csv(PIRAMIDA), rzedna=1.0)
        p = self.masy(w).wlasciwosci
        self.assertAlmostEqual(p["wykop"], 100 * 8 / 27, 5)
        self.assertEqual((p["jednostka_objętości"], self.masy(w).status), ("m³", "niepewny"))
        self.assertAlmostEqual(p["skala_pola_odwzorowania"], .999923 ** 2, 6)
        self.assertIn("policzone, a nie odczytane", self.powody(w, "niepewny"))
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_plik_do_pliku(self):
        d = self.plik(self.csv([(0, 0, 1), (10, 0, 1), (10, 10, 1), (0, 10, 1)]), "projekt.csv")
        w = self.czytaj(self.csv(PIRAMIDA), powierzchnia=str(d))
        self.assertAlmostEqual(self.masy(w).wlasciwosci["nasyp"], 100 * 8 / 27, 5)

    def test_rozne_uklady_wysokosci(self):
        for glowa, tekst in ((self.CSV.replace("EVRF2007", "KRON86"), "bez siatki"), (self.CSV.replace("strefa 7", "strefa 6"), "różnych układach współrzędnych")):
            w = self.czytaj(self.csv(PIRAMIDA), powierzchnia=str(self.plik(self.csv(PIRAMIDA, glowa), "b.csv")))
            self.assertEqual(self.masy(w).status, "nieodczytany")
            self.assertNotIn("wykop", self.masy(w).wlasciwosci)
            self.assertIn(tekst, self.powody(w, "nieodczytany"))
        w = self.czytaj(self.csv(PIRAMIDA), powierzchnia=str(self.plik(self.csv(PIRAMIDA, "# EPSG:2178\nn;e;h\n"), "b.csv")))
        self.assertIn("nie potwierdzono, że obie powierzchnie mają ten sam układ wysokości", self.powody(w, "niepewny"))

    def test_las_tylko_grunt(self):
        p = [(Y + a, X + b, h) for a, b, h in [*PIRAMIDA, (2, 2, 50), (3, 3, 90)]]
        t = las_plik(p, 2178, 9651, klasy=[2, 2, 2, 2, 2, 5, 2], wycofane=(6,))
        w = self.czytaj(t, rzedna=0)
        self.assertAlmostEqual(self.masy(w).wlasciwosci["wykop"], 100, 1)  # zapis z dokładnością 1 cm
        w = self.czytaj(t, rzedna=0, klasy_terenu="6")
        self.assertIn("nie ma punktów klas terenu (6)", self.powody(w, "nieodczytany"))

    def test_rastry(self):
        # piksel 2 × 2 = 4: wykop (1 + 2) × 4, nasyp 1 × 4, piksel bez wartości pominięty
        a = tif_plik([[2, 3], [0, -1]], Y, X, 2, 2178, 9651, "-1")
        p = self.masy(self.czytaj(a, rzedna=1)).wlasciwosci
        self.assertEqual((p["wykop"], p["nasyp"], p["pole_obszaru"], p["piksele"]), (12, 4, 12, 3))
        b = self.plik(tif_plik([[1, -1], [1, 1]], Y, X, 2, 2178, 9651, "-1"), "b.tif")
        w = self.czytaj(a, powierzchnia=str(b))
        self.assertEqual((self.masy(w).wlasciwosci["wykop"], self.masy(w).wlasciwosci["nasyp"]), (4, 4))
        self.assertIn("pominięto: 1", self.powody(w, "niepewny"))

    def test_raster_z_punktami(self):
        a = tif_plik(np.full((5, 5), 3.), Y, X + 10, 2, 2178, 9651)
        b = self.plik(self.csv([(-5, -5, 1), (15, -5, 1), (15, 15, 1), (-5, 15, 1)]), "b.csv")
        p = self.masy(self.czytaj(a, powierzchnia=str(b))).wlasciwosci
        self.assertAlmostEqual(p["wykop"], 8 * 8 * 2, 4)  # środki skrajnych pikseli są odległe o 8

    def test_odmowy(self):
        self.assertIn("jednej prostej", self.powody(self.czytaj(self.csv([(0, 0, 1), (1, 1, 1), (2, 2, 1)]), rzedna=0), "nieodczytany"))
        self.assertIn("w stopniach", self.powody(self.czytaj("# EPSG:4258\nlat;lon;h\n52.1;21.1;1\n52.2;21.2;1\n52.1;21.3;2\n", rzedna=0), "nieodczytany"))
        self.assertIn("które obiekty są terenem", self.powody(self.czytaj(gml_plik([punkt(1, f"{X} {Y}")]), rzedna=0), "nieodczytany"))
        w = self.czytaj("n;e;h\n0;0;1\n0;10;1\n10;0;1\n0;0;3\n", rzedna=0)
        self.assertEqual(self.masy(w).wlasciwosci["jednostka_objętości"], "jednostka pliku³")
        self.assertIn("kilkoma różnymi wysokościami: 1", self.powody(w))
        for k in ({"rzedna": 1, "powierzchnia": "x"}, {"powierzchnia": "nie_ma"}, {"klasy_terenu": "2"}):
            with self.assertRaises(BladCzytnika):
                self.czytaj(self.csv(PIRAMIDA), **k)


class Proby(Baza):
    """Błędy znalezione przy próbie zepsucia modułu; rastry zapisuje tu rasterio, a nie tif_plik."""
    S = 'srsName="urn:ogc:def:crs:EPSG::2178"'

    def raster(self, a, nazwa="r.tif", maska=None, jednostka=None, mnoznik=None, pisz=True, **k):
        import rasterio
        a = np.asarray(a, "float32")
        p = self.t / nazwa
        with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True), rasterio.open(p, "w", driver="GTiff", height=a.shape[0], width=a.shape[1], count=1, dtype="float32", **{
                "crs": "EPSG:2178+9651", "transform": rasterio.Affine(1, 0, Y, 0, -1, X), **k}) as d:
            if mnoznik:  # przed zapisem pikseli; później GDAL gubi mnożnik przy układzie złożonym
                d.scales, d.offsets = [[x] for x in mnoznik]
            if pisz:
                d.write(a, 1)
            if jednostka:
                d.units = [jednostka]
            if maska is not None:
                d.write_mask(np.asarray(maska, "uint8"))
        return p

    def linia(self, srodek, atr=S):
        return self.czytaj(gml_plik([f'<e:L gml:id="l"><e:g><gml:LineString {atr}>{srodek}</gml:LineString></e:g></e:L>']))

    # --- tekst ---
    def test_kod_i_opis_nie_nadpisuja_sie(self):
        w = self.czytaj("nr;n;e;h;kod;opis;uwagi;uwagi;\n1;5.5;6.5;1.5;K1;hydrant;a;b;\n")
        self.assertEqual({v for v in w.dane.obiekty[0].wlasciwosci.values()}, {"1", "K1", "hydrant", "a", "b"})
        self.assertEqual((w.dane.obiekty[0].warstwa, w.dane.obiekty[0].wlasciwosci["opis"]), ("K1", "hydrant"))

    def test_jednostka_w_naglowku(self):
        t = "# EPSG:2178 PL-EVRF2007-NH\nn;e;h [{}]\n" + "".join(f"{X + a};{Y + b};1005\n" for a, b in ((0, 0), (9, 0), (0, 9)))
        w = self.czytaj(t.format("cm"), rzedna=0)
        self.assertIn("h [cm]", self.powody(w, "niepewny"))
        self.assertNotIn("wykop", self.masy(w).wlasciwosci)
        self.assertAlmostEqual(self.masy(self.czytaj(t.format("m"), rzedna=0)).wlasciwosci["wykop"], 1005 * 40.5, 3)

    def test_wymiary_przedmiotu_to_nie_wspolrzedne(self):
        t = "nr;nazwa;{0}długość{1};{0}szerokość{1};wysokość\n1;Pokój;5,2;3,4;2,7\n2;Kuchnia;4,2;3,1;2,7\n"
        self.assertIsNone(silnik.rozpoznaj(self.plik(t.format("", ""))))
        self.assertEqual(silnik.rozpoznaj(self.plik(t.format("", " geograficzna"))), "PUNKTY")
        self.assertEqual(silnik.rozpoznaj(self.plik("# EPSG:4258\n" + t.format("", ""))), "PUNKTY")

    def test_kod_w_miejscu_wysokosci(self):
        t = "# EPSG:2178 PL-EVRF2007-NH\nnr n e h kod\n" + "".join(f"{i} {X + a} {Y + b} 10.5 12\n" for i, (a, b) in enumerate(((0, 0), (9, 0), (0, 9), (2, 2), (3, 3)))) + f"9 {X + 1} {Y + 1} 17\n"
        w = self.czytaj(t, rzedna=0)
        self.assertEqual([o.status for o in w.dane.obiekty], ["odczytany"] * 5 + ["niepewny"] * 2)
        self.assertIn("może być kodem", self.powody(w, "niepewny"))
        self.assertAlmostEqual(self.masy(w).wlasciwosci["wykop"], 40.5 * 10.5, 3)

    def test_mieszane_znaki_dziesietne(self):
        self.assertIn("z kropką i z przecinkiem", self.powody(self.czytaj("n;e;h\n1.5;2.5;1,234\n1.5;2.5;1234.5\n"), "niepewny"))
        self.assertNotIn("z kropką", self.powody(self.czytaj("nr;n;e;h\n1.2;1,5;2,5;1,2\n")))  # kropka w numerze nie przeszkadza

    def test_urwany_ostatni_wiersz(self):
        t = "n;e;h\n1.5;2.5;101.25\n1.5;2.5;102.25\n1.5;3.5;10"
        w = self.czytaj(t)
        self.assertEqual([(p.kategoria, p.uchwyt) for p in w.dane.problemy if "urwany" in p.powod], [("niepewny", "w. 4")])
        self.assertIn("mógł zostać urwany", self.powody(self.czytaj(t + "3.25"), "informacja"))
        self.assertNotIn("urwany", self.powody(self.czytaj(t + "3.25\n")))

    def test_jeden_punkt_poza_obszarem(self):
        w = self.czytaj(f"# EPSG:2178\nnr;x;y\n1;{X};{Y}\n2;{X / 10};{Y}\n3;{X + 1};{Y}\n")
        self.assertEqual([o.status for o in w.dane.obiekty], ["odczytany", "niepewny", "odczytany"])
        self.assertIn("północ, wschód 1; wschód, północ 3", self.powody(w, "niepewny"))

    def test_opis_uzytkownika_sprzeczny_z_naglowkiem(self):
        t = f"n;e;h\n{X};{Y};1.5\n"
        self.assertIn("inne znaczenie kolumn", self.powody(self.czytaj(t, kolumny_punktow="e,n,h"), "różnica"))
        self.assertNotIn("inne znaczenie", self.powody(self.czytaj(t, kolumny_punktow="n,e,h")))

    # --- GML ---
    def test_wfs_czesc_danych(self):
        t = gml_plik([punkt(1, f"{X} {Y}")])
        w = self.czytaj(t.replace(b"<gml:FeatureCollection", b'<gml:FeatureCollection numberMatched="5000" numberReturned="1"'))
        self.assertIn("miała 5000", self.powody(w, "niepewny"))
        self.assertTrue(w.dane.bilans["zgodny"])
        w = self.czytaj(t.replace(b"<gml:FeatureCollection", b'<gml:FeatureCollection numberMatched="unknown" numberReturned="2"'))
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertNotIn("numberMatched)", self.powody(w, "niepewny"))

    def test_adres_bez_id(self):
        b = f'<e:P><e:g><gml:Point {self.S}><gml:pos>{X} {Y}</gml:pos></gml:Point></e:g></e:P>'
        w = self.czytaj(gml_plik([b, b]))
        self.assertEqual([o.uchwyt for o in w.dane.obiekty], ["w. 3, ob. 1", "w. 3, ob. 2"])
        self.assertNotIn("więcej niż raz", self.powody(w))

    def test_powtorzone_parametry(self):
        g = (f'<e:R gml:id="r"><e:g><gml:RectifiedGrid dimension="2" {self.S}><gml:axisName>i</gml:axisName><gml:axisName>j</gml:axisName><gml:origin><gml:Point>'
             f'<gml:pos>{X} {Y}</gml:pos></gml:Point></gml:origin><gml:offsetVector>1 0</gml:offsetVector><gml:offsetVector>0 5</gml:offsetVector></gml:RectifiedGrid></e:g></e:R>')
        p = self.czytaj(gml_plik([g])).dane.obiekty[0].geometria["geometrie"][0]["parametry"]
        self.assertEqual(p, {"@dimension": "2", "axisName": ["i", "j"], "offsetVector": ["1 0", "0 5"]})

    def test_zapisy_gml2(self):
        w = self.linia('<gml:coordinates decimal="," cs=" " ts=";">5785000,5 7500000,2;5785001,5 7500001,2</gml:coordinates>')
        self.assertEqual(w.dane.obiekty[0].geometria["geometrie"][0]["punkty"], [[5785000.5, 7500000.2], [5785001.5, 7500001.2]])
        self.assertTrue(w.dane.bilans["zgodny"])
        w = self.czytaj(gml_plik([
            '<e:P gml:id="p"><gml:boundedBy><gml:Box><gml:coord><gml:X>1</gml:X><gml:Y>2</gml:Y></gml:coord><gml:coord><gml:X>3</gml:X><gml:Y>4</gml:Y></gml:coord></gml:Box></gml:boundedBy>'
            f'<e:g><gml:Point {self.S}><gml:coord><gml:X>{X}</gml:X><gml:Y>{Y}</gml:Y></gml:coord></gml:Point></e:g></e:P>']))
        self.assertEqual((w.dane.obiekty[0].geometria["punkt"], w.dane.obiekty[0].wlasciwosci["obwiednia"], w.dane.obiekty[0].status), ([X, Y], "1 2 3 4", "odczytany"))
        self.assertEqual(w.dane.bilans["liczby współrzędnych"], {"w_źródle": 2, "w_wyniku": 2})

    def test_nieliczbowe_i_count(self):
        w = self.linia(f"<gml:posList>{X} {Y} NaN {Y}</gml:posList>")
        self.assertEqual((w.dane.obiekty[0].status, w.dane.obiekty[0].geometria["geometrie"][0]["nieodczytane_współrzędne"]), ("częściowy", [f"{X} {Y} NaN {Y}"]))
        w = self.linia(f'<gml:posList count="5">{X} {Y} {X} {Y + 1}</gml:posList>')
        self.assertIn("zapowiada 5 punktów", self.powody(w, "częściowy"))
        self.assertEqual(self.linia(f'<gml:posList count="2">{X} {Y} {X} {Y + 1}</gml:posList>').dane.obiekty[0].status, "odczytany")

    def test_wymiar_z_obwiedni_kolekcji(self):
        ob = f'<gml:boundedBy><gml:Envelope srsDimension="3" {self.S}><gml:lowerCorner>0 0 0</gml:lowerCorner></gml:Envelope></gml:boundedBy>'
        w = self.czytaj(gml_plik([f'<e:L gml:id="l"><e:g><gml:LineString><gml:posList>{X} {Y} 100 {X + 1} {Y} 101</gml:posList></gml:LineString></e:g></e:L>'], ob))
        self.assertEqual(w.dane.obiekty[0].geometria["geometrie"][0]["punkty"], [[X, Y, 100], [X + 1, Y, 101]])

    def test_czesc_zapisu_ukladu_i_puste_czlonki(self):
        w = self.czytaj(gml_plik([punkt(1, f"{X} {Y}", 'srsName="urn:ogc:def:crs,crs:EPSG::2178,crs:PL:KRON86-NH"'), "", '<e:P gml:id="o"><e:g xlink:href="#x"/></e:P>']))
        self.assertIn("nie rozpoznano części zapisu", self.powody(w, "niepewny"))
        self.assertIn("bez obiektu", self.powody(w, "nieodczytany"))
        self.assertIn("przez odwołanie (href)", self.powody(w, "informacja"))

    def test_uszkodzona_nazwa(self):
        with self.assertRaises(BladCzytnika):
            self.czytaj(gml_plik([punkt(1, f"{X} {Y}")]).replace(b"xmlns:gml=", b"xmlnsZgml="))

    # --- raster i LAS ---
    def test_maska_i_bloki_bez_danych(self):
        a = np.full((4, 4), 100.)
        a[:2] = 5
        m = np.where(a > 5, 255, 0)
        w = silnik.przetworz(self.raster(a, maska=m), rzedna=99)
        self.assertIn("maska pikseli", self.powody(w, "niepewny"))
        self.assertIn("maskę pikseli", self.powody(w, "nieodczytany"))
        p = self.raster(a, "s.tif", SPARSE_OK=True, pisz=False)
        w = silnik.przetworz(p, rzedna=99)
        self.assertEqual([o.status for o in w.dane.obiekty], ["niepewny", "niepewny", "nieodczytany"])
        self.assertIn("wstawiła zera", self.powody(w, "niepewny"))
        w = silnik.przetworz(self.raster(a, "n.tif", SPARSE_OK=True, pisz=False, nodata=-9999))  # tu biblioteka daje brak danych
        self.assertEqual((w.dane.obiekty[1].wlasciwosci["ważne_piksele"], w.dane.obiekty[1].status), (0, "odczytany"))

    def test_wysokosci_w_stopach(self):
        w = silnik.przetworz(self.raster(np.full((3, 3), 10.), jednostka="ft"), rzedna=0)
        self.assertIn("„ft”", self.powody(w, "nieodczytany"))
        self.assertAlmostEqual(self.masy(silnik.przetworz(self.raster(np.full((3, 3), 10.), jednostka="m"), rzedna=0)).wlasciwosci["wykop"], 90)

        def geo(*k):
            return uklady.z_geokluczy(dict(k))
        self.assertIn("EPSG:9002", geo((3072, 2178), (4096, 9651), (4099, 9002)).zla_jednostka)
        self.assertIn("EPSG:9003", geo((3072, 2178), (4099, 9003)).zla_jednostka)
        self.assertIn("EPSG:9002", geo((3072, 2178), (3076, 9002)).zla_jednostka)
        self.assertEqual(geo((3072, 2178), (3076, 9001), (4096, 9651), (4099, 9001)).zla_jednostka, "")
        t = las_plik(Las.P, 2178, 9651)
        w = self.czytaj(t.replace(struct.pack("<4H", 1024, 0, 1, 1), struct.pack("<4H", 4099, 0, 1, 9002)), rzedna=0)
        self.assertIn("9002", self.powody(w, "nieodczytany"))

    def test_dziury_w_rastrze(self):
        a = np.full((4, 4), 7.)
        a[1:3, 1:3] = -9999
        p = self.raster(a, nodata=-9999)
        w = silnik.przetworz(p, rzedna=5)
        self.assertEqual((self.masy(w).wlasciwosci["wykop"], self.masy(w).wlasciwosci["pole_obszaru"]), (24, 12))
        self.assertIn("bez wysokości terenu pominięto: 4", self.powody(w, "niepewny"))
        w = silnik.przetworz(p, powierzchnia=str(self.raster(np.full((4, 4), 5.), "b.tif")))
        self.assertIn("bez wysokości terenu pominięto: 4", self.powody(w, "niepewny"))
        b = self.plik(Masy.CSV + "".join(f"{X + n};{Y + e};5\n" for n, e in ((9, -9), (9, 9), (-9, 9), (-9, -9))), "b.csv")
        w = silnik.przetworz(p, powierzchnia=str(b))
        self.assertAlmostEqual(self.masy(w).wlasciwosci["wykop"], 18, 4)  # środki skrajnych pikseli: 3 × 3 × 2
        self.assertIn("dziury wypełniono", self.powody(w, "niepewny"))

    def test_raster_czesciowo_nieczytelny(self):
        a = np.random.default_rng(2).normal(100, 9, (64, 64))
        p = self.raster(a, tiled=True, blockxsize=16, blockysize=16, compress="deflate")
        od, ile = (tiff.strony(p)[0][k][5] for k in (324, 325))
        b = bytearray(p.read_bytes())
        b[od:od + ile] = b"\xff" * ile
        p.write_bytes(b)
        w = silnik.przetworz(p, rzedna=0)
        self.assertEqual(self.masy(w).status, "nieodczytany")
        self.assertFalse(w.dane.bilans["zgodny"])

    # --- masy ---
    def test_losowe_powierzchnie(self):
        """Dwie nieregularne siatki; objętości z sumy różnic interpolatora scipy w gęstej siatce próbek."""
        from scipy.interpolate import LinearNDInterpolator
        los = np.random.default_rng(5)
        rogi = np.array([(0, 0), (100, 0), (100, 100), (0, 100)], float)

        def pow_(n):
            xy = np.vstack((rogi, los.uniform(0, 100, (n, 2))))
            return np.column_stack((xy, 3 * np.sin(xy[:, 0] / 9) + los.normal(0, .5, len(xy))))
        a, b = pow_(300), pow_(200)
        w, _ = masy.miedzy_tin(a, b)
        s = np.meshgrid(*[(np.arange(600) + .5) / 6] * 2)
        d = LinearNDInterpolator(a[:, :2], a[:, 2])(*s) - LinearNDInterpolator(b[:, :2], b[:, 2])(*s)
        self.assertAlmostEqual(w["wykop"] / (d[d > 0].sum() / 36), 1, 2)
        self.assertAlmostEqual(w["nasyp"] / (-d[d < 0].sum() / 36), 1, 2)

    def test_rzedna_nieskonczona(self):
        for r in (float("nan"), float("inf")):
            with self.assertRaisesRegex(BladCzytnika, "zwykłą liczbą"):
                self.czytaj(Masy.csv(None, PIRAMIDA), rzedna=r)

    def test_uklad_drugiej_powierzchni_od_uzytkownika(self):
        b = self.plik(Masy.csv(None, PIRAMIDA, "n;e;h\n"), "b.csv")
        w = self.czytaj(Masy.csv(None, PIRAMIDA), powierzchnia=str(b), uklad_epsg=2178, uklad_wysokosci="EVRF2007")
        self.assertIn("układ drugiej powierzchni podał użytkownik", " ".join(self.masy(w).wlasciwosci["założenia"]))

    # --- przypadki, których brak wykazały celowe usterki w kopii kodu ---
    def test_granica_strefy(self):
        for lon, st in ((19.42, "odczytany"), (19.2, "niepewny")):  # strefa 7: 19,5–22,5; dopuszczone 0,1 stopnia
            x, y = pl2000(52, lon, 7)
            self.assertEqual(self.czytaj(gml_plik([punkt(1, f"{x} {y}")])).dane.obiekty[0].status, st)

    def test_uklad_poziomy_od_uzytkownika_nie_przesadza_osi(self):
        w = self.czytaj(gml_plik([punkt(1, "600000 400000 100", 'srsName="urn:ogc:def:crs:EPSG::9651" srsDimension="3"')]), uklad_epsg=2180)
        self.assertEqual((w.dane.uklady[0]["osie"], w.dane.uklady[0]["wysokości"]), ("nieustalona", "EPSG:9651 (PL-EVRF2007-NH)"))

    def test_geometria_niejednoznaczna(self):
        p = f"<gml:pos>{X} {Y}</gml:pos>"
        w = self.czytaj(gml_plik([f'<e:P gml:id="p"><e:g><gml:Point {self.S}>{p}{p}</gml:Point></e:g></e:P>']))
        self.assertIn("więcej niż jedno położenie", self.powody(w, "częściowy"))
        w = self.linia(f'{p}<gml:pos srsName="urn:ogc:def:crs:EPSG::2180">600000 400000</gml:pos>')
        self.assertIn("różne układy", self.powody(w, "częściowy"))
        self.assertEqual(w.dane.obiekty[0].geometria["geometrie"][0]["liczby"], [[X, Y], [600000, 400000]])
        self.assertIn("nie podano wymiaru", self.powody(self.linia("<gml:posList>1 2 3 4 5 6</gml:posList>", ""), "częściowy"))
        w = self.czytaj(gml_plik(['<e:K gml:id="k"><e:g><gml:Curve gml:id="c"><gml:segments><gml:LineStringSegment interpolation="linear">'
                                  f'{p}{p}</gml:LineStringSegment></gml:segments></gml:Curve></e:g></e:K>']))
        self.assertEqual(w.dane.obiekty[0].geometria["geometrie"][0]["części"][0]["interpolacja"], "linear")

    def test_obiekty_poza_czlonkami(self):
        w = self.czytaj(gml_plik([punkt(1, f"{X} {Y}")], '<gml:featureMember xlink:href="#dalej"/><e:Luzem gml:id="z"/>'))
        self.assertIn("przez odwołanie: #dalej", self.powody(w, "nieodczytany"))
        self.assertIn("nie czyta: Luzem", self.powody(w, "nieodczytany"))

    def test_zla_wysokosc_to_zly_wiersz(self):
        w = self.czytaj("n;e;h\n1.5;2.5;brak\n1.5;2.5;3.5\n1.5;2.5;3.5\n1.5;2.5;3.5\n")
        self.assertEqual([(o.uchwyt, o.tekst) for o in w.dane.obiekty if o.status == "nieodczytany"], [("w. 2", "1.5;2.5;brak")])

    def test_las_sprzeczne_zapisy(self):
        import laspy
        import pyproj
        t = las_plik(Las.P, 2178, 9651)
        wkt = pyproj.CRS("EPSG:2177").to_wkt("WKT1_GDAL").encode() + b"\0"
        od, _ = struct.unpack_from("<II", t, 96)
        t = t[:96] + struct.pack("<II", od + 54 + len(wkt), 2) + t[104:od] + struct.pack("<H16sHH32s", 0, b"LASF_Projection", 2112, len(wkt), b"") + wkt + t[od:]
        w = self.czytaj(t)
        self.assertIn("dwa zapisy układu", self.powody(w, "różnica"))
        for fmt, wersja, tekst in ((4, "1.3", "waveform"), (6, "1.4", "dwie liczby punktów: 9 i 5")):
            d = laspy.LasData(laspy.LasHeader(point_format=fmt, version=wersja))
            d.x, d.y, d.z = np.array(PIRAMIDA).T
            d.write(self.t / "f.las")
            b = bytearray((self.t / "f.las").read_bytes())
            if fmt == 6:
                b[107:111] = struct.pack("<I", 9)
            self.assertIn(tekst, self.powody(self.czytaj(bytes(b))))

    def test_mnoznik_pasma(self):
        p = self.raster(np.full((2, 2), 3.), mnoznik=(2, 1))
        w = silnik.przetworz(p, rzedna=0)
        self.assertEqual((w.dane.obiekty[1].wlasciwosci["max"], self.masy(w).wlasciwosci["wykop"]), (3, 4 * 7))
        self.assertIn("mnożnik lub przesunięcie", self.powody(w, "ostrzeżenie"))

    def test_pliki_towarzyszace(self):
        p = self.raster(np.full((2, 2), 3.))
        self.assertNotIn("obok pliku", self.powody(silnik.przetworz(p)))
        self.plik("1\n0\n0\n-1\n0\n0\n", "r.tfw")
        self.assertIn("obok pliku jest r.tfw", self.powody(silnik.przetworz(p), "ostrzeżenie"))

    def test_brak_pewnego_przeliczenia(self):
        w = self.czytaj(gml_plik([punkt(1, "38 23", 'srsName="urn:ogc:def:crs:EPSG::4120"')]), na_epsg=2180)  # układ grecki
        self.assertIn("brak pewnego przeliczenia", self.powody(w, "niepewny"))
        self.assertNotIn("przeliczone", w.dane.obiekty[0].geometria["geometrie"][0])

    def test_srodki_pikseli(self):
        """Raster o wysokości równej odległości środka piksela od krawędzi pokrywa się z płaszczyzną h = e − Y."""
        p = self.raster(np.tile(np.arange(8) + .5, (8, 1)))
        b = self.plik(Masy.CSV + "".join(f"{X + n!r};{Y + e!r};{e}\n" for n in (-20, 20) for e in (-20, 20)), "b.csv")
        m = self.masy(silnik.przetworz(p, powierzchnia=str(b))).wlasciwosci
        self.assertAlmostEqual(m["wykop"] + m["nasyp"], 0, 5)
        self.assertAlmostEqual(m["pole_obszaru"], 49, 5)

    def test_masy_watpliwosci(self):
        b = self.plik("nr;x;y;h\n1;0;0;1\n2;0;9;1\n3;9;0;1\n", "b.csv")
        w = self.czytaj("n;e;h\n0;0;1\n0;9;1\n9;0;1\n", powierzchnia=str(b))
        self.assertIn("jednej z powierzchni jest nieustalona", self.powody(w, "nieodczytany"))
        (self.t / "u.las").write_bytes(las_plik([(Y + a, X + c, h) for a, c, h in PIRAMIDA], 2178, 9651)[:-20])
        w = self.czytaj(Masy.csv(None, PIRAMIDA), powierzchnia=str(self.t / "u.las"))
        self.assertIn("(u.las) nie jest odczytana w całości", self.powody(w, "niepewny"))


class Calosc(Baza):
    def setUp(self):
        super().setUp()
        l = mock.patch.object(rejestr, "MODULY", ("cad", "geo"))
        l.start()
        self.addCleanup(l.stop)

    def wiersz(self, *a):
        with mock.patch("builtins.print") as d:
            kod = main.wiersz([*map(str, a), "--wynik", str(self.t / "wy")])
        return kod, " ".join(str(c.args[0]) for c in d.call_args_list)

    def pytaj(self, f, *a):
        wy = []
        self.assertEqual(pytaj([str(f), *a], wy.append), 0)
        return wy

    def test_wszystkie_formaty(self):
        pliki = {"GML": gml_plik([punkt(1, f"{X} {Y}")]), "LAS": las_plik(Las.P, 2178, 9651), "GeoTIFF": tif_plik(Tiff.A, Y, X, 2, 2178, 9651, "-1"),
                 "PUNKTY": Masy.csv(None, PIRAMIDA)}
        for f, t in pliki.items():
            with self.subTest(f):
                kod, tekst = self.wiersz(self.plik(t, f + ".dat"), "--na-epsg", "2180")
                self.assertEqual(kod, 0, tekst)
                cel = next((self.t / "wy").glob(f + "_*"))
                d = json.loads((cel / "dane.json").read_text("utf-8"))
                self.assertEqual((d["modul"], d["format"], d["dane"]["bilans"]["zgodny"]), ("geo", f, True))
                self.assertIn("Układy", openpyxl.load_workbook(cel / "tabele.xlsx").sheetnames)
                self.assertIn("EPSG:2178", (cel / "raport.html").read_text("utf-8"))
                self.assertIn("2178", self.pytaj(cel, "podsumowanie")[0])
                self.assertIn("z 1 trafień", self.pytaj(cel, "uklady")[-1])

    def test_masy_i_kody(self):
        p = self.plik(Masy.csv(None, PIRAMIDA), "teren.csv")
        kod, t = self.wiersz(p, "--rzedna", "1,0")
        self.assertEqual(kod, 0)
        self.assertIn("wykop 29.63, nasyp 29.63 m³", t)
        f = next((self.t / "wy").glob("teren_*"))
        self.assertIn('"wykop": 29.62', self.pytaj(f, "masy")[0])
        self.assertIn("z 5 trafień", self.pytaj(f, "punkty")[-1])
        self.assertIn("Masy ziemne", openpyxl.load_workbook(f / "tabele.xlsx").sheetnames)
        self.assertEqual(self.wiersz(self.plik(las_plik(Las.P, 2178)[:-30], "u.las"))[0], 1)
        kod, t = self.wiersz(p, "--glowny", "ODA")
        self.assertEqual(kod, 2)
        self.assertIn("nie dotyczy formatu PUNKTY", t)


if __name__ == "__main__":
    unittest.main()
