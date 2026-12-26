"""Dokumenty budowy z danych:
  wzor [RODZAJ] [--wynik FOLDER]                pusty plik danych JSON z opisem pól; bez RODZAJU lista rodzajów
  utworz DANE.json [--wynik FOLDER]             DOCX (dla obmiaru także XLSX z formułami) i plik śladu
  wypelnij SZABLON.docx DANE.json [--wynik FOLDER]   własny szablon ze znacznikami {{pole}} i {{lista.pole}}"""
import argparse
import json
import zipfile
import zlib
from decimal import Decimal
from pathlib import Path

from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError

from pisma import dokument, obmiar, rodzaje, szablon
from pisma.wartosci import SPRAWDZ, ZNAK, Wartosc, Zrodlo, fizyczna, napis, specjalny, wczytaj_dane
from rdzen import PROGRAM, WERSJA, policz

LIMIT = 40


class Blad(Exception):
    pass


def _zapisz(folder, nazwa, pliki):
    """Zapis pod pierwszą wolną nazwą; istniejącego pliku nigdy nie nadpisuje. pliki: {końcówka: bajty}."""
    folder.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        rdzen = nazwa + (f"_{n}" if n > 1 else "")
        cele = {folder / (rdzen + k): b for k, b in pliki.items()}
        n += 1
        if any(c.exists() for c in cele):
            continue
        nowe = []
        try:
            for c, b in cele.items():
                with open(c, "xb") as f:
                    nowe.append(c)
                    f.write(b)
            return nowe
        except BaseException as e:
            for c in nowe:  # tylko pliki utworzone przed chwilą
                c.unlink()
            if not isinstance(e, FileExistsError):
                raise


def _json(d):
    return json.dumps(d, ensure_ascii=False, indent=1, default=str).encode("utf-8")


def _pusta(v):
    return not isinstance(v, (bool, int, Decimal)) and (not v or isinstance(v, str) and not v.strip(" ._…?")
                                              or isinstance(v, list) and all(isinstance(x, dict) and all(map(_pusta, x.values())) for x in v))


def _tabela(zr, d, p, v, nieznane):
    """Tabela z listy; zdanie zamiast listy (np. „nie stwierdzono”) zostaje zdaniem."""
    if isinstance(v, str) or not v or specjalny(v) or not isinstance(v, list):
        dokument.akapity(d, zr.wartosc(v, p.klucz, wymagane=p.wymagane))
        return
    wiersze = []
    for i, w in enumerate(v, 1):
        a = f"{p.klucz}[{i}]"
        if not isinstance(w, dict) or specjalny(w):
            if len(p.kolumny) > 1:
                zr.brak(a, "wiersz ma być słownikiem {…} z polami: " + ", ".join(k.klucz for k, _ in p.kolumny))
            w = {p.kolumny[0][0].klucz: w}
        nieznane += [f"{a}.{k}" for k in w if k not in {q.klucz for q, _ in p.kolumny} and not k.startswith("_")]
        if all(_pusta(x) for x in w.values()):
            zr.brak(a, "cały wiersz pusty", p.wymagane)
            wiersze.append([str(i)] + [Wartosc("", ZNAK)] * len(p.kolumny))
            continue
        kom = {}
        for q, _ in p.kolumny:
            if q.klucz == "jm" and _pusta(w.get("jm")) and kom["ilosc"].jednostka:  # jednostka z odwołania albo podana przy liczbie
                kom["jm"] = Wartosc(kom["ilosc"].jednostka)
            else:
                kom[q.klucz] = zr.wartosc(w.get(q.klucz), f"{a}.{q.klucz}", q.typ, q.wymagane)
        x = kom.get("ilosc")
        if x is not None and x.liczba is not None and isinstance(w["ilosc"], dict) and w["ilosc"].get("dzialanie") == "liczba" and fizyczna(kom["jm"].tekst):
            zr.brak(f"{a}.ilosc", f"liczba sztuk, a w kolumnie Jm jest {kom['jm'].tekst}")
            kom["ilosc"] = x._replace(brak=SPRAWDZ)
        if x is not None and x.jednostka:
            jm = kom["jm"]
            if policz._norm(jm.tekst) != policz._norm(x.jednostka):
                zr.brak(f"{a}.ilosc", f"jednostka ilości ({x.jednostka}) inna niż w kolumnie Jm ({jm.tekst or 'pusta'})")
                x = x._replace(brak=SPRAWDZ)
            else:
                x = x._replace(tekst=napis(x.liczba))
            kom["ilosc"] = x
        wiersze.append([str(i), *kom.values()])
    dokument.tabela(d, ["Lp.", *(q.etykieta for q, _ in p.kolumny)], [1, *(s for _, s in p.kolumny)], wiersze,
                    prawe=[i for i, (q, _) in enumerate(p.kolumny, 1) if q.typ == "liczba"])


def _tabela_obmiaru(d, poz):
    wiersze, grube = [], []
    for i, p in enumerate(poz, 1):
        grube.append(len(wiersze))
        wiersze.append([str(i), p.podstawa, p.opis, "", "", p.jm])
        for w in p.wiersze:
            wiersze.append(["", "", w.opis, w.dzialanie, Wartosc("", ZNAK) if w.wynik is None else napis(w.wynik), ""])
        wiersze.append(["", "", f"Razem poz. {i}", "", Wartosc("", ZNAK) if p.razem is None else Wartosc(napis(p.razem), SPRAWDZ if p.niepewne else ""), p.jm._replace(brak="") if p.jm.tekst else ""])
        grube.append(len(wiersze) - 1)
    dokument.tabela(d, ["Lp.", "Podstawa", "Opis / miejsce", "Działanie", "Ilość", "Jm"], [1, 2.3, 4.8, 4.3, 3.2, 1.4], wiersze, prawe=(4,), grube=grube)


def _utworz(dane, folder, pisz):
    d, sha = wczytaj_dane(dane)
    nazwa = d.get("rodzaj")
    if not isinstance(nazwa, str) or nazwa not in rodzaje.RODZAJE:
        raise Blad(f"nieznany „rodzaj” w danych: {nazwa}. Dostępne: {', '.join(rodzaje.RODZAJE)}")
    r, zr = rodzaje.RODZAJE[nazwa], Zrodlo(dane.resolve().parent)
    nieznane = [k for k in d if k not in {p.klucz for p in rodzaje.pola(nazwa)} | {"rodzaj", "podpisy"} and not k.startswith("_")]
    # Najpierw pola proste: nagłówek strony i XLSX potrzebują ich przed układem dokumentu.
    proste = {p.klucz: zr.wartosc(d.get(p.klucz), p.klucz, p.typ, p.wymagane) for p in rodzaje.pola(nazwa) if not p.kolumny}
    od, do = (proste.get(k) for k in ("okres_od", "okres_do"))
    if od and do and not od.brak and not do.brak and od.tekst.split(".")[::-1] > do.tekst.split(".")[::-1] and "." in od.tekst and "." in do.tekst:
        zr.brak("okres_do", f"wcześniejszy niż początek okresu ({od.tekst})")
        proste["okres_do"] = do._replace(brak=SPRAWDZ)
    doc = dokument.nowy(r.tytul, proste["numer"])
    pliki, uwaga, poz, miejsca = {}, "", [], None
    if nazwa == "obmiar":
        m = proste["miejsca"].liczba
        if m is not None and (m != m.to_integral() or not 0 <= m <= 6):
            zr.brak("miejsca", "liczba całkowita od 0 do 6; użyto pełnej dokładności")
            proste["miejsca"] = proste["miejsca"]._replace(brak=SPRAWDZ)
        elif m is not None:
            miejsca = int(m)
        uwaga = (f"Wynik każdego działania zaokrąglono do {miejsca} miejsc po przecinku (połówki w górę)" if miejsca is not None else "Wyników nie zaokrąglano (ułamki okresowe do 12 miejsc)") + "; ilość pozycji jest sumą tych wyników."
    for naglowek, pola in r.sekcje:
        if naglowek:
            doc.add_paragraph(naglowek, "Heading 1")
        tabelka = [(p.etykieta, proste[p.klucz]) for p in pola if not p.kolumny and p.typ != "dlugi"]
        if tabelka:
            dokument.pola(doc, tabelka)
        for p in pola:
            if p.kolumny or p.typ == "dlugi":
                doc.add_paragraph(p.etykieta, "Heading 1")
            if p.klucz == "pozycje":
                lista = d.get("pozycje")
                if not isinstance(lista, list) or not lista:
                    zr.brak("pozycje", "puste" if not lista else "ma być listą pozycji […]; tej treści nie ma w dokumencie")
                    lista = [{}]
                poz = obmiar.pozycje(zr, lista, miejsca, nieznane)
                _tabela_obmiaru(doc, poz)
                doc.add_paragraph(uwaga)
            elif p.kolumny:
                _tabela(zr, doc, p, d.get(p.klucz), nieznane)
            elif p.typ == "dlugi":
                dokument.akapity(doc, proste[p.klucz])
        if not pola:  # część dla zamawiającego: pusta z założenia, nie jest brakiem
            dokument.tabela(doc, None, (5, 12), [["Status wniosku", "☐ zatwierdzono    ☐ zatwierdzono z uwagami    ☐ nie zatwierdzono"], ["Uwagi", "\n\n"]])
    role = d.get("podpisy", list(r.podpisy))
    if not isinstance(role, list) or not role:
        role = [role if isinstance(role, str) else None]
    dokument.podpisy(doc, [zr.wartosc(x, f"podpisy[{i}]") for i, x in enumerate(role, 1)])
    pliki[".docx"] = dokument.bajty(doc)
    if nazwa == "obmiar":
        naglowek = [(p.etykieta, proste[p.klucz]) for p in rodzaje.pola(nazwa) if p.klucz in proste]
        pliki[".xlsx"] = obmiar.arkusz(r.tytul, naglowek, poz, miejsca, uwaga)
    return _koniec(dane, sha, zr, pliki, folder or dane.parent, dane.stem, {"rodzaj": nazwa}, {"Nieznane pola w danych (nie weszły do dokumentu)": nieznane}, pisz)


def _wypelnij(plik, dane, folder, pisz):
    d, sha = wczytaj_dane(dane)
    zr = Zrodlo(dane.resolve().parent)
    try:
        wynik, r = szablon.wypelnij(plik.read_bytes(), d, zr)
    except (zipfile.BadZipFile, PackageNotFoundError, XMLSyntaxError, KeyError, ValueError, EOFError, zlib.error) as e:
        raise Blad(f"nie da się odczytać szablonu {plik.name} jako dokumentu DOCX ({type(e).__name__}: {str(e)[:150]})") from e
    pisz(f"Znaczników wypełnionych lub oznaczonych: {r['znacznikow']}")
    wykazy = {"Znaczniki nieznane": [f"{k}: {v}" for k, v in r["nieznane"].items()], "Znaczniki uszkodzone (zostały bez zmian)": r["uszkodzone"],
              "Znaczniki w częściach nieobsługiwanych (część: liczba)": r["poza"], "Pola niewykorzystane": r["niewykorzystane"]}
    if not r["znacznikow"]:
        wykazy["Uwaga"] = ["szablon nie ma żadnego znacznika {{pole}}"]
    return _koniec(dane, sha, zr, {".docx": wynik}, folder or dane.parent, f"{plik.stem}_{dane.stem}", {"szablon": str(plik.resolve())}, wykazy, pisz)


def _koniec(dane, sha, zr, pliki, folder, nazwa, opis, wykazy, pisz):
    """Zapis plików, a na końcu wykazy braków z liczbą."""
    wykazy = {"Braki (w dokumencie: " + ZNAK + ")": [f"{b['pole']}: {b['powod']}" + (" (nieobowiązkowe)" if b.get("nieobowiązkowe") else "") for b in zr.braki], **wykazy}
    slad = {"program": f"{PROGRAM} {WERSJA}", **opis, "dane": str(dane.resolve()), "sha256_danych": sha, "liczby": zr.slad, "wykazy": wykazy}
    pliki["_slad.json"] = _json(slad)
    for c in _zapisz(Path(folder), nazwa, pliki):
        pisz(f"Zapisano: {c}")
    ze_skryptu = sum(any(x["pochodzenie"] == "skrypt" for x in (s, *(s["liczby"].values() if "liczby" in s else ()))) for s in zr.slad)
    pisz(f"Wartości z liczbami: {len(zr.slad)}, w tym ze skryptu (choćby w części) {ze_skryptu}, tylko z danych użytkownika {len(zr.slad) - ze_skryptu}")
    for n, w in wykazy.items():
        if w:
            pisz(f"{n}: {len(w)}")
            for x in w[:LIMIT]:
                pisz(f"  - {x}")
            if len(w) > LIMIT:
                pisz(f"  … pokazano {LIMIT} z {len(w)}; całość w pliku śladu")
    return 1 if any(wykazy.values()) else 0


def _wzor(rodzaj, folder, pisz):
    if rodzaj is None:
        for k, r in rodzaje.RODZAJE.items():
            pisz(f"{k}: {r.tytul}")
        return 0
    c, = _zapisz(folder or Path.cwd(), rodzaj, {".json": _json(rodzaje.wzor(rodzaj))})
    pp = rodzaje.pola(rodzaj)
    pisz(f"Zapisano: {c}")
    pisz(f"Pól: {len(pp)}, wymagane {sum(p.wymagane for p in pp)}: {', '.join(p.klucz for p in pp if p.wymagane)}")
    return 0


def main(argi, pisz=print):
    p = argparse.ArgumentParser(prog="pisma", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="co", required=True)
    w = s.add_parser("wzor")
    w.add_argument("rodzaj", nargs="?", choices=list(rodzaje.RODZAJE))
    u = s.add_parser("utworz")
    z = s.add_parser("wypelnij")
    z.add_argument("szablon", type=Path)
    for x in (u, z):
        x.add_argument("dane", type=Path)
    for x in (w, u, z):
        x.add_argument("--wynik", type=Path, help="folder na wyniki (domyślnie obok danych, a dla wzoru bieżący)")
    try:
        a = p.parse_args(argi)
    except SystemExit as e:
        return e.code or 0
    try:
        if a.co == "wzor":
            return _wzor(a.rodzaj, a.wynik, pisz)
        return _utworz(a.dane, a.wynik, pisz) if a.co == "utworz" else _wypelnij(a.szablon, a.dane, a.wynik, pisz)
    except (Blad, OSError, ValueError, RecursionError) as e:
        pisz(f"BŁĄD: {e or type(e).__name__}")
        return 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
