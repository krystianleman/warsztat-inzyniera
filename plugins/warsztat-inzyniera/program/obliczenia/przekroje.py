"""Charakterystyki geometryczne przekroju (sectionproperties, MES). Liczone w mm."""
import math

from obliczenia.wspolne import BrakDanych, Rezultat

LUK = 256   # odcinków na okrąg
NAROZE = 16  # odcinków na wyokrąglenie


def _wielokat(k, m):
    from shapely import Polygon
    from sectionproperties.pre import Geometry
    ob = Polygon([[a * m, b * m] for a, b in k["punkty"]])
    dziury = [Polygon([[a * m, b * m] for a, b in o]) for o in k["otwory"]]
    if not all(p.is_valid and p.area > 0 for p in [ob, *dziury]):
        raise BrakDanych(("/ksztalt", "wielokąt przecina sam siebie albo ma zerowe pole"))
    for i, o in enumerate(dziury):
        if not ob.contains_properly(o) or any(o.intersects(p) for p in dziury[:i]):
            raise BrakDanych(("/ksztalt", f"otwór nr {i + 1} wychodzi poza obrys, dotyka go albo nachodzi na inny otwór"))
    return Geometry(Polygon(ob.exterior, [o.exterior for o in dziury]))


def _geometria(k, m):
    from sectionproperties.pre import library as b
    w = {n: v * m for n, v in k.items() if isinstance(v, (int, float))}
    r = k["rodzaj"]
    zle = r == "rura" and 2 * w["t"] >= w["d"] or r in ("dwuteownik", "ceownik") and (
        2 * (w["tf"] + w["r"]) > w["h"] or w["tw"] + (2 if r == "dwuteownik" else 1) * w["r"] > w["b"])
    if zle:
        raise BrakDanych(("/ksztalt", "wymiary są sprzeczne: ścianki lub wyokrąglenia nie mieszczą się w obrysie"))
    if r == "prostokat":
        return b.rectangular_section(d=w["h"], b=w["b"])
    if r == "kolo":
        return b.circular_section(d=w["d"], n=LUK)
    if r == "rura":
        return b.circular_hollow_section(d=w["d"], t=w["t"], n=LUK)
    if r == "wielokat":
        return _wielokat(k, m)
    f = b.i_section if r == "dwuteownik" else b.channel_section
    return f(d=w["h"], b=w["b"], t_f=w["tf"], t_w=w["tw"], r=w["r"], n_r=NAROZE if w["r"] else 1)


def _siatka(g, dzielnik):
    from sectionproperties.analysis import Section
    g.create_mesh([g.geom.area / dzielnik])
    s = Section(g)
    s.calculate_geometric_properties()
    s.calculate_warping_properties()
    return s


def policz(z, j):
    k = z["ksztalt"]
    g = _geometria(k, j.p * 1000)
    g = g.shift_section(-g.geom.bounds[0], -g.geom.bounds[1])  # położenie środka podajemy od lewego dolnego rogu obrysu
    s, rzadka = _siatka(g, 2000), _siatka(g, 500)
    s.calculate_plastic_properties()
    r = Rezultat(f"MES: sectionproperties, {len(s.elements)} trójkątów 6-węzłowych", "nie dotyczy (sama geometria przekroju)", [
        "Przekrój z jednego materiału, wymiary nominalne z pliku.",
        "Osie: y pozioma, z pionowa, początek w środku ciężkości. Kąt osi głównej 1 od osi y, dodatni przeciwnie do zegara.",
        "Wskaźniki plastyczne względem osi y i z, dla osi dzielącej pole na połowy; bez wpływu siły podłużnej i klasy przekroju."])
    if k["rodzaj"] in ("kolo", "rura"):
        r.zalozenia.append(f"Okrąg zastąpiony wielobokiem wpisanym o {LUK} bokach: pole mniejsze o ok. 0,01%.")
    elif k.get("r"):
        r.zalozenia.append(f"Wyokrąglenia zastąpione łamaną z {NAROZE} odcinków.")
    e = 1 / (j.p * 1000)  # mm -> jednostka z pliku

    def d(n, v, pot, opis):
        r.dodaj(n, v * e ** pot, j.przekroj(pot), opis, adres="/ksztalt")
    pole, (yc, zc), (iy, iz, iyz) = s.get_area(), s.get_c(), s.get_ic()
    if abs(iyz) < 1e-9 * (iy + iz):  # szum siatki dla przekrojów symetrycznych
        iyz = 0.0
    i1, i2 = s.get_ip()
    d("A", pole, 2, "pole przekroju")
    d("y_c", yc, 1, "środek ciężkości od lewej krawędzi obrysu")
    d("z_c", zc, 1, "środek ciężkości od dolnej krawędzi obrysu")
    d("I_y", iy, 4, "moment bezwładności względem osi poziomej y")
    d("I_z", iz, 4, "moment bezwładności względem osi pionowej z")
    d("I_yz", iyz, 4, "moment dewiacji")
    d("I_1", i1, 4, "główny moment bezwładności, większy")
    d("I_2", i2, 4, "główny moment bezwładności, mniejszy")
    if i1 - i2 > 1e-6 * i1:
        # z tensora bezwładności: kierunek osi, względem której moment jest największy
        r.dodaj("alfa_1", math.degrees(0.5 * math.atan2(-2 * iyz, iy - iz)), "°", "kąt osi głównej 1 od osi y", adres="/ksztalt")
    d("i_y", (iy / pole) ** 0.5, 1, "promień bezwładności względem y")
    d("i_z", (iz / pole) ** 0.5, 1, "promień bezwładności względem z")
    for n, v, o in zip(("W_el,y,g", "W_el,y,d", "W_el,z,p", "W_el,z,l"), s.get_z(), ("górnych", "dolnych", "prawych", "lewych")):
        d(n, v, 3, f"wskaźnik sprężysty dla włókien {o}")
    for n, v, o in zip(("W_pl,y", "W_pl,z"), s.get_s(), "yz"):
        d(n, v, 3, f"wskaźnik plastyczny względem {o}")
    d("I_t", s.get_j(), 4, "moment bezwładności przy skręcaniu (MES)")
    d("I_w", s.get_gamma(), 6, "wycinkowy moment bezwładności (MES)")
    roznica = abs(s.get_j() / rzadka.get_j() - 1)
    # I_w bliskie zera (np. koło) to szum siatki, więc odniesienie nie jest mniejsze niż drobny ułamek A³
    roznica_w = abs(s.get_gamma() - rzadka.get_gamma()) / max(abs(s.get_gamma()), 1e-4 * pole ** 3)
    for n, v in (("I_t", roznica), ("I_w", roznica_w)):
        r.zalozenia.append(f"Zbieżność {n}: zmiana o {v * 100:.2g}% między siatką rzadką i gęstą.")
        if v > 0.01:
            r.uwagi.append(("niepewny", f"{n} zmienia się o {v * 100:.1f}% po zagęszczeniu siatki: wartość jest przybliżona", "/ksztalt"))
    return r
