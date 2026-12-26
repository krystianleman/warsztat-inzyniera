"""Czytnik główny (PDFium): znaki z położeniem, obrazy, kreski, warstwy. Położenia: punkty PDF od lewego górnego rogu strony."""
import ctypes
import math
from ctypes import byref, c_double, c_float, c_int, c_ulong
from dataclasses import dataclass, field

import pypdfium2 as pdfium
import pypdfium2.raw as c

NIEWIDOCZNY = (3, 7)  # tryby rysowania tekstu bez śladu na stronie, ISO 32000-1, tab. 106

ZAGNIEZDZENIE = " › "


@dataclass
class Znak:
    z: str
    srodek: tuple | None = None   # None: odstęp lub koniec wiersza dodany przez PDFium
    ramka: tuple | None = None
    punkt: tuple | None = None    # początek na linii pisma
    kat: float = 0.0
    wys: float = 0.0
    czcionka: str = ""
    warstwa: str = ""
    niewidoczny: bool = False
    ob: int | None = None         # obiekt tekstowy, z którego pochodzi znak
    przyciecie: tuple | None = None
    bez_mapy: bool = False        # PDFium nie znalazł znaku Unicode dla kodu


@dataclass
class Strona:
    szer: float
    wys: float
    obrot: int
    znaki: list = field(default_factory=list)
    obrazy: list = field(default_factory=list)   # słowniki
    kreski: dict = field(default_factory=dict)   # warstwa -> [ścieżki, odcinki]
    cieniowania: int = 0


def _napis(funkcja, *a):
    """Napis UTF-16 z funkcji (…, bufor, rozmiar, długość)."""
    n = c_ulong()
    if not funkcja(*a, None, 0, byref(n)) or n.value < 2:
        return ""
    b = ctypes.create_string_buffer(n.value)
    funkcja(*a, ctypes.cast(b, ctypes.POINTER(c.FPDF_WCHAR)), n.value, byref(n))
    return b.raw[:n.value].decode("utf-16-le", "replace").rstrip("\0")


def _warstwa(o):
    """Warstwa PDF (OCG) z oznaczeń treści /OC, także obiektu nadrzędnego; zagnieżdżone: „zewnętrzna › wewnętrzna”."""
    nazwy = []
    while o is not None:
        tu = []
        for i in range(c.FPDFPageObj_CountMarks(o)):
            m = c.FPDFPageObj_GetMark(o, i)
            if _napis(c.FPDFPageObjMark_GetName, m) == "OC":
                tu.append(_napis(c.FPDFPageObjMark_GetParamStringValue, m, b"Name") or "(warstwa złożona)")
        nazwy = tu + nazwy
        o = o.container
    return ZAGNIEZDZENIE.join(dict.fromkeys(nazwy))


def na_strone(strona, szer, wys):
    """Przekształcenie układu PDF na „jak widać”: uwzględnia obrót i przycięcie strony."""
    def p(x, y):
        a, b = c_int(), c_int()
        c.FPDF_PageToDevice(strona, 0, 0, round(szer * 1000), round(wys * 1000), 0, x, y, byref(a), byref(b))
        return a.value / 1000, b.value / 1000
    (x0, y0), (x1, y1), (x2, y2) = p(0, 0), p(10000, 0), p(0, 10000)
    a, b, d, e = (x1 - x0) / 1e4, (y1 - y0) / 1e4, (x2 - x0) / 1e4, (y2 - y0) / 1e4
    return lambda x, y: (x0 + a * x + d * y, y0 + b * x + e * y)


def ramka(punkty):
    x, y = zip(*punkty)
    return min(x), min(y), max(x), max(y)


def _na_kartke(o, rogi):
    """Punkty obiektu w układzie strony; wewnątrz formularza PDFium podaje je w układzie formularza."""
    while o.container is not None:
        o = o.container
        m = o.get_matrix()
        rogi = [m.on_point(*p) for p in rogi]
    return rogi


def _rogi(o):
    l, b, r, t = o.get_bounds()
    return _na_kartke(o, [(l, b), (r, b), (r, t), (l, t)])


def _przyciecie(o, uklad):
    """Prostokąt opisany na części wspólnej ścieżek przycinania (W, /BBox formularza) albo None, gdy obiekt nie jest przycięty."""
    sciezki, wynik = c.FPDFPageObj_GetClipPath(o), None
    for i in range(max(0, c.FPDFClipPath_CountPaths(sciezki))):
        punkty = []
        for j in range(max(0, c.FPDFClipPath_CountPathSegments(sciezki, i))):
            x, y = c_float(), c_float()
            if c.FPDFPathSegment_GetPoint(c.FPDFClipPath_GetPathSegment(sciezki, i, j), byref(x), byref(y)):
                punkty.append((x.value, y.value))
        r = ramka([uklad(*p) for p in _na_kartke(o, punkty)]) if punkty else (0, 0, 0, 0)
        wynik = r if wynik is None else (max(r[0], wynik[0]), max(r[1], wynik[1]), min(r[2], wynik[2]), min(r[3], wynik[3]))
    return wynik


def _adres(wsk):
    return ctypes.cast(wsk, ctypes.c_void_p).value


def _znaki(tp, warstwy, uklad, obrot):
    czcionki, wynik = {}, []
    for i in range(c.FPDFText_CountChars(tp)):
        u = c.FPDFText_GetUnicode(tp, i)
        if c.FPDFText_IsGenerated(tp, i) == 1:
            wynik.append(Znak("\n" if u in (10, 13) else " "))
            continue
        lacznik = c.FPDFText_IsHyphen(tp, i) == 1  # dzielenie wyrazu: PDFium zmienia kod znaku i pomija koniec wiersza
        z = "-" if lacznik else chr(u)
        if "\udc00" <= z <= "\udfff" and wynik and "\ud800" <= wynik[-1].z <= "\udbff":  # druga połowa pary UTF-16
            wynik[-1].z = (wynik[-1].z + z).encode("utf-16-le", "surrogatepass").decode("utf-16-le")
            continue
        l, r, b, t, x, y, m = c_double(), c_double(), c_double(), c_double(), c_double(), c_double(), c.FS_MATRIX()
        c.FPDFText_GetCharBox(tp, i, byref(l), byref(r), byref(b), byref(t))
        c.FPDFText_GetCharOrigin(tp, i, byref(x), byref(y))
        c.FPDFText_GetMatrix(tp, i, byref(m))
        ob = _adres(c.FPDFText_GetTextObject(tp, i))
        warstwa, tryb, przyciecie = warstwy.get(ob, ("", 0, None))
        if ob not in czcionki:
            bufor = ctypes.create_string_buffer(512)
            n = c.FPDFText_GetFontInfo(tp, i, bufor, 512, byref(c_int()))
            czcionki[ob] = bufor.raw[:max(0, min(n, 512) - 1)].decode("utf-8", "replace")
        obrys = ramka([uklad(l.value, b.value), uklad(r.value, t.value)])
        wynik.append(Znak(z, ((obrys[0] + obrys[2]) / 2, (obrys[1] + obrys[3]) / 2), obrys, uklad(x.value, y.value),
                          (math.degrees(math.atan2(m.b, m.a)) - obrot) % 360, c.FPDFText_GetFontSize(tp, i) * math.hypot(m.c, m.d),
                          czcionki[ob], warstwa, tryb in NIEWIDOCZNY, ob, przyciecie, c.FPDFText_HasUnicodeMapError(tp, i) == 1))
        if lacznik:
            wynik.append(Znak("\n"))
    return wynik


def czytaj(pdf, nr):
    """Strona nr (od 0). Wyjątek PDFium oznacza stronę nieodczytaną."""
    s = pdf[nr]
    try:
        szer, wys = s.get_size()
        w = Strona(szer, wys, s.get_rotation())
        uklad, warstwy = na_strone(s, szer, wys), {}
        for o in s.get_objects():
            if o.type == c.FPDF_PAGEOBJ_FORM:
                continue
            nazwa = _warstwa(o)
            if o.type == c.FPDF_PAGEOBJ_TEXT:
                warstwy[_adres(o.raw)] = nazwa, c.FPDFTextObj_GetTextRenderMode(o), _przyciecie(o, uklad)
            elif o.type == c.FPDF_PAGEOBJ_PATH:
                k = w.kreski.setdefault(nazwa, [0, 0])
                k[0] += 1
                k[1] += max(0, c.FPDFPath_CountSegments(o))
            elif o.type == c.FPDF_PAGEOBJ_IMAGE:
                w.obrazy.append({"ramka": ramka([uklad(*p) for p in _rogi(o)]), "piksele": list(o.get_px_size()),
                                 "zapis": o.get_filters(), "warstwa": nazwa})
            else:
                w.cieniowania += 1
        tp = s.get_textpage()
        try:
            w.znaki = _znaki(tp, warstwy, uklad, w.obrot)
        finally:
            tp.close()
        return w
    finally:
        s.close()


def rysuj(pdf, nr, plik, dpi, najwiecej):
    """Obraz strony do OCR; zwraca liczbę pikseli na punkt PDF."""
    s = pdf[nr]
    try:
        skala = min(dpi / 72, (najwiecej - 1) / max(s.get_size()))
        b = s.render(scale=skala, grayscale=True)
        b.to_pil().save(plik)
        b.close()
        return skala
    finally:
        s.close()


def tresc(znaki):
    """Znaki w kolejności PDFium jako tekst bez zbędnych odstępów na brzegach wierszy."""
    return "\n".join(w.strip() for w in "".join(z.z for z in znaki).split("\n") if w.strip())


def nalozone(a, b):
    """Czy znak b innego obiektu cofa się na znak a w tej samej linii pisma: dwa napisy jeden na drugim, a nie ciąg dalszy. Odstępów nie liczy."""
    if not a or a.ob == b.ob or not b.z.strip():
        return False
    r = math.radians(a.kat)
    dx, dy, h = b.punkt[0] - a.punkt[0], b.punkt[1] - a.punkt[1], max(a.wys, b.wys, 0.1)
    szer = abs((a.ramka[2] - a.ramka[0]) * math.cos(r)) + abs((a.ramka[3] - a.ramka[1]) * math.sin(r))
    wzdluz = dx * math.cos(r) - dy * math.sin(r)
    return -2 * h < wzdluz < 0.6 * szer and abs(dx * math.sin(r) + dy * math.cos(r)) < 0.3 * h and abs(a.kat - b.kat) < 2


def napisy(znaki):
    """Dzieli znaki na napisy: koniec wiersza, zmiana warstwy, kąta lub widoczności, duży odstęp (osobny opis na rysunku)."""
    grupa, wynik = [], []
    for z in znaki:
        ost = next((x for x in reversed(grupa) if x.srodek), None)
        litera = next((x for x in reversed(grupa) if x.srodek and x.z.strip()), None)
        nowy = z.z == "\n"
        if z.srodek and ost:
            r = math.radians(ost.kat)
            dx, dy = z.punkt[0] - ost.punkt[0], z.punkt[1] - ost.punkt[1]
            wzdluz, w_poprzek = dx * math.cos(r) - dy * math.sin(r), dx * math.sin(r) + dy * math.cos(r)
            szer = abs((ost.ramka[2] - ost.ramka[0]) * math.cos(r)) + abs((ost.ramka[3] - ost.ramka[1]) * math.sin(r))
            h = max(z.wys, ost.wys, 0.1)
            nowy = ((z.warstwa, z.niewidoczny) != (ost.warstwa, ost.niewidoczny) or abs((z.kat - ost.kat + 180) % 360 - 180) > 2
                    or wzdluz - szer > 2 * h or wzdluz < -2 * h or abs(w_poprzek) > 0.8 * h
                    or nalozone(litera, z))
        if nowy:
            wynik.append(grupa)
            grupa = []
        if z.z != "\n":
            grupa.append(z)
    return [g for g in wynik + [grupa] if any(x.srodek and x.z.strip() for x in g)]


def ramka_napisu(g):
    r = [z.ramka for z in g if z.srodek]
    return min(x[0] for x in r), min(x[1] for x in r), max(x[2] for x in r), max(x[3] for x in r)


WERSJA = pdfium.PYPDFIUM_INFO.version + " / PDFium " + pdfium.PDFIUM_INFO.version
