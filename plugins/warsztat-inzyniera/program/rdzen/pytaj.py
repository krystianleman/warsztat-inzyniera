"""Wybiórcze czytanie wyniku: pytaj FOLDER co [filtry]. Zawsze podaje, ile jest wszystkich trafień."""
import argparse
import collections
import json
from pathlib import Path

from rdzen import SCHEMAT, rejestr
from rdzen.model import STRUKTURA

# Listy wspólne: nazwa pytania -> (lista w danych, warunek na obiekt albo None)
WSPOLNE = {"raport": ("problemy", None), "obiekty": ("obiekty", None),
           "teksty": ("obiekty", lambda o: o["tekst"] is not None)}
POLA = ("typ", "warstwa", "miejsce", "status", "kategoria", "nazwa")


def skrot(co, o):
    """Pola potrzebne do odpowiedzi; komplet daje --pelne."""
    wsp = {k: o[k] for k in ("uchwyt", "typ", "warstwa", "miejsce", "status")}
    if o["niewidoczny"]:
        wsp["niewidoczny"] = o["niewidoczny"]
    g = o["geometria"]
    if o["tekst"] is not None:
        wsp["tekst"] = o["tekst"]
    pkt = g.get("punkt") or g.get("punkt_tekstu")
    if co == "teksty" and pkt:
        return {**wsp, "punkt": pkt}
    return {**wsp, **{k: o[k] for k in ("geometria", "wlasciwosci") if o[k]}}


def _tresc(v, klucze=False):
    """Same wartości, bez nazw pól modelu; nazwy cech i atrybutów pochodzą z pliku, więc też się liczą."""
    if isinstance(v, dict):
        for k, x in v.items():
            if klucze:
                yield str(k)
            yield from _tresc(x, k in ("wlasciwosci", "atrybuty"))
    elif isinstance(v, list):
        for x in v:
            yield from _tresc(x)
    elif v is not None:
        yield str(v)


def _pole(o, x):
    """Pole obiektu, jego geometrii albo właściwości; „a.b” sięga do środka."""
    for zr in (o, o.get("geometria"), o.get("wlasciwosci")):
        if isinstance(zr, dict) and x in zr:
            return zr[x]
    if "." in x:
        a, _, b = x.partition(".")
        v = _pole(o, a)
        if isinstance(v, dict):
            return v[b] if b in v else _pole(v, b)
    return None


def _pasuje(a, o, warunek, adres):
    if a.niewidoczne and not o.get("niewidoczny"):
        return False
    if warunek and not warunek(o):
        return False
    for nazwa in POLA:
        v = getattr(a, nazwa)
        if v is not None and str(o.get(nazwa, "")).lower() != v.lower():
            return False
    if a.uchwyt is not None and adres(str(o.get("uchwyt", ""))) != adres(a.uchwyt):
        return False
    return a.szukaj is None or any(a.szukaj.lower() in x.lower() for x in _tresc(o))


def filtry(p):
    """Argumenty wspólne dla `pytaj` i `policz`."""
    p.add_argument("folder", help="folder wyniku albo plik dane.json")
    p.add_argument("co", help="podsumowanie, raport, obiekty, teksty albo lista danego formatu; zła nazwa wypisuje dostępne")
    for n in POLA:
        p.add_argument("--" + n, help="dokładna wartość, wielkość liter bez znaczenia")
    p.add_argument("--uchwyt", help="adres obiektu w pliku (uchwyt CAD, GUID IFC…)")
    p.add_argument("--niewidoczne", action="store_true", help="tylko obiekty ukryte lub niewidoczne w dokumencie")
    p.add_argument("--szukaj", help="fragment tekstu w dowolnym polu")


def wczytaj(folder, p):
    plik = Path(folder)
    try:
        d = json.loads((plik / "dane.json" if plik.is_dir() else plik).read_text("utf-8"))
        r = d["dane"]
        if not (isinstance(r["obiekty"], list) and isinstance(r["problemy"], list)):
            raise ValueError("inna budowa pliku")
        if d["schemat"] > SCHEMAT:
            raise ValueError(f"wynik z nowszej wersji programu (schemat {d['schemat']})")
    except (OSError, ValueError, KeyError, TypeError) as e:
        p.error(f"to nie jest wynik Warsztatu inżyniera: {plik} ({type(e).__name__}: {e})")
    return d


def wybierz(a, p, r, m, pola=()):
    """Trafienia z listy a.co. Pole, którego lista nie ma, to błąd: dałoby wiarygodnie wyglądające zero."""
    listy = {**WSPOLNE, **getattr(m, "LISTY", {})}
    if a.co not in listy:
        p.error(f"nie ma listy „{a.co}”. Dostępne: podsumowanie, {', '.join(listy)}")
    zrodlo, warunek = listy[a.co]
    if not isinstance(r.get(zrodlo), list):
        p.error(f"ten wynik nie ma listy „{a.co}”")
    if zrodlo == "obiekty":
        powod = m.niewidoczny(r) if hasattr(m, "niewidoczny") else (lambda o: "obiekt ukryty" if o["ukryty"] else "")
        for o in r["obiekty"]:
            o["niewidoczny"] = powod(o)
        if a.typ is None and a.uchwyt is None:  # znaczniki struktury to nie treść
            r["obiekty"] = [o for o in r["obiekty"] if o["status"] != STRUKTURA]
    if zrodlo == "problemy":
        miejsca = {o["uchwyt"]: o["miejsce"] for o in r["obiekty"] if o["uchwyt"]}
        for o in r["problemy"]:
            o["miejsce"] = miejsca.get(o["uchwyt"], "")
    podane = [n for n in (*POLA, "uchwyt") if getattr(a, n) is not None] + ["niewidoczny"] * a.niewidoczne
    zle = [x for x in podane if r[zrodlo] and not any(x in o for o in r[zrodlo])]
    zle += [x for x in pola if r[zrodlo] and all(_pole(o, x) is None for o in r[zrodlo])]
    if zle:
        p.error(f"lista „{a.co}” nie ma pola: {', '.join(zle)}. Pola: {', '.join(dict.fromkeys(k for o in r[zrodlo] for k in o))}")
    return zrodlo, [o for o in r[zrodlo] if _pasuje(a, o, warunek, getattr(m, "adres", str))]


def pytaj(argi, pisz=print):
    p = argparse.ArgumentParser(prog="pytaj", description="Wybiórcze czytanie dane.json")
    filtry(p)
    p.add_argument("--policz", metavar="POLE[,POLE]", help="zamiast listy: liczba trafień według pól, np. typ,warstwa")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--od", type=int, default=0, help="pomiń tyle pierwszych trafień")
    p.add_argument("--pelne", action="store_true", help="wszystkie pola obiektu")
    a = p.parse_args(argi)
    if a.limit < 0 or a.od < 0:
        p.error("--limit i --od nie mogą być ujemne")
    d = wczytaj(a.folder, p)
    r = d["dane"]
    m = rejestr.pytania(d.get("modul"))
    if not rejestr.jest(d.get("modul")):
        pisz(f"# UWAGA: ten program nie ma modułu „{d.get('modul')}”, z którego pochodzi wynik. Działają tylko listy wspólne, "
             "a część filtrów (np. --niewidoczne) może pominąć obiekty")
    if a.co == "podsumowanie":
        ob = [o for o in r["obiekty"] if o["status"] != STRUKTURA]
        pisz(json.dumps({
            **{k: v for k, v in d.items() if k not in ("dane", "sha256", "schemat")},
            **(m.podsumowanie(r) if hasattr(m, "podsumowanie") else {}), "czytnik": f"{r['czytnik']} {r['wersja_czytnika']}".strip(), "jednostki": r["jednostki"],
            "bilans": r["bilans"], "obiekty_wg_typu": collections.Counter(o["typ"] for o in ob).most_common(),
            "liczba_miejsc": len({o["miejsce"] for o in ob}),  # lista niżej pokazuje najwyżej 40
            "obiekty_wg_miejsca": collections.Counter(o["miejsce"] for o in ob).most_common(40),
            "raport_wg_kategorii": collections.Counter(x["kategoria"] for x in r["problemy"]),
            "liczby": {k: len(v) for k, v in r.items() if isinstance(v, list)}}, ensure_ascii=False, indent=1))
        return 0
    pola = a.policz.split(",") if a.policz else []
    zrodlo, traf = wybierz(a, p, r, m, pola)
    if pola:
        def napis(v):
            return "" if v is None else str(v)
        for k, n in collections.Counter(tuple(napis(_pole(o, x)) for x in pola) for o in traf).most_common():
            pisz(json.dumps({**dict(zip(pola, k)), "liczba": n}, ensure_ascii=False))
        pisz(f"# razem trafień: {len(traf)}")
        return 0
    pokaz = getattr(m, "SKROTY", {}).get(a.co) or (lambda o: getattr(m, "skrot", skrot)(a.co, o))
    strona = traf[a.od:a.od + a.limit]
    for o in strona:
        pisz(json.dumps(pokaz(o) if zrodlo == "obiekty" and not a.pelne else o, ensure_ascii=False))
    dalej = a.od + len(strona)
    pisz(f"# pokazano {len(strona)} z {len(traf)} trafień (od {a.od})" + (f"; dalej: --od {dalej}" if dalej < len(traf) else ""))
    return 0
