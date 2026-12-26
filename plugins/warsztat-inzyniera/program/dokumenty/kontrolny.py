"""Czytnik kontrolny (pdfplumber/pdfminer.six): spis niezależny od PDFium, tabele, adnotacje, załączniki, czcionki, strumienie."""
import collections
import logging
import re
import unicodedata
import zlib

import pdfplumber
from pdfminer import pdftypes
from pdfminer.ascii85 import ascii85decode, asciihexdecode
from pdfminer.encodingdb import name2unicode
from pdfminer.pdftypes import PDFObjRef, PDFStream
from pdfminer.psparser import PSException, PSLiteral
from pdfminer.utils import decode_text

NAZWA = "pdfplumber"
WERSJA = pdfplumber.__version__
MAX_PRZECIEC = 4_000_000  # linie poziome × pionowe; więcej liczyłoby się wiele minut
TEKSTOWE = {"ASCII85Decode": ascii85decode, "A85": ascii85decode, "ASCIIHexDecode": asciihexdecode, "AHx": asciihexdecode}
CID = re.compile(r"\(cid:\d+\)")


class Dziennik(logging.Handler):
    """Zbiera ostrzeżenia bibliotek, które inaczej przepadłyby w konsoli."""
    LOGI = ("pdfminer", "pdfplumber", "pypdfium2")

    def __init__(self):
        super().__init__(logging.WARNING)
        self.wpisy = collections.Counter()

    def emit(self, r):
        self.wpisy["niepewny" if r.levelno >= logging.ERROR else "ostrzeżenie", f"{r.name.split('.')[0]}: {r.getMessage()[:200]}"] += 1

    def __enter__(self):
        self.byly = [(logging.getLogger(n), logging.getLogger(n).propagate) for n in self.LOGI]
        for log, _ in self.byly:
            log.addHandler(self)
            log.propagate = False
        return self

    def __exit__(self, *a):
        for log, p in self.byly:
            log.removeHandler(self)
            log.propagate = p


def resolve1(v):
    """Obiekt wskazany przez odnośnik; o błędnej składni traktowany jak brakujący, z wpisem w raporcie zamiast przerwania odczytu."""
    try:
        return pdftypes.resolve1(v)
    except PSException as e:
        logging.getLogger("pdfminer.obiekty").error("obiekt %s ma błędną składnię i nie został odczytany (%s)", getattr(v, "objid", "?"), type(e).__name__)
        return None


def napis(v):
    """Napis PDF: UTF-16, UTF-8 (PDF 2.0) albo PDFDocEncoding."""
    v = resolve1(v)
    if v is None:
        return ""
    if isinstance(v, PSLiteral):
        return v.name if isinstance(v.name, str) else v.name.decode("utf-8", "replace")
    if isinstance(v, PDFStream):
        v = v.get_data()
    if isinstance(v, bytes):
        if v.startswith(b"\xef\xbb\xbf"):
            return v[3:].decode("utf-8", "replace")
        return v[2:].decode("utf-16-le", "replace") if v.startswith(b"\xff\xfe") else decode_text(v)
    return ", ".join(napis(x) for x in v) if isinstance(v, list) else str(v)


def slownik(v):
    v = resolve1(v)
    return v.attrs if isinstance(v, PDFStream) else v if isinstance(v, dict) else {}


def lista(v):
    v = resolve1(v)
    return v if isinstance(v, list) else []


def liczby(v):
    x = [resolve1(i) for i in lista(v)]
    return [float(i) for i in x] if x and all(isinstance(i, (int, float)) for i in x) else []


def znaki(teksty):
    """Zestaw znaków bez odstępów; łącznik miękki i ligatury sprowadzone do zwykłych znaków."""
    t = unicodedata.normalize("NFKC", "".join(teksty).replace("\u00ad", "-"))
    return collections.Counter(z for z in t if not z.isspace() and unicodedata.category(z) != "Cc")


def _uszkodzony(s):
    """Powód, gdy strumień skompresowany Flate nie rozpakowuje się do końca. Obie biblioteki czytają wtedy po cichu część."""
    if not isinstance(s, PDFStream) or s.rawdata is None:
        return ""
    f = [napis(n) for n, _ in s.get_filters()]
    d = s.decipher(s.objid, s.genno, s.rawdata, s.attrs) if s.decipher else s.rawdata
    while f and f[0] in TEKSTOWE:  # np. reportlab: ASCII85, a pod nim Flate
        try:
            d = TEKSTOWE[f.pop(0)](d)
        except ValueError:
            return "nie daje się odkodować"
    if f[:1] not in (["FlateDecode"], ["Fl"]):
        return ""
    r = zlib.decompressobj()
    try:
        r.decompress(d)
    except zlib.error:
        return "nie daje się rozpakować do końca"
    return "" if r.eof else "urywa się przed końcem"


def _podejrzana(f):
    """Czy z kodów znaków tej czcionki nie da się pewnie ustalić liter (ISO 32000-1, 9.10.2)."""
    if isinstance(resolve1(f.get("ToUnicode")), PDFStream):
        return False
    rodzaj, kod = napis(f.get("Subtype")), resolve1(f.get("Encoding"))
    if rodzaj == "Type0":
        pod = slownik((lista(f.get("DescendantFonts")) or [None])[0])
        return napis(slownik(pod.get("CIDSystemInfo")).get("Ordering")) not in ("Japan1", "GB1", "CNS1", "Korea1", "KR")
    if isinstance(kod, dict):
        for n in lista(kod.get("Differences")):
            if isinstance(n, PSLiteral):
                try:
                    name2unicode(napis(n))
                except (KeyError, ValueError):
                    return True
        return False
    opis = slownik(f.get("FontDescriptor"))
    osadzona = any(k in opis for k in ("FontFile", "FontFile2", "FontFile3"))
    return rodzaj == "Type3" or (kod is None and osadzona and bool(int(resolve1(opis.get("Flags")) or 0) & 4))


class Dokument:
    def __init__(self, plik, haslo):
        self.pdf = pdfplumber.open(plik, password=haslo or "")
        self.zbadane = {}
        try:
            self.katalog = self.pdf.doc.catalog
            self.drzewo, self.braki = self._drzewo()
            self.strony = self.pdf.pages
        except Exception:
            self.pdf.close()
            raise

    def _drzewo(self):
        """Własne przejście drzewa stron: (numery obiektów stron, ile wskazań prowadzi donikąd). Zapamiętuje strony bez rozmiaru."""
        strony, braki, byly, self.bez_rozmiaru = [], 0, set(), set()
        stos = [(self.katalog.get("Pages"), None)]
        while stos:
            o, ramka = stos.pop()
            nr = o.objid if isinstance(o, PDFObjRef) else None
            if nr is not None and nr in byly:
                continue
            byly.add(nr)
            d = slownik(o)
            ramka = d.get("MediaBox", ramka)
            if not d:
                braki += 1
            elif "Kids" in d:
                stos += [(x, ramka) for x in reversed(lista(d["Kids"]))]
            else:
                r = liczby(ramka)
                if len(r) != 4 or r[0] == r[2] or r[1] == r[3]:
                    self.bez_rozmiaru.add(len(strony))
                    d["MediaBox"] = [0, 0, 612, 792]  # tak samo przyjmuje PDFium; bez tego pdfplumber nie otwiera pliku
                strony.append(nr)
        return strony, braki

    def warstwy(self):
        """Warstwy PDF (OCG) i ich widoczność w ustawieniu domyślnym; ISO 32000-1, 8.11."""
        w = slownik(self.katalog.get("OCProperties"))
        d = slownik(w.get("D"))

        def numery(k):
            return {x.objid for x in lista(d.get(k)) if isinstance(x, PDFObjRef)}
        wyl, wl = numery("OFF"), numery("ON")
        baza = napis(d.get("BaseState")) != "OFF"
        return [{"nazwa": napis(slownik(x).get("Name")), "widoczna": (baza and x.objid not in wyl) or x.objid in wl}
                for x in lista(w.get("OCGs")) if isinstance(x, PDFObjRef)]

    def zalaczniki(self):
        """[(nazwa, opis pliku)] z drzewa nazw EmbeddedFiles."""
        wynik, stos, byly = [], [slownik(self.katalog.get("Names")).get("EmbeddedFiles")], set()
        while stos:
            o = stos.pop()
            if isinstance(o, PDFObjRef):
                if o.objid in byly:
                    continue
                byly.add(o.objid)
            d = slownik(o)
            stos += reversed(lista(d.get("Kids")))
            n = lista(d.get("Names"))
            wynik += [(napis(a), slownik(b)) for a, b in zip(n[::2], n[1::2])]
        return wynik

    def informacje(self):
        """Wszystkie pola słownika Info; PDFium podaje tylko standardowe."""
        return {k: napis(v) for d in self.pdf.doc.info for k, v in d.items()}

    def _uszkodzony(self, s):
        """Wynik zapamiętany: po odczycie pierwszej strony biblioteka zwalnia surowe bajty wspólnego strumienia."""
        if id(s) not in self.zbadane:
            self.zbadane[id(s)] = _uszkodzony(s), s
        return self.zbadane[id(s)][0]

    def zasoby(self, nr):
        """Wszystkie czcionki i strumienie treści strony, także z formularzy zagnieżdżonych: (podejrzane czcionki, uszkodzenia)."""
        o = self.strony[nr].page_obj
        podejrzane, zle, byly = set(), [], set()
        tresc = resolve1(o.attrs.get("Contents"))
        for x in tresc if isinstance(tresc, list) else [o.attrs["Contents"]] if "Contents" in o.attrs else []:
            s = resolve1(x)
            powod = self._uszkodzony(s) if isinstance(s, PDFStream) else "jest wskazany w pliku, ale go nie ma"
            if powod:
                zle.append(f"strumień treści {powod}")
        stos = [slownik(o.resources)]
        while stos:
            z = stos.pop()
            for f in slownik(z.get("Font")).values():
                if _podejrzana(slownik(f)):
                    podejrzane.add(napis(slownik(f).get("BaseFont")))
            for n, x in slownik(z.get("Pattern")).items():
                w = slownik(slownik(x).get("Resources"))
                if slownik(w.get("Font")) or slownik(w.get("XObject")):
                    zle.append(f"deseń „{n}” zawiera tekst lub obrazy, których nie odczytano")
            for n, x in slownik(z.get("XObject")).items():
                s = resolve1(x)
                if not isinstance(s, PDFStream):
                    zle.append(f"obiekt „{n}” jest wskazany w pliku, ale go nie ma")
                elif napis(s.get("Subtype")) == "Form" and id(s) not in byly:
                    byly.add(id(s))
                    if self._uszkodzony(s):
                        zle.append(f"formularz „{n}” {self._uszkodzony(s)}")
                    if "OC" in s.attrs:
                        zle.append(f"formularz „{n}” ma własną warstwę, której widoczności nie ustalono")
                    stos.append(slownik(s.get("Resources")))
        return podejrzane, zle

    def tresc(self, nr, znaki_glowne):
        """(brakujące w głównym, nadmiarowe w głównym, ile znaków bez mapy, liczba obrazów)."""
        s = self.strony[nr]
        moje = znaki(CID.sub("", z["text"]) for z in s.chars)
        if moje != znaki_glowne:  # pogrubienie przez podwójny druk PDFium liczy raz
            bez = znaki(CID.sub("", z["text"]) for z in s.dedupe_chars().chars)
            moje = bez if bez == znaki_glowne else moje
        return moje - znaki_glowne, znaki_glowne - moje, sum(bool(CID.search(z["text"])) for z in s.chars), len(s.images)

    def tabele(self, nr):
        """Tabele z narysowanych linii: [(ramka, wiersze komórek, treść wg pdfplumber)]; None, gdy linii jest za dużo."""
        s = self.strony[nr]
        kier = collections.Counter(e["orientation"] for e in s.edges)
        if kier["h"] * kier["v"] > MAX_PRZECIEC:
            return None
        dx, dy = self._przyciecie(s)

        def przesun(r):
            return r and (r[0] - dx, r[1] - dy, r[2] - dx, r[3] - dy)
        return [(przesun(t.bbox), [[przesun(k) for k in w.cells] for w in t.rows], t.extract()) for t in s.find_tables()]

    @staticmethod
    def _przyciecie(s):
        """Lewy górny róg widocznej strony w układzie pdfplumber, liczonym od MediaBox (jego cropbox przy obrocie jest błędny)."""
        def rogi(r):
            return min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])
        m, c = rogi(s.page_obj.mediabox), rogi(s.page_obj.cropbox)
        c = max(m[0], c[0]), max(m[1], c[1]), min(m[2], c[2]), min(m[3], c[3])
        lewy, dol, prawy, gora = c[0] - m[0], c[1] - m[1], m[2] - c[2], m[3] - c[3]
        dx, dy = {90: (dol, lewy), 180: (prawy, dol), 270: (gora, prawy)}.get(s.rotation, (lewy, gora))
        return s.mediabox[0] + dx, s.mediabox[1] + dy

    def adnotacje(self, nr):
        return [slownik(a) for a in lista(self.strony[nr].page_obj.attrs.get("Annots"))]

    def atrybut(self, nr, nazwa):
        return resolve1(self.strony[nr].page_obj.attrs.get(nazwa))

    def zamknij_strone(self, nr):
        self.strony[nr].close()

    def close(self):
        self.pdf.close()
