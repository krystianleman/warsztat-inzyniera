"""Spis rekordów wprost z tekstu STEP (ISO 10303-21), bez ifcopenshell. Niezależny świadek dla bilansu."""
import bisect
import collections
import re
import zipfile
from pathlib import Path
from typing import NamedTuple

from rdzen.narzedzia import BladCzytnika

W = rb"(?:\s++|/\*.*?\*/)*+"                                                       # odstępy i komentarze
ARG = rb"\((?:[^'\";/]++|'(?:[^']++|'')*+'|\"[^\"]*+\"|/\*.*?\*/|/)*+"               # treść nawiasu; ; w napisie nie kończy rekordu
REKORD = re.compile(W + rb"#(\d+)" + W + rb"=" + W + rb"([A-Za-z]\w*+)?" + W + rb"(" + ARG + rb");", re.S)
INSTRUKCJA = re.compile(W + rb"([A-Za-z][\w-]*+)" + W + rb"(" + ARG + rb")?;", re.S)
KONIEC_ODSTEPU = re.compile(W, re.S)
DALEJ = re.compile(rb"[\r\n;]\s*(?=#\d+\s*=|ENDSEC\s*;|END-ISO)")
# Poprawne kody znaków w napisie (ISO 10303-21, 6.4.3); sam ukośnik poza nimi jest błędem
KOD_ZNAKU = re.compile(rb"\\(?:\\|S\\(?P<s>''|.)|P[A-I]\\|X\\[0-9A-Fa-f]{2}|X2\\(?P<x2>(?:[0-9A-Fa-f]{4})+)\\X0\\|X4\\(?:[0-9A-Fa-f]{8})+\\X0\\|[NF]\\)|\\")
SCHEMAT = re.compile(rb"FILE_SCHEMA\s*\(\s*\(\s*'\s*(IFC\w*)", re.I)


class Rekord(NamedTuple):
    nr: int
    klasa: str       # wielkimi literami; pusta przy zapisie złożonym
    od: int
    do: int


class Spis:
    """rekordy: wszystkie po kolei; szkody: [(od, do)] fragmenty, których nie da się odczytać; zakonczony: jest END-ISO-10303-21."""
    def __init__(self, dane):
        self.dane, self.rekordy, self.szkody, self.zakonczony = dane, [], [], False
        poz, w_danych, klasy = 0, False, {}
        while True:
            m = REKORD.match(dane, poz) if w_danych else None
            if m:
                k = m[2] or b""
                self.rekordy.append(Rekord(int(m[1]), klasy.setdefault(k, k.decode("ascii").upper()), m.start(1) - 1, m.end()))
                poz = m.end()
                continue
            od = KONIEC_ODSTEPU.match(dane, poz).end()
            if od >= len(dane):
                break
            m = INSTRUKCJA.match(dane, poz)
            slowo = m[1].upper() if m else b""
            if slowo == b"DATA":
                w_danych = True
            elif slowo == b"ENDSEC":
                w_danych = False
            elif slowo == b"END-ISO-10303-21":
                self.zakonczony = True
            elif not m or w_danych:
                n = DALEJ.search(dane, od)
                self.szkody.append((od, n.end() if n else len(dane)))
                poz = self.szkody[-1][1]
                continue
            poz = m.end()
        self.po_nr = {}
        self.powtorzone = []
        for r in self.rekordy:
            if r.nr in self.po_nr:
                self.powtorzone.append(r)
            else:
                self.po_nr[r.nr] = r
        self.klasy = collections.Counter(r.klasa for r in self.rekordy)
        self._poczatki = [r.od for r in self.rekordy]

    def wiersz(self, offset):
        """Numer wiersza: nie zmienia się po przepisaniu znaków w kopii, a położenie bajtu tak."""
        return self.dane.count(b"\n", 0, offset) + 1

    def tekst(self, r):
        return self.dane[r.od:r.do].decode("ascii", "replace")

    def w_miejscu(self, offset):
        """Rekord, w którym leży bajt o podanym położeniu."""
        i = bisect.bisect_right(self._poczatki, offset) - 1
        return self.rekordy[i] if i >= 0 and offset < self.rekordy[i].do else None


def rozpoznaj(plik):
    """IFC tylko wtedy, gdy nagłówek STEP podaje schemat IFC; inny STEP (np. AP214), ZIP i XML zostają innym modułom."""
    with open(plik, "rb") as f:
        p = f.read(1 << 16)
    if p[:4] == b"PK\x03\x04":
        return "ifcZIP" if _w_zip(plik, p) else None
    p = p.removeprefix(b"\xef\xbb\xbf").lstrip()
    if p.startswith(b"ISO-10303-21"):
        return "IFC" if SCHEMAT.search(p) else None
    if p.startswith(b"<") and re.search(rb"<(?:\w+:)?(?:ifcXML|iso_10303_28)\b", p) and re.search(rb"ifcxml|IFC\dX?\d?", p, re.I):
        return "ifcXML"
    return None


def _w_zip(plik, p):
    """ifcZIP ma w środku dokładnie jeden plik, model. Paczka z innymi plikami to nie ifcZIP."""
    try:
        with zipfile.ZipFile(plik) as z:
            n = [i for i in z.namelist() if not i.endswith("/")]
        return len(n) == 1 and n[0].lower().endswith((".ifc", ".ifcxml"))
    except zipfile.BadZipFile:  # urwane archiwum: nazwa pierwszego pliku jest też na początku
        nazwa = p[30:30 + int.from_bytes(p[26:28], "little")]
        return nazwa.lower().endswith((b".ifc", b".ifcxml"))


def rozpakuj(plik, cel):
    try:
        with zipfile.ZipFile(plik) as z:
            n = next(i for i in z.namelist() if not i.endswith("/"))
            with z.open(n) as f, open(cel, "wb") as g:
                while b := f.read(1 << 20):
                    g.write(b)
    except (zipfile.BadZipFile, EOFError, OSError, RuntimeError, NotImplementedError, StopIteration, ValueError) as e:
        raise BladCzytnika(f"archiwum ifcZIP jest uszkodzone lub zaszyfrowane: {e}") from e
    except Exception as e:  # zlib.error nie dziedziczy po żadnym z powyższych
        raise BladCzytnika(f"archiwum ifcZIP jest uszkodzone: {e}") from e
    if rozpoznaj(cel) != "IFC":
        raise BladCzytnika(f"plik „{n}” w archiwum nie jest modelem IFC w zapisie STEP (ifcXML nie jest obsługiwany)")
    return n


def _x2(tekst):
    return "".join(f"\\X2\\{c.encode('utf-16-be').hex().upper()}\\X0\\" if ord(c) < 0x10000 else f"\\X4\\{ord(c):08X}\\X0\\" for c in tekst)


def _kody(d):
    """ifcopenshell gubi bez śladu znaki z par zastępczych w \\X2\\ i z błędnych kodów, a przy samotnym ukośniku odrzuca cały plik.
    Pary i zapis \\S\\'' przepisuję na równoważne kody, błędne kody zostawiam w tekście dosłownie. Zwraca (dane, położenia błędnych)."""
    zle = []

    def zamien(m):
        if m["x2"] and re.search(rb"(?i)^(?:.{4})*?D[89A-F]", m["x2"]):
            try:
                return _x2(bytes.fromhex(m["x2"].decode()).decode("utf-16-be")).encode()
            except UnicodeDecodeError:  # połowa pary
                zle.append(m.start())
                return m[0].replace(b"\\", b"\\\\")
        if m["s"] == b"''":
            return b"\\X2\\00A7\\X0\\"  # apostrof + 128 = § (strony ISO 8859 używane domyślnie)
        if m[0] == b"\\":
            zle.append(m.start())
            return b"\\\\"
        return m[0]
    return KOD_ZNAKU.sub(zamien, d), zle


def znaki(kopia, kodowanie):
    """ifcopenshell pomija bez śladu bajty spoza ASCII („ściana” -> „ciana”), więc w kopii zamieniam je na zapis \\X2\\ z normy.
    Zwraca (dane, uwagi)."""
    d = Path(kopia).read_bytes()
    uwagi, bom = [], d.startswith(b"\xef\xbb\xbf")
    if bom:
        d = d[3:]
    try:
        "".encode(kodowanie or "utf-8")
    except LookupError as e:
        raise BladCzytnika(f"nieznane kodowanie: {kodowanie}") from e
    if d.isascii():
        if kodowanie:
            uwagi.append(("informacja", "plik ma tylko znaki ASCII, więc wskazane kodowanie nic nie zmienia"))
    else:
        d = _na_ascii(d, kodowanie, uwagi)
    d, zle = _kody(d)
    if zle:
        uwagi.append(("niepewny", f"błędne kody znaków w tekstach (liczba: {len(zle)}, pierwszy w wierszu {d.count(b'\n', 0, zle[0]) + 1}); zostawiono je w tekście dosłownie"))
    Path(kopia).write_bytes(d)
    return d, uwagi


def _na_ascii(d, kodowanie, uwagi):
    try:
        t = d.decode(kodowanie or "utf-8")
        uwagi.append(("ostrzeżenie", f"plik ma znaki spoza ASCII, czego norma STEP nie dopuszcza; odczytano je jako {kodowanie or 'UTF-8'}"))
    except UnicodeDecodeError:
        t = d.decode(kodowanie or "utf-8", "replace")
        uwagi.append(("niepewny", "plik ma znaki spoza ASCII w nieznanym kodowaniu; w tekstach zastąpiono je znakiem �. Podaj --kodowanie, np. cp1250"
                      if not kodowanie else f"część znaków nie należy do kodowania {kodowanie}; w tekstach zastąpiono je znakiem �"))
    return re.sub(r"[^\x00-\x7f]+", lambda m: _x2(m[0]), t).encode("ascii")
