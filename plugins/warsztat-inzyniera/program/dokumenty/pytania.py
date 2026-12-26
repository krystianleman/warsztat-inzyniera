"""Listy i skróty `pytaj` właściwe dla PDF."""
import re

SKALA = re.compile(r"(?<![\d:])1\s*:\s*\d+|\bskala\b", re.I)


def _typ(*t):
    return "obiekty", lambda o: o["typ"] in t


LISTY = {"strony": _typ("STRONA"), "tabele": _typ("TABELA"), "obrazy": _typ("OBRAZ"), "adnotacje": _typ("ADNOTACJA"), "zalaczniki": _typ("ZAŁĄCZNIK"),
         "teksty": _typ("TEKST", "TEKST_OCR"), "ocr": _typ("TEKST_OCR"),
         # wszystko, co może mówić o skali; wyboru dokonuje człowiek
         "skale": ("obiekty", lambda o: o["typ"] == "SKALA" or bool(SKALA.search(o["tekst"] or ""))),
         "warstwy": ("warstwy", None), "zakladki": ("zakladki", None)}


def podsumowanie(r):
    return {"metadane": r["metadane"], "stron": sum(o["typ"] == "STRONA" for o in r["obiekty"])}


def niewidoczny(r):
    return lambda o: o["wlasciwosci"].get("niewidoczny") or ("obiekt ukryty" if o["ukryty"] else "")
