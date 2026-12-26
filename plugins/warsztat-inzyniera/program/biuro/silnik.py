"""Przebieg modułu biuro: kopia -> czytnik DOCX albo XLSX -> bilans ze spisem z osobnego czytnika XML."""
from pathlib import Path

from biuro import pakiet, skoroszyt, stare, word
from rdzen import wynik as rw
from rdzen.bilans import zamknij
from rdzen.model import STRUKTURA
from rdzen.narzedzia import BladCzytnika, kopia_robocza, odcisk
from rdzen.zapis import Arkusz

FORMATY = {"DOCX": "*.docx *.docm *.dotx", "XLSX": "*.xlsx *.xlsm *.xltx"}


def rozpoznaj(plik):
    """Stare formaty też mają nazwę: przetworz() odmawia ich z radą zamiast „nieznany format”."""
    return pakiet.rozpoznaj(plik) or stare.rozpoznaj(plik)


class Wynik(rw.Wynik):
    MODUL = "biuro"

    @property
    def GRUPA(self):
        return "Arkusz" if self.format == "XLSX" else "Styl"

    @property
    def MIEJSCE(self):
        return "Kolumna" if self.format == "XLSX" else "Część dokumentu"

    def liczba(self, *kat):
        """Każdy wpis może opisywać całą grupę."""
        return sum(p.ile for p in self.dane.problemy if p.kategoria in kat)

    def wstep(self):
        return [f"Układ: {self.dane.uklad}."] if self.dane.uklad else []

    def podsumowanie(self):
        m = self.dane.metadane
        return super().podsumowanie() + [(k, m[k]) for k in sorted(m)]

    def arkusze(self):
        return [Arkusz("Treść", [self.ADRES, "Typ", self.GRUPA, self.MIEJSCE, "Status", "Tekst", "Tekst ze zmianami", "Obiekt nadrzędny", "Właściwości"],
                       ([o.uchwyt, o.typ, o.warstwa, o.miejsce, o.status, o.tekst, o.tekst_surowy, o.rodzic, o.wlasciwosci or ""]
                        for o in self.dane.obiekty if o.status != STRUKTURA), [26, 18, 22, 22, 14, 80, 50, 18, 60])]


def przetworz(plik, postep=lambda t: None):
    plik = Path(plik).resolve()
    f = rozpoznaj(plik)
    if f in stare.RADY:
        raise BladCzytnika(stare.RADY[f])
    if f is None:
        raise BladCzytnika("to nie jest dokument DOCX ani arkusz XLSX")
    with kopia_robocza(plik, "plik.zip") as (_, kopia, skrot), pakiet.Pakiet(kopia) as p:
        postep(f"Odczyt {f}…")
        z, spis, niepelny = (word if f == "DOCX" else skoroszyt).czytaj(p)
    z.zakoncz()
    zamknij(z, spis, niepelny=niepelny)
    return Wynik(plik.name, rw.teraz(), skrot, z, f, odcisk(plik) == skrot)


def parametry(a):
    """Moduł nie ma własnych opcji."""
