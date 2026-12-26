"""Obmiar: działania liczone na Decimal i te same działania jako formuły XLSX z zapisanymi wartościami."""
import ast
import io
import math
import re
from decimal import Decimal
from typing import NamedTuple

import xlsxwriter

from pisma.wartosci import SPRAWDZ, ZNAK, Wartosc, fizyczna, napis, specjalny, zaokr
from rdzen import policz

ZNAKI = str.maketrans({"×": "*", "·": "*", "−": "-", "–": "-", ":": "/", "^": "**"})
OPER = {ast.Add: ("+", 1), ast.Sub: ("-", 1), ast.Mult: ("*", 2), ast.Div: ("/", 2), ast.Pow: ("^", 3)}


class Wiersz(NamedTuple):
    opis: Wartosc
    dzialanie: Wartosc
    formula: str
    wynik: Decimal | None


class Pozycja(NamedTuple):
    podstawa: Wartosc
    opis: Wartosc
    jm: Wartosc
    wiersze: list
    razem: Decimal | None
    niepewne: bool = False  # w sumie jest działanie do sprawdzenia


def na_wzor(t):
    """Zapis z obmiaru („2×12,5”) na wzór dla `oblicz`; przecinek między cyframi jest dziesiętny, więc min i max odpadają."""
    w = re.sub(r"(?<=\d)\u00a0(?=\d{3}(?!\d))", "", t.translate(ZNAKI))  # twarda spacja w tysiącach, tak pisze `napis`
    w = re.sub(r"(?<=\d),(?=\d)", ".", w).strip()
    if "#" in w:  # dla Pythona „#” zaczyna komentarz, więc reszta działania zniknęłaby po cichu
        raise ValueError("niedozwolony znak „#” w działaniu")
    obce = set(re.findall(r"[^\W\d_]+", w)) - {"sqrt", "abs", "pi"}
    if obce or "_" in w:
        raise ValueError(f"niedozwolony zapis w działaniu: {', '.join(sorted(obce)) or '_'}")
    return w


def formula(wzor, dane):
    """Wzór sprawdzony już przez `oblicz` jako formuła Excela. Nawiasy z drzewa: w Excelu -2^2 to 4, a potęga łączy w lewo."""
    def w(n):
        if isinstance(n, ast.Constant):
            return format(Decimal(ast.get_source_segment(wzor, n)), "f"), 4
        if isinstance(n, ast.Name):
            x = dane.get(n.id)
            return ("PI()", 4) if x is None else (format(x, "f"), 4) if x >= 0 else (f"({x:f})", 4)
        if isinstance(n, ast.UnaryOp):
            t, p = w(n.operand)
            return (f"(-{t if p == 4 else f'({t})'})", 4) if isinstance(n.op, ast.USub) else (t, p)
        if isinstance(n, ast.BinOp):
            (l, a), (p, b), (znak, m) = w(n.left), w(n.right), OPER[type(n.op)]
            return (l if a > m or a == m < 3 else f"({l})") + znak + (p if b > m else f"({p})"), m
        return f"{n.func.id.upper()}({','.join(w(x)[0] for x in n.args)})", 4
    return w(ast.parse(wzor, mode="eval").body)[0]


def _dzialanie(zr, v, adres, jm, miejsca):
    """(Wartosc do pokazania, formuła, wynik zaokrąglony albo None)."""
    rodzaj = specjalny(v)
    if rodzaj in ("wzor", "z"):
        inne = v.get("miejsca") not in (None, miejsca) and v.get("dzialanie") != "liczba"
        v = {k: x for k, x in v.items() if k != "miejsca"}  # jedno zaokrąglenie dla całego obmiaru, inne dałoby liczbę niezgodną z formułą
        if rodzaj == "wzor" and not v.get("jednostka"):
            v["jednostka"] = jm
        w = zr.wartosc(v, adres, "liczba", zapisz=False)
        sztuki = rodzaj == "z" and v.get("dzialanie") == "liczba" and fizyczna(jm)
        if w.liczba is not None and jm and (sztuki or w.jednostka and policz._norm(w.jednostka) != policz._norm(jm)):
            zr.slad.pop()
            w = Wartosc("", ZNAK, powod=f"jednostka wyniku ({w.jednostka or 'liczba sztuk'}) inna niż jednostka pozycji ({jm})")
        if inne and w.liczba is not None:
            w = w._replace(brak=SPRAWDZ, powod="; ".join(x for x in (w.powod, "pominięto „miejsca” działania; obowiązuje pole „miejsca” obmiaru") if x))
        if w.liczba is None:
            zr.brak(adres, w.powod)
            return w, "", None
        if w.powod:
            zr.brak(adres, w.powod)
        slad = zr.slad[-1]
        if rodzaj == "z":
            y = zaokr(w.liczba, miejsca)
            slad["wynik_wiersza"] = str(y)
            f = [f"{k} {x}" for k, x in (v.get("filtry") or {}).items()]
            return Wartosc(f"ze skryptu: {v['dzialanie']} „{v.get('pole') or v['lista']}”, {slad['plik'] or 'wynik'}" + (f" ({', '.join(f)})" if f else ""), w.brak), format(w.liczba, "f") if w.liczba >= 0 else f"({w.liczba:f})", y
        dane = {k: Decimal(x["uzyto"]) for k, x in slad["dane"].items()}
        wzor, tekst = v["wzor"], v["wzor"] + (" [" + "; ".join(f"{k}={napis(x)}" for k, x in dane.items()) + "]" if dane else "")
        brak = w.brak
        zr.slad.pop()
        slad_danych = slad["dane"]
    else:
        w = zr.wartosc(v, adres, zapisz=False)
        liczby = zr.slad.pop().get("liczby") if zr.slad and zr.slad[-1]["pole"] == adres else None
        if w.powod and not w.tekst:
            zr.brak(adres, w.powod)
            return w, "", None
        if w.powod:
            zr.brak(adres, w.powod)
        tekst, brak, dane, slad_danych = w.tekst, w.brak, {}, liczby or "liczby w działaniu podane przez użytkownika"
    try:
        wzor = na_wzor(tekst) if rodzaj != "wzor" else wzor
        x = policz.oblicz(wzor, dane)
        f = formula(wzor, dane)
        if len(f) > 8000:
            raise ValueError("działanie za długie dla formuły Excela")
        y = zaokr(x, miejsca)
        napis(y)
    except (ValueError, RecursionError, MemoryError, ArithmeticError) as e:
        zr.brak(adres, f"nie policzono: {e or type(e).__name__}")
        return Wartosc(tekst, ZNAK), "", None
    zr.slad.append({"pole": adres, "w_dokumencie": napis(y), "pochodzenie": "skrypt", "metoda": "rdzen.policz.oblicz", "wzor": wzor, "dane": slad_danych,
                    "wartosc": str(zaokr(x, None)), "wynik_wiersza": str(y), "jednostka": jm})
    return Wartosc(tekst, brak), f, y


def pozycje(zr, lista, miejsca, nieznane):
    """Wynik każdego działania jest zaokrąglony, a ilość pozycji to suma wyników widocznych w dokumencie."""
    wynik = []
    for i, p in enumerate(lista, 1):
        a = f"pozycje[{i}]"
        if not isinstance(p, dict):
            zr.brak(a, "pozycja ma być słownikiem {…}")
            p = {}
        nieznane += [f"{a}.{k}" for k in p if k not in ("podstawa", "opis", "jm", "wiersze") and not k.startswith("_")]
        podstawa, opis, jm = (zr.wartosc(p.get(k), f"{a}.{k}") for k in ("podstawa", "opis", "jm"))
        wiersze, surowe = [], p.get("wiersze")
        if not isinstance(surowe, list) or not surowe:
            zr.brak(f"{a}.wiersze", "brak działań" if not surowe else "ma być listą działań […]; tej treści nie ma w dokumencie")
            surowe = []
        for j, w in enumerate(surowe, 1):
            b = f"{a}.wiersze[{j}]"
            if not isinstance(w, dict):
                w = {"opis": None, "dzialanie": w}
            nieznane += [f"{b}.{k}" for k in w if k not in ("opis", "dzialanie") and not k.startswith("_")]
            wiersze.append(Wiersz(zr.wartosc(w.get("opis"), f"{b}.opis"), *_dzialanie(zr, w.get("dzialanie"), f"{b}.dzialanie", jm.tekst, miejsca)))
        niepewne = any(w.dzialanie.brak for w in wiersze)
        if wiersze and all(w.wynik is not None for w in wiersze):
            razem = sum((w.wynik for w in wiersze), Decimal(0))
            zr.slad.append({"pole": f"{a}.razem", "w_dokumencie": napis(razem), "pochodzenie": "skrypt", "metoda": "suma wyników działań pozycji", "wartosc": str(razem), "jednostka": jm.tekst})
        else:
            razem = None
            zr.brak(f"{a}.razem", "nie zsumowano, bo nie każde działanie ma wynik")
        wynik.append(Pozycja(podstawa, opis, jm, wiersze, razem, niepewne))
    return wynik


def arkusz(tytul, naglowek, pozycje, miejsca, uwaga):
    """Plik XLSX w pamięci: formuły z wartościami policzonymi na Decimal, więc liczby widać też bez przeliczania."""
    plik = io.BytesIO()
    ks = xlsxwriter.Workbook(plik, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False})
    ks.set_calc_mode("auto")
    pods = {"font_name": "Arial", "font_size": 10, "valign": "top", "border": 1, "text_wrap": True}
    licz = "#,##0" + ("." + "0" * miejsca if miejsca else "") if miejsca is not None else "General"
    f = {n: ks.add_format({**pods, **d}) for n, d in {
        "t": {}, "g": {"bold": True, "bg_color": "#E7ECF1"}, "l": {"num_format": licz}, "s": {"num_format": licz, "bold": True}, "b": {"bold": True, "bg_color": "#FFFF00"}, "n": {"bold": True},
        "z": {"num_format": licz, "bold": True, "bg_color": "#FFFF00"}}.items()}
    a = ks.add_worksheet("Obmiar")
    a.set_paper(9)
    a.set_margins(0.6, 0.6, 0.7, 0.7)
    a.fit_to_pages(1, 0)
    a.set_footer("&CStrona &P z &N")
    for k, s in enumerate((6, 22, 42, 42, 18, 18, 8)):
        a.set_column(k, k, s)

    def tekst(w, k, v, fmt="t"):
        """Tekst; brak albo niepewność widać w tej samej komórce, na żółto."""
        a.write_string(w, k, calosc(v), f["b"] if v.brak else f[fmt])

    def calosc(v):
        t = " ".join(x for x in (v.tekst, v.brak) if x)
        return t if len(t) < 32000 else t[:32000] + " … [ucięte, pełna treść w DOCX]"
    a.write_string(0, 0, tytul, ks.add_format({"font_name": "Arial", "bold": True, "font_size": 14}))
    n = 1
    for etykieta, v in naglowek:
        a.merge_range(n, 0, n, 1, etykieta, f["g"])
        a.merge_range(n, 2, n, 6, calosc(v), f["b"] if v.brak else f["t"])
        a.set_row(n, 13.5 * min(30, sum(math.ceil((len(x) + 1) / 115) for x in calosc(v).split("\n"))))  # scalonych komórek Excel nie dopasowuje
        n += 1
    n += 1
    for k, t in enumerate(("Lp.", "Podstawa", "Opis / miejsce", "Działanie", "Wynik", "Ilość", "Jm")):
        a.write_string(n, k, t, f["g"])
    a.repeat_rows(n)
    n += 1
    for i, p in enumerate(pozycje, 1):
        glowa, n = n, n + 1
        a.write_number(glowa, 0, i, f["n"])
        tekst(glowa, 1, p.podstawa, "n")
        tekst(glowa, 2, p.opis, "n")
        a.write_blank(glowa, 3, None, f["n"])
        a.write_blank(glowa, 4, None, f["n"])
        tekst(glowa, 6, p.jm, "n")
        for w in p.wiersze:
            a.write_blank(n, 0, None, f["t"])
            a.write_blank(n, 1, None, f["t"])
            tekst(n, 2, w.opis)
            tekst(n, 3, w.dzialanie)
            if w.wynik is None:
                a.write_string(n, 4, ZNAK, f["b"])
            else:
                a.write_formula(n, 4, f"=ROUND({w.formula},{12 if miejsca is None else miejsca})", f["l"], float(w.wynik))
            a.write_blank(n, 5, None, f["t"])
            a.write_blank(n, 6, None, f["t"])
            n += 1
        if p.razem is None:
            a.write_string(glowa, 5, ZNAK, f["b"])
        else:
            a.write_formula(glowa, 5, f"=ROUND(SUM(E{glowa + 2}:E{n}),{12 if miejsca is None else miejsca})", f["z" if p.niepewne else "s"], float(p.razem))
    a.write_string(n + 1, 0, uwaga, ks.add_format({"font_name": "Arial", "font_size": 9, "italic": True}))
    ks.close()
    return plik.getvalue()
