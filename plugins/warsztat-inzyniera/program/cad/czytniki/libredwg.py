"""LibreDWG: DWG -> DXF oraz niezależnie DWG -> JSON."""
import json
import os
import shutil
from pathlib import Path

from rdzen import INSTALATOR
from rdzen.narzedzia import BladCzytnika, katalog_programu, uruchom

NAZWA = "LibreDWG"


def znajdz():
    dane = os.environ.get("WARSZTAT_DANE")  # tu rozkłada go instalator
    for k in ([Path(dane) / "libredwg"] if dane else []) + [katalog_programu() / "narzedzia" / "libredwg"]:
        if (k / "dwg2dxf.exe").is_file() and (k / "dwgread.exe").is_file():
            return k
    p = shutil.which("dwg2dxf")
    if p and shutil.which("dwgread", path=str(Path(p).parent)):
        return Path(p).parent
    return None


def wersja(kat):
    try:
        return uruchom([kat / "dwg2dxf", "--version"], kat)[1].split()[-1]
    except (BladCzytnika, IndexError):
        return "nieznana"


def konwertuj(dwg, roboczy):
    """Zwraca (plik_dxf, spis_json albo None, komunikaty, uwagi)."""
    kat = znajdz()
    if not kat:
        raise BladCzytnika(f"brak konwertera LibreDWG, więc DWG nie da się odczytać. Wtyczka go nie zawiera; użytkownik uruchamia instalator ze strony {INSTALATOR}")
    dxf, js = roboczy / "libredwg.dxf", roboczy / "libredwg.json"
    kod, kom = uruchom([kat / "dwg2dxf", "-y", "-o", dxf, dwg], roboczy)
    if not dxf.is_file() or dxf.stat().st_size == 0:
        raise BladCzytnika(f"LibreDWG nie utworzył DXF (kod {kod}): {kom.strip()[-400:]}")
    uwagi = []
    if kod:
        uwagi.append(f"dwg2dxf zakończył się kodem {kod}; wynik może być niepełny")
    spis = None
    try:
        kod, _ = uruchom([kat / "dwgread", "-O", "JSON", "-o", js, dwg], roboczy)
        if kod:
            uwagi.append(f"dwgread zakończył się kodem {kod}; spis obiektów może być niepełny")
        dane = js.read_bytes()
        try:
            tekst = dane.decode("utf-8")
        except UnicodeDecodeError as e:
            uwagi.append(f"spis JSON zawiera błędne znaki ({e.reason}); zastąpiono je znakiem \ufffd")
            tekst = dane.decode("utf-8", "replace")
        spis = json.loads(tekst, strict=False)
    except (BladCzytnika, OSError, ValueError) as e:
        uwagi.append(f"nie udało się odczytać spisu JSON ({e}); bilans opiera się tylko na DXF")
    return dxf, spis, kom, uwagi
