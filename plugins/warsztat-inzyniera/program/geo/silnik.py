"""Przebieg geodezyjny: kopia -> czytnik -> układy -> masy ziemne -> bilans. Zapis robi rdzen.zapis."""
import contextlib
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path

import laspy
from lxml import etree

from geo import gml, las, masy, punkty, tiff, uklady
from geo.model import Opcje
from rdzen import bilans
from rdzen import wynik as rw
from rdzen.narzedzia import BladCzytnika, kopia_robocza, odcisk
from rdzen.zapis import Arkusz

FORMATY = {"GML": "*.gml *.xml", "LAS": "*.las", "LAZ": "*.laz", "GeoTIFF": "*.tif *.tiff", "PUNKTY": "*.txt *.csv *.xyz"}
Z_KODOWANIEM = ("PUNKTY",)
CZYTNIKI = {"GML": gml, "LAS": las, "LAZ": las, "GeoTIFF": tiff, "PUNKTY": punkty}
WYSOKOSCI = {"KRON86": uklady.KRON86, "EVRF2007": uklady.EVRF2007}


@dataclass
class Wynik(rw.Wynik):
    MODUL = "geo"
    ADRES, GRUPA, MIEJSCE = "Adres", "Rodzaj lub kod", "Układ współrzędnych"

    def masy(self):
        return [o for o in self.dane.obiekty if o.typ == "MASY ZIEMNE"]

    def wstep(self):
        w = []
        for u in self.dane.uklady:
            w.append(f"Układ: {u['poziomy'] or 'NIE PODANO'}; wysokości: {u['wysokości'] or 'nie podano'}; kolejność osi: {u['osie']}.")
        for o in self.masy():
            p = o.wlasciwosci
            w.append(f"Masy ziemne: wykop {p['wykop']:.2f}, nasyp {p['nasyp']:.2f} {p['jednostka_objętości']} (policzone, do sprawdzenia)."
                     if "wykop" in p else "Mas ziemnych nie policzono; powód jest w raporcie.")
        return w

    def podsumowanie(self):
        p = super().podsumowanie()
        p[2:2] = [("Układ współrzędnych", "; ".join(dict.fromkeys(u["poziomy"] or "nie podano" for u in self.dane.uklady)) or "nie podano"),
                  ("Układ wysokości", "; ".join(dict.fromkeys(u["wysokości"] or "nie podano" for u in self.dane.uklady)) or "nie podano"),
                  ("Kolejność osi w pliku", "; ".join(dict.fromkeys(u["osie"] for u in self.dane.uklady)) or "nie dotyczy")]
        return p

    def arkusze(self):
        a = []
        pkt = [o for o in self.dane.obiekty if "punkt" in o.geometria]
        if pkt:
            def wiersz(o):
                g = o.geometria
                p = g.get("przeliczone") or (g.get("geometrie") or [{}])[0].get("przeliczone") or []
                return [o.uchwyt, o.typ, o.tekst, *(list(g["punkt"][:3]) + [None] * 3)[:3], o.warstwa, *(list(p[:2]) + [None] * 2)[:2], o.miejsce, o.status]
            a.append(Arkusz("Punkty", ["Adres", "Typ", "Numer", "1. współrzędna", "2. współrzędna", "Wysokość", "Rodzaj lub kod", "1. przeliczona",
                                       "2. przeliczona", "Układ", "Status"], (wiersz(o) for o in pkt), [18, 20, 14, 18, 18, 12, 18, 18, 18, 40, 14]))
        if self.masy():
            a.append(Arkusz("Masy ziemne", ["Pozycja", "Wartość"], [[k, "\n".join(v) if isinstance(v, list) else v] for o in self.masy()
                                                                    for k, v in o.wlasciwosci.items() if v is not None], [30, 100]))
        a.append(Arkusz("Układy", ["Układ poziomy", "Układ wysokości", "Kolejność osi", "Zapis w pliku", "Punkty"],
                        [[u["poziomy"], u["wysokości"], u["osie"], u["zapis"], u["ile"]] for u in self.dane.uklady], [44, 34, 20, 60, 12]))
        return a + super().arkusze()

    def sekcje(self):
        s = [("Układy współrzędnych", ["Układ poziomy", "Układ wysokości", "Kolejność osi", "Punkty"],
              [[u["poziomy"] or "nie podano", u["wysokości"] or "nie podano", u["osie"], u["ile"]] for u in self.dane.uklady], (3,))]
        kl = [o for o in self.dane.obiekty if o.typ == "KLASA"]
        if kl:
            s.append(("Klasy punktów", ["Klasa", "Znaczenie", "Punkty", "Wysokość od", "Wysokość do"],
                      [[o.wlasciwosci["klasa"], o.tekst, o.wlasciwosci["punkty"], o.geometria["wysokość_min"], o.geometria["wysokość_max"]] for o in kl], (0, 2, 3, 4)))
        pas = [o for o in self.dane.obiekty if o.typ == "PASMO"]
        if pas:
            k = ("typ_danych", "ważne_piksele", "bez_wartości", "min", "max", "średnia")
            s.append(("Pasma rastra", ["Pasmo", "Typ danych", "Ważne piksele", "Bez wartości", "Min", "Max", "Średnia"],
                      [[o.uchwyt, *(o.wlasciwosci[x] for x in k)] for o in pas], (2, 3, 4, 5, 6)))
        for o in self.masy():
            s.append(("Masy ziemne", ["Pozycja", "Wartość"],
                      [[k.replace("_", " "), "; ".join(v) if isinstance(v, list) else v] for k, v in o.wlasciwosci.items() if v is not None], ()))
        return s


def rozpoznaj(plik):
    plik = Path(plik)
    for c in (las, tiff, gml, punkty):
        f = c.rozpoznaj(plik)
        if f:
            return f
    return None


def _uklad(epsg, wysokosci):
    """Układ podany przez użytkownika albo None."""
    if epsg is None and wysokosci is None:
        return None
    kody = []
    if epsg is not None:
        uklady.podany(epsg)
        kody.append(("EPSG", int(epsg)))
    if wysokosci is not None:
        kody.append(("EPSG", WYSOKOSCI[wysokosci]))
    return uklady.z_kodow(kody, "podany przez użytkownika", osie_pewne=False)


def _obok(z, plik, format):
    """Pliki towarzyszące mogą zawierać położenie, maskę, mnożnik lub układ; program czyta sam plik, więc je zgłasza."""
    if format in ("GeoTIFF", "LAS", "LAZ"):
        nazwy = [plik.name + k for k in (".aux.xml", ".msk", ".ovr")] + [plik.stem + k for k in (".tfw", ".tifw", ".prj", ".wld")]
        for n in nazwy:
            if plik.with_name(n).is_file():
                z.zglos("ostrzeżenie", f"obok pliku jest {n}; program go nie czyta, a może zmieniać położenie, układ, maskę lub mnożnik wysokości", typ="PLIK")


def przetworz(plik, postep=lambda t: None, kodowanie=None, uklad_epsg=None, uklad_wysokosci=None, na_epsg=None, kolumny_punktow=None,
              rzedna=None, powierzchnia=None, klasy_terenu=None):
    """uklad_epsg i uklad_wysokosci uzupełniają tylko brak w pliku. rzedna albo powierzchnia (drugi plik) włącza masy ziemne."""
    plik = Path(plik).resolve()
    f = rozpoznaj(plik)
    if f is None:
        raise BladCzytnika("to nie jest plik GML, LAS, GeoTIFF ani plik z punktami")
    if rzedna is not None and not math.isfinite(rzedna):
        raise BladCzytnika("--rzedna musi być zwykłą liczbą")
    if rzedna is not None and powierzchnia is not None:
        raise BladCzytnika("podaj --rzedna albo --powierzchnia, nie obie")
    drugi, f2 = None, None
    if powierzchnia is not None:
        drugi = Path(powierzchnia).resolve()
        f2 = rozpoznaj(drugi) if drugi.is_file() else None
        if f2 is None:
            raise BladCzytnika(f"druga powierzchnia: brak pliku albo nieobsługiwany format: {powierzchnia}")
    formaty = {f, f2}
    if klasy_terenu is not None and not (formaty & {"LAS", "LAZ"} and (drugi or rzedna is not None)):
        raise BladCzytnika("--klasy-terenu dotyczy tylko mas ziemnych z chmury LAS")
    if klasy_terenu is not None and not re.fullmatch(r"\d{1,3}(,\d{1,3})*", klasy_terenu.replace(" ", "")):
        raise BladCzytnika("--klasy-terenu: podaj numery klas po przecinku, np. 2,8")
    if (kolumny_punktow or kodowanie) and "PUNKTY" not in formaty:
        raise BladCzytnika("--kolumny-punktow i --kodowanie dotyczą tylko plików tekstowych z punktami")
    o = Opcje(_uklad(uklad_epsg, uklad_wysokosci), punkty.kolumny_z_opcji(kolumny_punktow) if kolumny_punktow else None,
              [int(x) for x in klasy_terenu.split(",")] if klasy_terenu else None, kodowanie, uklady.docelowy(na_epsg) if na_epsg is not None else None,
              drugi is not None or rzedna is not None)

    def czytaj(kopia, format, opcje):
        return CZYTNIKI[format].odczytaj(kopia, opcje if format == "PUNKTY" else replace(opcje, kolumny=None, kodowanie=None))
    with kopia_robocza(plik, "dane.bin") as (_, kopia, skrot), \
            (kopia_robocza(drugi, "druga.bin") if drugi else contextlib.nullcontext((None, None, ""))) as (_, kopia2, _s):
        postep(f"Odczyt {f}…")
        w = czytaj(kopia, f, o)
        z = w.dane
        _obok(z, plik, f)
        if drugi:
            _obok(z, drugi, f2)
            postep("Odczyt drugiej powierzchni…")
            w2 = czytaj(kopia2, f2, replace(o, cel=None))
            bilans.zamknij(w2.dane, w2.spis, niepelny=w2.niepelny)
            if not w2.dane.bilans["zgodny"]:
                z.zglos("niepewny", f"druga powierzchnia ({drugi.name}) nie jest odczytana w całości", typ="MASY ZIEMNE")
            for p in w2.dane.problemy:
                if p.kategoria in ("nieodczytany", "niepewny", "częściowy", "różnica"):
                    z.zglos("ostrzeżenie", f"{drugi.name}: {p.powod}", typ=p.typ, zrodlo="druga powierzchnia", ile=p.ile)
            postep("Masy ziemne…")
            masy.policz(z, w.teren, w2.teren, nazwa_b=drugi.name)
        elif rzedna is not None:
            postep("Masy ziemne…")
            masy.policz(z, w.teren, rzedna=rzedna)
    bilans.zamknij(z, w.spis, niepelny=w.niepelny)
    return Wynik(plik.name, rw.teraz(), skrot, z, f, odcisk(plik) == skrot)


def _rzedna(t):
    return float(t.replace(",", "."))


def parametry(a):
    a.add_argument("--uklad-epsg", type=int, metavar="KOD", help="geodezja: układ współrzędnych, gdy plik go nie podaje (2176–2179 PL-2000, 2180 PL-1992)")
    a.add_argument("--uklad-wysokosci", choices=list(WYSOKOSCI), help="geodezja: układ wysokości, gdy plik go nie podaje")
    a.add_argument("--na-epsg", type=int, metavar="KOD", help="geodezja: przelicz współrzędne poziome na podany układ")
    a.add_argument("--kolumny-punktow", metavar="LISTA", help="geodezja: znaczenie kolumn pliku tekstowego, np. nr,n,e,h,kod (n = północ, e = wschód, - = pomiń)")
    a.add_argument("--rzedna", type=_rzedna, metavar="H", help="geodezja: policz wykop i nasyp od terenu do tej rzędnej")
    a.add_argument("--powierzchnia", metavar="PLIK", help="geodezja: policz wykop i nasyp między plikiem a tą powierzchnią docelową")
    a.add_argument("--klasy-terenu", metavar="LISTA", help="geodezja: klasy punktów LAS uznane za teren (domyślnie 2 = grunt)")


def stan():
    return (f"Czytniki: lxml {etree.__version__}, laspy {laspy.__version__}, rasterio; LAZ: "
            + ("jest dekoder" if laspy.LazBackend.detect_available() else "brak dekodera"))
