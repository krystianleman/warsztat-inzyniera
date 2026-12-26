"""Praca na folderze z wieloma plikami:
  indeks FOLDER                 tworzy lub odświeża indeks (czyta tylko pliki nowe i zmienione)
  indeks szukaj FOLDER SŁOWA    szuka w treści wszystkich plików; --fraza dla dokładnego ciągu
  indeks stan [FOLDER]          rozliczenie plików i ścieżki wyników dla `pytaj` i `policz`
Folder o nazwie „szukaj” lub „stan” podaj z kropką: ./szukaj
Kod wyjścia: 0 = wszystko przeszukane, 1 = są braki, 2 = błąd."""
import argparse
import json
import sys

from indeks import baza, przebieg, szukanie
from rdzen.narzedzia import BladCzytnika

ILE_POWODOW = 8
DL_POWODU = 160


def _dodatnia(t):
    n = int(t)
    if n < 0:
        raise argparse.ArgumentTypeError("liczba nie może być ujemna")
    return n


def _od_jednego(t):
    n = int(t)
    if n < 1:
        raise argparse.ArgumentTypeError("liczba musi być większa od zera")
    return n


def _parser(nazwa, opis):
    p = argparse.ArgumentParser(prog=nazwa, description=opis)
    p.add_argument("--baza", metavar="FOLDER", help="gdzie leżą indeksy (domyślnie folder danych użytkownika albo WARSZTAT_DANE)")
    return p


def _suma(roz, znaleziono):
    return f"Znaleziono {znaleziono} = " + " + ".join(f"{k} {roz[k]}" for k in (*baza.STANY, *([baza.CZEKA] if roz[baza.CZEKA] else [])))


def _pisz_powody(powody, pisz):
    for stan, powod, n, przyklady in powody[:ILE_POWODOW]:
        pisz(f"  {stan} {n}: {powod if len(powod) <= DL_POWODU else powod[:DL_POWODU] + '…'} [{przyklady}{' …' if n > 3 else ''}]")
    if len(powody) > ILE_POWODOW:
        pisz(f"  … i {len(powody) - ILE_POWODOW} innych powodów ({", ".join(f"{s}: {n}" for s in baza.STANY if (n := sum(x[2] for x in powody[ILE_POWODOW:] if x[0] == s)))} plików); komplet: indeks stan FOLDER --stan nieodczytane|częściowo|pominięte")


def _pisz_niedostepne(x, pisz):
    if x:
        pisz(f"  UWAGA: {len(x)} folderów lub łączy nie sprawdzono, ich plików nie ma w rozliczeniu: " + "; ".join(f"{a} ({b})" for a, b in x[:5]) + (" …" if len(x) > 5 else ""))


def indeksuj(argi, pisz):
    p = _parser("indeks", "Tworzy lub odświeża indeks folderu")
    p.add_argument("folder")
    p.add_argument("--procesy", type=_od_jednego, help="ile plików czytać naraz (domyślnie według procesora i pamięci)")
    p.add_argument("--limit-czasu", type=_od_jednego, default=przebieg.LIMIT_S, metavar="S", help="najwyżej tyle sekund na plik")
    p.add_argument("--sprawdz-odciski", action="store_true", help="porównaj treść każdego pliku, nie tylko rozmiar i czas")
    a = p.parse_args(argi)
    w = przebieg.odswiez(a.folder, a.baza, a.procesy, a.limit_czasu, a.sprawdz_odciski, pisz)
    pisz(f"Indeks folderu {w['folder']}" + (" – PRZERWANO, ponowne uruchomienie dokończy" if w["przerwano"] else ""))
    pisz(_suma(w["rozliczenie"], w["znaleziono"]) + ("" if w["zgodne"] else "  UWAGA: ROZLICZENIE SIĘ NIE ZGADZA"))
    pisz("Ten przebieg: " + ", ".join(f"{k} {n}" for k, n in w["przebieg"].items() if n or k == "nowe") + f"; odczytano {w['przeczytane_teraz']} plików w {w['czas']:.1f} s, procesów {w['procesy']}")
    _pisz_powody(w["powody"], pisz)
    _pisz_niedostepne(w["niedostepne"], pisz)
    pisz(f"Wyniki: {w['miejsce'] / 'wyniki'}  (numer folderu pliku podaje: indeks stan FOLDER --plik NAZWA)")
    r = w["rozliczenie"]
    braki = r["częściowo"] or r["nieodczytane"] or r[baza.CZEKA] or w["niedostepne"] or any(x[0] == "pominięte" and x[1].startswith("archiwum") for x in w["powody"])
    return 1 if braki or not w["zgodne"] else 0


def szukaj(argi, pisz):
    p = _parser("indeks szukaj", "Szuka w treści i nazwach plików; słowo jest fragmentem, wielkość liter i polskie znaki bez znaczenia")
    p.add_argument("folder", help="folder z indeksem albo jego podfolder")
    p.add_argument("tekst", nargs="+", help="słowa; wszystkie muszą być w jednym miejscu (akapicie, komórce, wierszu arkusza, obiekcie)")
    p.add_argument("--fraza", action="store_true", help="cały tekst jako jeden ciąg")
    p.add_argument("--dokladnie", action="store_true", help="rozróżniaj polskie znaki")
    p.add_argument("--cale", action="store_true", help="tylko całe słowa i liczby (12 nie znajdzie 112 ani 12,5)")
    p.add_argument("--modul", help="np. cad, bim, dokumenty, kosztorys, biuro")
    p.add_argument("--plik", help="fragment ścieżki pliku")
    p.add_argument("--typ", help="typ obiektu, np. TEXT, Akapit, Komórka")
    p.add_argument("--policz", choices=("plik", "typ", "modul", "status"), help="zamiast trafień ich liczba w grupach")
    p.add_argument("--limit", type=_dodatnia, default=20)
    p.add_argument("--od", type=_dodatnia, default=0, help="pomiń tyle pierwszych trafień")
    p.add_argument("--bez-sprawdzania", action="store_true", help="nie porównuj folderu z indeksem")
    a = p.parse_args(argi)
    wiersze, o = szukanie.szukaj(a.folder, a.tekst, a.baza, a.fraza, a.dokladnie, a.cale, a.modul, a.plik, a.typ, a.limit, a.od, a.policz, not a.bez_sprawdzania)
    for w in wiersze:
        pisz(json.dumps(w, ensure_ascii=False))
    zapytanie = " oraz ".join(f"„{s}”" + (f" (także „{v[1]}”)" if len(v := szukanie.warianty(s)) > 1 else "") for s in o["slowa"])
    braki, n = o["braki"], sum(o["braki"].values())
    niepewne = bool(n or o["niedostepne"] or o["przerwany"])
    sw = o["swiezosc"] or {}
    nieaktualny = bool(sw.get("błąd") or any(sw.get(k) for k in ("nowe", "zmienione", "usunięte")))
    if o["razem"]:
        dalej = a.od + len(wiersze)
        pisz(f"# {zapytanie}: trafień {o['razem']} w {o['w_plikach']} plikach; pokazano {len(wiersze)}{' grup' if a.policz else ''} z {o['grup']} (od {a.od})" + (f"; dalej: --od {dalej}" if dalej < o["grup"] else ""))
        if not a.policz and any("wynik" in w for w in wiersze):
            pisz(f"# wyniki dla pytaj i policz: {o['miejsce'] / 'wyniki'}/NUMER_Z_POLA_wynik")
    elif niepewne or nieaktualny:
        pisz(f"# {zapytanie}: brak trafień w przeszukanej części. TO NIE JEST PEWNA ODPOWIEDŹ „nie ma”: patrz niżej")
    else:
        pisz(f"# {zapytanie}: nie znaleziono; przeszukano w całości wszystkie pliki, które mają treść ({o['plikow']} w zakresie)")
    if not o["razem"] and any(c.isdigit() for s in o["slowa"] for c in s):
        pisz("# liczby: arkusze mają wartość bez formatu (12,50 zł to 12.5, a 23% to 0.23), a liczb z geometrii i cech rysunków CAD oraz plików geo indeks nie obejmuje; szukaj ich przez pytaj")
    if o["osobno"]:
        pisz(f"# wszystkie słowa, ale w różnych miejscach, ma {len(o['osobno'])} plików: {', '.join(o['osobno'][:5])}" + (" …" if len(o["osobno"]) > 5 else ""))
    opis = {"częściowo": "przeszukane tylko częściowo", "nieodczytane": "nieodczytane", "pominięte": "archiwa bez rozpakowania", baza.CZEKA: "czekające na odczyt"}
    pisz(f"# nieprzeszukane w całości: {n} z {o['plikow']} plików" + (" (" + ", ".join(f"{opis[k]}: {v}" for k, v in braki.items()) + f"), np. {', '.join(o['przyklady'])}; powody: indeks stan FOLDER" if n else ""))
    if o["niedostepne"]:
        pisz(f"# poza indeksem: {len(o['niedostepne'])} niedostępnych folderów lub łączy, np. {o['niedostepne'][0][0]}")
    if o["przerwany"]:
        pisz("# UWAGA: ostatnie indeksowanie nie dobiegło końca; dokończ je: indeks FOLDER")
    if nieaktualny:
        pisz("# UWAGA: " + (sw.get("błąd") or f"folder zmienił się od indeksowania (nowe {sw['nowe']}, zmienione {sw['zmienione']}, usunięte {sw['usunięte']}); odśwież: indeks FOLDER"))
    return 1 if niepewne or nieaktualny else 0


def stan(argi, pisz):
    p = _parser("indeks stan", "Rozliczenie plików w indeksie i ścieżki wyników")
    p.add_argument("folder", nargs="?", help="bez folderu: spis indeksów")
    p.add_argument("--stan", choices=(*baza.STANY, baza.CZEKA), help="wypisz pliki w tym stanie")
    p.add_argument("--plik", help="wypisz pliki z tym fragmentem ścieżki")
    p.add_argument("--limit", type=_dodatnia, default=50)
    p.add_argument("--od", type=_dodatnia, default=0)
    a = p.parse_args(argi)
    if not a.folder:
        k = baza.korzen(a.baza)
        lista = sorted(k.glob("*/indeks.db")) if k.is_dir() else []
        for x in lista:
            b = baza.otworz(x.parent)
            pisz(json.dumps({"folder": baza.meta(b, "folder"), "koniec": baza.meta(b, "koniec"), **baza.rozliczenie(b), "indeks": str(x.parent)}, ensure_ascii=False))
            b.close()
        pisz(f"# indeksów: {len(lista)} w {k}")
        return 0
    m, podfolder = baza.znajdz(a.folder, a.baza)
    b = baza.otworz(m)
    try:
        wszystkie = b.execute("SELECT * FROM pliki WHERE substr(sciezka, 1, ?)=? ORDER BY sciezka", (len(podfolder), podfolder)).fetchall()
        roz = {s: sum(w["stan"] == s for w in wszystkie) for s in (*baza.STANY, baza.CZEKA)}
        if a.stan or a.plik:
            f = szukanie.bez_ogonkow(szukanie.czysty(a.plik or "").replace("\\", "/"))
            traf = [w for w in wszystkie if (not a.stan or w["stan"] == a.stan) and f in szukanie.bez_ogonkow(w["sciezka"])]
            for w in traf[a.od:a.od + a.limit]:
                pisz(json.dumps({"plik": w["sciezka"], "stan": w["stan"], **{k: w[k] for k in ("powod", "modul", "format", "niepewne") if w[k]},
                                 **({"obiektow": w["obiektow"], "wynik": str(m / "wyniki" / f"{w['id']:06}")} if w["wynik"] and w["stan"] != baza.CZEKA else {})}, ensure_ascii=False))
            dalej = a.od + len(traf[a.od:a.od + a.limit])
            pisz(f"# pokazano {dalej - min(a.od, dalej)} z {len(traf)} plików (od {a.od})" + (f"; dalej: --od {dalej}" if dalej < len(traf) else ""))
        else:
            pisz(f"Indeks {baza.meta(b, 'folder')}" + (f", podfolder {podfolder}" if podfolder else "") + f"; ukończony: {baza.meta(b, 'koniec')}")
            pisz(_suma(roz, len(wszystkie)))
            wg = {}
            for w in wszystkie:
                if w["modul"]:
                    wg[w["modul"], w["format"]] = wg.get((w["modul"], w["format"]), 0) + 1
            if wg:
                pisz("Formaty: " + ", ".join(f"{k[0]}/{k[1]} {n}" for k, n in sorted(wg.items())))
            niep = [w for w in wszystkie if w["niepewne"]]
            if niep:
                pisz(f"Z miejscami niepewnymi (treść jest w indeksie, ale wymaga sprawdzenia): {len(niep)} plików, np. {', '.join(w['sciezka'] for w in niep[:3])}")
            _pisz_powody(przebieg.powody(b, "(brak=1 OR stan='pominięte') AND substr(sciezka, 1, ?)=?", (len(podfolder), podfolder)), pisz)
        nied = json.loads(baza.meta(b, "niedostępne") or "[]")
        _pisz_niedostepne(nied, pisz)
        sw = szukanie.swiezosc(b)
        if sw.get("błąd") or any(sw.values()):
            pisz("UWAGA: " + (sw.get("błąd") or "folder zmienił się od indeksowania: " + ", ".join(f"{k} {n}" for k, n in sw.items()) + "; odśwież: indeks FOLDER"))
        return 1 if nied or sw.get("błąd") or any(sw.values()) or any(w["brak"] or w["stan"] == baza.CZEKA for w in wszystkie) else 0
    finally:
        b.close()


def main(argi, pisz=print):
    if not argi or argi[0] in ("-h", "--help"):
        pisz(__doc__)
        return 0 if argi else 2
    try:
        if argi[0] in ("szukaj", "stan"):
            return (szukaj if argi[0] == "szukaj" else stan)(argi[1:], pisz)
        return indeksuj(argi, pisz)
    except BladCzytnika as e:
        pisz(f"BŁĄD: {e}")
        return 2
    except SystemExit as e:  # argparse
        return e.code if isinstance(e.code, int) else 2


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        if s:
            s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
