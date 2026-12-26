"""Belki i ramy płaskie: statyka liniowa I rzędu (PyNiteFEA). Liczone w kN i m; równowaga i niestateczność sprawdzane tu niezależnie."""
import collections

from obliczenia.wspolne import BrakDanych, Rezultat

ROWNOWAGA = 1e-6
MM = 1e-3  # przemieszczenia podajemy zawsze w mm, żeby nikt nie przeliczał ich ręcznie
CHWIEJNY, SLABY = 1e-13, 1e-10  # najmniejsza wartość własna macierzy sztywności po przeskalowaniu do jedynek na przekątnej
PUNKTY = 401


def _nazwy(z, lista, w):
    s = {}
    for i, x in enumerate(z[lista]):
        if x["nazwa"] in s:
            w.append((f"/{lista}/{i}", f"nazwa „{x['nazwa']}” powtarza się na liście „{lista}”"))
        s[x["nazwa"]] = x
    return s


def _sprawdz(z):
    """Spójność opisu ramy; zwraca słowniki według nazw i długości prętów (w jednostkach pliku)."""
    w = []
    s = {k: _nazwy(z, k, w) for k in ("materialy", "przekroje", "wezly", "prety", "przypadki", "kombinacje")}

    def jest(lista, nazwa, adres):
        if nazwa not in s[lista]:
            w.append((adres, f"„{nazwa}” nie ma na liście „{lista}”"))
        return nazwa in s[lista]
    dl, uzyte = {}, set()
    for i, p in enumerate(z["prety"]):
        a = f"/prety/{i}"
        jest("materialy", p["material"], a)
        jest("przekroje", p["przekroj"], a)
        if jest("wezly", p["od"], a) & jest("wezly", p["do"], a):
            q, k = s["wezly"][p["od"]], s["wezly"][p["do"]]
            dl[p["nazwa"]] = ((k["x"] - q["x"]) ** 2 + (k["y"] - q["y"]) ** 2) ** 0.5
            uzyte |= {p["od"], p["do"]}
            if not dl[p["nazwa"]]:
                w.append((a, "pręt ma zerową długość"))
    w += [(f"/wezly/{i}", f"węzeł „{x['nazwa']}” nie należy do żadnego pręta") for i, x in enumerate(z["wezly"]) if x["nazwa"] not in uzyte]
    podparte = set()
    for i, p in enumerate(z["podpory"]):
        a = f"/podpory/{i}"
        jest("wezly", p["wezel"], a)
        if p["wezel"] in podparte:
            w.append((a, f"węzeł „{p['wezel']}” ma więcej niż jedną podporę"))
        if not (p["ux"] or p["uy"] or p["fi"]):
            w.append((a, "podpora niczego nie blokuje"))
        podparte.add(p["wezel"])
    luzne = _luzne(z)
    w += _wezly_na_pretach(z, s, dl)
    for i, o in enumerate(z["obciazenia"]):
        a = f"/obciazenia/{i}"
        jest("przypadki", o["przypadek"], a)
        if o["rodzaj"] == "wezlowe":
            if jest("wezly", o["wezel"], a) and o["kierunek"] == "M" and o["wezel"] in luzne:
                w.append((a, "moment przyłożony w węźle, w którym wszystkie pręty mają przegub: nie wiadomo, który pręt go przejmuje"))
        elif jest("prety", o["pret"], a) and o["pret"] in dl:
            koniec = o["x2"] if o["rodzaj"] == "ciagle" else o["x"]
            if koniec > dl[o["pret"]] * (1 + 1e-9):
                w.append((a, f"obciążenie sięga {koniec}, a pręt „{o['pret']}” ma długość {dl[o['pret']]:.6g}"))
            if o["rodzaj"] == "ciagle" and o["x1"] >= o["x2"]:
                w.append((a, "x1 ma być mniejsze niż x2"))
    for i, k in enumerate(z["kombinacje"]):
        a = f"/kombinacje/{i}/wspolczynniki"
        for n in k["wspolczynniki"]:
            jest("przypadki", n, a)
        brak = [n for n in s["przypadki"] if n not in k["wspolczynniki"]]
        if brak:
            w.append((a, f"kombinacja „{k['nazwa']}” nie podaje współczynnika dla: {', '.join(brak)} (gdy przypadek ma nie działać, wpisz 0)"))
    if w:
        raise BrakDanych(*w)
    return s, dl, luzne


def _luzne(z):
    """Węzły bez podpory obrotowej, w których każdy pręt ma przegub: ich obrót nie istnieje, więc jest blokowany."""
    konce = collections.defaultdict(set)
    for p in z["prety"]:
        konce[p["od"]].add(p["polaczenie_od"])
        konce[p["do"]].add(p["polaczenie_do"])
    return {n for n, k in konce.items() if k == {"przegub"}} - {p["wezel"] for p in z["podpory"] if p["fi"]}


def _wezly_na_pretach(z, s, dl):
    """Węzeł na pręcie, który go nie wymienia. PyNiteFEA łączy je albo nie, zależnie od zaokrągleń, i źle dzieli wtedy trapez obciążenia."""
    w = []
    for i, n in enumerate(z["wezly"]):
        for p in z["prety"]:
            if n["nazwa"] in (p["od"], p["do"]) or not dl.get(p["nazwa"]):
                continue
            q, k, d = s["wezly"][p["od"]], s["wezly"][p["do"]], dl[p["nazwa"]]
            ex, ey, px, py = (k["x"] - q["x"]) / d, (k["y"] - q["y"]) / d, n["x"] - q["x"], n["y"] - q["y"]
            if abs(ex * py - ey * px) < 1e-6 * d and -1e-6 * d <= ex * px + ey * py <= d * (1 + 1e-6):
                w.append((f"/wezly/{i}", f"węzeł „{n['nazwa']}” leży na pręcie „{p['nazwa']}”, który go nie wymienia: nie wiadomo, czy są połączone. "
                                         "Podziel pręt w tym węźle, użyj wspólnego węzła albo odsuń węzeł"))
    return w


def _podejrzane_jednostki(z, s, dl, r, j):
    """Liczby niemożliwe dla konstrukcji to zwykle pomylona jednostka; wartość z pliku zostaje, ale z wpisem."""
    for i, m in enumerate(z["materialy"]):
        if not 1e6 <= m["E"] * j.n <= 1e9:
            r.uwagi.append(("niepewny", f"E = {m['E'] * j.n / 1e6:.6g} GPa nie pasuje do materiału konstrukcyjnego (1–1000 GPa): sprawdź jednostkę naprężenia", f"/materialy/{i}"))
    zle = set()
    for i, p in enumerate(z["przekroje"]):
        if not 1e-3 <= p["I"] / p["A"] ** 2 <= 1e3:
            zle.add(p["nazwa"])
            r.uwagi.append(("niepewny", f"I/A² = {p['I'] / p['A'] ** 2:.3g} nie pasuje do przekroju pręta (0,001–1000): sprawdź, czy A i I są w {j.przekroj(2)} i {j.przekroj(4)}", f"/przekroje/{i}"))
    for i, p in enumerate(z["prety"]):
        q = s["przekroje"][p["przekroj"]]
        smuklosc = dl[p["nazwa"]] * j.d / ((q["I"] / q["A"]) ** 0.5 * j.p)
        if p["przekroj"] not in zle and not 2 <= smuklosc <= 400:
            r.uwagi.append(("ostrzeżenie", f"długość pręta to {smuklosc:.3g} promieni bezwładności: sprawdź jednostki długości i przekroju", f"/prety/{i}"))


def _uwagi_do_modelu(z, s, dl, r):
    uz = {o["przypadek"] for o in z["obciazenia"]}
    r.uwagi += [("ostrzeżenie", f"przypadek „{x['nazwa']}” nie ma żadnego obciążenia", f"/przypadki/{i}") for i, x in enumerate(z["przypadki"]) if x["nazwa"] not in uz]
    for lista, pole in (("materialy", "material"), ("przekroje", "przekroj")):
        uz = {p[pole] for p in z["prety"]}
        r.uwagi += [("ostrzeżenie", f"„{x['nazwa']}” nie jest użyty w żadnym pręcie", f"/{lista}/{i}") for i, x in enumerate(z[lista]) if x["nazwa"] not in uz]
    for lista, klucz, opis in (("prety", lambda p: frozenset((p["od"], p["do"])), "drugi pręt między tymi samymi węzłami: sztywności się sumują"),
                               ("obciazenia", lambda o: tuple(sorted((k, x) for k, x in o.items() if k != "opis")), "takie samo obciążenie jest już na liście: działa podwójnie")):
        juz = set()
        for i, x in enumerate(z[lista]):
            if klucz(x) in juz:
                r.uwagi.append(("niepewny", opis + ". Sprawdź, czy to nie powtórzony wpis", f"/{lista}/{i}"))
            juz.add(klucz(x))
    for i, k in enumerate(z["kombinacje"]):
        r.zalozenia.append(f"Kombinacja „{k['nazwa']}” ({k['stan']}): " + "; ".join(f"{n} × {v:g}" for n, v in k["wspolczynniki"].items()) + ".")
        if not any(k["wspolczynniki"].values()):
            r.uwagi.append(("ostrzeżenie", f"kombinacja „{k['nazwa']}” ma same zera: wyniki są zerowe", f"/kombinacje/{i}/wspolczynniki"))


def _obciazenie(z, s, dl, wsp, j):
    """Suma obciążeń wprost z pliku: (Fx, Fy, moment względem (0, 0)) i ich skala; kN, m."""
    f = [0.0, 0.0, 0.0]
    skala = [0.0, 0.0]
    for o in z["obciazenia"]:
        m = wsp[o["przypadek"]] * j.s
        if o["rodzaj"] == "wezlowe":
            w = s["wezly"][o["wezel"]]
            x, y, sila, ramie = w["x"], w["y"], o["P"] * m, 0
            if o["kierunek"] == "M":
                f[2] += sila * j.d
                skala[1] += abs(sila * j.d)
                continue
        else:
            p, d = s["prety"][o["pret"]], dl[o["pret"]]
            q, k = s["wezly"][p["od"]], s["wezly"][p["do"]]
            if o["rodzaj"] == "skupione":
                sila, ramie = o["P"] * m, o["P"] * m * o["x"]
            else:
                a, b = o["x1"], o["x2"]
                sila = (o["q1"] + o["q2"]) / 2 * (b - a) * m
                ramie = (b - a) * (o["q1"] * (2 * a + b) + o["q2"] * (a + 2 * b)) / 6 * m
            x, y = q["x"], q["y"]
            ramie *= ((k["x"] - q["x"]) if o["kierunek"] == "Y" else -(k["y"] - q["y"])) / d
        os = "XY".index(o["kierunek"])
        f[os] += sila
        mom = ((x if os else -y) * sila + ramie) * j.d
        f[2] += mom
        skala[0] += abs(sila)
        skala[1] += abs(mom) + abs(sila) * j.d * max(dl.values())
    return f, skala


def _model(z, dl, luzne, j):
    from Pynite import FEModel3D
    f = FEModel3D()
    podp = {p["wezel"]: p for p in z["podpory"]}
    pret = {p["nazwa"]: p for p in z["prety"]}
    for w in z["wezly"]:
        n, p = w["nazwa"], podp.get(w["nazwa"], {})
        f.add_node(n, w["x"] * j.d, w["y"] * j.d, 0)
        f.def_support(n, p.get("ux", False), p.get("uy", False), True, True, True, p.get("fi", False) or n in luzne)
    for m in z["materialy"]:
        e = m["E"] * j.n
        f.add_material(m["nazwa"], e, e / 2.6, 0.3, 0)  # G, nu i ciężar nie wpływają na wynik w płaszczyźnie
    for p in z["przekroje"]:
        i = p["I"] * j.p ** 4
        f.add_section(p["nazwa"], p["A"] * j.p ** 2, i, i, i)
    for p in z["prety"]:
        f.add_member(p["nazwa"], p["od"], p["do"], p["material"], p["przekroj"])
        f.def_releases(p["nazwa"], Rzi=p["polaczenie_od"] == "przegub", Rzj=p["polaczenie_do"] == "przegub")
    for o in z["obciazenia"]:
        if o["rodzaj"] == "wezlowe":
            f.add_node_load(o["wezel"], {"X": "FX", "Y": "FY", "M": "MZ"}[o["kierunek"]], o["P"] * j.s * (j.d if o["kierunek"] == "M" else 1), o["przypadek"])
        elif o["rodzaj"] == "skupione":
            p, d = pret[o["pret"]], dl[o["pret"]]
            if 1e-9 * d < o["x"] < d * (1 - 1e-9):
                f.add_member_pt_load(o["pret"], "F" + o["kierunek"], o["P"] * j.s, o["x"] * j.d, o["przypadek"])
            else:  # siła na końcu działa na węzeł; na pręcie zaokrąglenie długości dawało czasem fałszywy skok N i V
                f.add_node_load(p["od"] if o["x"] < d / 2 else p["do"], "F" + o["kierunek"], o["P"] * j.s, o["przypadek"])
        else:
            f.add_member_dist_load(o["pret"], "F" + o["kierunek"], o["q1"] * j.s / j.d, o["q2"] * j.s / j.d, o["x1"] * j.d, min(o["x2"], dl[o["pret"]]) * j.d, o["przypadek"])
    for k in z["kombinacje"]:
        f.add_load_combo(k["nazwa"], dict(k["wspolczynniki"]))
    return f


def _statecznosc(f, kombinacja, r):
    """Mechanizm wykrywany z samej macierzy sztywności, także gdy obciążenie go akurat nie uruchamia."""
    import numpy as np
    from Pynite import Analysis
    Analysis._prepare_model(f)
    wolne, nazwy = [], []
    for i, n in enumerate(f.nodes.values()):
        for st, blok, opis in ((0, n.support_DX, "poziomo"), (1, n.support_DY, "pionowo"), (5, n.support_RZ, "obrót")):
            if not blok:
                wolne.append(n.ID * 6 + st)
                nazwy.append((n.name, opis))
    if not wolne:
        return
    cala = f.Ke(kombinacja, check_stability=False, sparse=True).tocsr()
    k = cala[wolne][:, wolne].toarray()
    prz = np.diag(k)
    # odniesienie do całej macierzy: po zwolnieniu przegubów zostaje reszta z zaokrągleń, która sama dla siebie wygląda na sztywność
    zero = np.flatnonzero(prz <= 1e-14 * cala.diagonal().max())
    if len(zero):
        n, opis = nazwy[zero[0]]
    else:
        q = 1 / np.sqrt(prz)
        wart, wek = np.linalg.eigh(k * q[:, None] * q)
        if wart[0] > CHWIEJNY:
            if wart[0] < SLABY:
                r.uwagi.append(("niepewny", "układ jest na granicy geometrycznej zmienności albo sztywności prętów skrajnie się różnią: wynik może być niedokładny", ""))
            return
        n, opis = nazwy[int(np.argmax(abs(wek[:, 0])))]
    raise BrakDanych(("", f"UKŁAD NIESTATECZNY (geometrycznie zmienny): ruch bez oporu m.in. w węźle „{n}” ({opis}). Sprawdź podpory i przeguby"))


def _ekstrema(fun, dl, skoki):
    """[(wartość, x)] maksimum i minimum: próbkowanie z zagęszczaniem wokół ekstremum."""
    import numpy as np
    drobne = dl * 1e-9
    baza = np.unique(np.clip(np.concatenate([np.linspace(0, dl, PUNKTY), *([x - drobne, x + drobne] for x in skoki)]), 0, dl))
    wynik = []
    for znak in (1, -1):
        x, krok = baza, dl / (PUNKTY - 1)
        for _ in range(4):
            y = np.array([fun(t) for t in x]) * znak
            # pierwszy punkt o wartości równej największej: szum obliczeń nie ma przesuwać x
            i = int(np.flatnonzero(y >= y.max() - 1e-12 * abs(y).max())[0])
            naj = (float(y[i]) * znak, float(x[i]))
            x, krok = np.unique(np.append(np.clip(np.linspace(x[i] - krok, x[i] + krok, 41), 0, dl), x[i])), krok / 20
        wynik.append(naj)
    return wynik


def policz(z, j):
    s, dl, luzne = _sprawdz(z)
    r = Rezultat("statyka liniowa I rzędu, metoda przemieszczeń, pręty Bernoulliego-Eulera (PyNiteFEA)",
                 z["norma"] if z["norma"] != "brak" else "brak: kombinacje bez podstawy normowej", [
        "Współczynniki kombinacji wzięte z pliku; program nie sprawdza ich zgodności z normą ani kompletności kombinacji.",
        "Bez efektów II rzędu, wyboczenia, imperfekcji i odkształceń postaciowych; materiał liniowo sprężysty.",
        "Ciężar własny działa tylko wtedy, gdy jest wpisany jako obciążenie.",
        "Pręty krzyżujące się bez wspólnego węzła nie są ze sobą połączone.",
        "Obciążenie ciągłe jest odniesione do długości pręta, nie do jego rzutu.",
        "Reakcje: siły w kierunku osi X i Y, moment dodatni przeciwnie do zegara. N dodatnie = rozciąganie.",
        "Oś lokalna y pręta skierowana ku górze (pręt pionowy: w lewo, gdy prowadzony w górę, w prawo, gdy w dół). "
        "M dodatni rozciąga stronę przeciwną do osi y, czyli dolne włókna belki. V = dM/dx dla x od początku pręta.",
        "Położenie x wartości skrajnych: z próbkowania, z dokładnością ok. 0,1% długości pręta."])
    if luzne:
        r.zalozenia.append(f"W węzłach {', '.join(sorted(luzne))} wszystkie pręty mają przegub; obrót węzła nie ma znaczenia i go nie podano.")
    _uwagi_do_modelu(z, s, dl, r)
    _podejrzane_jednostki(z, s, dl, r, j)
    f = _model(z, dl, luzne, j)
    _statecznosc(f, z["kombinacje"][0]["nazwa"], r)
    f.analyze_linear()
    js = j.j["sila"]
    skoki = collections.defaultdict(list)
    for o in z["obciazenia"]:
        if o["rodzaj"] != "wezlowe":
            skoki[o["pret"]] += [o[k] * j.d for k in ("x", "x1", "x2") if k in o]
    for k in z["kombinacje"]:
        kn = k["nazwa"]
        suma = [0.0, 0.0, 0.0]
        for i, p in enumerate(z["podpory"]):
            w = f.nodes[p["wezel"]]
            rx, ry, m = w.RxnFX[kn], w.RxnFY[kn], w.RxnMZ[kn]
            for n, jest, v, jed, opis in (("R_x", p["ux"], rx / j.s, js, "reakcja pozioma"), ("R_y", p["uy"], ry / j.s, js, "reakcja pionowa"),
                                          ("R_m", p["fi"], m / j.s / j.d, j.moment, "moment utwierdzenia")):
                if jest:
                    r.dodaj(n, v, jed, opis, p["wezel"], f"/podpory/{i}", kn)
            suma = [suma[0] + rx, suma[1] + ry, suma[2] + m + w.X * ry - w.Y * rx]
        _rownowaga(r, suma, *_obciazenie(z, s, dl, k["wspolczynniki"], j), kn, j)
        for i, p in enumerate(z["prety"]):
            b, d = f.members[p["nazwa"]], dl[p["nazwa"]] * j.d
            for n, fun, m, jed, opis in (("N", lambda x: -b.axial(x, kn), j.s, js, "siła podłużna"), ("V", lambda x: b.shear("Fy", x, kn), j.s, js, "siła poprzeczna"),
                                         ("M", lambda x: -b.moment("Mz", x, kn), j.s * j.d, j.moment, "moment zginający"),
                                         ("v", lambda x: b.deflection("dy", x, kn), MM, "mm", "przemieszczenie prostopadłe do pręta, w kierunku osi y pręta")):
                for ktore, (wart, x) in zip(("max", "min"), _ekstrema(fun, d, skoki[p["nazwa"]])):
                    r.dodaj(f"{n}_{ktore}", wart / m, jed, f"{opis}: wartość {'największa' if ktore == 'max' else 'najmniejsza'} ze znakiem", p["nazwa"], f"/prety/{i}", kn, x / j.d)
        for i, w in enumerate(z["wezly"]):
            n = f.nodes[w["nazwa"]]
            r.dodaj("u_x", n.DX[kn] / MM, "mm", "przemieszczenie poziome", w["nazwa"], f"/wezly/{i}", kn)
            r.dodaj("u_y", n.DY[kn] / MM, "mm", "przemieszczenie pionowe", w["nazwa"], f"/wezly/{i}", kn)
            if w["nazwa"] not in luzne:
                r.dodaj("fi", n.RZ[kn], "rad", "obrót, dodatni przeciwnie do zegara", w["nazwa"], f"/wezly/{i}", kn)
    return r


def _rownowaga(r, reakcje, obc, skala, kn, j):
    """Suma reakcji i obciążeń ma dać zero; obciążenia liczone z pliku, bez udziału PyNiteFEA."""
    zle = []
    for n, a, b, sk, m, jed, opis in (("ΣX", reakcje[0], obc[0], skala[0], j.s, j.j["sila"], "siły poziome"), ("ΣY", reakcje[1], obc[1], skala[0], j.s, j.j["sila"], "siły pionowe"),
                                      ("ΣM", reakcje[2], obc[2], skala[1], j.s * j.d, j.moment, "momenty względem punktu (0, 0)")):
        r.dodaj(n, (a + b) / m, jed, f"kontrola równowagi, {opis}: reakcje {a / m:.6g}, obciążenia {b / m:.6g}", kombinacja=kn)
        if not abs(a + b) <= ROWNOWAGA * max(sk, 1e-9):
            zle.append(n)
    if zle:
        r.uwagi.append(("niepewny", f"RÓWNOWAGA NIESPEŁNIONA w kombinacji „{kn}” ({', '.join(zle)}): wyników tej kombinacji nie wolno używać", ""))
