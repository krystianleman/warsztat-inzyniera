"""Model BIM: wspólny Zbior z rdzenia i listy właściwe dla IFC."""
from dataclasses import dataclass, field

from rdzen import model


@dataclass
class Element(model.Obiekt):
    """uchwyt = GUID (albo „#n”, gdy go brak), typ = klasa IFC, warstwa = nazwa typu elementu, tekst = Name."""
    rekord: str = ""               # numer rekordu w pliku, np. „#120”
    typ_elementu: str = ""         # GUID typu
    struktura: list = field(default_factory=list)    # od projektu do najbliższej przestrzeni
    miejsce_z: str = ""            # „wprost” albo element, z którego wynika kondygnacja
    materialy: list = field(default_factory=list)
    klasyfikacje: list = field(default_factory=list)
    grupy: list = field(default_factory=list)
    z_typu: list = field(default_factory=list)       # nazwy właściwości przejętych z typu
    ilosci_policzone: list = field(default_factory=list)  # nazwy ilości policzonych z geometrii (--licz-ilosci)
    ma_ilosci: bool | None = None  # None: dla tej klasy ilości nie są oczekiwane


@dataclass
class Zbior(model.Zbior):
    schemat_ifc: str = ""
    program_zrodlowy: str = ""
    data_zapisu: str = ""          # z nagłówka pliku
    kondygnacje: list = field(default_factory=list)
    ilosci: list = field(default_factory=list)       # zrodlo: „plik” albo „policzone z geometrii”
    wlasciwosci: list = field(default_factory=list)  # wartości zapisane przy samym obiekcie albo typie, bez dziedziczenia
    ids_wymagania: list = field(default_factory=list)
    ids: list = field(default_factory=list)          # wynik na wymaganie i element
    rekordy: list = field(default_factory=list)      # spis klas rekordów w pliku
