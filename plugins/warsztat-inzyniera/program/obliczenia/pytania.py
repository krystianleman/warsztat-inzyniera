"""Listy `pytaj` dla obliczeń: wyniki, obliczenia (metoda, norma, założenia) i stan norm."""
from obliczenia.wspolne import DOPISEK

LISTY = {"wyniki": ("wyniki", None), "obliczenia": ("obliczenia", None)}


def podsumowanie(r):
    return {"zastrzeżenie": DOPISEK, "zadania": [{k: o.get(k) for k in ("uchwyt", "miejsce", "warstwa", "status", "norma")} for o in r["obliczenia"]], "stan_norm": r["normy"]}
