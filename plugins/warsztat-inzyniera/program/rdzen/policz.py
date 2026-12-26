"""Rachunki wykonywane skryptem, żeby model językowy nie liczył sam. Każdy wynik podaje metodę, dane wejściowe i pominięte pozycje."""
import argparse
import ast
import datetime
import decimal
import json
import operator
from decimal import Decimal

from rdzen import rejestr
from rdzen.pytaj import _pole, filtry, wczytaj, wybierz

# Mnożnik do jednostki podstawowej wymiaru, wartości dokładne z definicji
JEDNOSTKI = {
    "długość": {"mm": "0.001", "cm": "0.01", "dm": "0.1", "m": "1", "km": "1000", "in": "0.0254", "ft": "0.3048"},
    "pole": {"mm2": "0.000001", "cm2": "0.0001", "dm2": "0.01", "m2": "1", "a": "100", "ha": "10000", "km2": "1000000"},
    "objętość": {"mm3": "0.000000001", "cm3": "0.000001", "dm3": "0.001", "l": "0.001", "m3": "1"},
    "masa": {"g": "0.001", "dag": "0.01", "kg": "1", "t": "1000"},
    "siła": {"N": "1", "kN": "1000", "MN": "1000000"},
    "naprężenie": {"Pa": "1", "kPa": "1000", "kN/m2": "1000", "MPa": "1000000", "N/mm2": "1000000", "GPa": "1000000000"},
    "moment": {"Nm": "1", "kNm": "1000", "MNm": "1000000"},
    "obciążenie liniowe": {"N/m": "1", "kN/m": "1000", "N/mm": "1000"},
    "czas": {"s": "1", "min": "60", "h": "3600"},
    "kąt": {"deg": "1", "°": "1", "gon": "0.9"},
}
PI = Decimal("3.141592653589793238462643383")


def liczba(v):
    """Liczba z pliku albo None. Tekst tylko w zapisie, który daje się czytać w jeden sposób („12.5”, „12,5”, nie „1.234,5”)."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        w = Decimal(str(v).strip().replace(",", ".", 1) if isinstance(v, str) else str(v))
    except decimal.InvalidOperation:
        return None
    return w if w.is_finite() else None


def _norm(j):
    return j.strip().replace("²", "2").replace("³", "3").replace("^", "").replace("·", "")


def mnoznik(z, na):
    z, na = _norm(z), _norm(na)
    for wymiar, t in JEDNOSTKI.items():
        if z in t and na in t:
            return Decimal(t[z]) / Decimal(t[na])
    znane = {j for t in JEDNOSTKI.values() for j in t}
    obce = [j for j in (z, na) if j not in znane]
    raise ValueError(f"nieznana jednostka: {', '.join(obce)}. Znane: {', '.join(j for t in JEDNOSTKI.values() for j in t)}" if obce
                     else f"nie da się zamienić {z} na {na}: to różne wielkości")


def _tekst(x):
    return format(x.normalize(), "f")


def _zaokr(x, miejsca):
    return x.quantize(Decimal(1).scaleb(-miejsca), decimal.ROUND_HALF_UP)


def _pisz(pisz, wynik, miejsca, d, nazwa="zaokrąglony"):
    if miejsca is not None:
        d[nazwa] = format(_zaokr(wynik, miejsca), "f")
        d["zaokrąglenie"] = f"do {miejsca} miejsc, połówki w górę"
    pisz(json.dumps(d, ensure_ascii=False))
    return 0


def _miejsca(p):
    p.add_argument("--miejsca", type=int, choices=range(0, 13), metavar="0-12", help="dodatkowo wynik zaokrąglony do tylu miejsc")


def _jednostka(o, pole, d):
    """Jednostka wartości z tego pola. „jm” pozycji kosztorysu dotyczy tylko ilości, a nie ceny ani wartości."""
    if o.get("jednostka"):
        return str(o["jednostka"])
    n = pole.rpartition(".")[2].lower()
    if n.startswith(("ilosc", "ilość")):
        return next((str(o[k]) for k in ("jm", "j.m.") if o.get(k)), None)
    if d.get("modul") == "kosztorys" and n.startswith(("cena", "wartosc", "wartość")):
        return d["dane"]["jednostki"].get("nazwa") or None
    return None


def policz(argi, pisz=print):
    p = argparse.ArgumentParser(prog="policz", description="Suma, liczba, min, max i średnia pola na liście z dane.json")
    filtry(p)
    p.add_argument("--pole", required=True, help="pole z liczbą; do środka przez kropkę, np. geometria.promień")
    p.add_argument("--wg", default="", metavar="POLE[,POLE]", help="osobno dla każdej wartości tych pól")
    p.add_argument("--z", metavar="JEDN", help="jednostka wartości, gdy pozycje jej nie podają")
    p.add_argument("--na", metavar="JEDN", help="przelicz wynik na tę jednostkę")
    _miejsca(p)
    a = p.parse_args(argi)
    d = wczytaj(a.folder, p)
    r, wg = d["dane"], [x for x in a.wg.split(",") if x]
    zrodlo, traf = wybierz(a, p, r, rejestr.pytania(d.get("modul")), (a.pole, *wg))
    if len({o.get("nazwa") for o in traf if "zestaw" in o}) > 1 and "nazwa" not in wg:
        wg.append("nazwa")  # ilości IFC: netto, brutto i pole boczne to różne wielkości, więc nie wolno ich dodać
    grupy, bez, statusy = {}, [], {}
    decimal.getcontext().prec = 50
    for o in traf:
        v = liczba(_pole(o, a.pole))
        if v is None:
            bez.append(str(o.get("uchwyt") or "?"))
            continue
        jedn = _jednostka(o, a.pole, d)
        if jedn and a.z and _norm(a.z) != _norm(jedn):
            p.error(f"--z {a.z} przeczy jednostce zapisanej przy pozycjach: {jedn}")
        z = jedn or a.z
        if a.na:
            if not z:
                p.error("pozycje nie podają jednostki; podaj ją jawnie przez --z (informacja w `pytaj FOLDER podsumowanie`, pole jednostki)")
            try:
                v *= mnoznik(z, a.na)
            except ValueError as e:
                p.error(str(e))
        # Różnych jednostek nie sumujemy: jednostka zawsze tworzy osobną grupę.
        klucz = (*(json.dumps(_pole(o, x), ensure_ascii=False) for x in wg), a.na or z)
        g = grupy.setdefault(klucz, ([], set()))
        g[0].append(v)
        g[1].add(z + (" (jednostka podana przez użytkownika, nie z pozycji)" if not jedn else "") if a.na else "")
        if o.get("status") not in (None, "odczytany"):
            statusy[o["status"]] = statusy.get(o["status"], 0) + 1
    for klucz, (w, z) in grupy.items():
        s = sum(w)
        # Średnia bywa ułamkiem okresowym, więc ma stałą dokładność.
        wynik = {**{x: json.loads(k) for x, k in zip(wg, klucz)}, "pozycji": len(w), "suma": _tekst(s), "min": _tekst(min(w)), "max": _tekst(max(w)),
                 "średnia": format(_zaokr(s / len(w), 9), "f"), "jednostka": klucz[-1] or "nieustalona"}
        if a.na:
            wynik["przeliczono"] = "z " + ", ".join(sorted(z))
        _pisz(pisz, s, a.miejsca, wynik, "suma_zaokrąglona")
    pisz(json.dumps({"źródło": d.get("plik", d.get("zrodlo", str(a.folder))), "lista": a.co, "pole": a.pole, "trafień": len(traf), "policzono": len(traf) - len(bez),
                     "jednostki_pliku": r["jednostki"].get("nazwa", "")}, ensure_ascii=False))
    if bez:
        pisz(f"# UWAGA: {len(bez)} trafień nie ma liczby w polu „{a.pole}” i nie weszło do wyniku: {', '.join(bez[:20])}" + (" …" if len(bez) > 20 else ""))
    if statusy:
        pisz("# UWAGA: w wyniku są pozycje do sprawdzenia: " + ", ".join(f"{k}: {n}" for k, n in statusy.items()))
    if ukryte := 0 if a.niewidoczne else sum(bool(o.get("niewidoczny")) for o in traf):
        pisz(f"# UWAGA: w wyniku są obiekty ukryte lub niewidoczne: {ukryte}")
    if bloki := 0 if a.miejsce or a.uchwyt else sum(str(o.get("miejsce", "")).startswith("blok:") for o in traf):
        pisz(f"# UWAGA: w wyniku są obiekty z definicji bloków, a nie z rysunku: {bloki}; zawęź przez --miejsce Model")
    for x in getattr(rejestr.pytania(d.get("modul")), "uwagi_policz", lambda a, r: [])(a, r):
        pisz(f"# UWAGA: {x}")
    if not r["bilans"].get("zgodny"):
        pisz("# UWAGA: bilans pliku nie zgadza się, więc wynik może być niepełny (szczegóły: pytaj FOLDER raport)")
    if len(grupy) > 1:
        pisz(f"# grup: {len(grupy)}; nie dodawaj ich samodzielnie, użyj --wg z mniejszą liczbą pól")
    return 0


DZIALANIA = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
FUNKCJE = {"sqrt": Decimal.sqrt, "abs": abs, "min": min, "max": max}


def oblicz(wzor, dane):
    """Wzór na Decimal: + - * / **, nawiasy, sqrt, abs, min, max, pi. Zwraca wynik; niejasny zapis to ValueError."""
    uzyte = set()
    if "#" in wzor or "\n" in wzor.strip():
        raise ValueError("niedozwolony zapis: „#” albo koniec wiersza we wzorze")  # Python uznałby resztę za komentarz

    def w(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return Decimal(ast.get_source_segment(wzor, n))
        if isinstance(n, ast.Name):
            if n.id in dane:
                uzyte.add(n.id)
                return dane[n.id]
            if n.id == "pi":
                return PI
            raise ValueError(f"brak wartości dla „{n.id}”")
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return -w(n.operand) if isinstance(n.op, ast.USub) else w(n.operand)
        if isinstance(n, ast.BinOp):
            l, p = w(n.left), w(n.right)
            if type(n.op) in DZIALANIA:
                return DZIALANIA[type(n.op)](l, p)
            if isinstance(n.op, ast.Pow) and p == p.to_integral() and abs(p) <= 100:
                return l ** int(p)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNKCJE and n.args and not n.keywords:
            return FUNKCJE[n.func.id](*map(w, n.args))
        raise ValueError(f"niedozwolony zapis: {ast.get_source_segment(wzor, n)}")
    try:
        with decimal.localcontext(decimal.Context(prec=50)):
            wynik = w(ast.parse(wzor, mode="eval").body)
    except (SyntaxError, TypeError) as e:
        raise ValueError(f"nieczytelny wzór: {e}") from None
    except decimal.DivisionByZero:
        raise ValueError("dzielenie przez zero") from None
    except decimal.DecimalException as e:
        raise ValueError(f"nie da się policzyć: {type(e).__name__}") from None
    if set(dane) - uzyte:
        raise ValueError(f"wartości nieużyte we wzorze: {', '.join(sorted(set(dane) - uzyte))}")
    return wynik


def licz(argi, pisz=print):
    p = argparse.ArgumentParser(prog="licz", description="Rachunek na podanych liczbach, np. licz \"a*b\" a=12,5 b=3")
    p.add_argument("wzor", help="kropka dziesiętna we wzorze; w danych także przecinek")
    p.add_argument("dane", nargs="*", metavar="NAZWA=LICZBA")
    p.add_argument("--jednostka", help="jednostka wyniku, przepisywana do odpowiedzi bez sprawdzania")
    _miejsca(p)
    a = p.parse_intermixed_args(argi)
    dane = {}
    for x in a.dane:
        k, z, v = x.partition("=")
        if not z or not k.isidentifier() or liczba(v) is None or k in dane:
            p.error(f"nieczytelna albo powtórzona wartość: {x}")
        dane[k] = liczba(v)
    try:
        w = oblicz(a.wzor, dane)
    except ValueError as e:
        p.error(str(e))
    d = {"wzór": a.wzor, "dane": {k: _tekst(v) for k, v in dane.items()}, "wynik": _tekst(+w if w == w.to_integral() else w.quantize(Decimal("1e-12")).normalize())}
    if a.jednostka:
        d["jednostka"] = a.jednostka + " (podana, niesprawdzona)"
    return _pisz(pisz, w, a.miejsca, d)


def przelicz(argi, pisz=print):
    p = argparse.ArgumentParser(prog="przelicz", description="Zamiana jednostek, np. przelicz 12,5 m mm")
    p.add_argument("wartosc")
    p.add_argument("z")
    p.add_argument("na")
    _miejsca(p)
    a = p.parse_args(argi)
    v = liczba(a.wartosc)
    if v is None:
        p.error(f"to nie jest liczba w jednoznacznym zapisie: {a.wartosc}")
    try:
        with decimal.localcontext(decimal.Context(prec=50)):
            w = v * mnoznik(a.z, a.na)
    except ValueError as e:
        p.error(str(e))
    return _pisz(pisz, w, a.miejsca, {"wartość": _tekst(v), "z": a.z, "na": a.na, "wynik": _tekst(w)})


def dni(argi, pisz=print):
    p = argparse.ArgumentParser(prog="dni", description="Różnica dat w dniach kalendarzowych (RRRR-MM-DD)")
    p.add_argument("od", type=datetime.date.fromisoformat)
    p.add_argument("do", type=datetime.date.fromisoformat)
    a = p.parse_args(argi)
    n = (a.do - a.od).days
    pisz(json.dumps({"od": str(a.od), "do": str(a.do), "różnica_dni": n, "dni_łącznie_z_pierwszym_i_ostatnim": abs(n) + 1,
                     "uwaga": "dni kalendarzowe, bez kalendarza pracy"}, ensure_ascii=False))
    return 0
