"""Listy `pytaj` właściwe dla danych geodezyjnych."""
LISTY = {"punkty": ("obiekty", lambda o: "punkt" in o["geometria"]), "klasy": ("obiekty", lambda o: o["typ"] == "KLASA"),
         "pasma": ("obiekty", lambda o: o["typ"] == "PASMO"), "masy": ("obiekty", lambda o: o["typ"] == "MASY ZIEMNE"),
         "uklady": ("uklady", None)}


def podsumowanie(r):
    return {"układy": r["uklady"], "masy_ziemne": [o["wlasciwosci"] for o in r["obiekty"] if o["typ"] == "MASY ZIEMNE"]}
