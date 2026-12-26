"""Wynik odczytu jednego pliku: wspólna koperta dane.json, wnioski i miejsca, które moduł uzupełnia."""
import datetime
from dataclasses import dataclass

from rdzen import PROGRAM, SCHEMAT, WERSJA
from rdzen.model import STRUKTURA, Zbior
from rdzen.zapis import Arkusz


def teraz():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Wynik:
    nazwa: str
    data: str
    sha256: str
    dane: Zbior
    format: str = ""
    oryginal_nietkniety: bool = True
    folder: str = ""

    MODUL = ""                # nazwa pakietu modułu, np. „cad”
    ADRES = "Adres"           # czym jest Obiekt.uchwyt, np. „GUID”
    GRUPA = "Grupa"           # czym jest Obiekt.warstwa, np. „Klasa”
    MIEJSCE = "Miejsce"       # czym jest Obiekt.miejsce, np. „Kondygnacja”

    # --- do uzupełnienia w module ---
    def wstep(self):
        """Wnioski przed bilansem."""
        return []

    def uzupelnienie(self):
        """Wnioski po liczbach."""
        return []

    def podsumowanie(self):
        return [("Format", self.format), ("Czytnik", f"{self.dane.czytnik} {self.dane.wersja_czytnika}".strip()),
                ("Jednostki", self.dane.jednostki.get("nazwa") or "nie podano"), ("Obiekty w wyniku", self.dane.bilans.get("w_wyniku")),
                ("Statusy obiektów", ", ".join(f"{k}: {v}" for k, v in self.dane.bilans.get("wg_statusu", {}).items())), ("Odcisk pliku (SHA-256)", self.sha256)]

    def arkusze(self):
        """Arkusze Excela po Podsumowaniu i Raporcie; moduł zwykle daje własne, bardziej czytelne."""
        return [Arkusz("Obiekty", [self.ADRES, "Typ", self.GRUPA, self.MIEJSCE, "Status", "Tekst", "Obiekt nadrzędny", "Właściwości", "Geometria"],
                       ([o.uchwyt, o.typ, o.warstwa, o.miejsce, o.status, o.tekst, o.rodzic, o.wlasciwosci or "", o.geometria or ""]
                        for o in self.dane.obiekty if o.status != STRUKTURA), [26, 20, 24, 24, 14, 60, 26, 60, 48])]

    def sekcje(self):
        """Dodatkowe tabele raportu HTML: (tytuł, kolumny, wiersze, numery kolumn z liczbami)."""
        return []

    def w_kopercie(self):
        """Dodatkowe pola na najwyższym poziomie dane.json."""
        return {}

    def poza_wynikiem(self, p):
        """Wpis, który nie dotyczy samego wyniku (np. uwaga czytnika porównawczego)."""
        return False

    def do_sprawdzenia(self):
        return bool(self.liczba("niepewny", "różnica", "częściowy"))
    # --------------------------------

    def liczba(self, *kat):
        """Liczba wpisów, a dla nieodczytanych liczba pozycji: jeden wpis może opisywać całą grupę (ile)."""
        return sum(p.ile if p.kategoria == "nieodczytany" else 1 for p in self.dane.problemy if p.kategoria in kat and not self.poza_wynikiem(p))

    def wnioski(self):
        w = list(self.wstep())
        if self.dane.bilans.get("niepełny_plik"):
            w.append(f"PLIK JEST NIEPEŁNY ({self.dane.bilans['niepełny_plik']}): wyniku nie wolno traktować jako całego dokumentu.")
        else:
            w.append("Bilans się zgadza: każdy znaleziony obiekt jest odczytany albo opisany niżej." if self.dane.bilans.get("zgodny")
                     else "BILANS SIĘ NIE ZGADZA: wyniku nie wolno traktować jako pełnego.")
        w.append(f"Pozycji nieodczytanych: {self.liczba('nieodczytany')}. Niepewnych: {self.liczba('niepewny')}. "
                 f"Odczytanych częściowo: {self.liczba('częściowy')}.")
        ost = [p for p in self.dane.problemy if p.kategoria == "ostrzeżenie" and not any(p.powod in x for x in w)]
        w += [f"UWAGA: {p.powod}" for p in ost[:5]] + ([f"UWAGA: ostrzeżeń jest więcej: {len(ost) - 5}; wszystkie w liście „raport”"] if len(ost) > 5 else [])
        w += self.uzupelnienie()
        if not self.oryginal_nietkniety:
            w.append("UWAGA: oryginalny plik zmienił się w trakcie pracy. Program go nie zapisuje, więc zmienił go inny program.")
        return w

    def slownik(self):
        return {"program": f"{PROGRAM} {WERSJA}", "schemat": SCHEMAT, "modul": self.MODUL, "format": self.format,
                "plik": self.nazwa, "data": self.data, "sha256": self.sha256,
                "pola": {"uchwyt": self.ADRES, "warstwa": self.GRUPA, "miejsce": self.MIEJSCE},
                "oryginał_nietknięty": self.oryginal_nietkniety, **self.w_kopercie(), "wnioski": self.wnioski(),
                "dane": self.dane.slownik()}
