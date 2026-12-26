"""Surowy spis rekordów DXF, niezależny od ezdxf – podstawa bilansu."""
from dataclasses import dataclass, field


@dataclass
class Rekord:
    sekcja: str
    typ: str
    uchwyt: str = ""
    miejsce: str = ""      # nazwa bloku w sekcji BLOCKS
    papier: bool = False
    wlasciciel: str = ""
    warstwa: str = ""
    od: int = 0
    do: int = 0
    linia_uchwytu: int | None = None


def norm(uchwyt):
    """Jednakowy zapis uchwytu (bez zer wiodących)."""
    try:
        return f"{int(str(uchwyt), 16):X}"
    except ValueError:
        return str(uchwyt)


class SurowyDXF:
    def __init__(self, sciezka=None, linie=None):
        """Z pliku albo z gotowych wierszy. Binarny DXF zamienia wcześniej plik_dxf.przygotuj."""
        if linie is None:
            linie = [x.rstrip(b"\r") for x in sciezka.read_bytes().split(b"\n")]
        self.linie = linie
        self.uwagi = []
        self.wersja, self.strona = "AC1009", ""   # bez nagłówka DXF to z definicji R12
        self.kodowanie = "cp1252"
        self.zmienne = {}       # zmienne nagłówka obecne w pliku; ezdxf dokłada do nich własne domyślne
        self.zakonczony = False   # czy jest znacznik EOF; bez niego plik jest urwany
        self.rekordy = []
        self._czytaj()

    def _czytaj(self):
        L = self.linie
        n = len(L) - 1
        sekcja, blok, r, i = None, "", None, 0
        zmienna = ""
        while i < n:
            try:
                kod = int(L[i])
            except ValueError:
                if L[i].strip():
                    self.uwagi.append(f"uszkodzona struktura DXF w wierszu {i + 1}; dalszy ciąg nieprzeczytany")
                break
            v = L[i + 1]
            if kod == 0:
                if r:
                    r.do = i
                t = v.decode("ascii", "replace").strip()
                r = None
                if t == "EOF":
                    self.zakonczony = True
                    break
                if t == "SECTION":
                    sekcja = "?"
                elif t == "ENDSEC":
                    sekcja = None
                elif sekcja and sekcja not in ("HEADER", "CLASSES", "?"):
                    if t == "BLOCK":
                        blok = ""
                    r = Rekord(sekcja, t, miejsce=blok, od=i)
                    self.rekordy.append(r)
            elif sekcja == "?" and kod == 2:
                sekcja = v.decode("ascii", "replace").strip()
            elif sekcja == "HEADER":
                if kod == 9:
                    zmienna = v.strip()
                    nazwa = zmienna.decode("ascii", "replace")
                    self.zmienne[nazwa] = None
                    i += 2
                    continue
                if zmienna and self.zmienne[nazwa] is None:
                    self.zmienne[nazwa] = v.decode("ascii", "replace").strip()
                if zmienna == b"$ACADVER" and kod == 1:
                    self.wersja = v.decode("ascii", "replace").strip()
                    self._ustaw()
                elif zmienna == b"$DWGCODEPAGE" and kod == 3:
                    self.strona = v.decode("ascii", "replace").strip()
                    self._ustaw()
            elif r:
                if not r.uchwyt and (kod == 105 or (kod == 5 and r.typ != "DIMSTYLE")):
                    r.uchwyt, r.linia_uchwytu = norm(v.decode("ascii", "replace").strip()), i
                elif kod == 330:
                    # Ostatnie 330 przed pierwszą podklasą to właściciel (wcześniejsze to reaktory).
                    if not r.warstwa:
                        r.wlasciciel = norm(v.decode("ascii", "replace").strip())
                elif kod == 8 and not r.warstwa:
                    r.warstwa = v.decode(self.kodowanie, "replace")
                elif kod == 67 and v.strip() == b"1":
                    r.papier = True
                elif kod == 2 and r.typ == "BLOCK" and not blok:
                    blok = r.miejsce = v.decode(self.kodowanie, "replace")
            i += 2
        if r and not r.do:
            r.do = i

    def _ustaw(self):
        if self.wersja >= "AC1021":
            self.kodowanie = "utf-8"
        else:
            from ezdxf.tools.codepage import toencoding
            self.kodowanie = toencoding(self.strona)

    def zle_znaki(self):
        """Rekordy z bajtami spoza kodowania pliku: takiego tekstu nie da się wiernie odczytać."""
        for r in self.rekordy:
            for i in range(r.od + 1, r.do, 2):
                v = self.linie[i]
                if not v.isascii():
                    try:
                        v.decode(self.kodowanie)
                    except UnicodeDecodeError:
                        yield r
                        break

    def znaczniki(self, r):
        """Pełna treść rekordu: [[kod, wartość], ...]."""
        return [[int(self.linie[i]), self.linie[i + 1].decode(self.kodowanie, "replace")]
                for i in range(r.od, r.do - 1, 2)]
