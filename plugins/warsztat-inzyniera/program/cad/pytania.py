"""Listy i skróty `pytaj` właściwe dla rysunków CAD."""
from rdzen import pytaj

WYMIARY = ("DIMENSION", "ARC_DIMENSION")
LISTY = {**{n: (n, None) for n in ("warstwy", "bloki", "uklady", "xref", "pomocnicze")},
         "teksty": ("obiekty", lambda o: o["tekst"] is not None and o["typ"] not in WYMIARY),
         "wymiary": ("obiekty", lambda o: o["typ"] in WYMIARY),
         "tabele": ("obiekty", lambda o: o["typ"] == "ACAD_TABLE"),
         "wstawienia": ("obiekty", lambda o: o["typ"] == "INSERT"),
         "zagniezdzone": ("wstawienia_zagniezdzone", None)}


def adres(u):
    """Uchwyty są szesnastkowe: „0a1” i „A1” to ten sam obiekt."""
    return u.lstrip("0").upper()


def skrot(co, o):
    """Bez surowych atrybutów DXF: ma je każdy obiekt, a geometria mówi to samo czytelniej. Komplet daje --pelne."""
    w = pytaj.skrot(co, o)
    w.pop("wlasciwosci", None)
    return w


def _pola(*pola, **inne):
    def f(o):
        w = skrot("", o)
        g = w.pop("geometria", {})
        w.pop("tekst", None)
        return {**w, **{k: o[v] for k, v in inne.items()}, **{k: g.get(k) for k in pola}}
    return f


SKROTY = {
    "wymiary": _pola("rodzaj", "zmierzono_z_pliku", "zmierzono_z_geometrii", "tekst_nadpisany", "mnożnik_wymiaru", "styl",
                     tekst_na_rysunku="tekst"),
    "wstawienia": _pola("blok", "blok_dynamiczny", "punkt", "obrót", "skala", "szyk", "atrybuty")}


def podsumowanie(r):
    return {"wersja_pliku": r["wersja_dwg"]}


def niewidoczny(r):
    """Zwraca funkcję: obiekt -> powód, dla którego nie widać go na rysunku (pusty, gdy widać)."""
    warstwy = {w["nazwa"].lower(): w for w in r["warstwy"]}

    def powod(o):
        w = warstwy.get(o["warstwa"].lower(), {})
        return ", ".join(n for n, jest in (("obiekt ukryty", o["ukryty"]), ("warstwa wyłączona", w.get("wyłączona")),
                                           ("warstwa zamrożona", w.get("zamrożona"))) if jest)
    return powod
