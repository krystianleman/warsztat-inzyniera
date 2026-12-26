"""Rozpoznanie pliku CAD po treści i jego wersja."""
import re

from rdzen.narzedzia import BladCzytnika

WERSJE = {
    "AC1009": "R11/R12", "AC1012": "R13", "AC1014": "R14", "AC1015": "2000–2002",
    "AC1018": "2004–2006", "AC1021": "2007–2009", "AC1024": "2010–2012",
    "AC1027": "2013–2017", "AC1032": "2018 i nowsze",
}
BINARNY_DXF = b"AutoCAD Binary DXF\r\n\x1a\x00"
BOM = b"\xef\xbb\xbf"


def rozpoznaj(sciezka):
    """„DWG”, „DXF” albo None. Rozszerzenie bywa mylące, więc liczy się tylko początek pliku."""
    with open(sciezka, "rb") as f:
        p = f.read(65536)
    if re.match(rb"(AC|MC)\d", p):
        return "DWG"
    if p.startswith(BINARNY_DXF):
        return "DXF"
    # Pierwszy znacznik po komentarzach (999) musi otwierać sekcję.
    if re.match(rb"\s*(999[ \t]*\r*[\n\r][^\r\n]*\r*[\n\r]\s*)*0[ \t]*\r*[\n\r][ \t]*SECTION[ \t]*[\r\n]", p.removeprefix(BOM)):
        return "DXF"
    return None


def wersja_dwg(sciezka):
    """Wersja z pierwszych 6 bajtów pliku DWG (a nie z DXF)."""
    with open(sciezka, "rb") as f:
        kod = f.read(6).decode("ascii", "replace")
    if not kod.startswith(("AC", "MC")):
        raise BladCzytnika("to nie jest plik DWG (brak znacznika wersji na początku pliku)")
    return kod, WERSJE.get(kod, "nieznana lub starsza niż R11")
