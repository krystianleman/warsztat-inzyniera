"""Układy współrzędnych: rozpoznanie zapisu w pliku, kolejność osi i przeliczenie. Niczego nie dobiera „na oko”.

Źródła: rejestr EPSG z pakietu pyproj (2176–2179 PL-2000, 2180 PL-1992: osie x = północ, y = wschód; 9650 PL-KRON86-NH,
9651 PL-EVRF2007-NH); gdal.org/drivers/vector/gml: zapis urn i http ma osie według EPSG, a „EPSG:n” nie mówi o kolejności."""
import re
from dataclasses import dataclass, replace

import numpy as np
import pyproj
from pyproj import CRS
from pyproj.aoi import AreaOfInterest
from pyproj.exceptions import CRSError, ProjError
from pyproj.transformer import TransformerGroup

from rdzen.narzedzia import BladCzytnika

pyproj.network.set_network_enabled(False)  # siatek nie pobieramy z sieci

KRON86, EVRF2007 = 9650, 9651
NAZWY = {2176: "PL-2000 strefa 5", 2177: "PL-2000 strefa 6", 2178: "PL-2000 strefa 7", 2179: "PL-2000 strefa 8",
         2180: "PL-1992", KRON86: "PL-KRON86-NH", EVRF2007: "PL-EVRF2007-NH"}
MARGINES = 0.1  # stopnie; obiekty przy granicy strefy wolno zapisać w sąsiedniej
BEZ_WYSOKOSCI = "nie podano układu wysokości (np. PL-KRON86-NH, PL-EVRF2007-NH); wysokości z różnych układów nie wolno łączyć"


@dataclass(frozen=True)
class Uklad:
    poziomy: CRS | None = None
    pionowy: CRS | None = None
    osie_pewne: bool = False   # zapis w pliku przesądza kolejność osi
    zapis: str = ""            # dosłowny zapis z pliku albo opis źródła
    uwaga: str = ""            # czego nie udało się rozpoznać
    zla_jednostka: str = ""    # jednostka w pliku inna niż w układzie; wtedy mas ziemnych się nie liczy

    @property
    def opis(self):
        return " + ".join(nazwa(c) for c in (self.poziomy, self.pionowy) if c is not None) or "nie podano"

    @property
    def jednostka(self):
        return self.poziomy.axis_info[0].unit_name if self.poziomy is not None and self.poziomy.axis_info else ""


def kod(crs):
    """Kod EPSG zapisany w układzie; bez zgadywania po podobieństwie."""
    i = crs.to_json_dict().get("id") if crs is not None else None
    return int(i["code"]) if i and i.get("authority") == "EPSG" else None


def nazwa(crs):
    k = kod(crs)
    return f"EPSG:{k} ({NAZWY.get(k, crs.name)})" if k else crs.name


def ten_sam(a, b):
    """Zapis WKT i kod EPSG tego samego układu różnią się szczegółami, więc == nie wystarcza."""
    return a.equals(b, ignore_axis_order=True) or (kod(a) is not None and kod(a) == kod(b))


def rozloz(crs, **k):
    """Układ złożony dzieli na poziomy i pionowy."""
    czesci = crs.sub_crs_list if crs.is_compound else [crs]
    while any(c.is_bound for c in czesci):
        czesci = [c.source_crs if c.is_bound else c for c in czesci]
    poz = next((c for c in czesci if not c.is_vertical), None)
    pion = next((c for c in czesci if c.is_vertical), None)
    if poz is not None and not (poz.is_projected or poz.is_geographic):
        return Uklad(None, pion, uwaga=f"układ {nazwa(poz)} nie jest płaski ani geograficzny; program go nie używa", **k)
    return Uklad(poz, pion, **k)


def z_kodow(kody, zapis, osie_pewne=True):
    """Układ z listy kodów (rejestr, numer): poziomy i ewentualnie pionowy."""
    w = Uklad(zapis=zapis, osie_pewne=osie_pewne)
    for rejestr, numer in kody:
        try:
            u = rozloz(CRS.from_authority(rejestr, numer))
        except CRSError:
            return Uklad(zapis=zapis, uwaga=f"nieznany kod układu {rejestr}:{numer}")
        for pole in ("poziomy", "pionowy"):
            c = getattr(u, pole)
            if c is not None:
                if getattr(w, pole) is not None:
                    return Uklad(zapis=zapis, uwaga=f"dwa różne układy w jednym zapisie: {zapis}")
                w = replace(w, **{pole: c})
        w = replace(w, uwaga=w.uwaga or u.uwaga)
    return w


def z_srsname(t):
    """Układ z atrybutu srsName w GML."""
    s = t.strip()
    kody = re.findall(r"crs:(\w+):(?:[^:,]*:)?(\w+)(?=,|$)", s) if re.match(r"urn:(x-)?ogc:def:crs", s, re.I) else []
    if kody:
        u = z_kodow(kody, t)
        ile = sum(1 for x in s.split(",") if x.count(":") > 1 and not re.fullmatch(r"urn:(x-)?ogc:def:crs", x, re.I))
        return u if len(kody) == ile or u.uwaga else replace(u, uwaga=f"nie rozpoznano części zapisu układu „{t}”; przyjęto {u.opis}")
    kody = re.findall(r"opengis\.net/def/crs/(\w+)/[^/]+/(\w+)", s, re.I)
    if kody:
        return z_kodow(kody, t)
    m = re.fullmatch(r"EPSG:(\d+)(?:\+(?:EPSG:)?(\d+))?|https?://www\.opengis\.net/gml/srs/epsg\.xml#(\d+)", s, re.I)
    if m:
        return z_kodow([("EPSG", n) for n in m.groups() if n], t, osie_pewne=False)
    return Uklad(zapis=t, uwaga=f"nierozpoznany zapis układu „{t}”")


def z_opisu(t):
    """Układ nazwany w komentarzu pliku tekstowego, np. „EPSG:2178” albo „PL-2000 strefa 7, PL-EVRF2007-NH”."""
    kody = {int(x) for x in re.findall(r"EPSG:{1,2}\s*(\d{4,6})", t, re.I)}
    if re.search(r"(?<![\w-])PL-?1992\b", t, re.I):
        kody.add(2180)
    strefy = {int(x) for x in re.findall(r"(?<![\w-])PL-?2000\W{0,3}(?:strefa|strefy|s|/)?\s*([5-8])\b", t, re.I)}
    kody |= {2171 + s for s in strefy}
    kody |= {KRON86} if re.search(r"KRON-?86", t, re.I) else set()
    kody |= {EVRF2007} if re.search(r"PL-EVRF-?2007", t, re.I) else set()
    if not kody:
        uw = "podano PL-2000 bez numeru strefy" if re.search(r"(?<![\w-])PL-?2000\b", t, re.I) else ""
        return Uklad(uwaga=uw)
    return z_kodow([("EPSG", k) for k in sorted(kody)], t.strip(), osie_pewne=False)


def z_wkt(t):
    try:
        return rozloz(CRS.from_wkt(t), zapis="WKT", osie_pewne=True)
    except CRSError:
        return Uklad(zapis="WKT", uwaga="nie udało się odczytać zapisu WKT układu")


def z_geokluczy(krotki):
    """Układ z GeoKeyDirectory (GeoTIFF i LAS), {numer klucza: wartość}. 3072 rzut, 2048 geograficzny, 4096 wysokości (OGC 19-008r4)."""
    g = krotki or {}
    kody, uw = [], []
    for klucz in ((3072 if 3072 in g else 2048), 4096):
        k = g.get(klucz)
        if k in (None, 0):
            continue
        if k == 32767:
            uw.append(f"klucz {klucz}: układ zdefiniowany przez użytkownika")
        else:
            kody.append(("EPSG", k))
    u = z_kodow(kody, "klucze GeoTIFF: " + ", ".join(f"{a}:{b}" for a, b in kody)) if kody else Uklad()
    zle = []
    for klucz, crs, co in ((3076, u.poziomy, "współrzędnych"), (4099, u.pionowy, "wysokości")):  # kod jednostki, 9001 = metr
        j = g.get(klucz)
        if j in (None, 0, 32767) or (crs is None and (klucz == 3076 or j == 9001)) or (crs is not None and crs.axis_info[0].unit_code == str(j)):
            continue
        zle.append(f"klucz {klucz}: jednostka {co} to EPSG:{j}" + (f", a układ {nazwa(crs)} ma {crs.axis_info[0].unit_name}" if crs is not None else ", nie metr"))
    return replace(u, uwaga="; ".join([u.uwaga] * bool(u.uwaga) + uw), zla_jednostka="; ".join(zle))


def uzupelnij(z, u, reczny):
    """Dokłada układ podany przez użytkownika, ale tylko tam, gdzie plik milczy; sprzeczność zgłasza."""
    if reczny is None:
        return u
    for pole, co in (("poziomy", "układ współrzędnych"), ("pionowy", "układ wysokości")):
        r, p = getattr(reczny, pole), getattr(u, pole)
        if r is None:
            continue
        if p is None:
            u = replace(u, **{pole: r}, osie_pewne=u.osie_pewne and pole != "poziomy", zapis=(u.zapis + "; " if u.zapis else "") + f"{co} podany przez użytkownika")
            z.zglos("informacja", f"{co} podał użytkownik ({nazwa(r)}); plik go nie zawiera", typ="UKŁAD")
        elif not ten_sam(p, r):
            z.zglos("różnica", f"{co} w pliku ({nazwa(p)}) jest inny niż podany przez użytkownika ({nazwa(r)}); użyto zapisu z pliku", typ="UKŁAD")
    return u


def zglos_uklad(z, u, wysokosci):
    """Wpisy o brakach w opisie układu."""
    if u.uwaga:
        z.zglos("niepewny", u.uwaga, typ="UKŁAD")
    elif u.poziomy is None:
        z.zglos("niepewny", "nie podano układu współrzędnych poziomych; podaj go opcją --uklad-epsg, jeśli jest znany", typ="UKŁAD")
    if u.zla_jednostka:
        z.zglos("niepewny", f"{u.zla_jednostka}; wartości zostawiono bez przeliczenia", typ="UKŁAD")
    if wysokosci and u.pionowy is None:
        z.zglos("niepewny", BEZ_WYSOKOSCI, typ="UKŁAD")


def urzedowe(crs):
    """Kolejność osi według rejestru: „NE”, „EN” albo pusto (inne kierunki)."""
    k = {"north": "N", "east": "E"}
    w = "".join(k.get(a.direction, "?") for a in crs.axis_info[:2])
    return w if w in ("NE", "EN") else ""


def _na_en(p, osie):
    p = np.asarray(p, float).reshape(-1, np.shape(p)[-1])[:, :2]
    return p[:, ::-1] if osie == "NE" else p


def w_obszarze(crs, p, osie):
    """Dla każdego punktu: czy przy tej kolejności osi leży w obszarze stosowania układu."""
    ob = crs.area_of_use
    en = _na_en(p, osie)
    if ob is None:
        return np.ones(len(en), bool)
    if crs.is_projected:
        t = pyproj.Transformer.from_crs(crs, crs.geodetic_crs, always_xy=True)
        x, y = t.transform(en[:, 0], en[:, 1])
    else:
        x, y = en.T
    with np.errstate(invalid="ignore"):
        w = (y >= ob.south - MARGINES) & (y <= ob.north + MARGINES)
        return w & ((x >= ob.west - MARGINES) & (x <= ob.east + MARGINES) if ob.west <= ob.east else True)


def ustal_osie(u, p, zapisane=""):
    """Kolejność osi współrzędnych w pliku. zapisane: kolejność wynikająca z formatu lub nagłówka.
    Zwraca (osie, maska punktów poza obszarem układu, maska pasujących tylko do odwrotnej kolejności, uwaga)."""
    p = np.asarray(p, float)
    nic = np.zeros(len(p), bool)
    if u.poziomy is None:
        return zapisane, nic, nic, "" if zapisane else "bez układu nie wiadomo, która współrzędna to północ, a która wschód"
    osie = zapisane or (urzedowe(u.poziomy) if u.osie_pewne else "")
    if not osie and not urzedowe(u.poziomy):
        return "", nic, nic, "układ ma nietypowe kierunki osi; kolejności nie ustalono"
    ne, en = w_obszarze(u.poziomy, p, "NE"), w_obszarze(u.poziomy, p, "EN")
    if osie:
        dobre, odwrotne = (ne, en) if osie == "NE" else (en, ne)
        return osie, ~dobre, ~dobre & odwrotne, ""
    if ne.all() != en.all():
        osie = "NE" if ne.all() else "EN"
        return osie, nic, nic, f"plik nie podaje kolejności osi; ustalono ją z położenia w obszarze układu: {slownie(osie)}"
    if ne.all():
        return "", nic, nic, "plik nie podaje kolejności osi, a współrzędne pasują do obu; kolejności nie ustalono"
    return "", ~(ne | en), nic, ("kolejność osi nieustalona: przy żadnej kolejności wszystkie punkty nie leżą w obszarze układu "
                                 f"(poza obszarem z {len(p)}: północ, wschód {int((~ne).sum())}; wschód, północ {int((~en).sum())})")


def slownie(osie):
    return {"NE": "północ, wschód", "EN": "wschód, północ"}.get(osie, "nieustalona")


def powod_poza(u, odwrotnie, p, osie):
    if odwrotnie:
        return f"współrzędne pasują do {nazwa(u.poziomy)} tylko przy odwrotnej kolejności osi niż zapisana; zostawiono je bez zmian"
    if not osie:
        return f"współrzędne leżą poza obszarem układu {nazwa(u.poziomy)} przy każdej kolejności osi"
    e = _na_en(np.asarray(p, float), osie)[0][0]
    k, strefa = kod(u.poziomy), int(e // 1_000_000) if np.isfinite(e) else 0
    podp = f"; pierwsza cyfra współrzędnej wschodniej ({strefa}) wskazuje inną strefę PL-2000" if k in range(2176, 2180) and strefa in range(5, 9) and strefa != k - 2171 else ""
    return f"współrzędne leżą poza obszarem układu {nazwa(u.poziomy)}{podp}"


def podany(epsg):
    """Kod podany przez użytkownika jako układ pliku: ma być znany i poziomy."""
    try:
        c = CRS.from_epsg(int(epsg))
    except (CRSError, ValueError) as e:
        raise BladCzytnika(f"nieznany układ EPSG: {epsg}") from e
    if c.is_vertical or c.is_compound:
        raise BladCzytnika(f"EPSG:{epsg} nie jest układem poziomym; wysokości podaj opcją --uklad-wysokosci")
    return c


def docelowy(epsg):
    try:
        c = CRS.from_epsg(int(epsg))
    except (CRSError, ValueError) as e:
        raise BladCzytnika(f"nieznany układ EPSG: {epsg}") from e
    if c.is_compound or c.is_vertical:
        raise BladCzytnika("--na-epsg przyjmuje tylko układ poziomy: wysokości nie są przeliczane między układami, bo wymaga to siatki różnic")
    if not (c.is_projected or c.is_geographic) or len(c.axis_info) != 2 or not urzedowe(c):
        raise BladCzytnika(f"układu EPSG:{epsg} program nie obsługuje jako docelowego")
    return c


class Przelicznik:
    """Przeliczenie współrzędnych poziomych jednego układu na docelowy; wysokości zostają bez zmian."""

    def __init__(self, crs, cel, osie, p):
        self.osie, self.wy = osie, urzedowe(cel)
        self.stopnie = cel.is_geographic
        en = _na_en(p, osie)
        aoi = None
        if crs.is_projected:
            x, y = pyproj.Transformer.from_crs(crs, crs.geodetic_crs, always_xy=True).transform(en[:, 0], en[:, 1])
        else:
            x, y = en.T
        if np.isfinite(x).all() and np.isfinite(y).all():
            aoi = AreaOfInterest(float(x.min()), float(y.min()), float(x.max()), float(y.max()))
        try:
            g = TransformerGroup(crs, cel, always_xy=True, allow_ballpark=False, area_of_interest=aoi)
        except ProjError as e:
            raise BladCzytnika(f"nie można przeliczyć współrzędnych: {e}") from e
        if not g.transformers:
            raise BladCzytnika(f"brak pewnego przeliczenia {nazwa(crs)} -> {nazwa(cel)}")
        self.t = g.transformers[0]
        d = self.t.accuracy
        self.opis = (f"{nazwa(crs)} -> {nazwa(cel)}, osie wyniku: {slownie(self.wy)}; dokładność przeliczenia według rejestru EPSG: "
                     + (f"{d:g} m" if d and d > 0 else "wzór ścisły" if d == 0 else "nieznana"))
        if not g.best_available:
            self.opis += "; dokładniejsze przeliczenie wymaga siatki, której nie ma w programie"

    def __call__(self, p):
        """Tablica n × 2+ w kolejności osi pliku -> n × 2+ w urzędowej kolejności układu docelowego."""
        p = np.asarray(p, float).reshape(-1, np.shape(p)[-1])
        x, y = self.t.transform(*_na_en(p, self.osie).T)
        if not (np.isfinite(x).all() and np.isfinite(y).all()):
            raise BladCzytnika("punkt leży poza zakresem przeliczenia")
        w = p.copy()
        w[:, :2] = np.round(np.column_stack((y, x) if self.wy == "NE" else (x, y)), 9 if self.stopnie else 4)
        return w


def przelicznik(z, u, osie, p, cel):
    """Przelicznik albo None z wpisem, dlaczego się nie da."""
    try:
        if u.poziomy is None or not osie:
            raise BladCzytnika("nieznany układ" if u.poziomy is None else "nieustalona kolejność osi")
        t = Przelicznik(u.poziomy, cel, osie, p)
        z.zglos("informacja", f"współrzędne policzone, a nie odczytane: {t.opis}; wysokości bez zmian, w układzie z pliku", typ="PRZELICZENIE")
        return t
    except BladCzytnika as e:
        z.zglos("niepewny", f"nie przeliczono współrzędnych na {nazwa(cel)}: {e}", typ="PRZELICZENIE")
        return None


def wpis(u, osie, ile):
    return {"poziomy": nazwa(u.poziomy) if u.poziomy is not None else None, "wysokości": nazwa(u.pionowy) if u.pionowy is not None else None,
            "osie": slownie(osie), "zapis": u.zapis, "ile": ile}


def jednostki(u):
    return {"nazwa": {"metre": "metr", "degree": "stopień"}.get(u.jednostka, u.jednostka) or None,
            "układ_poziomy": nazwa(u.poziomy) if u.poziomy is not None else None,
            "układ_wysokości": nazwa(u.pionowy) if u.pionowy is not None else None}
