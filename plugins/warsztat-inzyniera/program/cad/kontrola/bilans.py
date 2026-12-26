"""Bilans: każdy obiekt ze spisu DWG musi być odczytany albo opisany w raporcie."""
import collections
import re

from cad.model import NIEODCZYTANY, STRUKTURA, Obiekt
from rdzen.bilans import powtorzone, zamknij

TOL = 1e-6
NAZWY = {"TABLE": "ACAD_TABLE", "UNKNOWN_ENT": "ACAD_PROXY_ENTITY", "PROXY_ENTITY": "ACAD_PROXY_ENTITY",
         "_3DFACE": "3DFACE", "_3DSOLID": "3DSOLID", "MINSERT": "INSERT", "MLEADER": "MULTILEADER"}


def _typ(n):
    for poczatek in ("DIMENSION", "POLYLINE", "VERTEX"):
        if n.startswith(poczatek + "_"):
            return poczatek
    return NAZWY.get(n, n)


def _uch(ref):
    return f"{ref[-1]:X}" if isinstance(ref, list) and ref and isinstance(ref[-1], int) else ""


def _bliskie(a, b):
    return all(abs(x - y) <= max(TOL, abs(x) * 1e-12) for x, y in zip(a, b))


def _komunikaty(rys, kom):
    """Ostrzeżenia LibreDWG; „Unstable” oznacza typ czytany niepewnie."""
    niepewne, ile, zgubione = set(), collections.Counter(), []
    for w in kom.splitlines():
        w = w.strip()
        if not w.startswith(("Warning:", "ERROR:")):
            continue
        z = re.match(r"Warning: Object handle not found \d+/0x([0-9A-Fa-f]+)", w)
        if z:
            zgubione.append(z[1].upper())
            continue
        m = re.match(r"Warning: (Unstable|Unhandled) Class (entity|object) \d+ (\S+)", w)
        if m:
            if m[1] == "Unstable":
                niepewne.add(m[3])
            ile[f"{'niepewny' if m[1] == 'Unstable' else 'nieobsługiwany'} typ w LibreDWG: {m[3]}"] += 1
        else:
            ile[w] += 1
    if zgubione:
        u = sorted(set(zgubione))
        rys.zglos("ostrzeżenie", f"plik odwołuje się do {len(u)} uchwytów, pod którymi nie ma obiektu (usunięte albo "
                  "nieodczytane): " + ", ".join(u), zrodlo="LibreDWG", ile=len(zgubione))
    for t, n in ile.items():
        kat = "niepewny" if t.startswith("ERROR") else "pomocniczy" if " typ w LibreDWG: " in t else "ostrzeżenie"
        rys.zglos(kat, f"komunikat czytnika: {t}", zrodlo="LibreDWG", ile=n)
    return niepewne


def _porownaj_pola(rys, o, j, warstwy):
    """Ten sam obiekt w JSON (wprost z DWG) i po drodze przez DXF."""
    def pole(nazwa, a, b):
        rys.zglos("różnica", f"{nazwa}: wprost z DWG {a!r}, przez DXF {b!r}", o, zrodlo="LibreDWG JSON/DXF")

    w = warstwy.get(_uch(j.get("layer")))
    if w is not None and w.lower() != o.warstwa.lower():
        pole("warstwa", w, o.warstwa)
    g = o.geometria
    pary = []
    if o.typ == "LINE":
        pary = [("początek", j.get("start"), g.get("początek")), ("koniec", j.get("end"), g.get("koniec"))]
    elif o.typ in ("CIRCLE", "ARC") and j.get("extrusion") == [0.0, 0.0, 1.0]:
        pary = [("środek", j.get("center"), g.get("środek")), ("promień", [j.get("radius")], [g.get("promień")])]
    elif o.typ == "INSERT" and j.get("extrusion") == [0.0, 0.0, 1.0]:
        pary = [("punkt", j.get("ins_pt"), g.get("punkt"))]
    elif o.typ == "MTEXT":
        pary = [("punkt", j.get("ins_pt"), g.get("punkt"))]
    elif o.typ == "POINT" and all(k in j for k in "xyz"):
        pary = [("punkt", [j["x"], j["y"], j["z"]], g.get("punkt"))]
    elif o.typ == "LWPOLYLINE" and j.get("extrusion", [0.0, 0.0, 1.0]) == [0.0, 0.0, 1.0]:
        a, b = j.get("points") or [], g.get("punkty") or []
        if len(a) != len(b):
            pole("liczba punktów", len(a), len(b))
        else:
            pary = [(f"punkt {i + 1}", x, y) for i, (x, y) in enumerate(zip(a, b))]
    elif o.typ == "DIMENSION" and g.get("zmierzono_z_pliku") is not None and j.get("act_measurement") is not None:
        import math
        v = j["act_measurement"]
        if j["entity"] in ("DIMENSION_ANG2LN", "DIMENSION_ANG3PT"):
            v = math.degrees(v)
        pary = [("wartość wymiaru", [v], [g["zmierzono_z_pliku"]])]
    for n, a, b in pary:
        if a and b and None not in a and None not in b and not _bliskie(a, b):
            pole(n, a, b)
    from cad.odczyt.dokument import czysty
    t = {"TEXT": "text_value", "ATTRIB": "text_value", "ATTDEF": "default_value", "MTEXT": "text"}.get(o.typ)
    if t and isinstance(j.get(t), str) and o.tekst_surowy is not None:
        def n(s):
            return re.sub(r"\s+", " ", czysty(s).replace("^J", " ").replace("\\P", " ")).strip()
        if n(j[t]) != n(o.tekst_surowy):
            pole("tekst", j[t][:200], o.tekst_surowy[:200])


def sprawdz(rys, sur, spis, kom, obcy_spis=False, z_dxf=False, niepelny=""):
    """obcy_spis: spis zrobił inny program niż DXF. Wtedy sprawdzamy tylko, czy nic nie zginęło;
    treść obiektów porównuje kontrola/porownanie.py.
    z_dxf: źródłem jest sam plik DXF, więc jego surowy spis rekordów jest już spisem pełnym."""
    niepewne = _komunikaty(rys, kom)
    wg_uchwytu = {o.uchwyt: o for o in rys.obiekty if o.uchwyt}
    powtorzone(rys, "uchwyt")
    surowe_ob = sum(1 for r in sur.rekordy if r.sekcja in ("ENTITIES", "BLOCKS"))
    w_dwg = None
    if spis is not None:
        klasy = {k.get("number"): k.get("dxfname", "") for k in spis.get("CLASSES", [])}
        obiekty = spis.get("OBJECTS", [])
        warstwy = {_uch(o.get("handle")): o.get("name", "") for o in obiekty if o.get("object") == "LAYER"}
        w_dxf_pom = {r.uchwyt: r.typ for r in sur.rekordy if r.sekcja in ("TABLES", "OBJECTS") and r.uchwyt}
        w_dwg, znane = 0, set()
        for j in obiekty:
            u = _uch(j.get("handle"))
            if u:
                znane.add(u)
            if "entity" in j:
                w_dwg += 1
                typ = _typ(j["entity"])
                klasa = klasy.get(j.get("type"), "")
                o = wg_uchwytu.get(u)
                if o is None:
                    o = Obiekt(u, klasa or typ, warstwy.get(_uch(j.get("layer")), ""), "?", NIEODCZYTANY)
                    rys.obiekty.append(o)
                    if u in w_dxf_pom:
                        rys.zglos("nieodczytany", f"obiekt jest w DWG, a w DXF zapisano go wśród danych niegraficznych jako {w_dxf_pom[u]}", o)
                    else:
                        rys.zglos("nieodczytany", "obiekt jest w DWG, ale zginął przy zamianie na DXF"
                                  + (f" ({rys.czytnik} go pominął, widzi go LibreDWG)" if obcy_spis else ""), o)
                    continue
                if klasa and o.typ == "ACAD_PROXY_ENTITY":
                    o.wlasciwosci["typ_w_dwg"] = klasa
                    for pr in rys.problemy:
                        if pr.uchwyt == u and pr.kategoria == "częściowy":
                            pr.powod += f" (typ w DWG: {klasa})"
                            break
                elif obcy_spis:
                    continue
                elif typ != o.typ and klasa != o.typ:
                    rys.zglos("różnica", f"typ: wprost z DWG {j['entity']}, przez DXF {o.typ}", o, zrodlo="LibreDWG JSON/DXF")
                if klasa in niepewne or j["entity"] in niepewne:
                    rys.zglos("niepewny", "LibreDWG czyta ten typ niepewnie", o)
                if o.status not in (STRUKTURA, NIEODCZYTANY):
                    _porownaj_pola(rys, o, j, warstwy)
            elif "object" in j:
                n = j["object"]
                klasa = klasy.get(j.get("type"), "") or n
                jest = u in w_dxf_pom
                rys.pomocnicze.append({"uchwyt": u, "typ": klasa, "nazwa": j.get("name", "") if isinstance(j.get("name", ""), str) else "",
                                       "stan": "przeniesiony do DXF" if jest else "brak w DXF"})
                if not jest and not obcy_spis and not n.endswith("_CONTROL"):
                    rys.zglos("pomocniczy", "obiekt niegraficzny jest w DWG, ale nie trafił do DXF", typ=klasa, uchwyt=u)
        # Bloki wskazują swoje obiekty; wskazanie bez obiektu oznacza zgubiony obiekt.
        for j in obiekty:
            if j.get("object") != "BLOCK_HEADER":
                continue
            for ref in j.get("entities") or []:
                u = _uch(ref)
                if u and u != "0" and u not in znane:
                    rys.zglos("nieodczytany", f"blok „{j.get('name')}” wskazuje obiekt, którego czytnik nie znalazł", uchwyt=u)
    elif not z_dxf:
        rys.zglos("ostrzeżenie", "brak niezależnego spisu z DWG: bilans potwierdza tylko zgodność z plikiem DXF")
    zamknij(rys, {"w_dwg": w_dwg, "w_dxf": surowe_ob}, "uchwyt", niepelny)
