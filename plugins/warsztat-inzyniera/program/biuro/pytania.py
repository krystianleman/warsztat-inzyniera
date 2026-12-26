"""Listy `pytaj` właściwe dla dokumentów i arkuszy."""
ZMIANY = ("Wstawiono", "Usunięto", "Przeniesiono stąd", "Przeniesiono tutaj")


def _typ(*t):
    return "obiekty", lambda o: o["typ"] in t


LISTY = {"akapity": _typ("Akapit", "Nagłówek"), "naglowki": _typ("Nagłówek"), "tabele": _typ("Tabela"), "przypisy": _typ("Przypis", "Przypis końcowy"),
         "zmiany": _typ(*ZMIANY), "komentarze": _typ("Komentarz"), "arkusze": _typ("Arkusz"), "nazwy": ("nazwy", None),
         "komorki": ("obiekty", lambda o: "wartość" in o["wlasciwosci"] or "komórki" in o["wlasciwosci"] or o["typ"] == "Komórka"),
         "formuly": ("obiekty", lambda o: "formuła" in o["wlasciwosci"] or "formuły" in o["wlasciwosci"])}


def podsumowanie(r):
    return {"metadane": r["metadane"], "układ": r["uklad"], "arkusze": [o["uchwyt"] for o in r["obiekty"] if o["typ"] == "Arkusz"][:40]}


def niewidoczny(r):
    return lambda o: o["wlasciwosci"].get("niewidoczny") or ("obiekt ukryty" if o["ukryty"] else "")
