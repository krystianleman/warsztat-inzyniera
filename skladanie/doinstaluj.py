"""Część instalatora, nie wtyczki: pobiera biblioteki, Javę i konwerter ODA, rozkłada LibreDWG. Uruchamia ją `Zainstaluj Warsztat inżyniera.cmd`.
  doinstaluj.py --program FOLDER --dane FOLDER przeglad                      co jest, a co będzie pobrane
  doinstaluj.py --program FOLDER --dane FOLDER przygotuj [MODUŁ... | wszystko]
Pisze tylko w folderze danych. Systemowego Pythona nie zmienia."""
import contextlib
import filecmp
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

TU = Path(__file__).resolve().parent
if len(sys.argv) < 6 or sys.argv[1] != "--program" or sys.argv[3] != "--dane":
    raise SystemExit(__doc__)
PROGRAM, DANE = Path(sys.argv[2]).absolute(), Path(sys.argv[4]).absolute()
sys.path.insert(0, str(PROGRAM))
sys.dont_write_bytecode = True
from warsztat import BIBLIOTEKI, PODSTAWA, Srodowisko  # noqa: E402

# Java (Eclipse Temurin JRE, GPL-2.0 z wyjątkiem Classpath) rozpakowana w folderze danych; systemu nie zmienia.
JAVA = ("https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.zip",
        "e15ee1e54a5a3b38027a09cedfa87bc3348d7dd3ce50866dd3d9671d7fffc6c1")
# ODA File Converter: zamknięty program Open Design Alliance, więc nie wolno go dołączyć. Pobieramy go od producenta
# i tylko rozpakowujemy: bez instalacji w systemie, skrótów i okien. Adres nie ma wersji, dlatego sprawdzamy podpis, nie sumę.
ODA = "https://www.opendesign.com/guestfiles/get?filename=ODAFileConverter_QT6_vc16_amd64dll.msi"


def pisz(t):
    print(t, file=sys.stderr, flush=True)


class Instalator(Srodowisko):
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

    def libredwg(self):
        """Kopia z paczki instalatora do folderu danych; zgodnej nie rusza."""
        z = next((k for k in (TU / "libredwg", PROGRAM / "narzedzia" / "libredwg") if (k / "dwg2dxf.exe").is_file()), None)
        if not z:
            raise SystemExit("BŁĄD: instalator nie zawiera LibreDWG. Pobierz go ponownie.")
        cel, nowa = self.dane / "libredwg", self.dane / "libredwg.nowa"
        pliki = [p.name for p in z.iterdir()]
        if cel.is_dir() and filecmp.cmpfiles(z, cel, pliki, shallow=False)[0] == pliki:
            return
        try:
            shutil.rmtree(nowa, ignore_errors=True)
            shutil.copytree(z, nowa)
            if cel.exists():
                shutil.rmtree(cel)
            nowa.rename(cel)
        except OSError as e:
            raise SystemExit(f"BŁĄD: nie udało się zapisać konwertera LibreDWG ({e}). Zamknij Claude i uruchom instalator ponownie.") from None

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
            pisz(f"UWAGA: konwerter ODA niedostępny ({e}). DWG będą czytane tylko przez LibreDWG. Ponowna próba: uruchom instalator jeszcze raz")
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


def main(argi):
    s = Instalator(DANE)
    if argi[0] == "przeglad":
        g, java, oda = s.gotowe(), s.java(), s.oda_jest()
        brak = sorted({"podstawa", *BIBLIOTEKI} - {"oda"} - g)

        def skad(p):
            return "z folderu Warsztatu" if s.dane in Path(p).parents else f"Twoja, użyję jej: {p}"
        print(f"Java (pliki MS Project)      {f'jest, wersja {java[1]}, ' + skad(java[0]) if java else 'brak -> pobiorę przenośną'}")
        print(f"Konwerter ODA (DWG)          {'jest, ' + skad(oda) if oda else 'brak -> pobiorę od producenta'}")
        print("LibreDWG (DWG)               jest, w instalatorze")
        print(f"Biblioteki Pythona           {'komplet w aktualnych wersjach' if not brak else 'do pobrania dla: ' + ', '.join(brak)}")
        if brak:
            # Pakietów użytkownika nie używamy: inne wersje dawałyby inne wyniki, a zmiana wersji psułaby jego programy.
            print("                             (osobne środowisko; Twoich pakietów Pythona nie zmieniam)")
            wolne = shutil.disk_usage(next(p for p in (s.dane, *s.dane.parents) if p.exists())).free / 1e9
            if wolne < 2:
                raise SystemExit(f"BŁĄD: na dysku jest {wolne:.1f} GB wolnego miejsca, potrzeba co najmniej 2 GB")
        return 0
    if argi[0] != "przygotuj":
        raise SystemExit(__doc__)
    m = argi[1:]
    obce = [x for x in m if x not in (*BIBLIOTEKI, "wszystko", "podstawa")]
    if obce:
        raise SystemExit(f"BŁĄD: nieznany moduł: {', '.join(obce)}. Dostępne: {', '.join(BIBLIOTEKI)}, wszystko")
    s.dane.mkdir(parents=True, exist_ok=True)
    s.libredwg()
    s.przygotuj(set(BIBLIOTEKI) if "wszystko" in m else m)
    if {"oda", "wszystko"} & set(m):
        s.oda()  # gdy poprzednie pobranie się nie udało
    return 0


if __name__ == "__main__":
    for w in (sys.stdout, sys.stderr):
        w.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[5:]))
