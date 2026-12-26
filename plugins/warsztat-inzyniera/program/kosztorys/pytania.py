"""Listy `pytaj` właściwe dla kosztorysów."""
LISTY = {**{n: (n, None) for n in ("pozycje", "dzialy", "sumy", "kolumny")},
         "zasoby": ("obiekty", lambda o: o["typ"] in ("Zasób", "Nakład")),
         "surowe": ("obiekty", lambda o: bool(o["surowe"]))}
SKROTY = {"surowe": lambda o: {k: o[k] for k in ("uchwyt", "typ", "warstwa", "miejsce", "status", "surowe")}}


def podsumowanie(r):
    return {"pozycji": len(r["pozycje"]), "sumy_w_pliku": r["sumy"]}
