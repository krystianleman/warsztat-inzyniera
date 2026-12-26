"""Listy i skróty `pytaj` dla harmonogramów."""
from rdzen import pytaj


def _typ(t):
    return "obiekty", lambda o: o["typ"] == t


LISTY = {"zadania": _typ("Zadanie"), "powiazania": _typ("Powiązanie"), "kalendarze": _typ("Kalendarz"), "zasoby": _typ("Zasób"), "przydzialy": _typ("Przydział"),
         "wbs": _typ("WBS"), "krytyczne": ("obiekty", lambda o: o["typ"] == "Zadanie" and bool(o["plan"].get("krytyczne"))),
         "krytyczne_policzone": ("obiekty", lambda o: bool((o["plan"].get("cpm") or {}).get("krytyczne")))}


def adres(u):
    return u.upper()


def skrot(co, o):
    """Pola ujednolicone zamiast surowych; surowe daje --pelne. Rekordy bez interpretacji mają tylko surowe."""
    w = pytaj.skrot(co, o)
    if o["plan"]:
        w.pop("wlasciwosci", None)
        w["plan"] = {k: v for k, v in o["plan"].items() if v not in (None, [], {})}
    return w


def podsumowanie(r):
    return {"kodowanie": r["kodowanie"]}
