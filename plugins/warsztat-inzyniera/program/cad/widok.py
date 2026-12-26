"""Arkusze Excela i sekcje raportu HTML właściwe dla rysunku CAD."""
from rdzen.zapis import Arkusz


def _xyz(o):
    for k in ("punkt", "początek", "środek"):
        v = o.geometria.get(k)
        if v:
            return v
    pk = o.geometria.get("punkty") or o.geometria.get("narożniki") or o.geometria.get("punkty_kontrolne")
    return pk[0] if pk else ["", "", ""]


def arkusze(r):
    lista = []

    def dodaj(*a):
        lista.append(Arkusz(*a))
    dodaj("Warstwy", ["Nazwa", "Wyłączona", "Zamrożona", "Zablokowana", "Drukowana", "Kolor", "Rodzaj linii", "Z xref", "Obiektów"],
           ([w["nazwa"], w["wyłączona"], w["zamrożona"], w["zablokowana"], w["drukowana"], w["kolor"], w["rodzaj_linii"], w["z_xref"], w["liczba_obiektów"]] for w in r.warstwy),
           [40, 11, 11, 12, 11, 8, 20, 8, 10])

    def ob():
        for o in r.obiekty:
            x, y, z = _xyz(o)
            yield [o.uchwyt, o.typ, o.warstwa, o.miejsce, o.status, o.ukryty, x, y, z, o.rodzic, o.geometria]
    dodaj("Obiekty", ["Uchwyt", "Typ", "Warstwa", "Układ lub blok", "Status", "Ukryty", "X", "Y", "Z", "Obiekt nadrzędny", "Geometria"],
           ob(), [10, 20, 24, 24, 14, 8, 16, 16, 12, 12, 48])
    dodaj("Teksty", ["Uchwyt", "Typ", "Warstwa", "Układ lub blok", "Tekst", "Zapis surowy"],
           ([o.uchwyt, o.typ, o.warstwa, o.miejsce, o.tekst, o.tekst_surowy] for o in r.obiekty
            if o.tekst is not None and o.typ not in ("DIMENSION", "ARC_DIMENSION")), [10, 14, 24, 24, 60, 60])
    dodaj("Wymiary", ["Uchwyt", "Rodzaj", "Warstwa", "Układ lub blok", "Zapisana w pliku", "Policzona z punktów", "Tekst na rysunku",
                       "Wpisany ręcznie", "Mnożnik", "Styl"],
           ([o.uchwyt, o.geometria.get("rodzaj"), o.warstwa, o.miejsce, o.geometria.get("zmierzono_z_pliku"), o.geometria.get("zmierzono_z_geometrii"),
             o.tekst, o.geometria.get("tekst_nadpisany"), o.geometria.get("mnożnik_wymiaru"), o.geometria.get("styl")]
            for o in r.obiekty if o.typ in ("DIMENSION", "ARC_DIMENSION")), [10, 18, 24, 24, 18, 18, 24, 12, 10, 18])
    dodaj("Bloki", ["Nazwa", "Dynamiczny", "Anonimowy", "Xref", "Obiektów w środku", "Wstawień wprost", "Wstawień w innych blokach", "Atrybuty", "Opis"],
           ([b["nazwa"], b["dynamiczny"], b["anonimowy"], b["xref"], b["liczba_obiektów"], b["wstawień_wprost"], b["wstawień_w_innych_blokach"],
             ", ".join(b["atrybuty"]), b["opis"]] for b in r.bloki), [36, 11, 11, 7, 11, 11, 14, 40, 40])

    def wst():
        for o in r.obiekty:
            if o.typ == "INSERT" and "punkt" in o.geometria:
                g = o.geometria
                x, y, z = g["punkt"]
                yield [o.miejsce, g["blok"], g.get("blok_dynamiczny"), 0, "", o.uchwyt, x, y, z, g.get("atrybuty") or ""]
        for z_ in r.wstawienia_zagniezdzone:
            x, y, z = z_["punkt"]
            yield [z_["układ"], z_["blok"], z_["blok_dynamiczny"], z_["poziom"], z_["ścieżka"], z_["uchwyt"], x, y, z, z_["atrybuty"] or ""]
    dodaj("Wstawienia bloków", ["Układ lub blok", "Blok", "Blok dynamiczny (źródło)", "Poziom", "Wewnątrz", "Uchwyt", "X", "Y", "Z", "Atrybuty"],
           wst(), [24, 28, 26, 8, 40, 10, 16, 16, 12, 60])

    def tab():
        for o in r.obiekty:
            for i, wiersz in enumerate(o.geometria.get("komórki") or [], 1):
                yield [o.uchwyt, o.warstwa, i, *wiersz]
    dane = list(tab())
    kol = max((len(x) for x in dane), default=4) - 3
    dodaj("Tabele", ["Uchwyt", "Warstwa", "Wiersz"] + [f"Kolumna {i + 1}" for i in range(kol)], dane, [10, 24, 8] + [22] * kol)
    dodaj("Pliki zewnętrzne", ["Rodzaj", "Nazwa", "Ścieżka w rysunku", "Stan", "Znaleziono", "Uchwyt"],
           ([x["rodzaj"], x["nazwa"], x["ścieżka"], x["stan"], x["znaleziono"], x["uchwyt"]] for x in r.xref), [16, 28, 60, 28, 60, 10])
    dodaj("Układy", ["Nazwa", "Model", "Obiektów", "Arkusz", "Szerokość mm", "Wysokość mm", "Drukarka", "Skala wydruku"],
           ([u["nazwa"], u["model"], u["liczba_obiektów"], u["arkusz"], u["szerokość_mm"], u["wysokość_mm"], u["drukarka"], u["skala_wydruku"]] for u in r.uklady),
           [28, 8, 10, 34, 14, 14, 30, 18])
    return lista


def sekcje(r):
    s = [("Warstwy", ["Nazwa", "Wyłączona", "Zamrożona", "Zablokowana", "Drukowana", "Obiektów"],
          ([w["nazwa"], w["wyłączona"], w["zamrożona"], w["zablokowana"], w["drukowana"], w["liczba_obiektów"]] for w in r.warstwy), (5,)),
         ("Układy wydruku", ["Nazwa", "Arkusz", "Obiektów"], ([u["nazwa"], u["arkusz"], u["liczba_obiektów"]] for u in r.uklady), (2,))]
    if r.xref:
        s.append(("Pliki zewnętrzne", ["Rodzaj", "Nazwa", "Ścieżka w rysunku", "Stan"],
                  ([x["rodzaj"], x["nazwa"], x["ścieżka"], x["stan"]] for x in r.xref), ()))
    return s
