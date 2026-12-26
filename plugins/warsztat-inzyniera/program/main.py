"""Warsztat inżyniera, wiersz poleceń:
  main.py PLIK... [--wynik FOLDER]          odczyt pliku do dane.json, tabele.xlsx i raport.html
  main.py pytaj FOLDER podsumowanie         wybiórcze czytanie wyniku
  main.py policz FOLDER LISTA --pole POLE   suma, liczba, min, max, średnia, także w grupach
  main.py indeks FOLDER                     cały folder: odczyt wszystkich plików i wyszukiwanie (indeks szukaj, indeks stan)
  main.py rewizje A B                       co się zmieniło między dwiema wersjami pliku
  main.py zamien PLIK_LUB_FOLDER --na DWG   DWG i DXF na inny typ lub wersję (ODA)
  main.py przedmiar PLIK                    ilości z rysunku lub modelu do XLSX
  main.py zgodnosc PRZEDMIAR KOSZTORYS      przedmiar względem kosztorysu
  main.py opoznienie PLIK ZADANIE --dni N   nowe daty harmonogramu po opóźnieniu zadania
  main.py pisma wzor|utworz|wypelnij        dokumenty budowy DOCX i XLSX z danych
  main.py licz "a*b/2" a=3 b=4,5            rachunek na podanych liczbach
  main.py przelicz 12,5 m mm                zamiana jednostek
  main.py dni 2026-01-05 2026-03-01         różnica dat"""
import argparse
import sys

from pathlib import Path

from rdzen import PROGRAM, WERSJA, rejestr


def wiersz(argi):
    from rdzen.zapis import zapisz
    a = argparse.ArgumentParser(prog=PROGRAM, description="Dokładny odczyt plików budowlanych; format rozpoznawany po treści",
                                argument_default=argparse.SUPPRESS)  # moduł dostaje tylko opcje podane przez użytkownika
    a.add_argument("pliki", nargs="+", help=f"pliki do odczytania ({', '.join(rejestr.formaty())})")
    a.add_argument("--wynik", help="folder na wyniki (domyślnie obok pliku)")
    a.add_argument("--kodowanie", help="kodowanie tekstów, gdy plik podaje błędne (np. cp1250, cp852, utf-8)")
    a.add_argument("--wersja", action="version", version=f"{PROGRAM} {WERSJA}")
    for _, s in rejestr.silniki():
        s.parametry(a)
    opcje = vars(a.parse_args(argi))
    pliki, folder = opcje.pop("pliki"), opcje.pop("wynik", None)
    if folder and Path(folder).exists() and not Path(folder).is_dir():
        a.error(f"--wynik to nie jest folder: {folder}")

    def pisz(t):
        if sys.stdout:
            print(t, flush=True)
    kod = 0
    for p in pliki:
        try:
            w = rejestr.odczytaj(p, pisz, **opcje)
            pisz(f"{p}\n  " + "\n  ".join(w.wnioski()) + f"\n  Wyniki: {zapisz(w, p, folder, pisz)}")
            kod = max(kod, 0 if w.dane.bilans["zgodny"] else 1)
        except Exception as e:
            pisz(f"{p}\n  BŁĄD: {e}")
            kod = 2
    return kod


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        if s:
            s.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:2] == ["pytaj"]:
        from rdzen.pytaj import pytaj
        sys.exit(pytaj(sys.argv[2:]))
    if sys.argv[1:2] and sys.argv[1] in ("policz", "licz", "przelicz", "dni"):
        from rdzen import policz
        sys.exit(getattr(policz, sys.argv[1])(sys.argv[2:]))
    if sys.argv[1:2] == ["indeks"]:
        from indeks import polecenie
        sys.exit(polecenie.main(sys.argv[2:]))
    if sys.argv[1:2] == ["zamien"]:
        from cad import zamiana
        sys.exit(zamiana.main(sys.argv[2:]))
    if sys.argv[1:2] == ["opoznienie"]:
        from harmonogram import opoznienie
        sys.exit(opoznienie.main(sys.argv[2:]))
    if sys.argv[1:2] == ["pisma"]:
        from pisma import polecenie
        sys.exit(polecenie.main(sys.argv[2:]))
    if sys.argv[1:2] and sys.argv[1] in ("rewizje", "przedmiar", "zgodnosc"):
        from zestawienia import polecenie
        sys.exit(polecenie.main(sys.argv[1:]))
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(wiersz(sys.argv[1:]))
