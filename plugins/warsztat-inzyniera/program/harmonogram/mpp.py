"""MS Project MPP: rozpoznanie po spisie pliku złożonego (OLE) i zamiana na MSPDI przez mpxj + Javę.

Nazwy katalogów i program zamieniający: kod źródłowy MPXJ (MPP8/9/12/14Reader, sample.MpxjConvert), odczyt 2026-12-26."""
import importlib.util
import os
import shutil
import struct
from pathlib import Path

from rdzen import INSTALATOR
from rdzen.narzedzia import BladCzytnika, katalog_programu, uruchom

KATALOGI = {"   1", "   19", "   112", "   114"}  # dane projektu w MPP8, 9, 12 i 14
BRAK_JAVY = ("plik MS Project (MPP) wymaga Javy, a nie ma jej na tym komputerze. Otwórz plik w MS Project i zapisz go jako XML "
             f"(Plik > Zapisz jako > Format XML), a potem odczytaj ten XML. Druga droga: uruchom instalator ze strony {INSTALATOR}, który pobiera Javę")


def to_mpp(plik):
    """Czy w katalogu głównym pliku OLE leżą dane MS Project. Dokument z osadzonym projektem tu nie pasuje."""
    with open(plik, "rb") as f:
        n = f.read(512)
        if n[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or len(n) < 512:
            return False
        rozm = 1 << struct.unpack_from("<H", n, 30)[0]
        if rozm not in (512, 4096):
            return False

        def sektor(i):
            f.seek((i + 1) * rozm)
            return f.read(rozm)
        fat, wpisy, s, byly = {}, b"", struct.unpack_from("<I", n, 48)[0], set()
        difat, d, ile = list(struct.unpack_from("<109I", n, 76)), struct.unpack_from("<I", n, 68)[0], struct.unpack_from("<I", n, 72)[0]
        for _ in range(min(ile, 10000)):  # duży plik: dalsza część spisu tablic FAT
            t = sektor(d) if d < 0xFFFFFFFA else b""
            if len(t) < rozm:
                break
            *cz, d = struct.unpack(f"<{rozm // 4}I", t)
            difat += cz
        while s < 0xFFFFFFFA and s not in byly:
            byly.add(s)
            wpisy += sektor(s)
            k = s // (rozm // 4)
            if k >= len(difat) or difat[k] >= 0xFFFFFFFA:
                break
            t = fat.setdefault(k, sektor(difat[k]))
            if len(t) < rozm:
                break
            s = struct.unpack_from("<I", t, s % (rozm // 4) * 4)[0]

    def wpis(i):
        w = wpisy[i * 128:i * 128 + 128]
        return (w[:max(struct.unpack_from("<H", w, 64)[0] - 2, 0)].decode("utf-16-le", "replace"), w[66], *struct.unpack_from("<3I", w, 68)) if len(w) == 128 else None
    korzen = wpis(0)
    stos, byly = [korzen[4]] if korzen else [], set()
    while stos:  # dzieci katalogu głównego tworzą drzewo lewo/prawo
        i = stos.pop()
        w = wpis(i) if i < 0xFFFFFFFA and i not in byly else None
        if w:
            byly.add(i)
            if w[1] == 1 and w[0] in KATALOGI:
                return True
            stos += w[2:4]
    return False


def java():
    """Najpierw Java wybrana i sprawdzona przez warsztat.py, potem systemowa."""
    wybrana = os.environ.get("WARSZTAT_JAVA")
    if wybrana and Path(wybrana).is_file():
        return wybrana
    dane = os.environ.get("WARSZTAT_DANE")
    wlasna = shutil.which("java", path=str(Path(dane) / "java" / "bin")) if dane else None
    if wlasna:
        return wlasna
    dom = os.environ.get("JAVA_HOME")
    return shutil.which("java") or (shutil.which("java", path=str(Path(dom) / "bin")) if dom else None)


def biblioteki():
    """Folder plików .jar pakietu mpxj: w .exe obok programu, inaczej z pakietu; bez importu, bo import mpxj uruchamia jpype."""
    s = importlib.util.find_spec("mpxj")
    miejsca = [katalog_programu() / "mpxj", *map(Path, (s.submodule_search_locations or ()) if s else ())]
    return next((m / "lib" for m in miejsca if (m / "lib" / "mpxj.jar").is_file()), None)


def na_xml(kopia, folder):
    """MPP -> bajty MSPDI. Osobny proces Javy, więc po pracy nic nie zostaje w pamięci."""
    j, lib = java(), biblioteki()
    if not j:
        raise BladCzytnika(BRAK_JAVY)
    if not lib:
        raise BladCzytnika("brak biblioteki mpxj w programie; zapisz plik w MS Project jako XML i odczytaj ten XML")
    wy = Path(folder) / "projekt.xml"
    kod, kom = uruchom([j, "-Djava.awt.headless=true", "-cp", str(lib / "*"), "org.mpxj.sample.MpxjConvert", kopia, wy], folder)
    if kod or not wy.is_file() or not wy.stat().st_size:
        raise BladCzytnika(f"mpxj nie odczytał pliku MPP (np. hasło albo uszkodzenie): {' '.join(kom.split())[:500]}")
    return wy.read_bytes()
