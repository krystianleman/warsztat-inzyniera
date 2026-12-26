"""Przebieg modułu kosztorysów: kopia -> czytnik (ATH albo XLSX) -> bilans."""
from pathlib import Path

from kosztorys import arkusz, ath
from rdzen import wynik as rw
from rdzen.bilans import zamknij
from rdzen.model import STRUKTURA
from rdzen.narzedzia import BladCzytnika, kopia_robocza, odcisk
from rdzen.zapis import MAX_HTML, Arkusz, zapisz  # noqa: F401 – silnik.zapisz używają okno i testy

FORMATY = {"ATH": "*.ath", "ATH (ZIP)": "*.ath", "XLSX": "*.xlsx"}
Z_KODOWANIEM = ("ATH", "ATH (ZIP)")
POLA = ("uchwyt", "miejsce", "lp", "podstawa", "opis", "jm", "ilosc", "cena", "wartosc", "wartosc_wyliczona", "status")
KOLUMNY = ["Dział", "Lp.", "Podstawa", "Opis", "J.m.", "Ilość", "Cena jedn.", "Wartość w pliku", "Ilość × cena (wyliczona)", "Status"]


def rozpoznaj(plik):
    return ath.rozpoznaj(plik) or arkusz.rozpoznaj(plik)


class Wynik(rw.Wynik):
    MODUL = "kosztorys"
    GRUPA, MIEJSCE = "Sekcja", "Dział"

    @property
    def ADRES(self):
        return "Wiersz arkusza" if self.format == "XLSX" else "Wiersz pliku"

    def _sumy_arkuszy(self):
        """Osobno dla każdego arkusza: dwa arkusze to często dwie wersje tego samego kosztorysu."""
        ark = {}
        for p in self.dane.pozycje:
            ark.setdefault(p["uchwyt"].rpartition("!")[0], []).append(p["wartosc"])
        return {a: sum(w) if None not in w else None for a, w in ark.items()}

    def wstep(self):
        d = self.dane
        bez = sum(not p["cena"] and not p["wartosc"] for p in d.pozycje)
        w = [f"Pozycji: {len(d.pozycje)}, w tym bez ceny i wartości: {bez}. Działów: {len(d.dzialy)}."]
        if self.format != "XLSX":
            return w + ["Sumy kosztorysu nie podano: format ATH nie ma publicznego opisu, więc nie wiadomo, które pole ją zawiera i jakie narzuty obejmuje."]
        ile = {k: sum(s["wynik"] == k for s in d.sumy) for k in ("zgodna", "niezgodna", "nie sprawdzono")}
        if d.sumy:
            w.append(f"Sumy w pliku: zgodne z pozycjami {ile['zgodna']}, niezgodne {ile['niezgodna']}, niesprawdzone {ile['nie sprawdzono']}.")
        return w

    def podsumowanie(self):
        w = super().podsumowanie()
        dod = [("Pozycje kosztorysu", len(self.dane.pozycje)), ("Działy", len(self.dane.dzialy))]
        if self.format == "XLSX":
            s = self._sumy_arkuszy()
            dod += [("Suma wartości pozycji (policzona z wartości w pliku)" + (f", arkusz „{a}”" if len(s) > 1 else ""),
                     x if x is not None else "nie policzono: nie każda pozycja ma wartość w pliku") for a, x in s.items()]
        return w[:3] + dod + w[3:]

    def _pozycje(self):
        return ([p[k] for k in POLA] for p in self.dane.pozycje)

    def arkusze(self):
        d = self.dane
        a = [Arkusz("Pozycje", [self.ADRES, *KOLUMNY], self._pozycje(), [18, 34, 9, 26, 70, 9, 13, 13, 16, 16, 14]),
             Arkusz("Działy", [self.ADRES, "Numer", "Nazwa", "Poziom", "Wartość w pliku", "Suma pozycji (wyliczona)"],
                    ([x[k] for k in ("uchwyt", "nr", "nazwa", "poziom", "wartosc", "wartosc_wyliczona")] for x in d.dzialy), [18, 10, 70, 9, 18, 18]),
             Arkusz("Sumy", [self.ADRES, "Opis", "W pliku", "Wyliczona", "Wynik", "Dotyczy"],
                    ([x[k] for k in ("uchwyt", "opis", "w_pliku", "wyliczona", "wynik", "dotyczy")] for x in d.sumy), [18, 60, 18, 18, 16, 50])]
        return a + [Arkusz("Wszystkie wiersze", [self.ADRES, "Typ", self.GRUPA, self.MIEJSCE, "Status", "Tekst", "Obiekt nadrzędny", "Właściwości", "Surowe"],
                           ([o.uchwyt, o.typ, o.warstwa, o.miejsce, o.status, o.tekst, o.rodzic, o.wlasciwosci or "", o.surowe or ""]
                            for o in d.obiekty if o.status != STRUKTURA), [18, 18, 22, 34, 14, 70, 18, 60, 50])]

    def sekcje(self):
        d = self.dane
        n = len(d.pozycje)
        s = [("Pozycje" + (f" (pierwsze {MAX_HTML} z {n}; komplet w pliku Excel)" if n > MAX_HTML else ""), [self.ADRES, *KOLUMNY],
              list(self._pozycje())[:MAX_HTML], (6, 7, 8, 9))]
        if d.sumy:
            s.append(("Sumy w pliku", [self.ADRES, "Opis", "W pliku", "Wyliczona", "Wynik", "Dotyczy"],
                      [[x[k] for k in ("uchwyt", "opis", "w_pliku", "wyliczona", "wynik", "dotyczy")] for x in d.sumy], (2, 3)))
        return s


def przetworz(plik, postep=lambda t: None, kodowanie=None):
    """kodowanie: tylko ATH."""
    plik = Path(plik).resolve()
    format = rozpoznaj(plik)
    if format is None:
        raise BladCzytnika("to nie jest kosztorys ATH ani arkusz z tabelą kosztorysu lub przedmiaru")
    if kodowanie and format not in Z_KODOWANIEM:
        raise BladCzytnika("kodowanie można wskazać tylko dla ATH")
    with kopia_robocza(plik, "plik.xlsx" if format == "XLSX" else "plik.ath") as (_, kopia, skrot):
        postep(f"Odczyt {format}…")
        if format == "XLSX":
            (z, spis), niepelny = arkusz.czytaj(kopia), ""
        else:
            z, spis, niepelny = ath.czytaj(kopia, format, kodowanie)
    z.zakoncz()
    zamknij(z, spis, "wiersz", niepelny)
    return Wynik(plik.name, rw.teraz(), skrot, z, format, odcisk(plik) == skrot)


def parametry(a):
    """Moduł nie ma własnych opcji."""
