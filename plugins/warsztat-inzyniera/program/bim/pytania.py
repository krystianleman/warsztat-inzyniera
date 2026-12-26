"""Listy i skróty `pytaj` właściwe dla IFC."""
from rdzen import pytaj

PRZESTRZEN = ("IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcSpace")
LISTY = {**{n: (n, None) for n in ("ilosci", "wlasciwosci", "kondygnacje", "ids", "ids_wymagania", "rekordy")},
         "elementy": ("obiekty", lambda o: o["ma_ilosci"] is not None),
         "bez_ilosci": ("obiekty", lambda o: o["ma_ilosci"] is False),
         "struktura": ("obiekty", lambda o: o["typ"] in PRZESTRZEN),
         "typy": ("obiekty", lambda o: o["typ"].endswith(("Type", "Style")))}


def skrot(co, o):
    w = pytaj.skrot(co, o)
    return {**w, **{k: o[k] for k in ("materialy", "klasyfikacje", "rodzic", "ma_ilosci", "ilosci_policzone") if o[k] not in ([], "", None)}}


def uwagi_policz(a, r):
    """Suma ilości nie obejmuje elementów, które ich nie mają; ilości z brył mają inną nazwę niż w pliku."""
    if a.co != "ilosci":
        return []
    bez = [o for o in r["obiekty"] if o["ma_ilosci"] is False and all(getattr(a, k) is None or o[k].lower() == getattr(a, k).lower() for k in ("typ", "warstwa", "miejsce"))]
    pol = [o for o in bez if o.get("ilosci_policzone")]
    w = [f"elementów bez ilości w pliku: {len(bez)} (lista bez_ilosci)"] if bez else []
    if pol:
        w.append(f"dla {len(pol)} z nich ilości policzono z geometrii, są pod nazwami: {', '.join(sorted({n for o in pol for n in o['ilosci_policzone']}))} "
                 "(cała bryła po odjęciu otworów, ze wszystkimi warstwami)")
    return w


def podsumowanie(r):
    return {"schemat_ifc": r["schemat_ifc"], "program_zrodlowy": r["program_zrodlowy"], "kondygnacje": r["kondygnacje"], "ids_wymagania": r["ids_wymagania"]}
