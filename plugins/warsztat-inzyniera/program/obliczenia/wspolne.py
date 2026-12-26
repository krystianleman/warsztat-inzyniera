"""Wspólne dla obliczeń: jednostki, lista braków, komplet wyników zadania."""
import math
from dataclasses import dataclass, field

from obliczenia.wejscie import JEDNOSTKI

DOPISEK = "Obliczenie pomocnicze, wymaga sprawdzenia przez osobę z uprawnieniami"


class BrakDanych(Exception):
    """Zadania nie da się policzyć; braki: [(adres względem zadania, opis)]."""

    def __init__(self, *braki):
        super().__init__("; ".join(b for _, b in braki))
        self.braki = braki


class Jednostki:
    """Przeliczanie na m, kN, kPa i z powrotem na jednostki z pliku."""

    def __init__(self, j):
        self.j = j
        self.d, self.p, self.s, self.n = (JEDNOSTKI[k][j[k]] for k in ("dlugosc", "przekroj", "sila", "naprezenie"))
        self.moment = f"{j['sila']}·{j['dlugosc']}"

    def przekroj(self, n=1):
        return self.j["przekroj"] + (f"^{n}" if n > 1 else "")


def zapis(v):
    """Liczba do podania w odpowiedzi: 4 cyfry znaczące, części całkowitej nie zaokrągla do setek."""
    if v is None:
        return None
    if abs(v) < 1e-12:
        return "0"
    return f"{v:.{max(0, 3 - math.floor(math.log10(abs(v))))}f}"


@dataclass
class Rezultat:
    metoda: str
    norma: str
    zalozenia: list
    wyniki: list = field(default_factory=list)
    uwagi: list = field(default_factory=list)   # (kategoria, opis, adres względem zadania)

    def dodaj(self, wielkosc, wartosc, jednostka, opis, element="", adres="", kombinacja="", x=None):
        self.wyniki.append({"typ": wielkosc, "wartosc": None if wartosc is None else float(wartosc) + 0.0, "zapis": zapis(None if wartosc is None else float(wartosc)), "jednostka": jednostka, "opis": opis,
                            "element": element, "kombinacja": kombinacja, "x": None if x is None else float(x), "adres": adres})
