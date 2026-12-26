"""Pakiet Office (ZIP z częściami XML): dostęp do części, powiązania, rozpoznanie. Bez Worda i Excela."""
import posixpath
import re
import zipfile
from xml.parsers import expat

from lxml import etree

from rdzen.narzedzia import BladCzytnika

LIMIT_BAJTOW = 4 << 30  # po rozpakowaniu; większy pakiet to zwykle bomba ZIP
_O = "http://schemas.openxmlformats.org/"
_S = "http://purl.oclc.org/ooxml/"  # odmiana „strict” ma inne przestrzenie nazw
_M = "http://schemas.microsoft.com/office/"
NS = {_O + "wordprocessingml/2006/main": "w", _S + "wordprocessingml/main": "w",
      _O + "spreadsheetml/2006/main": "x", _S + "spreadsheetml/main": "x",
      _O + "officeDocument/2006/relationships": "r", _S + "officeDocument/relationships": "r",
      _O + "drawingml/2006/main": "a", _S + "drawingml/main": "a",
      _O + "drawingml/2006/wordprocessingDrawing": "wp", _S + "drawingml/wordprocessingDrawing": "wp",
      _O + "drawingml/2006/spreadsheetDrawing": "xdr", _S + "drawingml/spreadsheetDrawing": "xdr",
      _O + "drawingml/2006/chart": "c", _S + "drawingml/chart": "c", _O + "drawingml/2006/diagram": "dgm", _S + "drawingml/diagram": "dgm",
      _O + "officeDocument/2006/math": "m", _S + "officeDocument/math": "m",
      _O + "markup-compatibility/2006": "mc", "urn:schemas-microsoft-com:vml": "v", "urn:schemas-microsoft-com:office:office": "o",
      _M + "word/2010/wordml": "w14", _M + "word/2012/wordml": "w15", _M + "word/2010/wordprocessingShape": "wps",
      _M + "spreadsheetml/2018/threadedcomments": "tc", "http://www.w3.org/XML/1998/namespace": "xml"}
_nazwy = {}


def nazwa(tag):
    """„{uri}p” -> „w:p”; nieznana przestrzeń: „?:p”."""
    if not isinstance(tag, str):  # komentarz albo instrukcja XML
        return ""
    if tag not in _nazwy:
        uri, _, lok = tag[1:].rpartition("}") if tag[0] == "{" else ("", "", tag)
        _nazwy[tag] = f"{NS.get(uri, '?')}:{lok}" if uri else lok
    return _nazwy[tag]


def atr(e, n, brak=None):
    """Atrybut po nazwie „w:val”, w obu odmianach przestrzeni nazw."""
    for k, v in e.attrib.items():
        if nazwa(k) == n:
            return v
    return brak


def dziecko(e, *sciezka):
    for n in sciezka:
        e = next((x for x in e if nazwa(x.tag) == n), None) if e is not None else None
    return e


def wlaczony(e, n):
    """Przełącznik OOXML: sam element znaczy „tak”. None, gdy elementu nie ma."""
    x = dziecko(e, n) if e is not None else None
    return None if x is None else atr(x, "w:val", "1") not in ("0", "false", "off")


def _typ_glowny(typy):
    m = re.search(rb"(wordprocessingml\.(?:document|template)|ms-word\.(?:document|template)\.macroEnabled\w*|spreadsheetml\.(?:sheet|template)"
                  rb"|ms-excel\.(?:sheet|template|addin)\.(?:macroEnabled\w*|binary\.macroEnabled\w*))\.main", typy)
    return None if not m else "XLSB" if b"binary" in m[1] else "DOCX" if b"word" in m[1] else "XLSX"


def rozpoznaj(plik):
    """DOCX, XLSX, XLSB albo None. Pakiet urwany też poznaje, żeby odmowa podała prawdziwy powód."""
    with open(plik, "rb") as f:
        if f.read(4) != b"PK\3\4":
            return None
    try:
        with zipfile.ZipFile(plik) as z:
            return _typ_glowny(z.read("[Content_Types].xml"))
    except KeyError:
        return None
    except Exception:
        with open(plik, "rb") as f:
            p = f.read(1 << 20)
        return "DOCX" if b"word/document.xml" in p else "XLSX" if b"xl/workbook.xml" in p or b"xl/worksheets/" in p else "Office" if p[30:49] == b"[Content_Types].xml" else None


def litery(n):
    """Numer kolumny -> litery: 28 -> AB."""
    w = ""
    while n:
        n, r = divmod(n - 1, 26)
        w = chr(65 + r) + w
    return w


class Pakiet:
    def __init__(self, plik):
        try:
            self.z = zipfile.ZipFile(plik)
        except (zipfile.BadZipFile, OSError) as e:
            raise BladCzytnika(f"plik jest uszkodzony lub urwany: nie da się otworzyć pakietu ZIP ({e})") from e
        try:
            if sum(i.file_size for i in self.z.infolist()) > LIMIT_BAJTOW:
                raise BladCzytnika(f"pakiet po rozpakowaniu przekracza {LIMIT_BAJTOW >> 30} GB; nie czytam")
            self.nazwy = {n.replace("\\", "/").lower(): n for n in self.z.namelist() if not n.endswith("/")}
            self.przeczytane = set()
            gl = [c for t, c, _ in self.powiazania("").values() if t == "officeDocument"]
            if not gl or gl[0].lower() not in self.nazwy:
                raise BladCzytnika("plik jest uszkodzony: brak głównej części dokumentu")
            self.glowna = gl[0]
        except BaseException:
            self.z.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.z.close()

    def jest(self, n):
        return n.lower() in self.nazwy

    def otworz(self, n):
        self.przeczytane.add(n.lower())
        return self.z.open(self.nazwy[n.lower()])

    def xml(self, n):
        try:
            with self.otworz(n) as f:
                return etree.parse(f, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)).getroot()
        except KeyError as e:
            raise BladCzytnika(f"w pakiecie nie ma części {n}") from e
        except (etree.XMLSyntaxError, zipfile.BadZipFile, EOFError, RuntimeError, NotImplementedError, ValueError, OSError) as e:
            raise BladCzytnika(f"część {n} jest uszkodzona ({type(e).__name__}: {e})") from e
        except Exception as e:  # zlib.error
            raise BladCzytnika(f"części {n} nie da się rozpakować ({type(e).__name__}: {e})") from e

    def powiazania(self, czesc):
        """{id: (rodzaj, część docelowa albo adres, czy zewnętrzne)}."""
        folder, plik = posixpath.split(czesc)
        n = posixpath.join(folder, "_rels", plik + ".rels")
        if not self.jest(n):
            return {}
        w = {}
        for e in self.xml(n):
            if e.get("Id"):
                cel, zewn = e.get("Target", ""), e.get("TargetMode") == "External"
                w[e.get("Id")] = (e.get("Type", "").rpartition("/")[2], cel if zewn else posixpath.normpath(posixpath.join("/", folder, cel)).lstrip("/"), zewn)
        return w

    def metadane(self):
        if not self.jest("docProps/core.xml"):
            return {}
        try:
            return {nazwa(e.tag).rpartition(":")[2]: e.text for e in self.xml("docProps/core.xml") if e.text}
        except BladCzytnika as e:
            return {"błąd": str(e)}

    def nieczytane(self):
        return sorted(n for k, n in self.nazwy.items() if k not in self.przeczytane and not k.endswith(".rels") and k != "[content_types].xml")


def przejdz(strumien, start, koniec, dane):
    """Niezależny od lxml przebieg po XML (expat); start(nazwa, atrybuty), koniec(nazwa), dane(tekst)."""
    p = expat.ParserCreate(namespace_separator="}")
    p.buffer_text = True
    znane = {}

    def n(t):
        w = znane.get(t)
        if w is None:
            w = znane[t] = nazwa("{" + t if "}" in t else t)
        return w
    p.StartElementHandler = lambda t, a: start(n(t), a)
    p.EndElementHandler = lambda t: koniec(n(t))
    p.CharacterDataHandler = dane
    p.ParseFile(strumien)
