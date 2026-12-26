"""Uruchamia Warsztat inżyniera we własnym środowisku i sam doinstalowuje biblioteki potrzebne do danego pliku.
Działa na samym Pythonie 3.12+ (bez bibliotek):
  warsztat.py [--dane FOLDER] PLIK... | pytaj | policz | licz | przelicz | dni | …   jak main.py
  warsztat.py stan                      co jest zainstalowane, a czego brakuje (JSON)
  warsztat.py przeglad                  to samo po ludzku; używa go instalator
  warsztat.py przygotuj [MODUŁ... | wszystko]
Pisze tylko w folderze danych (--dane, zmienna WARSZTAT_DANE albo ~/.warsztat-inzyniera). Systemowego Pythona nie zmienia."""
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

TU = Path(__file__).resolve().parent
PODSTAWA = ("xlsxwriter", "openpyxl", "python-docx")
BIBLIOTEKI = {
    "cad": ("ezdxf",), "bim": ("ifcopenshell", "ifctester", "xmlschema", "numpy"), "harmonogram": ("lxml",),
    "dokumenty": ("pypdfium2", "pdfplumber"), "kosztorys": (), "biuro": ("lxml",),
    "geo": ("lxml", "pyproj", "laspy", "rasterio", "scipy", "shapely", "numpy"),
    "obliczenia": ("PyNiteFEA", "sectionproperties", "scipy", "numpy"),
    "mpp": ("mpxj",),  # pliki MS Project .mpp; razem z nim przenośna Java
}
# Java (Eclipse Temurin JRE, GPL-2.0 z wyjątkiem Classpath) rozpakowana w folderze danych; systemu nie zmienia.
JAVA = ("https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.zip",
        "e15ee1e54a5a3b38027a09cedfa87bc3348d7dd3ce50866dd3d9671d7fffc6c1")
BIBLIOTEKI["oda"] = ()  # drugi, niezależny konwerter DWG; bez niego działa LibreDWG
# ODA File Converter: zamknięty program Open Design Alliance, więc nie wolno go dołączyć. Pobieramy go od producenta
# i tylko rozpakowujemy: bez instalacji w systemie, skrótów i okien. Adres nie ma wersji, dlatego sprawdzamy podpis, nie sumę.
ODA = "https://www.opendesign.com/guestfiles/get?filename=ODAFileConverter_QT6_vc16_amd64dll.msi"
ROZSZERZENIA = {
    ".ifc": "bim", ".ifczip": "bim", ".ifcxml": "bim", ".ids": "bim", ".xer": "harmonogram", 
    ".pdf": "dokumenty", ".ath": "kosztorys", ".xlsx": "biuro", ".xlsm": "biuro", ".docx": "biuro", ".doc": "biuro", ".xls": "biuro", ".xlsb": "biuro", ".rtf": "biuro", ".json": "obliczenia",
    ".gml": "geo", ".las": "geo", ".laz": "geo", ".tif": "geo", ".tiff": "geo", ".txt": "geo", ".csv": "geo", ".xyz": "geo", ".pts": "geo",
}
WIELE = {".dwg": ("cad", "oda"), ".dxf": ("cad", "oda"), ".mpp": ("harmonogram", "mpp"), ".xml": ("harmonogram", "geo", "bim")}  # rozszerzenie nie mówi, który moduł
BEZ_PLIKOW = ("pytaj", "policz", "licz", "przelicz", "dni")


def pisz(t):
    print(t, file=sys.stderr, flush=True)


class Srodowisko:
    def __init__(self, dane):
        self.dane = Path(dane)
        self.venv = self.dane / "srodowisko"
        self.python = self.venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.spis = self.dane / "zainstalowane.json"
        self.wersje = TU / "wersje.txt"

    def gotowe(self):
        """Moduły zainstalowane w obecnych wersjach bibliotek; po zmianie wersje.txt instalacja idzie od nowa."""
        try:
            d = json.loads(self.spis.read_text("utf-8"))
            return set(d["moduly"]) if d["wersje"] == self.wersje.read_text("utf-8") and self.python.is_file() else set()
        except (OSError, ValueError, KeyError):
            return set()

    @contextlib.contextmanager
    def blokada(self):
        """Dwie instalacje naraz zepsułyby środowisko. Blokadę po przerwanym procesie zwalnia system."""
        self.dane.mkdir(parents=True, exist_ok=True)
        with open(self.dane / "instalacja.lock", "a+b") as f:
            koniec = time.monotonic() + 1800
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt
                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() > koniec:
                        raise SystemExit("BŁĄD: inna instalacja Warsztatu trwa ponad 30 minut") from None
                    time.sleep(1)
            yield

    def przygotuj(self, moduly):
        potrzebne = {"podstawa", *moduly}
        if potrzebne <= self.gotowe():
            return
        with self.blokada():
            jest = self.gotowe()  # mogła to zrobić druga instalacja
            brak = sorted(potrzebne - jest)
            if not brak:
                return
            if not jest and self.venv.exists():
                shutil.rmtree(self.venv)  # niedokończone albo ze starych wersji
            if not self.python.is_file():
                pisz("Warsztat: zakładam środowisko (tylko za pierwszym razem)…")
                self._uruchom([sys.executable, "-m", "venv", str(self.venv)])
            pisz(f"Warsztat: pobieram biblioteki dla: {', '.join(brak)}. Może to potrwać kilka minut…")
            pakiety = sorted({p for m in brak for p in (PODSTAWA if m == "podstawa" else BIBLIOTEKI[m])})
            if pakiety:
                self._uruchom([str(self.python), "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "-q", "--prefer-binary",
                               "-c", str(self.wersje), *pakiety])
            if "mpp" in brak:
                self._java()
                self.zapamietaj_jave()
            if "oda" in brak:
                self.oda()
            tymcz = self.spis.with_suffix(".tmp")
            tymcz.write_text(json.dumps({"wersje": self.wersje.read_text("utf-8"), "moduly": sorted(jest | potrzebne)}, ensure_ascii=False), "utf-8")
            os.replace(tymcz, self.spis)
            pisz("Warsztat: gotowe.")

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

    def zapamietaj_jave(self):
        j = self.java()
        if j:
            (self.dane / "java.txt").write_text(j[0], "utf-8")

    def _java(self):
        cel = self.dane / "java"
        if os.name != "nt" or self.java():
            return
        pisz("Warsztat: pobieram Javę do plików MS Project (47 MB)…")
        paczka, nowa = self.dane / "java.zip", self.dane / "java.nowa"
        try:
            with urllib.request.urlopen(JAVA[0], timeout=60) as r, open(paczka, "wb") as f:
                shutil.copyfileobj(r, f)
            if hashlib.sha256(paczka.read_bytes()).hexdigest() != JAVA[1]:
                raise SystemExit("BŁĄD: pobrana Java ma złą sumę kontrolną; nie rozpakowano jej")
            shutil.rmtree(nowa, ignore_errors=True)
            with zipfile.ZipFile(paczka) as z:
                z.extractall(nowa)
            shutil.rmtree(cel, ignore_errors=True)
            next(nowa.iterdir()).rename(cel)  # w archiwum jest jeden folder z numerem wersji
        except (OSError, zipfile.BadZipFile) as e:
            raise SystemExit(f"BŁĄD: nie udało się pobrać Javy: {e}") from None
        finally:
            paczka.unlink(missing_ok=True)
            shutil.rmtree(nowa, ignore_errors=True)

    def oda_jest(self):
        wzory = [(self.dane / "oda", "*/ODAFileConverter.exe")]
        wzory += [(Path(os.environ[z]) / "ODA", "*/ODAFileConverter.exe") for z in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(z)]
        return next((p for f, w in wzory for p in f.glob(w)), None)

    def oda(self):
        """Niepowodzenie nie przerywa pracy: DWG czyta też LibreDWG, a brak drugiej kontroli jest wpisany do każdego raportu."""
        if os.name != "nt" or self.oda_jest():
            return
        pisz("Warsztat: pobieram konwerter ODA od producenta (32 MB)…")
        paczka, nowa = self.dane / "oda.msi", self.dane / "oda.nowa"
        try:
            with urllib.request.urlopen(ODA, timeout=60) as r, open(paczka, "wb") as f:
                shutil.copyfileobj(r, f)

            def ps(polecenie, plik):
                r = subprocess.run(["powershell", "-NoProfile", "-Command", polecenie], env={**os.environ, "PLIK": str(plik)}, stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, errors="replace", timeout=120)
                return r.stdout.strip()
            podpis = ps("$p=Get-AuthenticodeSignature -LiteralPath $env:PLIK; \"$($p.Status)|$($p.SignerCertificate.Subject)\"", paczka)
            if not podpis.startswith("Valid|") or 'O=OPEN DESIGN ALLIANCE' not in podpis.replace('"', ""):
                raise OSError("podpis pobranego pliku się nie zgadza")
            shutil.rmtree(nowa, ignore_errors=True)
            # /a = samo rozpakowanie. Cudzysłowy muszą obejmować wartość, a nie cały argument.
            r = subprocess.run(f'msiexec /a "{paczka}" /qn /norestart TARGETDIR="{nowa}"', stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
            exe = nowa / "ODAFileConverter.exe"
            if r.returncode or not exe.is_file():
                raise OSError(f"nie udało się rozpakować (kod {r.returncode})")
            for p in nowa.glob("*.msi"):
                p.unlink()
            wersja = ps("(Get-Item -LiteralPath $env:PLIK).VersionInfo.ProductVersion", exe).replace(", ", ".") or "nieznana"
            (self.dane / "oda").mkdir(exist_ok=True)
            nowa.rename(self.dane / "oda" / f"ODAFileConverter {wersja}")
        except (OSError, subprocess.TimeoutExpired) as e:
            pisz(f"UWAGA: konwerter ODA niedostępny ({e}). DWG będą czytane tylko przez LibreDWG. Ponowna próba: warsztat.py przygotuj oda")
        finally:
            paczka.unlink(missing_ok=True)
            shutil.rmtree(nowa, ignore_errors=True)

    def _uruchom(self, polecenie):
        # Izolacja od ustawień użytkownika: obcy PYTHONPATH albo PYTHONHOME potrafi zepsuć środowisko.
        sr = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
        r = subprocess.run(polecenie, stdin=subprocess.DEVNULL, capture_output=True, env=sr)
        if r.returncode:
            t = (r.stderr + r.stdout).decode("utf-8", "replace").strip()
            raise SystemExit(f"BŁĄD: nie udało się przygotować bibliotek (sprawdź połączenie z internetem i miejsce na dysku).\n{t[-1200:]}")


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
    if sys.prefix != sys.base_prefix and (argi[:1] == ["przygotuj"] or not {"podstawa", *potrzebne(argi)} <= s.gotowe()):
        # Uruchomiony z własnego środowiska nie mógłby go wymienić, więc oddaje pracę właściwemu Pythonowi.
        return subprocess.run([sys._base_executable, "-X", "utf8", str(Path(__file__).resolve()), "--dane", str(s.dane), *argi]).returncode
    if argi[:1] == ["stan"]:
        g = s.gotowe()
        java = s.java()
        print(json.dumps({"folder_danych": str(s.dane), "python": sys.version.split()[0], "zainstalowane": sorted(g),
                          "doinstalują_się_przy_pierwszym_użyciu": sorted({"podstawa", *BIBLIOTEKI} - g),
                          "java (tylko .mpp)": java[0] if java else "brak",
                          "konwerter ODA (druga kontrola DWG)": str(s.oda_jest() or "brak")}, ensure_ascii=False, indent=1))
        return 0
    if argi[:1] == ["przeglad"]:
        g, java, oda = s.gotowe(), s.java(), s.oda_jest()
        brak = sorted({"podstawa", *BIBLIOTEKI} - {"oda"} - g)

        def skad(p):
            return "z folderu Warsztatu" if s.dane in Path(p).parents else f"Twoja, użyję jej: {p}"
        print(f"Java (pliki MS Project)      {f'jest, wersja {java[1]}, ' + skad(java[0]) if java else 'brak -> pobiorę przenośną'}")
        print(f"Konwerter ODA (DWG)          {'jest, ' + skad(oda) if oda else 'brak -> pobiorę od producenta'}")
        print("LibreDWG (DWG)               jest, w paczce")
        print(f"Biblioteki Pythona           {'komplet w aktualnych wersjach' if not brak else 'do pobrania dla: ' + ', '.join(brak)}")
        if brak:
            # Pakietów użytkownika nie używamy: inne wersje dawałyby inne wyniki, a zmiana wersji psułaby jego programy.
            print("                             (osobne środowisko; Twoich pakietów Pythona nie zmieniam)")
            wolne = shutil.disk_usage(next(p for p in (s.dane, *s.dane.parents) if p.exists())).free / 1e9
            if wolne < 2:
                raise SystemExit(f"BŁĄD: na dysku jest {wolne:.1f} GB wolnego miejsca, potrzeba co najmniej 2 GB")
        return 0
    if argi[:1] == ["przygotuj"]:
        m = argi[1:]
        obce = [x for x in m if x not in (*BIBLIOTEKI, "wszystko", "podstawa")]
        if obce:
            raise SystemExit(f"BŁĄD: nieznany moduł: {', '.join(obce)}. Dostępne: {', '.join(BIBLIOTEKI)}, wszystko")
        s.przygotuj(set(BIBLIOTEKI) if "wszystko" in m else m)
        if {"oda", "wszystko"} & set(m):
            s.oda()  # gdy poprzednie pobranie się nie udało
        return 0
    s.przygotuj(potrzebne(argi))
    sr = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    with contextlib.suppress(OSError):
        sr["WARSZTAT_JAVA"] = (s.dane / "java.txt").read_text("utf-8")
    sr.update(WARSZTAT_DANE=str(s.dane), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([str(s.python), "-X", "utf8", str(TU / "main.py"), *argi], env=sr).returncode


if __name__ == "__main__":
    for w in (sys.stdout, sys.stderr):
        w.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
