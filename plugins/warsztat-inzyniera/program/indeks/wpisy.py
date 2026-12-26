"""Wynik odczytu -> wpisy do wyszukiwania: (adres, adresy części, typ, miejsce, status, ukryty, tekst). Także postać tekstu do porównań."""
import datetime
import re
import unicodedata
from decimal import Decimal

from rdzen.model import Obiekt

CZESC = "\x1f"  # rozdziela części wpisu, więc fraza nigdy nie łączy dwóch komórek
# Nazwy stylów i uchwyty, które ma każdy obiekt rysunku; szuka się ich przez `pytaj`.
POMIN_CAD = {"linetype", "styl", "style", "style_name", "dimstyle", "geometry", "blok_graficzny", "uid", "rodzaj", "granice", "plot_style_name", "table_style_id"}
ZAMIEN = {**dict.fromkeys("‐‑‒–—―−", "-"), **dict.fromkeys("„”“‟«»", '"'), **dict.fromkeys("‘’‚′", "'"), "×": "x", "ł": "l", "Ł": "l", "đ": "d", "ø": "o", "Ø": "o", "⌀": "o", "∅": "o"}
# Pola własne modułów, które powtarzają adresy i nazwy innych obiektów albo są określeniami programu, a nie treścią pliku
POMIN_POLA = {"struktura", "rekord", "typ_elementu", "miejsce_z", "z_typu", "rodzaj"}
LIGATURY = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}  # częste w PDF


class _Tablica(dict):
    """Znak -> jeden znak bez ogonków i małą literą. Zawsze jeden za jeden, więc miejsce w tekście się nie przesuwa."""

    def __init__(self, ogonki):
        self.ogonki = ogonki

    def __missing__(self, kod):
        z = chr(kod)
        if self.ogonki:
            w = z.lower()
        else:
            w = ZAMIEN.get(z) or unicodedata.normalize("NFKD", z)[0].lower()
            w = ZAMIEN.get(w, w)
            if len(unicodedata.normalize("NFKC", z)) != 1:  # „½” to nie „1”
                w = z.lower()
        w = w if len(w) == 1 else z
        self[kod] = w
        return w


_BEZ, _Z = _Tablica(False), _Tablica(True)
_USUN = {**dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff\0" + CZESC)), **str.maketrans(LIGATURY)}


def czysty(t):
    """Jeden odstęp zamiast białych znaków, bez znaków niewidocznych, litery złożone."""
    return " ".join(unicodedata.normalize("NFC", t).translate(_USUN).split())


def bez_ogonkow(t):
    return t.translate(_BEZ)


def male(t):
    return t.translate(_Z)


def _wartosci(v, liczby, klucze=False, pomin=()):
    if isinstance(v, dict):
        for k, x in v.items():
            if k in pomin or k.endswith("_handle") and pomin:
                continue
            if klucze:
                yield str(k)
            yield from _wartosci(x, liczby, k == "atrybuty", pomin)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _wartosci(x, liczby, False, pomin)
    elif isinstance(v, str) or liczby and isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        yield str(v)
    elif isinstance(v, (datetime.date, datetime.time)):  # tak samo zapisane jest w dane.json
        yield v.isoformat()


def _sprzed_zmian(o):
    """Tekst przed śledzonymi zmianami: w Wordzie go widać, a pole tekst pokazuje tylko stan po ich przyjęciu."""
    if not o.tekst_surowy or not (o.tekst or "").strip():  # treść w całości usuniętą ma osobny obiekt zmiany
        return []
    t = re.sub(r"\[-(.*?)-\]", r"\1", re.sub(r"\[\+.*?\+\]", "", o.tekst_surowy, flags=re.S), flags=re.S)
    return [f"[przed zmianami] {t}"] if t.strip() and t != o.tekst else []


def _napis(x):
    return "" if x is None else ("PRAWDA" if x else "FAŁSZ") if isinstance(x, bool) else str(x)


def _obiekt(o, modul):
    """(adresy części albo None, części)."""
    w, t = o.wlasciwosci, o.tekst
    if modul == "biuro":
        if "komórki" in w:
            ark, _, nr = o.uchwyt.rpartition("!")
            pary = [(k, _napis(x)) for k, x in w["komórki"].items()] + [(k, x) for k, x in w.get("formuły", {}).items() if not x.startswith("jak ")]
            return [f"{ark}!{k}{nr}" for k, _ in pary], [x for _, x in pary]
        if o.typ == "Wiersze":
            od = int(o.uchwyt[3:].split("–")[0])
            linie = t.split("\n")
            return [f"w. {od + i}" for i in range(len(linie))], linie
        pomin = {"wartość", "format", "format_kolumny", "liczba", "rozdział", "scalenie", "scalenia", "niewidoczny", "zmiana", "NIEZATWIERDZONA ZMIANA", "znak końca akapitu", "data", "komórek z treścią", "poziom",
                 "poziom listy", "wiersz w śledzonych zmianach"}
        return None, [t or "", *_sprzed_zmian(o), *_wartosci({k: v for k, v in w.items() if k not in pomin}, False)]
    cad = modul == "cad"
    pomin = POMIN_CAD if cad else ()
    cz = [t or "", *_wartosci(w, not cad and modul != "geo", modul == "bim", pomin), *_wartosci(o.geometria, False, False, pomin)]
    if o.surowe and not cad:
        cz += _wartosci(o.surowe, False)
    # Pola dodane przez moduł, np. materiały i klasyfikacje IFC, plan harmonogramu
    cz += _wartosci({k: v for k, v in vars(o).items() if k not in Obiekt.__dataclass_fields__ and k not in POMIN_POLA}, False, False, POMIN_POLA)
    return None, cz


def z_wyniku(wynik):
    """Wpisy z obiektów, z pozostałych list modułu i po jednym na każdą warstwę, styl, arkusz i miejsce."""
    from rdzen.model import STRUKTURA
    z, modul = wynik.dane, wynik.MODUL
    znane = {}

    def wpis(adres, adresy, typ, miejsce, status, ukryty, czesci):
        if adresy is None:
            czesci = list(dict.fromkeys(c for c in map(czysty, czesci) if c))
        else:
            pary = [(a, c) for a, c in zip(adresy, map(czysty, czesci), strict=True) if c]
            adresy, czesci = [a for a, _ in pary], [c for _, c in pary]
        if czesci:
            if modul != "biuro":  # tylko tam inne listy powtarzają obiekty
                znane.setdefault(adres, set()).update(czesci)
            yield adres, CZESC.join(adresy) if adresy else None, typ, miejsce, status, int(ukryty), CZESC.join(czesci)
    grupy = {}
    for o in z.obiekty:
        if o.status == STRUKTURA:
            continue
        adresy, czesci = _obiekt(o, modul)
        yield from wpis(o.uchwyt, adresy, o.typ, str(o.miejsce), o.status, o.ukryty, czesci)
        for nazwa, v in ((wynik.GRUPA, o.warstwa), (wynik.MIEJSCE, o.miejsce)):
            if v and not (modul == "biuro" and nazwa == wynik.MIEJSCE):
                grupy.setdefault((nazwa, str(v)), o.status)
    for lista, v in vars(z).items():
        if lista in ("obiekty", "problemy") or lista[0] == "_" or not isinstance(v, (list, dict)):
            continue
        for i, x in enumerate(v if isinstance(v, list) else [v], 1):
            cz = list(_wartosci(vars(x) if hasattr(x, "__dataclass_fields__") else x, False, False, POMIN_CAD if modul == "cad" else ()))
            u = str(x["uchwyt"]) if isinstance(x, dict) and x.get("uchwyt") else ""
            yield from wpis(u or (f"{lista}[{i}]" if isinstance(v, list) else lista), None, f"lista {lista}", "", "", False,
                            [c for c in cz if czysty(c) not in znane.get(u, ()) and c != u])
            grupy.pop((wynik.GRUPA, x.get("nazwa")) if isinstance(x, dict) else None, None)
    for (nazwa, v), _ in grupy.items():
        yield from wpis(f"{nazwa}: {v}", None, nazwa, "", "", False, [v])
