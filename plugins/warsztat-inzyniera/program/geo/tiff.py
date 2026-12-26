"""GeoTIFF: raster i pasma ze statystyką (rasterio). Spis znaczników, stron i bloków robi własny czytnik nagłówka.

Znaczniki: TIFF 6.0, BigTIFF, GeoTIFF OGC 19-008r4 (33550, 33922, 34264, 34735), GDAL 42113 (brak danych)."""
import struct
import warnings

import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning, RasterioError, RasterioIOError

from geo import uklady
from geo.model import Odczyt, Powierzchnia, ZbiorGeo
from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, Obiekt
from rdzen.narzedzia import BladCzytnika

TYPY = {1: "B", 2: "c", 3: "H", 4: "I", 5: "II", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I", 16: "Q", 17: "q", 18: "Q"}
GEO = (33550, 33922, 34264, 34735)
PODEJRZANE = (-9999, -99999, -32768, -32767)


def strony(plik, tylko_pierwsza=False):
    """[{znacznik: krotka wartości}] dla każdej strony TIFF."""
    rozmiar = plik.stat().st_size
    with open(plik, "rb") as f:
        b = f.read(16)
        if b[:4] not in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+"):
            return []
        e, duzy = "<" if b[:2] == b"II" else ">", b"+" in b[:4]
        dalej = struct.unpack_from(e + ("Q" if duzy else "I"), b, 8 if duzy else 4)[0]
        wynik, byly = [], set()
        while dalej and dalej not in byly:
            byly.add(dalej)
            f.seek(dalej)
            ile = struct.unpack(e + ("Q" if duzy else "H"), f.read(8 if duzy else 2))[0]
            dl = 20 if duzy else 12
            tab = f.read(ile * dl)
            dalej = struct.unpack(e + ("Q" if duzy else "I"), f.read(8 if duzy else 4))[0]
            zn = {}
            for i in range(ile):
                nr, typ, n = struct.unpack_from(e + ("HHQ" if duzy else "HHI"), tab, i * dl)
                if typ not in TYPY:
                    continue
                form = f"{n}s" if typ == 2 else TYPY[typ] * n if len(TYPY[typ]) > 1 else f"{n}{TYPY[typ]}"
                if n * 8 > rozmiar * 2:  # niemożliwa liczba wartości
                    raise struct.error("uszkodzony katalog")
                bajty = struct.calcsize(e + form)
                miejsce = tab[i * dl + dl - (8 if duzy else 4):i * dl + dl]
                if bajty > len(miejsce):
                    f.seek(struct.unpack(e + ("Q" if duzy else "I"), miejsce)[0])
                    miejsce = f.read(bajty)
                zn[nr] = struct.unpack_from(e + form, miejsce)
            wynik.append(zn)
            if tylko_pierwsza:
                break
    return wynik


def rozpoznaj(plik):
    try:
        s = strony(plik, True)
    except (struct.error, OSError, MemoryError):
        return None
    return "GeoTIFF" if s and any(k in s[0] for k in GEO) else None


def wazne_piksele(a, brak):
    """Maska wartości skończonych i różnych od „brak danych”; porównanie w typie pikseli, bo float32 zaokrągla."""
    ok = np.isfinite(a)
    if brak is None or brak != brak:
        return ok
    if a.dtype.kind in "iu" and not (float(brak).is_integer() and np.iinfo(a.dtype).min <= brak <= np.iinfo(a.dtype).max):
        return ok  # takiej wartości nie da się zapisać w tym typie
    return ok & (a != a.dtype.type(brak))


def geoklucze(zn):
    """{klucz: wartość} tylko dla wartości zapisanych wprost."""
    d = zn.get(34735, ())
    return {d[i]: d[i + 3] for i in range(4, len(d) - 3, 4) if d[i + 1] == 0}


def _bloki(zn, rozmiar):
    """(liczba bloków, puste, wychodzące poza koniec pliku)."""
    od, ile = zn.get(324) or zn.get(273) or (), zn.get(325) or zn.get(279) or ()
    return len(od), sum(1 for a, b in zip(od, ile) if not a or not b), sum(1 for a, b in zip(od, ile) if a + b > rozmiar)


def odczytaj(plik, opcje):
    z = ZbiorGeo("rasterio", f"{rasterio.__version__} (GDAL {rasterio.__gdal_version__})")
    urwany_spis = ""
    try:
        s = strony(plik)
    except (struct.error, OSError):
        s, urwany_spis = strony(plik, True), "urwany w katalogu stron TIFF"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", NotGeoreferencedWarning)  # brak położenia zgłasza _czytaj
            d = rasterio.open(plik, driver="GTiff")
        with d:
            return _czytaj(z, d, plik, s, urwany_spis, opcje)
    except (RasterioError, RasterioIOError) as e:
        raise BladCzytnika(f"nie udało się odczytać GeoTIFF: {e}") from e


def _czytaj(z, d, plik, s, niepelny, opcje):
    zn = s[0]
    if len(zn.get(258, (1,))) != d.count:  # TIFF 6.0: jedna liczba bitów na każde pasmo
        raise BladCzytnika("plik GeoTIFF jest uszkodzony: liczba pasm nie zgadza się z opisem pikseli")
    kl = geoklucze(zn)
    u = uklady.z_geokluczy(kl)
    if u.poziomy is None and d.crs and (d.crs.is_projected or d.crs.is_geographic):  # układ opisany parametrami; lokalny dopisuje sama biblioteka
        w = uklady.z_wkt(d.crs.to_wkt())
        u = w if u.pionowy is None else uklady.Uklad(w.poziomy, u.pionowy, True, w.zapis, u.uwaga, u.zla_jednostka)
    u = uklady.uzupelnij(z, u, opcje.uklad)
    r = Obiekt("raster", "RASTER", "raster", u.opis, wlasciwosci={
        "szerokość_px": d.width, "wysokość_px": d.height, "pasma": d.count, "kompresja": d.compression.value if d.compression else "brak",
        "piksel": {1: "powierzchnia", 2: "punkt"}.get(kl.get(1025), "nie podano"), "opisy": {k: v for k, v in d.tags().items() if k != "AREA_OR_POINT"}})
    z.obiekty.append(r)
    polozony = 34264 in zn or (33550 in zn and 33922 in zn)
    osie = "EN"  # GeoTIFF: X rastra = wschód
    if polozony:
        t = d.transform
        r.geometria = {"osie": uklady.slownie(osie), "przekształcenie": list(t)[:6],
                       "rozmiar_piksela": [float(np.hypot(t.a, t.d)), float(np.hypot(t.b, t.e))],
                       "narożniki": [list(t @ p) for p in ((0, 0), (d.width, 0), (d.width, d.height), (0, d.height))]}
        rogi = np.array(r.geometria["narożniki"])
        _, poza, odw, _ = uklady.ustal_osie(u, rogi, osie)
        if poza.any():
            r.status = NIEPEWNY
            z.zglos("niepewny", uklady.powod_poza(u, bool(odw[poza].all()), rogi[poza], osie) + " (narożniki rastra)", r)
        if opcje.cel is not None:
            p = uklady.przelicznik(z, u, osie, rogi, opcje.cel) if not poza.any() else None
            if p:
                r.geometria["narożniki_przeliczone"] = {"osie": uklady.slownie(p.wy), "punkty": p(rogi).tolist()}
            z.zglos("informacja" if p else "niepewny", "dla rastra przelicza się tylko narożniki; obrazu nie przekształcono" if p else "narożników rastra nie przeliczono", r)
    else:
        r.status = CZESCIOWY
        z.zglos("częściowy", "raster nie ma zapisanego położenia (brak przekształcenia; ewentualnych punktów dostosowania program nie używa)", r)
    if 34735 in zn and 1025 not in kl:
        z.zglos("informacja", "nie podano, czy wartość dotyczy powierzchni czy środka piksela", r)
    ile_blokow, puste, poza_plikiem = _bloki(zn, plik.stat().st_size)
    r.wlasciwosci["bloki_danych"] = ile_blokow
    bh, bw = d.block_shapes[0]
    if ile_blokow != -(-d.height // bh) * -(-d.width // bw) * (d.count if zn.get(284, (1,))[0] == 2 else 1):
        raise BladCzytnika("plik GeoTIFF jest uszkodzony: liczba bloków danych nie zgadza się z rozmiarem rastra")
    zmyslone = puste and any(x is None for x in d.nodatavals)
    if puste:
        z.zglos("niepewny" if zmyslone else "informacja", f"bloki bez danych w pliku: {puste} z {ile_blokow}; " + (
            "plik nie podaje wartości braku danych, więc biblioteka wstawiła zera, których w pliku nie ma; weszły do statystyki" if zmyslone else "to brak danych"), r)
        r.status = NIEPEWNY if zmyslone and r.status != CZESCIOWY else r.status
    if poza_plikiem:
        niepelny = niepelny or f"urwany: {poza_plikiem} z {ile_blokow} bloków danych leży poza końcem pliku"
        z.zglos("nieodczytany", niepelny, r)
    if niepelny.startswith("urwany w katalogu"):
        z.zglos("nieodczytany", niepelny, r)
    zapisany_brak = b"".join(zn.get(42113, ())).decode("ascii", "replace").strip("\0 ") if 42113 in zn else None
    if zapisany_brak and d.nodata is None:
        z.zglos("niepewny", f"wartości braku danych „{zapisany_brak}” nie da się zastosować do tego typu pikseli", r)
    spis = {}
    for i in d.indexes:
        o = _pasmo(z, d, i, u, zmyslone)
        z.obiekty.append(o)
        spis[f"piksele pasma {i}"] = (zn[256][0] * zn[257][0], o.wlasciwosci["odczytane_piksele"])
    spis["pasma"] = (zn.get(277, (1,))[0], d.count)
    maska = False
    for nr, x in enumerate(s[1:], 2):
        podtyp = x.get(254, (0,))[0]
        if podtyp & 1:
            z.zglos("informacja", f"strona {nr}: pomniejszony podgląd, nie wczytano", typ="STRONA")
        elif podtyp & 4:
            maska = True
            z.zglos("niepewny", f"strona {nr}: maska pikseli, nie wczytano; zasłonięte piksele weszły do statystyki pasm", r)
            r.status = NIEPEWNY if r.status != CZESCIOWY else r.status
        else:
            z.obiekty.append(Obiekt(f"strona {nr}", "STRONA", "raster", "", NIEODCZYTANY))
            z.zglos("nieodczytany", "kolejny obraz w tym samym pliku; program czyta tylko pierwszy", z.obiekty[-1])
    wys = d.count == 1 and d.dtypes[0] not in ("uint8", "complex64", "complex128")
    uklady.zglos_uklad(z, u, wys)
    z.jednostki = uklady.jednostki(u)
    z.uklady.append(uklady.wpis(u, osie, d.width * d.height))
    brak = "raster nie ma położenia" if not polozony else "raster ma więcej niż jedno pasmo lub jest obrazem, więc nie jest modelem wysokości" if not wys else ""
    if not brak and (maska or zmyslone or niepelny):
        brak = "raster ma maskę pikseli, której program nie stosuje" if maska else niepelny and f"raster jest {niepelny}" or "raster ma bloki bez danych i nie podaje wartości braku danych"
    if not brak and any(o.typ == "PASMO" and o.status == CZESCIOWY for o in z.obiekty):
        brak = "części rastra nie udało się odczytać"
    if not brak and (d.units[0] or "m").strip().lower() not in ("m", "metre", "metres", "meter", "meters", "metr", "metry"):
        brak = f"wysokości rastra są w jednostce „{d.units[0]}”, nie w metrach"
    return Odczyt(z, spis, niepelny, Powierzchnia(u, osie, raster={
        "plik": plik, "w": d.width, "h": d.height, "transform": d.transform}, opis=f"raster {d.width} × {d.height}, pasmo 1", brak=brak))


def _pasmo(z, d, i, u, zmyslone):
    o = Obiekt(f"pasmo {i}", "PASMO", "raster", u.opis, rodzic="raster", tekst=d.descriptions[i - 1])
    ile = wazne = bledy = 0
    suma, lo, hi, podejrzane = 0.0, None, None, 0
    brak = d.nodatavals[i - 1]
    for _, okno in d.block_windows(i):
        try:
            a = d.read(i, window=okno)
        except RasterioError:
            bledy += 1
            continue
        ile += a.size
        if np.iscomplexobj(a):
            continue
        v = a[wazne_piksele(a, brak)]
        if v.size:
            wazne += v.size
            suma += float(v.sum(dtype=float))
            lo, hi = v.min() if lo is None else min(lo, v.min()), v.max() if hi is None else max(hi, v.max())
            podejrzane += int(np.isin(v, PODEJRZANE).sum()) if v.dtype.kind in "if" else 0
    o.wlasciwosci = {"typ_danych": d.dtypes[i - 1], "brak_danych": brak, "odczytane_piksele": ile, "ważne_piksele": wazne, "bez_wartości": ile - wazne,
                     "min": None if lo is None else lo.item(), "max": None if hi is None else hi.item(), "średnia": suma / wazne if wazne else None,
                     "jednostka": d.units[i - 1], "mnożnik": d.scales[i - 1], "przesunięcie": d.offsets[i - 1]}
    if zmyslone:
        o.status = NIEPEWNY
        z.zglos("niepewny", "statystyka obejmuje zera wstawione przez bibliotekę w miejsce bloków, których nie ma w pliku", o)
    if bledy:
        o.status = CZESCIOWY
        z.zglos("nieodczytany", f"nie udało się odczytać bloków: {bledy}", o, ile=bledy)
    if (d.scales[i - 1], d.offsets[i - 1]) != (1.0, 0.0):
        z.zglos("ostrzeżenie", "pasmo ma mnożnik lub przesunięcie; podane min, max i średnia są wartościami surowymi", o)
    if brak is None:
        z.zglos("informacja", "plik nie podaje wartości oznaczającej brak danych", o)
    if podejrzane:
        o.status = NIEPEWNY if o.status != CZESCIOWY else o.status
        z.zglos("niepewny", f"piksele o wartości typowej dla braku danych (np. -9999), nieoznaczonej w pliku: {podejrzane}; weszły do min i średniej", o)
    if wazne == 0 and not bledy:
        z.zglos("ostrzeżenie", "pasmo nie ma ani jednej ważnej wartości", o)
    return o
