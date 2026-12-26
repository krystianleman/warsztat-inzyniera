"""Zamiana rysunków DWG i DXF na inny typ lub wersję przez ODA File Converter. Oryginały zostają bez zmian.
Kod wyjścia: 0 = wszystkie zamienione, 1 = są pliki niezamienione albo z zastrzeżeniem, 2 = błąd użycia."""
import argparse
import re
import shutil
import sys
import tempfile
from pathlib import Path

from cad.czytniki import oda
from rdzen import INSTALATOR
from rdzen.narzedzia import BladCzytnika, kopia_robocza

BINARNY = b"AutoCAD Binary DXF"


def _wersja(t):
    """„2018”, „R12” i „ACAD2018” to ta sama nazwa co w oknie zapisu AutoCAD."""
    n = "ACAD" + re.sub(r"^(ACAD|R)", "", t.strip().upper())
    if n not in oda.WERSJE:
        raise argparse.ArgumentTypeError(f"nie ma wersji {t}; dostępne: {', '.join(w[4:] for w in oda.WERSJE)} (nowszy AutoCAD też zapisuje i czyta 2018)")
    return n


def rozpoznaj(plik):
    """(typ, kod wersji) z treści pliku, nie z nazwy."""
    with open(plik, "rb") as f:
        p = f.read(1 << 16)
    if re.match(rb"AC1\d\d\d", p):
        return "DWG", p[:6].decode()
    if p.startswith(BINARNY):
        m = re.search(rb"\$ACADVER\0\x01\0?(AC\d{4})", p)
        return "DXB", m[1].decode() if m else ""
    if re.search(rb"(?m)^\s*0\s*\r?\n\s*SECTION\s*$", p):
        m = re.search(rb"\$ACADVER\s+1\s+(AC\d{4})", p)
        return "DXF", m[1].decode() if m else ""
    return None, ""


def zamien(plik, cel, wersja, typ, napraw):
    """Zwraca uwagi. Wynik trafia na miejsce dopiero po kontroli, więc przerwanie nie zostawia połowy pliku."""
    z, kod = rozpoznaj(plik)
    if not z:
        raise BladCzytnika("treść nie jest rysunkiem DWG ani DXF")
    if cel.exists():
        raise BladCzytnika(f"plik wynikowy już istnieje, nie nadpisuję: {cel}")
    with kopia_robocza(plik, "rysunek" + (".dwg" if z == "DWG" else ".dxf")) as (kat, kopia, _):
        wynik, _, uwagi = oda.przeksztalc(kopia, kat, wersja, typ, napraw)
        jest, w = rozpoznaj(wynik)
        if (jest, w) != (typ, oda.WERSJE[wersja]):
            raise BladCzytnika(f"ODA zapisał {jest or 'nieznany plik'} {w or 'bez wersji'} zamiast {typ} {oda.WERSJE[wersja]}")
        if typ == "DXF" and not wynik.read_bytes().rstrip().endswith(b"EOF"):
            raise BladCzytnika("ODA zapisał plik niepełny (brak końca DXF)")
        if kod and oda.WERSJE[wersja] < kod:
            uwagi.append(f"zapis do starszej wersji ({kod} na {oda.WERSJE[wersja]}): nowsze obiekty mogły zostać rozbite lub pominięte")
        cel.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cel.parent, prefix="zamiana_") as t:
            shutil.copyfile(wynik, Path(t) / cel.name)
            try:
                (Path(t) / cel.name).rename(cel)
            except FileExistsError:
                raise BladCzytnika(f"plik wynikowy już istnieje, nie nadpisuję: {cel}") from None
    return uwagi


def _main(argi, pisz):
    p = argparse.ArgumentParser(prog="zamien", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("wejscie", nargs="+", type=Path, help="pliki DWG lub DXF albo foldery")
    p.add_argument("--na", required=True, type=str.upper, choices=list(oda.TYPY), help="typ wyniku; DXB = binarny DXF")
    p.add_argument("--wersja", type=_wersja, default="ACAD2018", help="wersja wyniku, np. 2018, 2010, R12 (domyślnie 2018)")
    p.add_argument("--wynik", type=Path, help="folder na wyniki (domyślnie „zamienione” obok pliku lub w podanym folderze)")
    p.add_argument("--podfoldery", action="store_true", help="także rysunki z podfolderów, z zachowaniem układu folderów")
    p.add_argument("--napraw", action="store_true", help="ODA naprawia plik przy odczycie; treść może się zmienić")
    a = p.parse_args(argi)
    if a.wynik and a.wynik.exists() and not a.wynik.is_dir():
        p.error(f"--wynik to nie jest folder: {a.wynik}")
    praca = []
    for w in a.wejscie:
        if w.is_dir():
            baza = a.wynik or w / "zamienione"
            zn = [x for x in sorted((w.rglob if a.podfoldery else w.glob)("*")) if x.suffix.lower() in (".dwg", ".dxf") and x.is_file() and baza.resolve() not in x.resolve().parents]
            if not zn:
                p.error(f"w folderze nie ma plików DWG ani DXF: {w}")
            praca += [(x, baza / x.relative_to(w)) for x in zn]
        elif w.is_file():
            praca.append((w, (a.wynik or w.parent / "zamienione") / w.name))
        else:
            p.error(f"nie ma takiego pliku ani folderu: {w}")
    if not oda.znajdz():
        raise BladCzytnika(f"brak ODA File Converter, a tylko on zapisuje DWG. Pobiera go instalator ze strony {INSTALATOR}")
    dobre = zastrz = 0
    for x, cel in praca:
        cel = cel.with_name(cel.stem + oda.TYPY[a.na])
        try:
            uw = zamien(x, cel, a.wersja, a.na, a.napraw)
        except (BladCzytnika, OSError) as e:
            pisz(f"NIEZAMIENIONY: {x}\n  powód: {e}")
            continue
        dobre += 1
        zastrz += bool(uw)
        pisz(f"ZAMIENIONY: {x}\n  wynik: {cel} ({a.na}, {a.wersja[4:]}, {cel.stat().st_size} bajtów)" + "".join(f"\n  UWAGA: {u}" for u in uw))
    pisz(f"Plików: {len(praca)}, zamienionych: {dobre}, w tym z zastrzeżeniem: {zastrz}, niezamienionych: {len(praca) - dobre}."
         + (" Włączono naprawę, więc treść może różnić się od oryginału." if a.napraw else "") + " Oryginały bez zmian.")
    return int(dobre < len(praca) or bool(zastrz))


def main(argi, pisz=print):
    try:
        return _main(argi, pisz)
    except BladCzytnika as e:
        pisz(f"BŁĄD: {e}")
        return 2
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
