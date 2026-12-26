"""Ilości z brył, tylko na opcję --licz-ilosci i tylko dla elementów bez ilości w pliku. Zawsze oznaczone jako policzone."""
import collections
import re

import ifcopenshell.geom
from ifcopenshell.util import shape

from bim.jednostki import opis, w_metrach

ZRODLO = "policzone z geometrii"


def zamknieta(faces):
    """Objętość ma sens tylko dla bryły zamkniętej: każda krawędź należy do dwóch trójkątów, w przeciwnych kierunkach."""
    k = collections.Counter()
    for i in range(0, len(faces), 3):
        a, b, c = faces[i:i + 3]
        k.update(((a, b), (b, c), (c, a)))
    return bool(k) and all(k[b, a] == n for (a, b), n in k.items())


def _bledy(dziennik):
    """Czytnik pomija bryłę lub otwór, których nie przeliczył, i pisze o tym tylko w dzienniku (GEO132: odejmowanie bez otworu)."""
    b = [re.sub(r"^(\[[^\]]*\]\s*)+", "", w).strip(" :") for w in dziennik.splitlines() if w.startswith("[error]") or "[GEO132]" in w]
    return "; ".join(dict.fromkeys(b))


def _przeszkoda(e, ksztalt, dziennik):
    """Powód, dla którego policzona ilość nie byłaby ilością całego elementu."""
    if b := _bledy(dziennik):
        return f"części geometrii nie da się przeliczyć ({b})"
    if ksztalt.context not in ("Body", ""):
        return f"element nie ma bryły „Body”, tylko reprezentację „{ksztalt.context}”"
    if sum(r.RepresentationIdentifier == "Body" for r in e.Representation.Representations) > 1:
        return "element ma kilka reprezentacji „Body”, a czytnik przelicza jedną"
    puste = [r.RelatedOpeningElement for r in getattr(e, "HasOpenings", ()) or () if r.RelatedOpeningElement and not r.RelatedOpeningElement.Representation]
    return f"otwór {puste[0].GlobalId} nie ma geometrii, więc nie da się go odjąć" if puste else ""


def policz(od, postep=lambda t: None):
    model, z = od.m, od.z
    do_zrobienia = [o for o in z.obiekty if o.ma_ilosci is False]
    if not do_zrobienia:
        return
    if "LENGTHUNIT" not in z.jednostki:
        z.zglos("nieodczytany", "nie policzono ilości z geometrii: plik nie podaje jednostki długości", typ="ILOŚCI", ile=len(do_zrobienia))
        return
    u = od.j.projektu["LENGTHUNIT"]
    if "LENGTHUNIT" in od.j.sprzeczne or not w_metrach(u):  # czytnik wziąłby inną jednostkę albo metry
        z.zglos("nieodczytany", "nie policzono ilości z geometrii: " + ("plik podaje dwie różne jednostki długości" if "LENGTHUNIT" in od.j.sprzeczne
                else f"plik nie mówi, ile metrów ma jednostka długości „{opis(u)}”"), typ="ILOŚCI", ile=len(do_zrobienia))
        return
    postep(f"Ilości z geometrii: {len(do_zrobienia)} elementów…")
    ust = ifcopenshell.geom.settings()
    for o in do_zrobienia:
        e = model.by_id(int(o.rekord[1:]))
        if not getattr(e, "Representation", None):
            z.zglos("ostrzeżenie", "nie policzono ilości: element nie ma geometrii", o)
            continue
        ifcopenshell.get_log()
        try:
            ksztalt = ifcopenshell.geom.create_shape(ust, e)
            g = ksztalt.geometry
            pole = shape.get_area(g) if g.faces else 0
            obj = shape.get_volume(g) if zamknieta(g.faces) else None
        except Exception as x:
            z.zglos("niepewny", f"nie policzono ilości: geometrii nie da się przeliczyć ({type(x).__name__}: {x})", o)
            continue
        if p := _przeszkoda(e, ksztalt, ifcopenshell.get_log()):
            z.zglos("niepewny", f"nie policzono ilości: {p}", o)
            continue
        if not pole:
            z.zglos("ostrzeżenie", "nie policzono ilości: geometria nie ma powierzchni", o)
            continue
        w = [("pole powierzchni bryły", pole, "m²")]
        if obj and obj > 0:
            w.insert(0, ("objętość bryły", obj, "m³"))
        for n, v, j in w:
            z.ilosci.append({"uchwyt": o.uchwyt, "rekord": o.rekord, "typ": o.typ, "tekst": o.tekst, "warstwa": o.warstwa, "miejsce": o.miejsce,
                             "zestaw": "", "nazwa": n, "wartosc": float(v), "jednostka": j, "rodzaj": "obliczenie", "wzor": None, "opis": None,
                             "metoda": "siatka trójkątów z ifcopenshell.geom, po odjęciu otworów; krzywizny przybliżone, części nachodzące na siebie liczone osobno", "zrodlo": ZRODLO})
        o.ilosci_policzone = [n for n, _, _ in w]
        z.zglos("niepewny", "ilości policzone z geometrii, nie odczytane z pliku" + ("" if len(w) > 1 else "; bez objętości, bo bryła nie jest zamknięta"), o)
