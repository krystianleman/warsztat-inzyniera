"""Punkty z plików tekstowych (TXT, CSV, XYZ). Znaczenie kolumn musi wynikać z nagłówka albo z opcji użytkownika."""
import collections
import re

import numpy as np

from geo import uklady
from geo.model import Odczyt, Powierzchnia, ZbiorGeo
from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, Obiekt
from rdzen.narzedzia import BladCzytnika

LIMIT_OBIEKTOW = 50_000  # większy plik to chmura: jeden obiekt z liczbami
LICZBA = re.compile(r"[+-]?\d+([.,]\d+)?([eE][+-]?\d+)?")
KOMENTARZ = ("#", "//", "*", "!", "%")
NAZWY = {**dict.fromkeys(("nr", "id", "numer", "punkt", "nazwa", "pkt", "point", "name", "nr_pkt", "nr pkt", "nr punktu"), "nr"),
         **dict.fromkeys(("n", "north", "northing", "północ", "polnoc"), "n"), **dict.fromkeys(("e", "east", "easting", "wschód", "wschod"), "e"),
         "x": "x", "y": "y", **dict.fromkeys(("h", "z", "rzędna", "rzedna", "wysokość", "wysokosc", "height", "elevation", "elev"), "h"),
         **dict.fromkeys(("lat", "latitude", "szerokość", "szerokosc", "szerokość geograficzna", "szerokosc geograficzna"), "lat"),
         **dict.fromkeys(("lon", "long", "longitude", "długość", "dlugosc", "długość geograficzna", "dlugosc geograficzna"), "lon"),
         **dict.fromkeys(("kod", "code", "opis", "description"), "kod")}
PARY = (("n", "e"), ("lat", "lon"), ("x", "y"))
OPCJA = "--kolumny-punktow, np. nr,n,e,h,kod (n = północ, e = wschód, h = wysokość, - = pomiń)"
OBCE_JEDNOSTKI = re.compile(r"[\[(]\s*(mm|cm|dm|km|ft|us-?ft|in|cal|cale|stopy|feet|yd)\.?\s*[\])]", re.I)
BRAK_H = (-9999.0, -99999.0, -32768.0, 9999.0, 99999.0)


def liczba(t):
    t = t.strip()
    return float(t.replace(",", ".")) if LICZBA.fullmatch(t) else None


def podziel(linia, sep):
    return [x.strip().strip('"') for x in (linia.split(sep) if sep else linia.split())]


def _naglowek(linia, sep):
    """Znaczenie kolumn z nagłówka albo None. Nazwę nieznaną zostawia jako własną cechę."""
    pola = podziel(linia.lstrip("#/*!% "), sep)
    zn = [NAZWY.get(re.sub(r"\s*[\[(].*?[\])]", "", p).strip().lower(), "=" + p) for p in pola]
    if any(liczba(p) is not None for p in pola):
        return None
    for i, p in enumerate(pola):  # druga kolumna numeru lub kodu (np. „kod” i „opis”) i powtórzone nazwy nie mogą się nadpisać
        if zn[i][0] == "=" or (zn[i] in ("nr", "kod") and zn[i] in zn[:i]):
            zn[i] = "=" + (p or "kolumna")
            if zn[i] in zn[:i] or zn[i] in ("=nr", "=kod", "=kolumna"):
                zn[i] += f" {i + 1}"
    return zn if any(a in zn and b in zn for a, b in PARY) else None


def _dane(linie):
    """Numery i treść wierszy bez komentarzy i pustych."""
    return [(i, t) for i, t in enumerate(linie, 1) if t.strip() and not t.lstrip().startswith(KOMENTARZ)]


def _separatory(linie):
    """Separatory, przy których prawie każdy wiersz ma tyle samo pól, a co najmniej dwa z nich są liczbami."""
    for sep in (";", "\t", "|", ",", None):
        ile = collections.Counter()
        for t in linie:
            p = podziel(t, sep)
            if sep == "," and any(re.search(r"\d\s+[\d-]", x) for x in p):
                continue  # przecinek dziesiętny w pliku rozdzielonym spacjami
            if sum(liczba(x) is not None for x in p) >= 2:
                ile[len(p)] += 1
        if ile and ile.most_common(1)[0][1] >= 0.8 * len(linie):
            yield sep


def _wykryj(linie):
    """(separator, kolumny z nagłówka albo None, numer wiersza nagłówka)."""
    dane = _dane(linie)
    glowa = dane[0] if dane else (0, "")
    proba = [t for _, t in dane[1:200]] or [t for _, t in dane]
    for sep in _separatory(proba):
        kandydaci = [glowa] + [(i, t) for i, t in enumerate(linie[:glowa[0]], 1) if t.lstrip().startswith(KOMENTARZ)][::-1]
        for i, t in kandydaci:
            k = _naglowek(t, sep)
            if k:
                return sep, k, i
        return sep, None, 0
    return "", None, 0


def _tekst(surowe, kodowanie):
    if kodowanie:
        try:
            return surowe.decode(kodowanie), kodowanie
        except (LookupError, UnicodeDecodeError) as e:
            raise BladCzytnika(f"pliku nie da się odczytać w kodowaniu {kodowanie}") from e
    try:
        return surowe.decode("utf-8-sig"), ""
    except UnicodeDecodeError:
        return surowe.decode("cp1250", "replace"), "cp1250"


def _linie(t):
    return re.split(r"\r\n|\r|\n", t)


def rozpoznaj(plik):
    """Nagłówek z nazwami współrzędnych albo dwie kolumny z wielkościami typowymi dla polskich układów."""
    with open(plik, "rb") as f:
        surowe = f.read(65536)
    if b"\0" in surowe or surowe.lstrip(b"\xef\xbb\xbf \r\n\t")[:1] in (b"<", b"{", b"[", b"("):
        return None
    if len(surowe) == 65536:
        surowe = surowe[:surowe.rfind(b"\n") + 1]
    linie = _linie(_tekst(surowe, None)[0])
    sep, kol, nr = _wykryj(linie)
    if sep == "":
        return None
    if kol:  # samo x;y ma też zwykła tabela lub wykres
        opis = uklady.z_opisu("\n".join(t for t in linie if t.lstrip().startswith(KOMENTARZ)))
        if "lat" in kol and opis.poziomy is None and not re.search(r"(?<!\w)lat|geogr", linie[nr - 1], re.I):
            return None  # „długość” i „szerokość” to zwykle wymiary przedmiotu
        return "PUNKTY" if "x" not in kol or "h" in kol or "nr" in kol or opis.poziomy is not None else None
    wiersze = [podziel(t, sep) for _, t in _dane(linie)]
    ile = min(map(len, wiersze))

    def wspolrzedna(x):  # od 100 km do 9000 km, z ułamkiem
        v = liczba(x)
        return v is not None and 1e5 <= abs(v) < 9e6 and re.search(r"[.,]\d", x) is not None
    return "PUNKTY" if sum(all(wspolrzedna(w[i]) for w in wiersze) for i in range(ile)) == 2 else None


def kolumny_z_opcji(t):
    k = [x.strip().lower() for x in t.split(",")]
    zle = [x for x in k if x not in ("nr", "n", "e", "h", "kod", "lat", "lon", "-")]
    if zle or not any(a in k and b in k for a, b in PARY[:2]) or any(k.count(x) > 1 for x in k if x != "-"):
        raise BladCzytnika(f"niepoprawny opis kolumn „{t}”. Podaj {OPCJA}")
    return k


def odczytaj(plik, opcje):
    surowe = plik.read_bytes()
    tekst, kodowanie = _tekst(surowe, opcje.kodowanie)
    linie = _linie(tekst)
    z = ZbiorGeo("Warsztat inżyniera")
    if kodowanie == "cp1250" and not opcje.kodowanie:
        z.zglos("niepewny", "tekst nie jest w UTF-8; przyjęto cp1250, sprawdź polskie litery", typ="PLIK")
    sep, kol, nr_nag = _wykryj(linie)
    if opcje.kolumny:
        if any(a in ("n", "e", "h", "lat", "lon") and a != b for a, b in zip(kol or (), opcje.kolumny)):
            z.zglos("różnica", f"użytkownik podał inne znaczenie kolumn niż nagłówek pliku w w. {nr_nag}; użyto opisu użytkownika", typ="KOLUMNY")
        kol = opcje.kolumny
        z.zglos("informacja", f"znaczenie kolumn podał użytkownik: {','.join(kol)}", typ="KOLUMNY")
    if not kol:
        raise BladCzytnika(f"plik z punktami nie ma nagłówka, więc nie wiadomo, co znaczą kolumny. Podaj {OPCJA}")
    para = next(p for p in PARY if p[0] in kol and p[1] in kol)
    if len([p for p in PARY if p[0] in kol and p[1] in kol]) > 1 or any(kol.count(x) > 1 for x in (*para, "h")):
        raise BladCzytnika(f"nagłówek ma więcej niż jedną parę współrzędnych albo wysokość. Podaj {OPCJA}")
    ia, ib, ih = kol.index(para[0]), kol.index(para[1]), kol.index("h") if "h" in kol else None
    dane = [(i, t) for i, t in _dane(linie) if i != nr_nag]
    if sep == "," and all(re.fullmatch(r"[+-]?\d+", x) for _, t in dane[:200] for x in podziel(t, ",") if liczba(x) is not None):
        raise BladCzytnika("przecinek rozdziela pola, a może też być znakiem dziesiętnym; zapisz plik ze średnikami albo tabulatorami")
    if nr_nag:
        z.zglos("informacja", f"nagłówek kolumn w w. {nr_nag}: {linie[nr_nag - 1].strip()[:200]}", typ="KOLUMNY")

    pola = podziel(linie[nr_nag - 1].lstrip("#/*!% "), sep) if nr_nag else []
    obce = {k: m[1] for k in (ia, ib, ih) if k is not None and k < len(pola) and (m := OBCE_JEDNOSTKI.search(pola[k]))}
    if obce:
        z.zglos("niepewny", "jednostka w nagłówku inna niż metr: " + ", ".join(pola[k] for k in obce) + "; wartości zostawiono bez przeliczenia", typ="KOLUMNY")

    kom = [t.strip() for t in linie if t.lstrip().startswith(KOMENTARZ)]
    u = uklady.uzupelnij(z, uklady.z_opisu("\n".join([*kom, linie[nr_nag - 1] if nr_nag else ""])), opcje.uklad)
    if kom:
        z.zglos("informacja", "komentarze w pliku: " + " | ".join(kom)[:1000], typ="PLIK", ile=len(kom))

    wiersze, zle, znaki_dz = [], [], collections.Counter()
    for i, t in dane:
        p = podziel(t, sep)
        if len(p) > len(kol) and sep is None and kol[-1] == "kod":
            p = p[:len(kol) - 1] + [" ".join(p[len(kol) - 1:])]  # opis ze spacjami
        while len(p) > len(kol) and not p[-1]:  # separator na końcu wiersza
            p.pop()
        a, b = (liczba(p[k]) if k < len(p) else None for k in (ia, ib))
        th = p[ih] if ih is not None and ih < len(p) else ""
        h = liczba(th)
        if a is None or b is None or len(p) > len(kol) or (th and h is None):
            zle.append((i, t))
        else:
            wiersze.append((i, p, a, b, h))
            znaki_dz.update(x for x in (",", ".") for k in {ia, ib, ih} - {None} if k < len(p) and x in p[k])
    if not wiersze:
        raise BladCzytnika(f"żaden wiersz nie pasuje do opisu kolumn: {','.join(kol)}")
    if len(znaki_dz) == 2:
        z.zglos("niepewny", "w pliku są liczby z kropką i z przecinkiem; przecinek odczytano jako dziesiętny, a może oddzielać tysiące", typ="PLIK", ile=min(znaki_dz.values()))
    if not tekst.endswith(("\n", "\r")):
        def ksztalt(t):
            p = podziel(t, sep)
            return len(p), len(re.split("[.,]", p[-1])[-1]) if liczba(p[-1]) is not None and re.search("[.,]", p[-1]) else 0
        k = {ksztalt(t) for _, t in dane[:-1]}
        inny = len(k) == 1 and ksztalt(dane[-1][1]) not in k
        z.zglos("niepewny" if inny else "informacja", "ostatni wiersz nie ma znaku końca" + (" i jest krótszy lub inaczej zapisany niż pozostałe" if inny else "")
                + ": plik mógł zostać urwany", typ="WIERSZ" if inny else "PLIK", uchwyt=f"w. {dane[-1][0]}" if inny else "")
    xy = np.array([w[2:4] for w in wiersze], float)
    hs = np.array([np.nan if w[4] is None else w[4] for w in wiersze], float)

    zapisane = "" if para == ("x", "y") else "NE"
    osie, poza, odwrotne, uwaga = uklady.ustal_osie(u, xy, zapisane)
    uklady.zglos_uklad(z, u, ih is not None)
    if uwaga:
        z.zglos("informacja" if osie else "niepewny", uwaga + (" (kolumny nazywają się x i y)" if not zapisane else ""), typ="OSIE")
    z.jednostki = uklady.jednostki(u)
    z.uklady.append(uklady.wpis(u, osie, len(xy)))
    t = uklady.przelicznik(z, u, osie, xy[~poza], opcje.cel) if opcje.cel is not None and (~poza).any() else None
    prz = np.full_like(xy, np.nan)
    if t:
        prz[~poza] = t(xy[~poza])
    podejrzane = np.isin(hs, BRAK_H)
    niepelne = np.zeros(len(hs), bool)
    if sep is None and ih is not None:  # przy spacjach brak wysokości przesuwa kod na jej miejsce
        calkowite = np.array([ih < len(w[1]) and not re.search("[.,]", w[1][ih]) for w in wiersze])
        niepelne = calkowite & np.array([len(w[1]) < len(kol) for w in wiersze]) if not calkowite.all() else niepelne
    podejrzane |= niepelne
    if (hs == 0).any():
        z.zglos("niepewny", "wysokość dokładnie 0: może oznaczać brak pomiaru", typ="PUNKT", ile=int((hs == 0).sum()))

    if len(wiersze) <= LIMIT_OBIEKTOW:
        _obiekty(z, wiersze, kol, para, (ia, ib, ih), u, osie, poza, odwrotne, podejrzane, niepelne, prz if t else None)
    else:
        o = Obiekt("chmura", "CHMURA PUNKTÓW", "plik tekstowy", u.opis, geometria=zakres(xy, hs, osie), wlasciwosci={
            "punkty": len(xy), "bez_wysokości": int(np.isnan(hs).sum()), "poza_obszarem_układu": int(poza.sum())})
        z.obiekty.append(o)
        z.zglos("informacja", f"plik ma {len(xy)} punktów, więc opisano go jako jedną chmurę; punktów nie wypisano osobno", o)
        if poza.any() or podejrzane.any():
            o.status = NIEPEWNY
            z.zglos("niepewny", f"punkty poza obszarem układu: {int(poza.sum())}; z wysokością niepewną (typową dla braku danych albo z niepełnego wiersza): {int(podejrzane.sum())}", o)
        if t:
            o.geometria["zakres_przeliczony"] = zakres(prz[~poza], hs[~poza], t.wy)
            z.zglos("informacja", "dla chmury przeliczono tylko zakres, nie każdy punkt", o)
    for i, w in zle:
        z.obiekty.append(Obiekt(f"w. {i}", "WIERSZ", "", "", NIEODCZYTANY, tekst=w.strip()))
        z.zglos("nieodczytany", "wiersz nie pasuje do opisu kolumn", z.obiekty[-1])

    # Spis z surowych bajtów, bez dzielenia na pola
    znaki = tuple(k.encode() for k in KOMENTARZ)
    spis = sum(1 for w in surowe.removeprefix(b"\xef\xbb\xbf").splitlines() if w.strip() and not w.lstrip().startswith(znaki))
    if nr_nag and not linie[nr_nag - 1].lstrip().startswith(KOMENTARZ):
        spis -= 1
    ok = np.isfinite(hs) & ~podejrzane
    if opcje.teren and not ok.all():
        z.zglos("niepewny", "punkty bez wiarygodnej wysokości pominięto w powierzchni", typ="PUNKT", ile=int((~ok).sum()))
    teren = Powierzchnia(u, osie, np.column_stack((xy, hs))[ok], opis=f"{int(ok.sum())} punktów z pliku tekstowego, wszystkie kody",
                         brak="punkty nie mają wysokości" if not ok.any() else "współrzędne lub wysokości nie są w metrach" if obce else "")
    return Odczyt(z, {"wiersze danych": (spis, len(wiersze) + len(zle))}, teren=teren)


def zakres(xy, h, osie):
    ok = np.isfinite(h)
    return {"osie": uklady.slownie(osie), "min": xy.min(0).tolist(), "max": xy.max(0).tolist(),
            **({"wysokość_min": float(h[ok].min()), "wysokość_max": float(h[ok].max())} if ok.any() else {})}


def _obiekty(z, wiersze, kol, para, idx, u, osie, poza, odwrotne, podejrzane, niepelne, prz):
    ia, ib, ih = idx
    numery = collections.Counter(w[1][kol.index("nr")] for w in wiersze if "nr" in kol and kol.index("nr") < len(w[1]))
    for j, (i, p, a, b, h) in enumerate(wiersze):
        cechy = {(k[1:] if k[0] == "=" else k): v for k, v in zip(kol, p) if k not in (*para, "h", "-") and v}
        o = Obiekt(f"w. {i}", "PUNKT", cechy.get("kod", ""), u.opis, tekst=cechy.get("nr"), wlasciwosci=cechy,
                   geometria={"punkt": [a, b] + ([h] if h is not None else []), "osie": uklady.slownie(osie)})
        z.obiekty.append(o)
        if prz is not None and np.isfinite(prz[j]).all():
            o.geometria["przeliczone"] = prz[j].tolist() + ([h] if h is not None else [])
        if ih is not None and h is None:
            o.status = CZESCIOWY
            z.zglos("częściowy", "punkt bez wysokości", o)
        if poza[j]:
            o.status = NIEPEWNY
            z.zglos("niepewny", uklady.powod_poza(u, bool(odwrotne[j]), [[a, b]], osie), o)
        if podejrzane[j]:
            o.status = NIEPEWNY
            z.zglos("niepewny", "wiersz ma mniej pól niż kolumn, więc liczba odczytana jako wysokość może być kodem" if niepelne[j]
                    else f"wysokość {h:g} zwykle oznacza brak danych", o)
        if numery[cechy.get("nr")] > 1:
            z.zglos("niepewny", f"numer punktu {cechy['nr']} występuje więcej niż raz", o)
