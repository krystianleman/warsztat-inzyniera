"""Zbiór danych biurowych: uwagi zbierane w grupy, żeby tysiąc takich samych komórek nie dało tysiąca wpisów."""
from dataclasses import dataclass, field

from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, ODCZYTANY, Obiekt, Zbior

WAGA = {ODCZYTANY: 0, NIEPEWNY: 1, CZESCIOWY: 2, NIEODCZYTANY: 3}
ILE_ADRESOW = 20


@dataclass
class ZbiorBiuro(Zbior):
    metadane: dict = field(default_factory=dict)
    nazwy: list = field(default_factory=list)      # nazwy zdefiniowane w skoroszycie
    uklad: str = ""                                # czym jest jeden obiekt

    def __post_init__(self):
        self._grupy = {}

    def dodaj(self, *a, **k):
        self.obiekty.append(ob := Obiekt(*a, **k))
        return ob

    def uwaga(self, ob, status, powod, adres=None):
        """Obniża status obiektu i zapamiętuje powód; wpis do raportu robi zakoncz()."""
        if WAGA[status] > WAGA[ob.status]:
            ob.status = status
        self._grupy.setdefault((status, powod, ob.typ, ob.warstwa), []).append((ob.uchwyt, adres or ob.uchwyt))

    def zakoncz(self):
        for (status, powod, typ, warstwa), adresy in self._grupy.items():
            n = len(adresy)
            (uchwyt, adres), adresy = adresy[0], [a for _, a in adresy]
            lista = ("" if uchwyt == adres else f" [{adres}]") if n == 1 else f" [{n}: {', '.join(adresy[:ILE_ADRESOW])}{' …' if n > ILE_ADRESOW else ''}]"
            self.zglos(status, powod + lista, typ=typ, warstwa=warstwa, uchwyt=uchwyt if n == 1 else "", ile=n)
        self._grupy = {}

    def slownik(self):
        """Bez asdict: głęboka kopia setek tysięcy komórek trwa dłużej niż odczyt pliku."""
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        return {**d, "obiekty": [vars(o) for o in self.obiekty], "problemy": [vars(p) for p in self.problemy]}
