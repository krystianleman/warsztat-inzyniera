"""Wyszukiwanie w indeksie: słowa lub fraza jako fragment tekstu, z uczciwą informacją, czego nie przeszukano."""
import json
import re
from pathlib import Path

from indeks import baza, przebieg
from indeks.wpisy import CZESC, bez_ogonkow, czysty, male
from rdzen.narzedzia import BladCzytnika

OKNO = 60          # znaków po obu stronach trafienia
ILE_CZESCI = 5     # tyle najwyżej komórek lub wierszy pokazuje jedno trafienie
SPRAWDZENIE_S = 5  # tyle najwyżej trwa porównanie folderu z indeksem


def warianty(slowo):
    """„12,5” także jako „12.5”, „1.02.2026” także jako „2026-02-01” i odwrotnie: pliki i arkusze zapisują to różnie."""
    if m := re.fullmatch(r"(\d\d?)\.(\d\d?)\.(\d{4})", slowo):
        return [slowo, f"{m[3]}-{m[2]:0>2}-{m[1]:0>2}"]
    if m := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", slowo):
        return [slowo, f"{m[3]}.{m[2]}.{m[1]}"]
    if re.fullmatch(r"[+-]?\d+[.,]\d+", slowo):
        return [slowo, slowo.translate(str.maketrans(",.", ".,"))]
    return [slowo]


def _wzory(slowa, dokladnie, cale):
    """Wyrażenie na każde słowo; to samo wybiera trafienia i pokazuje ich miejsce."""
    zamien = male if dokladnie else bez_ogonkow
    wz = []
    for s in slowa:
        cz = "|".join(re.escape(zamien(w)) for w in warianty(s))
        if cale:
            liczba = r"(?<!\d[.,])", r"(?![.,]\d)"
            cz = rf"{liczba[0] if s[0].isdigit() else ''}(?<!\w)(?:{cz})(?!\w){liczba[1] if s[-1].isdigit() else ''}"
        wz.append(re.compile(cz))
    return wz


def _dopasuj(slowa):
    """(warunek SQL, argumenty): trigramy dla słów od 3 znaków, zwykłe porównanie dla krótszych."""
    dlugie, krotkie, argi = [], [], []
    for s in slowa:
        w = [bez_ogonkow(x) for x in warianty(s)]
        if len(w[0]) >= 3:
            dlugie.append("(" + " OR ".join('"' + x.replace('"', '""') + '"' for x in w) + ")")
        else:
            krotkie.append("(" + " OR ".join("instr(w.norm, ?)" for _ in w) + ")")
            argi += w
    war = (["w.id IN (SELECT rowid FROM slowa WHERE slowa MATCH ?)"] if dlugie else []) + krotkie
    return " AND ".join(war), ([" AND ".join(dlugie)] if dlugie else []) + argi


def _fragment(w, dokladnie, wzory):
    """(adres, fragment, liczba pasujących części): przy wierszu arkusza adresy komórek, w których jest trafienie."""
    tekst, norm = w["tekst"].split(CZESC), w["norm"].split(CZESC)
    adresy = w["adresy"].split(CZESC) if w["adresy"] else None
    wybrane = {}
    for wz in wzory:
        for i, (t, n) in enumerate(zip(tekst, norm)):
            m = wz.search(male(t) if dokladnie else n)
            if m:
                if i not in wybrane:
                    od, do = max(m.start() - OKNO, 0), m.end() + OKNO
                    wybrane[i] = ("…" if od else "") + t[od:do] + ("…" if do < len(t) else "")
                if not adresy:
                    break
    nr = sorted(wybrane)
    if not adresy or not nr:
        return w["adres"], " | ".join(wybrane.values()), 1
    if len(nr) > ILE_CZESCI:  # po jednej części na każde słowo, potem kolejne
        pierwsze = [next(i for i in nr if wz.search(male(tekst[i]) if dokladnie else norm[i])) for wz in wzory]
        nr = sorted(list(dict.fromkeys([*pierwsze, *nr]))[:max(ILE_CZESCI, len(set(pierwsze)))])
    adres = ", ".join(dict.fromkeys(adresy[i] for i in nr))
    return adres + (" …" if len(nr) < len(wybrane) else ""), " | ".join(wybrane[i] for i in nr), len({adresy[i] for i in wybrane})


def szukaj(folder, pytanie, gdzie=None, fraza=False, dokladnie=False, cale=False, modul=None, plik=None, typ=None, limit=20, od=0, policz=None, sprawdz=True):
    """Oddaje (wiersze trafień, opis: liczby i braki)."""
    m, podfolder = baza.znajdz(folder, gdzie)
    pytanie = czysty(" ".join(pytanie))
    slowa = [pytanie] if fraza else list(dict.fromkeys(pytanie.split()))
    if not pytanie:
        raise BladCzytnika("podaj szukany tekst")
    b = baza.otworz(m)
    try:
        war_pliku, argi_pliku = ["1"], []
        if podfolder:
            war_pliku.append("substr(p.sciezka, 1, ?)=?")
            argi_pliku += [len(podfolder), podfolder]
        if plik:
            b.create_function("bez_ogonkow", 1, bez_ogonkow, deterministic=True)
            war_pliku.append("instr(bez_ogonkow(p.sciezka), ?)")
            argi_pliku.append(bez_ogonkow(czysty(plik).replace("\\", "/")))
        zakres = " AND ".join(war_pliku)
        plikow = b.execute(f"SELECT count(*) FROM pliki p WHERE {zakres}", argi_pliku).fetchone()[0]
        if not plikow:
            raise BladCzytnika(f"żaden plik w indeksie nie pasuje do „{plik or podfolder}”" if plik or podfolder else "indeks jest pusty: w folderze nie ma plików")
        dodatkowe, argi_dod = "", []
        for kol, w in (("p.modul", modul), ("w.typ", typ)):
            if w is not None:
                male_w = {}  # moduły piszą ten sam typ różnie („Wiersz”, „wiersz”), a filtr ma objąć wszystkie
                for x in b.execute(f"SELECT DISTINCT {kol} FROM {'pliki p' if kol[0] == 'p' else 'wpisy w'}"):
                    if x[0]:
                        male_w.setdefault(bez_ogonkow(x[0]), []).append(x[0])
                if bez_ogonkow(w) not in male_w:  # literówka w filtrze dałaby fałszywe „nie znaleziono”
                    raise BladCzytnika(f"w indeksie nie ma {'modułu' if kol[0] == 'p' else 'typu'} „{w}”. Są: {', '.join(sorted(x[0] for x in male_w.values()))}")
                te = male_w[bez_ogonkow(w)]
                dodatkowe += f" AND {kol} IN ({','.join('?' * len(te))})"
                argi_dod += te
        wzory = _wzory(slowa, dokladnie, cale)
        if dokladnie or cale:
            b.create_function("pasuje", 2, lambda t, n: all(w.search(male(t) if dokladnie else n) for w in wzory), deterministic=True)
            dodatkowe += " AND pasuje(w.tekst, w.norm)"

        def trafienia(sl, dod, argi):
            war, a = _dopasuj(sl)
            return f"FROM wpisy w JOIN pliki p ON p.id=w.plik WHERE {war} AND p.stan!='{baza.CZEKA}' AND {zakres}{dod}", [*a, *argi_pliku, *argi]
        zap, argi = trafienia(slowa, dodatkowe, argi_dod)
        b.execute(f"CREATE TEMP TABLE traf AS SELECT w.id, w.plik {zap}", argi)
        razem, w_plikach = b.execute("SELECT count(*), count(DISTINCT plik) FROM traf").fetchone()
        wiersze = []
        if policz:
            kol = {"plik": "p.sciezka", "typ": "w.typ", "modul": "p.modul", "status": "w.status"}[policz]
            grupy = b.execute(f"SELECT {kol} k, count(*) n FROM traf t JOIN wpisy w ON w.id=t.id JOIN pliki p ON p.id=t.plik GROUP BY k ORDER BY n DESC, k").fetchall()
            wiersze, grup = [{policz: g["k"], "trafien": g["n"]} for g in grupy[od:od + limit]], len(grupy)
        else:
            grup = razem
            for w in b.execute("""SELECT w.*, p.sciezka, p.wynik, p.stan FROM traf t JOIN wpisy w ON w.id=t.id JOIN pliki p ON p.id=t.plik ORDER BY p.sciezka, w.id LIMIT ? OFFSET ?""", (limit, od)):
                adres, fragment, czesci = _fragment(w, dokladnie, wzory)
                wiersze.append({"plik": w["sciezka"], "adres": adres, "typ": w["typ"], **({"miejsce": w["miejsce"]} if w["miejsce"] else {}), "status": w["status"] or "nie dotyczy", **({"ukryty": True} if w["ukryty"] else {}),
                                "fragment": fragment, **({"miejsc_w_trafieniu": czesci} if czesci > 1 else {}), **({"wynik": f"{w['plik']:06}"} if w["wynik"] else {})})
        osobno = []
        if not razem and len(slowa) > 1:  # słowa są, ale nie w jednym miejscu
            zbiory = []
            for s in slowa:
                z, a = trafienia([s], "", [])
                zbiory.append({x[0] for x in b.execute(f"SELECT DISTINCT p.sciezka {z}", a)})
            osobno = sorted(set.intersection(*zbiory))
        braki = b.execute(f"SELECT stan, count(*) FROM pliki p WHERE (brak=1 OR stan='{baza.CZEKA}') AND {zakres} GROUP BY stan", argi_pliku).fetchall()
        przyklady = [x[0] for x in b.execute(f"SELECT sciezka FROM pliki p WHERE (brak=1 OR stan='{baza.CZEKA}') AND {zakres} ORDER BY stan='częściowo', sciezka LIMIT 5", argi_pliku)]
        opis = {"miejsce": m, "slowa": slowa, "fraza": fraza, "razem": razem, "w_plikach": w_plikach, "grup": grup, "plikow": plikow, "braki": dict(map(tuple, braki)), "przyklady": przyklady,
                "osobno": osobno, "niedostepne": json.loads(baza.meta(b, "niedostępne") or "[]"), "przerwany": baza.meta(b, "koniec") in ("", "nie"),
                "swiezosc": swiezosc(b) if sprawdz else None}
        return wiersze, opis
    finally:
        b.close()


def swiezosc(b):
    """Różnice między folderem a indeksem: {nowe, zmienione, usunięte} albo {błąd}."""
    folder = Path(baza.meta(b, "folder"))
    if not folder.is_dir():
        return {"błąd": f"folder źródłowy jest teraz niedostępny: {folder}"}
    pliki, _, calosc = przebieg.spisz(folder, SPRAWDZENIE_S)
    znane = {w[0]: (w[1], w[2]) for w in b.execute("SELECT sciezka, rozmiar, mtime FROM pliki")}
    if not calosc:
        return {"błąd": f"folder jest duży; nie sprawdzono, czy indeks jest aktualny (limit {SPRAWDZENIE_S} s)"}
    return {"nowe": len(pliki.keys() - znane.keys()), "zmienione": sum(znane[k] != v for k, v in pliki.items() if k in znane), "usunięte": len(znane.keys() - pliki.keys())}
