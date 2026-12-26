"""Uruchamia Warsztat inżyniera w środowisku przygotowanym przez instalator. Niczego nie pobiera ani nie instaluje.
Działa na samym Pythonie 3.12+ (bez bibliotek):
  warsztat.py [--dane FOLDER] PLIK... | pytaj | policz | licz | przelicz | dni | …   jak main.py
  warsztat.py stan                      co jest zainstalowane, a czego brakuje (JSON)
Folder danych: --dane, zmienna WARSZTAT_DANE albo ~/.warsztat-inzyniera. Braki uzupełnia instalator (rdzen.INSTALATOR)."""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from rdzen import INSTALATOR

TU = Path(__file__).resolve().parent
PODSTAWA = ("xlsxwriter", "openpyxl", "python-docx")
BIBLIOTEKI = {
    "cad": ("ezdxf",), "bim": ("ifcopenshell", "ifctester", "xmlschema", "numpy"), "harmonogram": ("lxml",),
    "dokumenty": ("pypdfium2", "pdfplumber"), "kosztorys": (), "biuro": ("lxml",),
    "geo": ("lxml", "pyproj", "laspy", "rasterio", "scipy", "shapely", "numpy"),
    "obliczenia": ("PyNiteFEA", "sectionproperties", "scipy", "numpy"),
    "mpp": ("mpxj",),  # pliki MS Project .mpp; potrzebna też Java
    "oda": (),  # drugi, niezależny konwerter DWG; bez niego działa LibreDWG
}
ROZSZERZENIA = {
    ".ifc": "bim", ".ifczip": "bim", ".ifcxml": "bim", ".ids": "bim", ".xer": "harmonogram", 
    ".pdf": "dokumenty", ".ath": "kosztorys", ".xlsx": "biuro", ".xlsm": "biuro", ".docx": "biuro", ".doc": "biuro", ".xls": "biuro", ".xlsb": "biuro", ".rtf": "biuro", ".json": "obliczenia",
    ".gml": "geo", ".las": "geo", ".laz": "geo", ".tif": "geo", ".tiff": "geo", ".txt": "geo", ".csv": "geo", ".xyz": "geo", ".pts": "geo",
}
WIELE = {".dwg": ("cad", "oda"), ".dxf": ("cad", "oda"), ".mpp": ("harmonogram", "mpp"), ".xml": ("harmonogram", "geo", "bim")}  # rozszerzenie nie mówi, który moduł
BEZ_PLIKOW = ("pytaj", "policz", "licz", "przelicz", "dni")


class Srodowisko:
    def __init__(self, dane):
        self.dane = Path(dane)
        self.venv = self.dane / "srodowisko"
        self.python = self.venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.spis = self.dane / "zainstalowane.json"
        self.wersje = TU / "wersje.txt"

    def gotowe(self):
        """Moduły zainstalowane w obecnych wersjach bibliotek; po zmianie wersje.txt trzeba uruchomić nowy instalator."""
        try:
            d = json.loads(self.spis.read_text("utf-8"))
            return set(d["moduly"]) if d["wersje"] == self.wersje.read_text("utf-8") and self.python.is_file() else set()
        except (OSError, ValueError, KeyError):
            return set()

    def libredwg_jest(self):
        """Konwerter DWG: z instalatora, obok programu albo z PATH (ta sama kolejność co cad/czytniki/libredwg.py)."""
        for k in (self.dane / "libredwg", TU / "narzedzia" / "libredwg"):
            if (k / "dwg2dxf.exe").is_file() and (k / "dwgread.exe").is_file():
                return k
        p = shutil.which("dwg2dxf")
        return Path(p).parent if p and shutil.which("dwgread", path=str(Path(p).parent)) else None

    def java(self):
        """(ścieżka, wersja) Javy 8+, która naprawdę się uruchamia: najpierw własna, potem użytkownika; albo None."""
        n = "java.exe" if os.name == "nt" else "java"
        k = [self.dane / "java" / "bin" / n, shutil.which("java"), os.environ.get("JAVA_HOME") and Path(os.environ["JAVA_HOME"]) / "bin" / n]
        for z in ("ProgramFiles", "LOCALAPPDATA"):
            for f in ("Java", "Eclipse Adoptium", "Microsoft", "Zulu", "Amazon Corretto", "BellSoft", "Programs/Eclipse Adoptium"):
                if os.environ.get(z):
                    k += sorted((Path(os.environ[z]) / f).glob("*/bin/" + n), reverse=True)
        for p in filter(None, k):
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                if Path(p).is_file():
                    r = subprocess.run([str(p), "-version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=30)
                    m = re.search(r'version "(?:1\.)?(\d+)[^"]*"', r.stderr + r.stdout)
                    if r.returncode == 0 and m and int(m[1]) >= 8:
                        return str(p), int(m[1])
        return None

    def oda_jest(self):
        wzory = [(self.dane / "oda", "*/ODAFileConverter.exe")]
        wzory += [(Path(os.environ[z]) / "ODA", "*/ODAFileConverter.exe") for z in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(z)]
        return next((p for f, w in wzory for p in f.glob(w)), None)


def dla_pliku(p):
    r = p.suffix.lower()
    return WIELE.get(r) or ((ROZSZERZENIA[r],) if r in ROZSZERZENIA else ())


def potrzebne(argi):
    """Moduły wynikające z rozszerzeń podanych plików i plików w podanych folderach."""
    if not argi or argi[0] in BEZ_PLIKOW:
        return set()
    m = {"cad", "oda"} if argi[0] == "zamien" else set()
    for a in argi:
        p = Path(a)
        with contextlib.suppress(OSError, ValueError):
            if p.is_file():
                m.update(dla_pliku(p))
            elif p.is_dir() and argi[0] == "indeks":
                for _, _, pliki in os.walk(p):
                    for n in pliki:
                        m.update(dla_pliku(Path(n)))
    return m


def main(argi):
    if sys.version_info < (3, 12):
        raise SystemExit(f"BŁĄD: potrzebny Python 3.12 lub nowszy, a ten to {sys.version.split()[0]}")
    dane = os.environ.get("WARSZTAT_DANE") or Path.home() / ".warsztat-inzyniera"
    if argi[:1] == ["--dane"]:
        if len(argi) < 2:
            raise SystemExit("BŁĄD: --dane wymaga folderu")
        dane, argi = argi[1], argi[2:]
    s = Srodowisko(Path(dane).absolute())
    g = s.gotowe()
    if argi[:1] == ["stan"]:
        java = s.java()
        print(json.dumps({"folder_danych": str(s.dane), "python": sys.version.split()[0], "zainstalowane": sorted(g),
                          "brakuje": sorted({"podstawa", *BIBLIOTEKI} - g), "braki uzupełnia": INSTALATOR,
                          "konwerter LibreDWG (DWG)": str(s.libredwg_jest() or "brak"),
                          "java (tylko .mpp)": java[0] if java else "brak",
                          "konwerter ODA (druga kontrola DWG)": str(s.oda_jest() or "brak")}, ensure_ascii=False, indent=1))
        return 0
    brak = sorted({"podstawa", *potrzebne(argi)} - {"oda"} - g)  # bez ODA działa LibreDWG, a brak drugiej kontroli jest w raporcie
    if brak:
        raise SystemExit(f"BŁĄD: brakuje bibliotek dla: {', '.join(brak)} (albo są ze starszej wersji Warsztatu). "
                         f"Wtyczka sama niczego nie pobiera. Użytkownik uruchamia instalator ze strony {INSTALATOR}")
    sr = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    with contextlib.suppress(OSError):
        sr["WARSZTAT_JAVA"] = (s.dane / "java.txt").read_text("utf-8")
    sr.update(WARSZTAT_DANE=str(s.dane), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([str(s.python), "-X", "utf8", str(TU / "main.py"), *argi], env=sr).returncode


if __name__ == "__main__":
    for w in (sys.stdout, sys.stderr):
        w.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
