"""Jednostki: pokazuje, co jest w pliku, i ostrzega. Niczego nie przelicza."""
import math

NAZWY = {0: "nieustawione", 1: "cale", 2: "stopy", 3: "mile", 4: "milimetry", 5: "centymetry", 6: "metry",
         7: "kilometry", 8: "mikrocale", 9: "milicale", 10: "jardy", 11: "angstremy", 12: "nanometry",
         13: "mikrometry", 14: "decymetry", 15: "dekametry", 16: "hektometry", 17: "gigametry",
         18: "jednostki astronomiczne", 19: "lata świetlne", 20: "parseki", 21: "stopy geodezyjne USA",
         22: "cale geodezyjne USA", 23: "jardy geodezyjne USA", 24: "mile geodezyjne USA"}
METRY = {1: .0254, 2: .3048, 4: .001, 5: .01, 6: 1.0, 7: 1000.0, 10: .9144, 14: .1, 15: 10.0, 16: 100.0}
CALOWE = {1, 2, 3, 8, 9, 10, 21, 22, 23, 24}


def _punkty(v):
    if isinstance(v, list):
        if len(v) == 3 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
            yield v
        else:
            for x in v:
                yield from _punkty(x)


KLUCZE = ("początek", "koniec", "punkt", "punkty", "narożniki")


def _zasieg(o):
    """Punkty wyznaczające rozmiar obiektu; łuki liczone z promienia, nie tylko z końców."""
    g = o.geometria
    for k in KLUCZE:
        yield from _punkty(g.get(k))
    yield from _punkty(g.get("punkty_dopasowania") or g.get("punkty_kontrolne"))
    if o.typ in ("CIRCLE", "ARC") and g.get("środek"):
        x, y, h = g["środek"]
        r, a, b = g["promień"], g.get("kąt_początkowy", 0.0), g.get("kąt_końcowy", 360.0)
        os_z = o.wlasciwosci.get("extrusion") or [0, 0, 1]
        znak = -1 if os_z[2] < 0 else 1
        for kat, dx, dy in ((0, r, 0), (90, 0, r), (180, -r, 0), (270, 0, -r)):
            if o.typ == "CIRCLE" or (kat - a) % 360 <= (b - a) % 360:
                yield [x + znak * dx, y + dy, h]
    elif o.typ == "ELLIPSE":
        (x, y, h), (ax, ay, _), s = g["środek"], g["oś_główna"], g["stosunek_osi"]
        dx, dy = math.hypot(ax, ay * s), math.hypot(ay, ax * s)
        yield from ([x - dx, y - dy, h], [x + dx, y + dy, h])
    elif o.typ == "DIMENSION" and g.get("rodzaj") in ("liniowy", "wyrównany"):
        for k in ("defpoint", "defpoint2", "defpoint3", "środek_tekstu"):
            yield from _punkty(g.get(k))
    elif o.typ == "LWPOLYLINE":
        w, pkt = g.get("wybrzuszenia") or [], g["punkty"]
        for i, b in enumerate(w[:len(pkt)]):
            if b and (i + 1 < len(pkt) or g["zamknięta"]):
                (x, y, h), (x2, y2, _) = pkt[i], pkt[(i + 1) % len(pkt)]
                yield [(x + x2 + b * (y2 - y)) / 2, (y + y2 - b * (x2 - x)) / 2, h]


def sprawdz(rys):
    kod = rys.naglowek.get("$INSUNITS")
    miara = rys.naglowek.get("$MEASUREMENT")
    x0 = y0 = float("inf")
    x1 = y1 = float("-inf")
    for o in rys.obiekty:
        # Linie konstrukcyjne są nieskończone, więc nie określają rozmiaru rysunku.
        if not o.geometria or o.miejsce != "Model" or o.typ in ("XLINE", "RAY", "VIEWPORT"):
            continue
        for x, y, _ in _zasieg(o):
            if abs(x) < 1e15 and abs(y) < 1e15:
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
    rozmiar = [x1 - x0, y1 - y0] if x1 >= x0 else None
    rys.jednostki = {"kod": kod, "nazwa": NAZWY.get(kod, "nieznane") if kod is not None else "brak w pliku",
                     "układ_miar": {0: "calowy", 1: "metryczny"}.get(miara, "brak w pliku"),
                     "rozmiar_modelu_w_jednostkach": rozmiar, "potwierdzone": False}
    if not kod:
        rys.zglos("niepewny", "jednostki rysunku nie są ustawione ($INSUNITS). Program ich nie zgaduje: liczby podano "
                  "bez jednostki, potwierdź ją na podstawie znanego wymiaru", typ="JEDNOSTKI")
    elif kod not in NAZWY:
        rys.zglos("niepewny", f"nieznany kod jednostek: {kod}", typ="JEDNOSTKI")
    if kod and miara is not None and (kod in CALOWE) == bool(miara):
        rys.zglos("ostrzeżenie", f"sprzeczne ustawienia: jednostki to {NAZWY.get(kod, kod)}, a układ miar jest "
                  f"{'metryczny' if miara else 'calowy'}", typ="JEDNOSTKI")
    if rozmiar and kod in METRY:
        m = max(rozmiar) * METRY[kod]
        rys.jednostki["rozmiar_modelu_w_metrach"] = [r * METRY[kod] for r in rozmiar]
        if m > 20000 or 0 < m < 0.05:
            rys.zglos("ostrzeżenie", f"przy jednostce „{NAZWY[kod]}” model miałby {m:.4g} m; jednostka może być błędna", typ="JEDNOSTKI")
    inne = {}
    for b in rys.bloki:
        if b["jednostki"] and kod and b["jednostki"] != kod and not b["anonimowy"]:
            inne.setdefault(b["jednostki"], []).append(b["nazwa"])
    for j, n in inne.items():
        rys.zglos("ostrzeżenie", f"{len(n)} bloków ma inną jednostkę ({NAZWY.get(j, j)}) niż rysunek: "
                  + ", ".join(n[:5]) + (" …" if len(n) > 5 else ""), typ="JEDNOSTKI")
