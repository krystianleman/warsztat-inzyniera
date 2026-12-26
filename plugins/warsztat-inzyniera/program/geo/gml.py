"""GML: obiekty z atrybutami i geometrią (lxml); niezależny spis robi expat, czyli inny parser XML.

Budowa według OGC 07-036 (GML 3.2.1): element z małej litery to własność, z wielkiej obiekt; brak srsName dziedziczy się
z geometrii nadrzędnej albo z gml:boundedBy."""
import collections
import re
import xml.parsers.expat

import numpy as np
from lxml import etree

from geo import uklady
from geo.model import Odczyt, Powierzchnia, ZbiorGeo
from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, Obiekt
from rdzen.narzedzia import BladCzytnika

GML_NS = "http://www.opengis.net/gml"
CZLONKI = {"featureMember", "featureMembers", "member", "members", "cityObjectMember"}
KOLEKCJE = {"FeatureCollection", "CityModel"}
GEOMETRIE = {"Point", "LineString", "Curve", "OrientableCurve", "CompositeCurve", "LinearRing", "Ring", "Polygon", "Surface",
             "OrientableSurface", "CompositeSurface", "PolyhedralSurface", "TriangulatedSurface", "Tin", "Solid", "CompositeSolid",
             "MultiPoint", "MultiCurve", "MultiLineString", "MultiSurface", "MultiPolygon", "MultiSolid", "MultiGeometry",
             "GeometricComplex", "Grid", "RectifiedGrid"}
WSPOLRZEDNE = ("pos", "posList", "coordinates", "coord")  # coord z polami X, Y, Z: GML 2.1.2
# Ciągi punktów, których znaczenie program zna; inne zachowuje jako częściowe.
CIAGI = {"Point", "LineString", "LinearRing", "LineStringSegment", "Arc", "ArcString", "Circle", "ArcByCenterPoint", "CircleByCenterPoint"}
OPISOWE = {"name", "description", "identifier", "metaDataProperty", "descriptionReference"}


def bez_ns(nazwa):  # etree.QName zgłasza wyjątek przy uszkodzonych nazwach
    return nazwa.rpartition("}")[2]


def lok(el):
    return bez_ns(el.tag)


def dzieci(el):
    return [d for d in el if isinstance(d.tag, str)]


def w_gml(tag):
    return tag.startswith("{" + GML_NS)


def _czysty(el):
    return " ".join(" ".join(el.itertext()).split())  # spacja, żeby liczby z sąsiednich elementów się nie skleiły


def rozpoznaj(plik):
    """Kolekcja obiektów w przestrzeni nazw GML; schemat, metadane i inny XML to nie to."""
    with open(plik, "rb") as f:
        pocz = f.read(65536)
    if b"<" not in pocz[:8] and not pocz.startswith((b"\xff\xfe", b"\xfe\xff")) and not pocz.lstrip().startswith(b"<"):
        return None
    p = etree.XMLPullParser(events=("start",), resolve_entities=False, no_network=True, load_dtd=False)
    try:
        p.feed(pocz)
    except etree.XMLSyntaxError:
        pass  # korzeń mógł zostać odczytany przed błędem
    try:
        for _, el in p.read_events():
            znany = any((u or "").startswith(GML_NS) for u in el.nsmap.values()) or GML_NS.encode() in pocz
            return "GML" if lok(el) in KOLEKCJE and znany else None
    except etree.XMLSyntaxError:
        pass
    return None


def spis(plik):
    """Liczby obiektów, geometrii i współrzędnych policzone przez expat. Zwraca (liczby, błąd składni)."""
    n = collections.Counter()
    stos, tekst, stan = [], None, {"ob": 0, "geo": 0, "rozdz": ""}
    p = xml.parsers.expat.ParserCreate(namespace_separator="}")

    def start(t, a):
        nonlocal tekst
        ns, _, l = t.rpartition("}")
        gml = ns.startswith(GML_NS)
        if not stan["ob"] and stos and stos[-1] in CZLONKI and l not in KOLEKCJE:
            stan["ob"] = len(stos) + 1
            n["obiekty"] += 1
        if stan["ob"] and not stan["geo"] and gml and l in GEOMETRIE:
            stan["geo"] = len(stos) + 1
            n["geometrie"] += 1
        stos.append(l)
        if stan["geo"] and gml and l in WSPOLRZEDNE:  # obwiednia (Box) to nie geometria
            tekst, stan["rozdz"] = [], (a.get("cs", ",") + a.get("ts", " ")) if l == "coordinates" else ""

    def koniec(t):
        nonlocal tekst
        if tekst is not None and stos[-1] not in WSPOLRZEDNE:
            tekst.append(" ")  # koniec X, Y albo Z w coord
        elif tekst is not None:
            n["liczby współrzędnych"] += len("".join(tekst).translate({ord(x): " " for x in stan["rozdz"]}).split())
            tekst = None
        for k in ("ob", "geo"):
            if stan[k] == len(stos):
                stan[k] = 0
        stos.pop()
    p.StartElementHandler, p.EndElementHandler = start, koniec
    p.CharacterDataHandler = lambda t: tekst.append(t) if tekst is not None else None
    p.buffer_text = True
    blad = ""
    try:
        with open(plik, "rb") as f:
            p.ParseFile(f)
    except xml.parsers.expat.ExpatError as e:
        blad = f"w. {e.lineno}: {e}"
    return n, blad


class _Czytnik:
    def __init__(self, z, opcje):
        self.z, self.opcje = z, opcje
        self.uklady = {}                             # srsName -> Uklad
        self.punkty = collections.defaultdict(list)  # srsName -> [(obiekt, słownik z „punkty”/„punkt”, tablica)]
        self.domyslny = self.wymiar = None           # srsName i srsDimension z obwiedni kolekcji
        self.n = collections.Counter()

    def uklad(self, srs):
        if srs not in self.uklady:
            u = uklady.z_srsname(srs) if srs else uklady.Uklad()
            self.uklady[srs] = uklady.uzupelnij(self.z, u, self.opcje.uklad)
        return self.uklady[srs]

    # --- geometria ---
    def liczby(self, el, wady, g):
        """[(wymiar albo None, lista liczb)] z jednego elementu pos/posList/coordinates; czego nie da się odczytać, zostaje jako tekst."""
        t = (" " if lok(el) == "coord" else "").join(el.itertext()).strip()
        if lok(el) != "coordinates":
            c = t.split()
            krotki = [c]
        else:
            dz, cs, ts = el.get("decimal", "."), el.get("cs", ","), el.get("ts", " ")
            krotki = [[x.strip().replace(dz, ".") for x in (k.split() if cs.isspace() else k.split(cs))]
                      for k in (t.split() if ts.isspace() else t.split(ts)) if k.strip()]
        wy = []
        for k in krotki:
            self.n["liczby współrzędnych"] += sum(1 for x in k if x)
            try:
                v = [float(x) for x in k]
                if not np.isfinite(v).all():
                    raise ValueError
            except ValueError:
                if k:
                    wady.append("współrzędne nie są liczbami: " + " ".join(k)[:60])
                    g.setdefault("nieodczytane_współrzędne", []).append(" ".join(k))
                continue
            wy.append((None if lok(el) == "posList" else len(v), v))
        return wy

    def geometria(self, el, ob, srs, dim, wady):
        srs, dim = el.get("srsName") or srs, el.get("srsDimension") or dim
        typ = lok(el)
        g, ciag, czesci = {"typ": typ}, [], []

        def parametr(k, v):  # nazwa może się powtarzać, np. offsetVector
            w = g.setdefault("parametry", {})
            w[k] = v if k not in w else (w[k] if isinstance(w[k], list) else [w[k]]) + [v]
        for a, v in el.attrib.items():
            if bez_ns(a) not in ("id", "srsName", "srsDimension", "orientation", "interpolation"):
                parametr("@" + bez_ns(a), v)
        if el.get("orientation"):
            g["orientacja"] = el.get("orientation")
        if el.get("interpolation"):
            g["interpolacja"] = el.get("interpolation")
        for d in dzieci(el):
            l = lok(d)
            if w_gml(d.tag) and l in WSPOLRZEDNE:
                nowe = [(d.get("srsName") or srs, d.get("srsDimension") or dim, *x) for x in self.liczby(d, wady, g)]
                ciag += nowe
                ile, w = d.get("count", ""), d.get("srsDimension") or dim or "2"
                if ile.isdigit() and nowe and w.isdigit() and int(ile) * int(w) != len(nowe[0][3]):
                    wady.append(f"plik zapowiada {ile} punktów (count), a liczb jest {len(nowe[0][3])}")
            elif l in ("pointProperty", "pointRep") or (l == "pointMember" and typ in CIAGI):
                for pos in d.iter("{*}pos", "{*}coordinates", "{*}coord"):
                    r = pos.getparent()
                    ciag += [(pos.get("srsName") or r.get("srsName") or srs, pos.get("srsDimension") or r.get("srsDimension") or dim, *x)
                             for x in self.liczby(pos, wady, g)]
                if not dzieci(d):
                    wady.append(f"punkt podany przez odwołanie, nie rozwinięto: {self.href(d) or l}")
            elif l[:1].isupper():  # obiekt bez własności pośredniej
                czesci.append(self.geometria(d, ob, srs, dim, wady))
            elif dzieci(d):
                for x in dzieci(d):
                    if not lok(x)[:1].isupper():
                        wady.append(f"nieznany element geometrii: {lok(x)}")
                        continue
                    c = self.geometria(x, ob, srs, dim, wady)
                    if l in ("exterior", "interior", "outerBoundaryIs", "innerBoundaryIs"):
                        c["rola"] = "zewnętrzny" if l in ("exterior", "outerBoundaryIs") else "wewnętrzny"
                    czesci.append(c)
            elif self.href(d):
                wady.append(f"część geometrii podana przez odwołanie, nie rozwinięto: {self.href(d)}")
            elif _czysty(d):
                parametr(l, _czysty(d) + (f" [{d.get('uom')}]" if d.get("uom") else ""))
        if ciag:
            self.ciag(g, ciag, ob, wady)
            if typ not in CIAGI:
                wady.append(f"typ {typ}: zachowano punkty, ale program nie zna przebiegu linii między nimi")
        if czesci:
            g["części"] = czesci
        elif not ciag:
            wady.append(f"{typ}: brak współrzędnych")
        return g

    @staticmethod
    def href(el):
        return el.get("{http://www.w3.org/1999/xlink}href")

    def ciag(self, g, ciag, ob, wady):
        """Składa pos/posList w tablicę punktów; wymiar bierze z pliku albo z układu."""
        nazwy = {c[0] for c in ciag}
        if len(nazwy) > 1:
            wady.append("jeden ciąg punktów ma różne układy; zachowano surowe liczby")
            g["liczby"] = [c[3] for c in ciag]
            return
        srs = nazwy.pop()
        wiersze = []
        for _, dim, ile, v in ciag:
            u = self.uklad(srs)
            try:
                d = int(dim) if dim else ile
            except ValueError:
                d = 0
            if d is None:
                d = 3 if u.pionowy is not None or (u.poziomy is not None and len(u.poziomy.axis_info) == 3) else 2
                if u.poziomy is None and len(v) % 3 == 0:
                    wady.append("nie podano wymiaru współrzędnych (srsDimension) ani układu; przyjęto 2")
            if d not in (2, 3) or len(v) % d:
                wady.append(f"liczba współrzędnych ({len(v)}) nie pasuje do wymiaru {d}; zachowano surowe liczby")
                g.setdefault("liczby", []).append(v)
                continue
            wiersze += [v[i:i + d] for i in range(0, len(v), d)]
        if len({len(x) for x in wiersze}) > 1:
            wady.append("punkty mają różny wymiar; zachowano surowe liczby")
            g.setdefault("liczby", []).extend(wiersze)
        elif wiersze:
            if g["typ"] == "Point":
                g["punkt"] = wiersze[0]
                if len(wiersze) > 1:
                    wady.append("punkt ma więcej niż jedno położenie")
                    g["liczby"] = wiersze[1:]
            else:
                g["punkty"] = wiersze
            self.punkty[srs].append((ob, g, np.array(wiersze, float)))

    # --- obiekt ---
    def atrybuty(self, el, sciezka, ob, srs, dim, wady):
        """Atrybuty jako ścieżki nazw; geometrie trafiają osobno."""
        def dodaj(k, v):
            w = ob.wlasciwosci
            w[k] = v if k not in w else (w[k] if isinstance(w[k], list) else [w[k]]) + [v]
        for a, v in el.attrib.items():
            if bez_ns(a) == "href":
                self.n["odwołania"] += 1
            if sciezka or bez_ns(a) != "id":
                dodaj(f"{sciezka}@{bez_ns(a)}", v)
        dz = dzieci(el)
        t = _czysty(el) if not dz else " ".join(" ".join([el.text or ""] + [d.tail or "" for d in el]).split())
        if t:
            dodaj(sciezka or "tekst", t)
        elif not dz and not el.attrib and sciezka:
            dodaj(sciezka, "")  # pusty element też jest informacją
        for d in dz:
            l = lok(d)
            if w_gml(d.tag) and l in GEOMETRIE:
                g = self.geometria(d, ob, srs, dim, wady)
                self.n["geometrie"] += 1
                ob.geometria.setdefault("geometrie", []).append(g)
                g["własność"], g["układ"] = sciezka, d.get("srsName") or srs
            elif w_gml(d.tag) and l == "boundedBy":
                for e in d.iter("{*}Envelope", "{*}Box"):
                    dodaj("obwiednia", " ".join(_czysty(x) for x in dzieci(e)))
                if next(d.iter("{*}Envelope", "{*}Box"), None) is None and _czysty(d):
                    dodaj("obwiednia", _czysty(d))
            else:
                self.atrybuty(d, f"{sciezka}/{l}" if sciezka else l, ob, srs, dim, wady)

    def obwiednia(self, el):
        for e in el.findall("{*}boundedBy/*"):
            if lok(e) in ("Envelope", "Box"):
                return e.get("srsName"), e.get("srsDimension")
        return None, None

    def obiekt(self, el):
        gid = next((v for a, v in el.attrib.items() if bez_ns(a) in ("id", "fid")), "")
        ob = Obiekt(gid or f"w. {el.sourceline}, ob. {self.n['obiekty'] + 1}", lok(el), "bez geometrii", "", rodzic="")
        if not gid:
            self.n["bez_id"] += 1
        wady = []
        srs, dim = self.obwiednia(el)
        # Obiekt będący sam geometrią (np. gml:Point w featureMember)
        if w_gml(el.tag) and lok(el) in GEOMETRIE:
            self.n["geometrie"] += 1
            g = self.geometria(el, ob, self.domyslny, self.wymiar, wady)
            g["własność"], g["układ"] = "", el.get("srsName") or self.domyslny
            ob.geometria["geometrie"] = [g]
        else:
            self.atrybuty(el, "", ob, srs or self.domyslny, dim or self.wymiar, wady)
        g = ob.geometria.get("geometrie", [])
        if g:
            ob.warstwa = ", ".join(dict.fromkeys(x["typ"] for x in g))
            if len(g) == 1 and "punkt" in g[0]:
                ob.geometria["punkt"] = g[0]["punkt"]
        self.n["obiekty"] += 1
        self.z.obiekty.append(ob)
        if wady:
            ob.status = CZESCIOWY
            for w in dict.fromkeys(wady):
                self.z.zglos("częściowy", w, ob)

    # --- po odczycie ---
    def zamknij_uklady(self):
        """Kolejność osi i położenie sprawdzane na wszystkich punktach danego układu naraz."""
        z = self.z
        for srs, lista in self.punkty.items():
            u = self.uklad(srs)
            p = np.vstack([a[:, :2] for _, _, a in lista])
            osie, poza, odwrotne, uwaga = uklady.ustal_osie(u, p)
            uklady.zglos_uklad(z, u, any(a.shape[1] == 3 for _, _, a in lista))
            if uwaga:
                z.zglos("informacja" if osie else "niepewny", uwaga, typ="OSIE")
            od, zle = 0, {}
            opis = u.opis
            for ob, _, a in lista:
                if opis not in ob.miejsce:
                    ob.miejsce += ("; " if ob.miejsce else "") + opis
                m = poza[od:od + len(a)]
                if m.any() and id(ob) not in zle:
                    zle[id(ob)] = (ob, bool(odwrotne[od:od + len(a)][m].all()), a[m])
                od += len(a)
            for ob, odw, a in zle.values():
                ob.status = NIEPEWNY if ob.status != CZESCIOWY else ob.status
                z.zglos("niepewny", uklady.powod_poza(u, odw, a, osie), ob)
            z.uklady.append(uklady.wpis(u, osie, len(p)))
            if self.opcje.cel is not None:
                t = uklady.przelicznik(z, u, osie, p[~poza], self.opcje.cel) if not poza.all() else None
                if t:
                    q = np.full_like(p, np.nan)
                    q[~poza] = t(p[~poza])
                    od = 0
                    for ob, g, a in lista:
                        w = np.column_stack((q[od:od + len(a)], a[:, 2:])).tolist()
                        od += len(a)
                        if id(ob) not in zle:
                            g["przeliczone"] = w[0] if "punkt" in g else w
                    if zle:
                        z.zglos("niepewny", "obiektów spoza obszaru układu nie przeliczono", typ="PRZELICZENIE", ile=len(zle))
        for pole, co in (("poziomy", "układach współrzędnych"), ("pionowy", "układach wysokości")):
            rozne = {uklady.nazwa(c) for s in self.punkty if (c := getattr(self.uklad(s), pole)) is not None}
            if len(rozne) > 1:
                z.zglos("różnica", f"obiekty są w różnych {co}: {', '.join(sorted(rozne))}; nie łącz ich bez przeliczenia", typ="UKŁAD")
        uzyte = [uklady.jednostki(self.uklad(s)) for s in self.punkty]
        if len(uzyte) == 1:
            z.jednostki = uzyte[0]
        elif uzyte:
            z.jednostki = {"nazwa": ", ".join(dict.fromkeys(j["nazwa"] or "nie podano" for j in uzyte))}


def odczytaj(plik, opcje):
    z = ZbiorGeo("lxml", etree.__version__)
    c = _Czytnik(z, opcje)
    ob = korzen = None
    naglowek = {}
    blad = ""
    zrodlo = open(plik, "rb")  # własny uchwyt, żeby zamknąć go także po błędzie
    kontekst = etree.iterparse(zrodlo, events=("start", "end"), resolve_entities=False, no_network=True, load_dtd=False,
                               huge_tree=True, remove_comments=True, remove_pis=True)
    try:
        for zd, el in kontekst:
            if not isinstance(el.tag, str):
                continue
            r = el.getparent()
            if korzen is None:
                korzen = el
                naglowek = {bez_ns(a): v for a, v in el.attrib.items() if bez_ns(a) not in ("id", "schemaLocation")}
                if el.getroottree().docinfo.internalDTD is not None or el.getroottree().docinfo.doctype:
                    raise BladCzytnika("plik zawiera DOCTYPE (własne definicje XML); ze względów bezpieczeństwa program go nie czyta")
            if zd == "start":
                if ob is None and r is not None and lok(r) in CZLONKI and lok(el) not in KOLEKCJE:
                    ob = el
                continue
            if ob is not None:
                if el is ob:
                    c.obiekt(el)
                    ob = None
                    el.clear()
                    while el.getprevious() is not None:
                        del r[0]
                continue
            if r is None or lok(r) not in KOLEKCJE:
                continue
            l = lok(el)
            if l == "boundedBy":
                c.domyslny, c.wymiar = c.obwiednia(r)
            elif l in CZLONKI:
                if c.href(el):
                    z.zglos("nieodczytany", f"obiekt podany przez odwołanie: {c.href(el)}", typ=l, uchwyt=f"w. {el.sourceline}")
                elif not dzieci(el):
                    z.zglos("nieodczytany", f"element {l} bez obiektu" + (f"; treść: {_czysty(el)[:200]}" if _czysty(el) else ""), typ=l, uchwyt=f"w. {el.sourceline}")
                el.clear()
                while el.getprevious() is not None:
                    del r[0]
            elif l in OPISOWE:
                z.zglos("informacja", f"opis kolekcji, {l}: {_czysty(el)[:300]}", typ="KOLEKCJA")
            else:
                z.zglos("nieodczytany", f"element kolekcji, którego program nie czyta: {l}", typ=l, uchwyt=f"w. {el.sourceline}")
    except etree.XMLSyntaxError as e:
        blad = f"błąd XML: {e}"
    finally:
        zrodlo.close()
    sp, blad2 = spis(plik)
    if blad or blad2:
        blad = blad or f"błąd XML: {blad2}"
        z.zglos("nieodczytany", f"{blad}; dalszej części pliku nie odczytano", typ="PLIK")
        if ob is not None:
            u = next((v for a, v in ob.attrib.items() if bez_ns(a) in ("id", "fid")), "") or f"w. {ob.sourceline}, ob. {c.n['obiekty'] + 1}"
            z.obiekty.append(Obiekt(u, lok(ob), "bez geometrii", "", NIEODCZYTANY))
            z.zglos("nieodczytany", "obiekt urwany w połowie", z.obiekty[-1])
            c.n["obiekty"] += 1
    c.zamknij_uklady()
    if c.n["bez_id"]:
        z.zglos("informacja", "obiekty bez gml:id mają jako adres numer wiersza i kolejny numer obiektu w pliku", typ="KOLEKCJA", ile=c.n["bez_id"])
    if c.n["odwołania"]:
        z.zglos("informacja", "cechy podane przez odwołanie (href): zapisano sam adres, bez treści i geometrii obiektu wskazanego", typ="KOLEKCJA", ile=c.n["odwołania"])
    if naglowek:
        z.zglos("informacja", "atrybuty kolekcji: " + ", ".join(f"{k} = {v}" for k, v in naglowek.items())[:300], typ="KOLEKCJA")
    if not z.obiekty and not blad:
        z.zglos("ostrzeżenie", "kolekcja nie zawiera żadnych obiektów", typ="KOLEKCJA")
    pary = {k: (sp[k], c.n[k]) for k in ("obiekty", "geometrie", "liczby współrzędnych")}
    # WFS 2.0 (OGC 09-025r2, 7.7.4): numberMatched to liczba obiektów w usłudze, numberReturned w odpowiedzi; WFS 1.1: numberOfFeatures
    podane = naglowek.get("numberReturned") or naglowek.get("numberOfFeatures") or ""
    if podane.isdigit():
        pary["obiekty zapowiedziane w nagłówku"] = (int(podane), c.n["obiekty"])
    pasuje = naglowek.get("numberMatched", "")
    if pasuje.isdigit() and int(pasuje) > c.n["obiekty"]:
        z.zglos("niepewny", f"plik zawiera tylko część danych: usługa miała {pasuje} obiektów (numberMatched), w pliku jest {c.n['obiekty']}", typ="KOLEKCJA")
    teren = Powierzchnia(uklady.Uklad(), brak="z GML nie wiadomo, które obiekty są terenem; użyj pliku z punktami, LAS albo GeoTIFF")
    return Odczyt(z, pary, blad, teren)
