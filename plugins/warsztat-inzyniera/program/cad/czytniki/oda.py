"""ODA File Converter: rozpakowany przez warsztat.py do folderu danych albo zainstalowany przez użytkownika."""
import glob
import os
import shutil
from pathlib import Path

from rdzen.narzedzia import BladCzytnika, uruchom

NAZWA = "ODA"
FORMATY = {
    "AC1009": "ACAD12", "AC1012": "ACAD13", "AC1014": "ACAD14", "AC1015": "ACAD2000",
    "AC1018": "ACAD2004", "AC1021": "ACAD2007", "AC1024": "ACAD2010",
    "AC1027": "ACAD2013", "AC1032": "ACAD2018",
}

# Każda para wersja i typ sprawdzona uruchomieniem na ODA 27.11.0; nieznana nazwa zawiesza program. DXB = binarny DXF.
# ACAD9 i ACAD10 ODA też zna, ale przy zapisie do DWG (ACAD9 także do DXB) zawisa, więc ich nie ma na liście.
WERSJE = {v: k for k, v in FORMATY.items()}
TYPY = {"DWG": ".dwg", "DXF": ".dxf", "DXB": ".dxf"}


def znajdz():
    wskazany = os.environ.get("ODA_FILE_CONVERTER")
    if wskazany and Path(wskazany).is_file():
        return Path(wskazany)
    dane = os.environ.get("WARSZTAT_DANE")
    kandydaci = glob.glob(os.path.join(glob.escape(dane), "oda", "*", "ODAFileConverter.exe")) if dane else []
    if kandydaci:
        return Path(max(kandydaci, key=os.path.getmtime))
    for zm in ("ProgramFiles", "ProgramFiles(x86)"):
        baza = os.environ.get(zm)
        if baza:
            kandydaci += glob.glob(os.path.join(glob.escape(baza), "ODA", "*", "ODAFileConverter.exe"))
    if kandydaci:
        return Path(max(kandydaci, key=os.path.getmtime))
    p = shutil.which("ODAFileConverter")
    return Path(p) if p else None


def wersja(exe):
    return exe.parent.name.replace("ODAFileConverter", "").strip() or "nieznana"


def limit(plik):
    """Zwykle wystarczają ułamki sekundy; zapas rośnie z wielkością pliku, żeby nie przerwać dużego rysunku."""
    return 120 + 10 * (plik.stat().st_size >> 20)


def przeksztalc(plik, roboczy, wersja_wy, typ="DXF", napraw=False):
    """Jedno uruchomienie ODA na jednym pliku. Zwraca (wynik w folderze roboczym, komunikaty, uwagi).

    Na złych argumentach ODA czeka bez końca na niewidocznym oknie, dlatego wszystko sprawdzamy przed startem,
    a filtr to dokładna nazwa skopiowanego pliku. Kod wyjścia bywa 0 także przy błędzie."""
    if wersja_wy not in WERSJE:
        raise BladCzytnika(f"ODA nie zapisuje wersji {wersja_wy}; dostępne: {', '.join(WERSJE)}")
    if typ not in TYPY:
        raise BladCzytnika(f"ODA nie zapisuje typu {typ}; dostępne: {', '.join(TYPY)}")
    exe = znajdz()
    if not exe:
        raise BladCzytnika("ODA File Converter nie jest zainstalowany")
    we, wy = roboczy / "oda_we", roboczy / "oda_wy"
    we.mkdir(parents=True)
    wy.mkdir()
    kopia = we / f"rysunek{plik.suffix.lower()}"
    shutil.copyfile(plik, kopia)
    # Parametry: podfoldery = 0, naprawa pliku = 0/1, filtr.
    kod, kom = uruchom([exe, we, wy, wersja_wy, typ, "0", str(int(napraw)), kopia.name], roboczy, limit=limit(plik))
    wynik = wy / f"rysunek{TYPY[typ]}"
    bledy = [" ".join(b.read_text("utf-8", "replace").split())[:500] for b in sorted(wy.glob("*.err"))]
    if not wynik.is_file() or wynik.stat().st_size == 0:
        raise BladCzytnika(f"ODA nie utworzył {typ} (kod {kod}): {' | '.join(bledy) or kom.strip()[-400:] or 'bez podania powodu'}")
    uwagi = [f"ODA zakończył się kodem {kod}"] if kod else []
    return wynik, kom, uwagi + ["ODA: " + b for b in bledy]


def konwertuj(rysunek, roboczy, kod_wersji, format="dwg"):
    """Dla silnika: DWG lub DXF na DXF tej samej wersji, bez naprawiania."""
    if kod_wersji not in FORMATY:
        raise BladCzytnika(f"wersja {kod_wersji} nie jest obsługiwana przez ten czytnik")
    if rysunek.suffix.lower() != f".{format}":
        raise BladCzytnika(f"plik {rysunek.name} nie ma rozszerzenia .{format}")
    dxf, kom, uwagi = przeksztalc(rysunek, roboczy, FORMATY[kod_wersji])
    return dxf, None, kom, uwagi
