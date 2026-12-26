"""Wspólny model danych. Każdy czytnik (DWG, IFC, PDF…) oddaje Zbior z listą Obiekt i listą Problem."""
from dataclasses import asdict, dataclass, field

# Status odczytu obiektu
ODCZYTANY = "odczytany"
CZESCIOWY = "częściowy"
NIEPEWNY = "niepewny"          # odczytany, ale do sprawdzenia przez człowieka (np. OCR)
NIEODCZYTANY = "nieodczytany"
STRUKTURA = "strukturalny"     # znaczniki pliku bez własnej treści (BLOCK, ENDBLK, SEQEND)


@dataclass
class Problem:
    kategoria: str   # nieodczytany | różnica | niepewny | częściowy | ostrzeżenie | pomocniczy | informacja
    powod: str
    typ: str = ""
    uchwyt: str = ""
    warstwa: str = ""
    zrodlo: str = ""  # czytnik, od którego pochodzi wpis
    ile: int = 1


@dataclass
class Obiekt:
    """Jedna pozycja. Źródło = plik wyniku + `uchwyt`, czyli adres w pliku: uchwyt CAD, GUID IFC, „s. 3, w. 12” w PDF.
    Rodzaj adresu i znaczenie grupy (`warstwa`) opisuje klasa Wynik modułu."""
    uchwyt: str
    typ: str
    warstwa: str              # grupa: warstwa CAD, klasa lub branża
    miejsce: str              # układ, blok, kondygnacja, strona
    status: str = ODCZYTANY
    geometria: dict = field(default_factory=dict)
    tekst: str | None = None
    tekst_surowy: str | None = None
    wlasciwosci: dict = field(default_factory=dict)  # wartości wprost z pliku
    rodzic: str = ""          # uchwyt obiektu nadrzędnego
    ukryty: bool = False
    surowe: list | None = None  # surowy zapis, gdy obiektu nie da się zinterpretować


@dataclass
class Zbior:
    """Zawartość jednego pliku. Moduł dopisuje własne pola w klasie pochodnej."""
    czytnik: str
    wersja_czytnika: str = ""
    jednostki: dict = field(default_factory=dict)
    obiekty: list = field(default_factory=list)
    problemy: list = field(default_factory=list)
    bilans: dict = field(default_factory=dict)

    def zglos(self, kategoria, powod, ob=None, **k):
        if ob is not None:
            k = {"typ": ob.typ, "uchwyt": ob.uchwyt, "warstwa": ob.warstwa, **k}
        k.setdefault("zrodlo", self.czytnik)
        self.problemy.append(Problem(kategoria, powod, **k))

    def slownik(self):
        return asdict(self)
