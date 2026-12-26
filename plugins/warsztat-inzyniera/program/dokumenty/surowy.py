"""Spis z surowych bajtów pliku, bez żadnej biblioteki PDF. Budowa pliku: ISO 32000-1, 7.5."""
import re
import zlib

OBIEKT = re.compile(rb"(?<!\d)(\d{1,10})\s+\d{1,5}\s+obj\b")
STRONA = re.compile(rb"/Type\s*/Page(?![A-Za-z])")


def jest_pdf(plik):
    """Nagłówek %PDF-n.n na początku; dopuszczalne tylko białe znaki i BOM, bo w głębi pliku może to być obcy format."""
    with open(plik, "rb") as f:
        return bool(re.match(rb"(?:\xef\xbb\xbf)?[\s\0]*%PDF-\d\.\d", f.read(1024)))


def niepelny(d):
    """Powód, dla którego plik jest urwany, albo pusty napis."""
    m = re.search(rb"/Linearized\b[^>]*?/L\s+(\d+)", d[:2048])
    if m and int(m[1]) > len(d):
        return f"urwany: ma {len(d)} z {int(m[1])} zapisanych w nim bajtów"
    if b"%%EOF" not in d[-2048:]:
        return "urwany, brak znacznika końca %%EOF"
    # startxref musi wskazywać spis obiektów; przesunięcie = w pliku brakuje bajtów albo je dodano, a biblioteki po cichu zgadują
    m = re.search(rb"startxref\s+(\d+)\s+%%EOF(?!.*startxref)", d[-2048:], re.S)
    if not m or not any(re.match(rb"\s*(?:xref\b|\d+\s+\d+\s+obj\b)", d[int(m[1]) + p:int(m[1]) + p + 40]) for p in (0, max(0, d.find(b"%PDF-")))):
        return "uszkodzony: spis obiektów nie leży w miejscu wskazanym w pliku, więc część treści mogła zginąć"
    return ""


def _ze_strumienia(slownik, d, od):
    """Obiekty ze strumienia ObjStm: (numer, treść). ValueError, gdy strumienia nie da się rozpakować."""
    n, pierwszy = (int(re.search(k + rb"\s+(\d+)(?!\s+\d+\s+R)", slownik)[1]) for k in (rb"/N", rb"/First"))
    pocz = re.compile(rb"\r?\n").match(d, od)
    dane = d[pocz.end() if pocz else od:d.index(b"endstream", od)]
    if b"/FlateDecode" in slownik:
        dane = zlib.decompressobj().decompress(dane)
    elif b"/Filter" in slownik:
        raise ValueError("inny filtr")
    licz = [int(x) for x in dane[:pierwszy].split()[:2 * n]]
    miejsca = licz[1::2] + [len(dane) - pierwszy]
    return [(nr, dane[pierwszy + a:pierwszy + b]) for nr, a, b in zip(licz[::2], miejsca, miejsca[1:])]


def strony(d):
    """Numery obiektów stron (obowiązuje ostatnia wersja obiektu) albo None, gdy spisu nie da się zrobić."""
    if re.search(rb"/Encrypt\s", d):
        return None
    jest = {}
    try:
        for m in OBIEKT.finditer(d):
            konce = [k for k in (d.find(b"endobj", m.end()), d.find(b"stream", m.end())) if k >= 0]
            k = min(konce, default=len(d))
            tresc = d[m.end():k]
            jest[int(m[1])] = bool(STRONA.search(tresc))
            if re.search(rb"/Type\s*/ObjStm\b", tresc):
                for nr, t in _ze_strumienia(tresc, d, k + 6):
                    jest[nr] = bool(STRONA.search(t))
    except (ValueError, TypeError, zlib.error):
        return None
    return {n for n, s in jest.items() if s}
