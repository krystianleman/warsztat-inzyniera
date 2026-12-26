"""Dane wspólne czytników geodezyjnych."""
from dataclasses import dataclass, field

from geo.uklady import Uklad
from rdzen.model import Zbior


@dataclass
class ZbiorGeo(Zbior):
    uklady: list = field(default_factory=list)  # [{poziomy, wysokości, osie, źródło, ile}]


@dataclass
class Opcje:
    """Życzenia użytkownika wspólne dla czytników."""
    uklad: Uklad | None = None        # układ podany ręcznie dla pliku, który go nie zapisuje
    kolumny: list | None = None
    klasy: list | None = None
    kodowanie: str | None = None
    cel: object = None                # układ docelowy przeliczenia (pyproj.CRS)
    teren: bool = False               # czy zebrać punkty powierzchni do mas ziemnych


@dataclass
class Powierzchnia:
    """Punkty terenu albo raster wysokości. brak: powód, dla którego nie da się jej użyć."""
    uklad: Uklad
    osie: str = ""                    # „EN”, „NE” albo pusto, gdy nieustalone
    punkty: object = None             # tablica n × 3 w kolejności osi
    raster: dict | None = None
    opis: str = ""
    brak: str = ""


@dataclass
class Odczyt:
    dane: ZbiorGeo
    spis: dict                        # niezależny spis dla rdzen.bilans.zamknij
    niepelny: str = ""
    teren: Powierzchnia | None = None
