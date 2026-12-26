"""Chmura punktów LAS: jeden obiekt na chmurę i po jednym na klasę. Liczby klas sprawdza drugi odczyt, wprost z bajtów.

Budowa pliku: ASPRS LAS 1.4-R15 (nagłówek, formaty punktu 0–10, klasy)."""
import collections
import struct

import laspy
import numpy as np

from geo import uklady
from geo.model import Odczyt, Powierzchnia, ZbiorGeo
from rdzen.model import NIEPEWNY, Obiekt
from rdzen.narzedzia import BladCzytnika

PORCJA = 1_000_000
KLASY = {0: "utworzone, nieklasyfikowane", 1: "nieklasyfikowane", 2: "grunt", 3: "niska roślinność", 4: "średnia roślinność",
         5: "wysoka roślinność", 6: "budynki", 7: "szum niski", 9: "woda"}
KLASY_14 = {10: "tory kolejowe", 11: "nawierzchnia drogi", 13: "przewód odgromowy", 14: "przewód", 15: "słup linii", 16: "osprzęt linii",
            17: "pomost mostu", 18: "szum wysoki", 19: "konstrukcja nadziemna", 20: "grunt pomijany", 21: "śnieg", 22: "obiekt czasowy"}


def naglowek(plik):
    """Najważniejsze pola nagłówka wprost z bajtów."""
    rozmiar = plik.stat().st_size
    with open(plik, "rb") as f:
        b = f.read(375)
    if len(b) < 227:
        raise BladCzytnika("plik LAS jest urwany w nagłówku")
    n = {"wersja": f"{b[24]}.{b[25]}", "rozmiar": rozmiar, "format": b[104] & 0x3F, "spakowany": bool(b[104] & 0xC0)}
    n["punkty_od"], n["ile_vlr"] = struct.unpack_from("<II", b, 96)
    n["rekord"], n["ile"] = struct.unpack_from("<HI", b, 105)
    n["krotkie_ile"] = n["ile"]
    n["zakres"] = struct.unpack_from("<6d", b, 179)  # max x, min x, max y, min y, max z, min z
    koniec = rozmiar
    if b[25] >= 3 and len(b) >= 235:
        fala = struct.unpack_from("<Q", b, 227)[0]
        koniec = min(koniec, fala) if fala > n["punkty_od"] else koniec
    if b[25] >= 4:
        if len(b) < 375:
            raise BladCzytnika("plik LAS jest urwany w nagłówku")
        evlr, ile = struct.unpack_from("<QI", b, 235)
        n["ile"] = struct.unpack_from("<Q", b, 247)[0]
        n["ile_evlr"] = ile
        koniec = min(koniec, evlr) if ile and evlr > n["punkty_od"] else koniec
    n["miejsca"] = max(0, koniec - n["punkty_od"]) // n["rekord"] if n["rekord"] else 0
    return n


def rozpoznaj(plik):
    with open(plik, "rb") as f:
        b = f.read(227)
    if b[:4] != b"LASF" or len(b) < 105 or b[24] != 1:
        return None
    return "LAZ" if b[104] & 0xC0 else "LAS"


def _klasy_z_bajtow(plik, n):
    """Drugi, niezależny spis: liczba punktów każdej klasy."""
    w = collections.Counter()
    zostalo = min(n["ile"], n["miejsca"])
    poz, maska = (16, 255) if n["format"] >= 6 else (15, 31)
    with open(plik, "rb") as f:
        f.seek(n["punkty_od"])
        while zostalo:
            ile = min(PORCJA, zostalo)
            b = np.frombuffer(f.read(ile * n["rekord"]), np.uint8).reshape(-1, n["rekord"])
            for k, v in enumerate(np.bincount(b[:, poz] & maska, minlength=256)):
                w[k] += int(v)
            zostalo -= ile
    return w


def _uklad(z, h):
    """Układ z VLR: WKT albo klucze GeoTIFF; sprzeczność obu zapisów zgłasza."""
    vlr = list(h.vlrs) + list(h.evlrs or [])
    wkt, klucze = uklady.Uklad(), uklady.Uklad()
    for v in vlr:
        if v.user_id.strip("\0 ") != "LASF_Projection":
            continue
        if v.record_id == 2112 and v.string.strip("\0 "):
            wkt = uklady.z_wkt(v.string.strip("\0 "))
        elif v.record_id == 34735:
            klucze = uklady.z_geokluczy({k.id: k.value_offset for k in v.geo_keys if k.tiff_tag_location == 0})
    if wkt.poziomy is not None and klucze.poziomy is not None and not uklady.ten_sam(wkt.poziomy, klucze.poziomy):
        z.zglos("różnica", f"dwa zapisy układu w pliku: WKT {wkt.opis}, klucze {klucze.opis}; użyto WKT", typ="UKŁAD")
    return wkt if wkt.zapis else klucze


def odczytaj(plik, opcje):
    n = naglowek(plik)
    if n["spakowany"] and not laspy.LazBackend.detect_available():
        raise BladCzytnika("plik LAZ jest spakowany, a program nie ma dekodera (lazrs lub laszip). Rozpakuj go do LAS, np. programem laszip")
    # Rekord VLR ma co najmniej 54 bajty, EVLR 60; uszkodzony licznik zawiesiłby odczyt na długo
    if (not n["rekord"] or n["punkty_od"] > n["rozmiar"] or 227 + 54 * n["ile_vlr"] > n["punkty_od"]
            or 60 * n.get("ile_evlr", 0) > n["rozmiar"]):
        raise BladCzytnika("plik LAS jest uszkodzony albo urwany przed danymi punktów")
    z = ZbiorGeo("laspy", laspy.__version__)
    try:
        with open(plik, "rb") as f, laspy.open(f, closefd=False) as r:
            return _czytaj(z, r, plik, n, opcje)
    except (laspy.errors.LaspyException, struct.error, ValueError, EOFError, OSError) as e:
        raise BladCzytnika(f"nie udało się odczytać LAS: {type(e).__name__}: {e}") from e


def _czytaj(z, r, plik, n, opcje):
    h = r.header
    u = uklady.uzupelnij(z, _uklad(z, h), opcje.uklad)
    klasy = {}   # kod -> [ile, min xyz, max xyz]
    flagi, zwroty, teren, ile = collections.Counter(), collections.Counter(), [], 0
    wszystkie = n["ile"] if n["spakowany"] else min(n["ile"], n["miejsca"])
    while ile < wszystkie:
        c = r.read_points(min(PORCJA, wszystkie - ile))
        if not len(c):
            break
        ile += len(c)
        p = np.column_stack([np.asarray(c.x), np.asarray(c.y), np.asarray(c.z)])
        kl = np.asarray(c.classification)
        for k in np.unique(kl):
            m = p[kl == k]
            s = klasy.setdefault(int(k), [0, m.min(0), m.max(0)])
            s[:] = s[0] + len(m), np.minimum(s[1], m.min(0)), np.maximum(s[2], m.max(0))
        for f in ("synthetic", "withheld") + (("overlap",) if n["format"] >= 6 else ()):
            flagi[f] += int(np.count_nonzero(np.asarray(getattr(c, f))))
        for k, v in enumerate(np.bincount(np.asarray(c.return_number), minlength=1)):
            zwroty[k] += int(v)
        if opcje.teren:
            m = np.isin(kl, opcje.klasy or [2]) & ~np.asarray(c.withheld).astype(bool)
            teren.append(p[m])
            if sum(map(len, teren)) > 20_000_000:
                raise BladCzytnika("chmura ma ponad 20 mln punktów terenu; rozrzedź ją przed liczeniem mas")
    ch = Obiekt("chmura", "CHMURA PUNKTÓW", "chmura punktów", u.opis, wlasciwosci={
        "wersja_LAS": n["wersja"], "format_punktu": n["format"], "punkty": ile, "punkty_według_nagłówka": n["ile"],
        "skala_zapisu": list(map(float, h.scales)), "przesunięcie": list(map(float, h.offsets)),
        "system": h.system_identifier.strip("\0 ") if isinstance(h.system_identifier, str) else "", "program": str(h.generating_software).strip("\0 "),
        "data": h.creation_date, "punkty_wg_numeru_odbicia": {str(k): v for k, v in sorted(zwroty.items()) if v},
        "oznaczone": {{"synthetic": "syntetyczne", "withheld": "wycofane", "overlap": "pokrycie pasów"}[k]: v for k, v in flagi.items()},
        "wymiary_punktu": list(h.point_format.dimension_names)})
    z.obiekty.append(ch)
    osie = "EN"  # LAS: X = wschód, Y = północ
    if klasy:
        lo, hi = np.min([s[1] for s in klasy.values()], 0), np.max([s[2] for s in klasy.values()], 0)
        ch.geometria = _zakres(lo, hi, osie)
        zap = np.array(n["zakres"]).reshape(3, 2)
        if np.abs(zap - np.column_stack((hi, lo))).max() > 1.01 * max(h.scales):
            ch.geometria["zakres_z_nagłówka"] = {"min": zap[:, 1].tolist(), "max": zap[:, 0].tolist()}
            z.zglos("różnica", "zakres współrzędnych w nagłówku nie zgadza się z punktami; podano oba", ch)
        rogi = np.array([[a, b] for a in (lo[0], hi[0]) for b in (lo[1], hi[1])])
        _, poza, odw, _ = uklady.ustal_osie(u, rogi, osie)
        if poza.any():
            ch.status = NIEPEWNY
            z.zglos("niepewny", uklady.powod_poza(u, bool(odw[poza].all()), rogi[poza], osie) + " (narożniki chmury)", ch)
        if opcje.cel is not None:
            t = uklady.przelicznik(z, u, osie, rogi, opcje.cel) if not poza.any() else None
            if t:
                q = t(rogi)
                ch.geometria["narożniki_przeliczone"] = {"osie": uklady.slownie(t.wy), "punkty": q.tolist()}
            z.zglos("informacja" if t else "niepewny", "dla chmury przelicza się tylko narożniki zakresu, nie każdy punkt" if t else "zakresu chmury nie przeliczono", ch)
    else:
        z.zglos("ostrzeżenie", "chmura nie ma żadnego punktu", ch)
    nowe = n["format"] >= 6
    for k, (m, lo, hi) in sorted(klasy.items()):
        op = KLASY.get(k) or (KLASY_14.get(k) if nowe else {8: "punkty kluczowe", 12: "pokrycie pasów"}.get(k))
        op = op or ("zdefiniowana przez użytkownika" if nowe and k >= 64 else "zarezerwowana, znaczenia nie określa norma")
        z.obiekty.append(Obiekt(f"klasa {k}", "KLASA", "chmura punktów", u.opis, tekst=op, rodzic="chmura",
                                wlasciwosci={"klasa": k, "punkty": m}, geometria=_zakres(lo, hi, osie)))
    if not klasy or set(klasy) <= {0, 1}:
        z.zglos("informacja", "chmura nie jest sklasyfikowana: grunt nie jest oddzielony od roślinności i budynków", ch)
    if n["krotkie_ile"] not in (0, n["ile"]):
        z.zglos("różnica", f"nagłówek podaje dwie liczby punktów: {n['krotkie_ile']} i {n['ile']}", ch)
    if n["miejsca"] > n["ile"]:
        z.zglos("niepewny", f"za zadeklarowanymi punktami jest w pliku miejsce na {n['miejsca'] - n['ile']} kolejnych; nie odczytano ich", ch)
    if n["format"] in (4, 5, 9, 10):
        z.zglos("nieodczytany", "pełnego przebiegu fali (waveform) program nie czyta", ch)
    for v in list(h.vlrs) + list(h.evlrs or []):
        if v.user_id.strip("\0 ") != "LASF_Projection":
            z.zglos("informacja", f"dodatkowy rekord w pliku: {v.user_id.strip(chr(0))} {v.record_id} {v.description.strip(chr(0))}".strip(), typ="VLR")
    uklady.zglos_uklad(z, u, True)
    z.jednostki = uklady.jednostki(u)
    z.uklady.append(uklady.wpis(u, osie, ile))
    niepelny = ""
    if n["spakowany"]:
        spis = {"punkty": (n["ile"], ile)}
        z.zglos("informacja", "liczby klas w LAZ nie sprawdzono drugim odczytem, bo plik jest spakowany", ch)
    else:
        kb = _klasy_z_bajtow(plik, n)
        spis = {"punkty": (n["ile"], ile), **{f"punkty klasy {k}": (kb[k], klasy.get(k, [0])[0]) for k in sorted(set(+kb) | set(klasy))}}
        for k in sorted(set(+kb) | set(klasy)):
            if kb[k] < klasy.get(k, [0])[0]:
                z.zglos("różnica", f"klasa {k}: drugi odczyt widzi {kb[k]} punktów, a pierwszy {klasy[k][0]}", ch)
        if n["miejsca"] < n["ile"]:
            niepelny = f"urwany: nagłówek podaje {n['ile']} punktów, a w pliku mieści się {n['miejsca']}"
    if ile < n["ile"]:
        niepelny = niepelny or f"odczytano {ile} z {n['ile']} punktów"
        ch.status = NIEPEWNY
        z.zglos("nieodczytany", niepelny, ch, ile=n["ile"] - ile)
    pkt = np.vstack(teren) if teren else np.empty((0, 3))
    kl = opcje.klasy or [2]
    return Odczyt(z, spis, niepelny, Powierzchnia(u, osie, pkt, opis=f"{len(pkt)} punktów klas {', '.join(map(str, kl))}, bez wycofanych",
                  brak="" if len(pkt) else f"chmura nie ma punktów klas terenu ({', '.join(map(str, kl))}); klasy można podać opcją --klasy-terenu"))


def _zakres(lo, hi, osie):
    return {"osie": uklady.slownie(osie), "min": lo[:2].tolist(), "max": hi[:2].tolist(), "wysokość_min": float(lo[2]), "wysokość_max": float(hi[2])}
