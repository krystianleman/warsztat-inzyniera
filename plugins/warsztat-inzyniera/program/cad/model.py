"""Model rysunku CAD na wspólnym rdzeniu."""
from dataclasses import dataclass, field

from rdzen.model import CZESCIOWY, NIEODCZYTANY, ODCZYTANY, STRUKTURA, Obiekt, Problem, Zbior  # noqa: F401


@dataclass
class Rysunek(Zbior):
    wersja_dwg: str = ""      # wersja formatu pliku źródłowego (DWG albo DXF)
    naglowek: dict = field(default_factory=dict)
    warstwy: list = field(default_factory=list)
    style: dict = field(default_factory=dict)
    uklady: list = field(default_factory=list)
    bloki: list = field(default_factory=list)
    wstawienia_zagniezdzone: list = field(default_factory=list)
    xref: list = field(default_factory=list)
    pomocnicze: list = field(default_factory=list)
