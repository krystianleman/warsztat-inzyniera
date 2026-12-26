"""Pliki i programy zewnętrzne: kopia robocza, odcisk, uruchamianie bez okna."""
import contextlib
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

LIMIT_S = 900


class BladCzytnika(Exception):
    pass


def katalog_programu():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # pliki dołączone do .exe
    return Path(__file__).resolve().parent.parent


def uruchom(polecenie, cwd, limit=LIMIT_S):
    """Uruchamia program bez okna; zwraca (kod, komunikaty). Po limicie czasu zamyka go razem z procesami potomnymi."""
    si = None
    flagi = 0
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        flagi = subprocess.CREATE_NO_WINDOW
    try:
        p = subprocess.Popen([str(x) for x in polecenie], cwd=str(cwd), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, startupinfo=si, creationflags=flagi)
    except OSError as e:
        raise BladCzytnika(f"nie można uruchomić programu: {e}") from e
    try:
        wyj, bl = p.communicate(timeout=limit)
    except BaseException as e:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, creationflags=flagi)
        p.kill()
        p.communicate()
        if isinstance(e, subprocess.TimeoutExpired):
            raise BladCzytnika(f"przekroczony limit czasu {limit} s") from e
        raise
    return p.returncode, (bl + b"\n" + wyj).decode("utf-8", "replace")


def odcisk(sciezka):
    h = hashlib.sha256()
    with open(sciezka, "rb") as f:
        for blok in iter(lambda: f.read(1 << 20), b""):
            h.update(blok)
    return h.hexdigest()


@contextlib.contextmanager
def kopia_robocza(plik, nazwa):
    """Folder tymczasowy z kopią pliku; daje (folder, kopia, odcisk). Oryginału nikt nie otwiera do zapisu."""
    skrot = odcisk(plik)
    with tempfile.TemporaryDirectory(prefix="warsztat_", ignore_cleanup_errors=True) as t:
        # Stała nazwa bez polskich znaków: programy zewnętrzne różnie znoszą ścieżki Unicode.
        kopia = Path(t) / nazwa
        shutil.copyfile(plik, kopia)
        if odcisk(kopia) != skrot:
            raise BladCzytnika("kopia różni się od oryginału (plik jest właśnie zapisywany?)")
        yield Path(t), kopia, skrot
