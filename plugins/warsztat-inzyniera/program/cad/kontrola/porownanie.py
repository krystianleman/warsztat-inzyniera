"""Porównanie dwóch czytników obiekt po obiekcie (po uchwycie)."""
import collections
import re

from cad.model import STRUKTURA, Problem

TOL = 1e-6


def _anonim(s):
    """Bloki anonimowe (*D3, *U12) każdy program numeruje po swojemu."""
    return re.sub(r"\*([A-Za-z])\d+", r"*\1", s) if isinstance(s, str) else s


def _wzor(s):
    """„SOLID,_O” = wzór SOLID z dopisanym stylem wysp (N, O, I), który i tak jest osobnym polem."""
    return re.sub(r",_?[NOI]$", "", s)


def _podpis(o):
    """Treść obiektu bez uchwytu: do parowania obiektów, które czytnik przenumerował."""
    def r(v):
        if isinstance(v, bool) or v is None:
            return v
        if isinstance(v, (int, float)):
            return round(v, 6) + 0.0
        if isinstance(v, dict):
            return tuple((k, r(x)) for k, x in sorted(v.items()))
        if isinstance(v, (list, tuple)):
            return tuple(r(x) for x in v)
        return _anonim(v)
    return (o.typ, o.warstwa.lower(), _anonim(o.miejsce.lower()), o.status, o.ukryty, o.tekst or "", r(o.geometria))


def _przenumerowane(A, B):
    """Pary obiektów o jednakowej treści, ale innym uchwycie."""
    wolne = collections.defaultdict(list)
    for u, b in B.items():
        if u not in A:
            wolne[_podpis(b)].append(u)
    pary = {}
    for u, a in A.items():
        if u not in B and wolne:
            k = wolne.get(_podpis(a))
            if k:
                pary[u] = k.pop(0)
    return pary


def _rozne(a, b, sc=""):
    """Zwraca (ścieżka, a, b) pierwszej różnicy albo None."""
    if isinstance(a, bool) or isinstance(b, bool):
        return None if bool(a) == bool(b) else (sc, a, b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return None if a == b or abs(a - b) <= max(TOL, abs(a) * 1e-12) else (sc, a, b)
    if isinstance(a, dict) and isinstance(b, dict):
        for k in list(a) + [k for k in b if k not in a]:
            r = _rozne(a.get(k), b.get(k), f"{sc}/{k}" if sc else str(k))
            if r:
                return r
        return None
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return (sc + " (liczba elementów)", len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            r = _rozne(x, y, f"{sc}[{i + 1}]")
            if r:
                return r
        return None
    # Nazwy stylów i bloków w DWG nie rozróżniają wielkości liter.
    if isinstance(a, str) and isinstance(b, str) and sc.split("/")[-1] in ("styl", "blok", "blok_graficzny", "blok_dynamiczny"):
        a, b = a.lower(), b.lower()
    if isinstance(a, str) and isinstance(b, str) and sc == "wzór":
        a, b = _wzor(a), _wzor(b)
    return None if _anonim(a) == _anonim(b) else (sc, a, b)


def porownaj(gl, kt):
    """Dopisuje różnice do raportu czytnika głównego; zwraca podsumowanie."""
    zr = f"{gl.czytnik} / {kt.czytnik}"
    roz = []

    def dodaj(powod, o=None, **k):
        if o is not None:
            k = {"typ": o.typ, "uchwyt": o.uchwyt, "warstwa": o.warstwa, **k}
        roz.append(Problem("różnica", powod, zrodlo=zr, **k))

    # Miejsce „?” ma obiekt dopisany z samego bilansu: czytnik go nie odczytał, więc nie ma czego porównać.
    A = {o.uchwyt: o for o in gl.obiekty if o.uchwyt and o.status != STRUKTURA and o.miejsce != "?"}
    B = {o.uchwyt: o for o in kt.obiekty if o.uchwyt and o.status != STRUKTURA and o.miejsce != "?"}
    zgodne = puste_wiersze = 0
    pary = _przenumerowane(A, B)
    for u, a in A.items():
        if u in pary:
            zgodne += 1
            continue
        b = B.get(u)
        if b is None:
            dodaj(f"obiekt widzi tylko {gl.czytnik}", a)
            continue
        przed = len(roz)
        if a.typ != b.typ:
            dodaj(f"typ: {a.typ} / {b.typ}", a)
        if a.warstwa.lower() != b.warstwa.lower():
            dodaj(f"warstwa: „{a.warstwa}” / „{b.warstwa}”", a)
        if _anonim(a.miejsce.lower()) != _anonim(b.miejsce.lower()):
            dodaj(f"położenie: {a.miejsce} / {b.miejsce}", a)
        if a.ukryty != b.ukryty:
            dodaj(f"ukryty: {a.ukryty} / {b.ukryty}", a)
        if a.status != b.status:
            dodaj(f"status odczytu: {a.status} / {b.status}", a)
        ta, tb = a.tekst or "", b.tekst or ""
        if ta != tb and ta.rstrip("\n") == tb.rstrip("\n"):
            puste_wiersze += 1
        elif ta != tb:
            dodaj(f"tekst: „{(a.tekst or '')[:150]}” / „{(b.tekst or '')[:150]}”", a)
        if a.typ == b.typ:
            r = _rozne(a.geometria, b.geometria)
            if r:
                dodaj(f"{r[0]}: {str(r[1])[:120]} / {str(r[2])[:120]}", a)
        zgodne += len(roz) == przed
    sparowane = set(pary.values())
    for u, b in B.items():
        if u not in A and u not in sparowane:
            dodaj(f"obiekt widzi tylko {kt.czytnik}", b)
    for o, r in ((gl, gl.czytnik), (kt, kt.czytnik)):
        n = sum(1 for x in o.obiekty if not x.uchwyt and x.status != STRUKTURA)
        if n:
            dodaj(f"{n} obiektów z {r} nie ma uchwytu, więc nie da się ich porównać pojedynczo")

    def licz(r, k):
        return collections.Counter(getattr(o, k) for o in r.obiekty if o.status != STRUKTURA)
    for k, n in (("typ", "typu"), ("warstwa", "warstwy")):
        a, b = licz(gl, k), licz(kt, k)
        for x in sorted(set(a) | set(b)):
            if a[x] != b[x]:
                dodaj(f"liczba obiektów wg {n} „{x}”: {a[x]} / {b[x]}")
    for lista, klucz in (("warstwy", "nazwa"), ("bloki", "nazwa"), ("uklady", "nazwa")):
        a = {_anonim(x[klucz].lower()): x for x in getattr(gl, lista)}
        b = {_anonim(x[klucz].lower()): x for x in getattr(kt, lista)}
        for x in sorted(set(a) ^ set(b)):
            dodaj(f"{lista}: „{(a.get(x) or b[x])[klucz]}” widzi tylko {gl.czytnik if x in a else kt.czytnik}")
        if lista == "warstwy":
            for x in set(a) & set(b):
                for p in ("wyłączona", "zamrożona", "zablokowana", "kolor"):
                    if a[x][p] != b[x][p]:
                        dodaj(f"warstwa „{a[x][klucz]}”, {p}: {a[x][p]} / {b[x][p]}")
    for v in ("$INSUNITS", "$MEASUREMENT"):
        # Brak $INSUNITS i wartość 0 znaczą to samo: jednostki nieustawione.
        if v == "$INSUNITS" and not gl.naglowek.get(v) and not kt.naglowek.get(v):
            continue
        if gl.naglowek.get(v) != kt.naglowek.get(v):
            dodaj(f"{v}: {gl.naglowek.get(v)} / {kt.naglowek.get(v)}")
    gl.problemy.extend(roz)
    if pary:
        gl.problemy.append(Problem("informacja", f"{len(pary)} obiektów ma w obu czytnikach tę samą treść, ale inny uchwyt (numer obiektu)", zrodlo=zr))
    if puste_wiersze:
        gl.problemy.append(Problem("informacja", f"{puste_wiersze} tekstów różni się tylko pustym wierszem na końcu", zrodlo=zr))
    return {"czytniki": zr, "porównane": len(set(A) & set(B)) + len(pary), "zgodne": zgodne, "różnice": len(roz)}
