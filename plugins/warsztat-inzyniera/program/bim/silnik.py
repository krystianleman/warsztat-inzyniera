"""Cały przebieg BIM: kopia -> spis z tekstu STEP -> ifcopenshell -> bilans -> (na życzenie) ilości z geometrii i kontrola IDS."""
import re
from dataclasses import dataclass, field
from pathlib import Path

import ifcopenshell

from bim import geometria, kontrola_ids, surowy
from bim.odczyt import PLIK, Odczyt, bilans_spisy
from rdzen import bilans
from rdzen import wynik as rw
from rdzen.model import NIEPEWNY
from rdzen.narzedzia import BladCzytnika, kopia_robocza, odcisk
from rdzen.zapis import Arkusz

FORMATY = {"IFC": "*.ifc", "ifcZIP": "*.ifczip"}
rozpoznaj = surowy.rozpoznaj


@dataclass
class Wynik(rw.Wynik):
    ids: dict = field(default_factory=dict)  # opis pliku IDS; wyniki są w dane.ids
    z_bryly: bool = False                    # odczyt z opcją --licz-ilosci

    MODUL = "bim"
    ADRES, GRUPA, MIEJSCE = "GUID", "Typ elementu", "Kondygnacja"

    def _bez_ilosci(self):
        w = [o.ma_ilosci for o in self.dane.obiekty if o.ma_ilosci is not None]
        return w.count(False), len(w)

    def do_sprawdzenia(self):
        return super().do_sprawdzenia() or bool(self._bez_ilosci()[0]) or any(w["status"] in (kontrola_ids.NIE, kontrola_ids.NIEPEWNE) for w in self.dane.ids_wymagania)

    def uzupelnienie(self):
        z, w = self.dane, []
        n, m = self._bez_ilosci()
        if n:
            p = len({i["rekord"] for i in z.ilosci if i["zrodlo"] != PLIK})
            w.append(f"Elementów i pomieszczeń bez ilości w pliku: {n} z {m}. " + (f"Dla {p} z nich ilości policzono z geometrii; są tak oznaczone i nie pochodzą z pliku." if p
                     else "Z geometrii nie dało się ich policzyć." if self.z_bryly else
                     "Program ich nie policzył, ale potrafi: przeczytaj model ponownie z opcją --licz-ilosci (objętość całej bryły bez otworów, ze wszystkimi warstwami)."))
        if "LENGTHUNIT" not in z.jednostki:
            w.append("Plik nie podaje jednostki długości. Ustal ją, zanim użyjesz wymiarów.")
        if self.ids:
            s = [x["status"] for x in z.ids_wymagania]
            w.append(f"Kontrola IDS „{self.ids['plik']}”: wymagań {len(s)}, " + ", ".join(f"{k}: {s.count(k)}" for k in (
                kontrola_ids.SPELNIA, kontrola_ids.NIE, kontrola_ids.NIE_DOTYCZY, kontrola_ids.NIEPEWNE)) + ".")
        return w

    def podsumowanie(self):
        z = self.dane
        n, m = self._bez_ilosci()
        ids = [("Plik IDS", f"{self.ids['plik']} ({self.ids['tytul']}), SHA-256 {self.ids['sha256']}"), ("Kontroler IDS", self.ids["kontroler"])] if self.ids else []
        return [("Schemat IFC", z.schemat_ifc), ("Program, który zapisał plik", z.program_zrodlowy or "nie podano"), ("Data zapisu według pliku", z.data_zapisu or "nie podano"), *super().podsumowanie(),
                ("Rekordy: w pliku / odczytane lub opisane", "{w_źródle} / {w_wyniku}".format(**z.bilans["rekordy"])),
                ("Kondygnacje", len(z.kondygnacje)), ("Elementy z ilościami w pliku", f"{m - n} z {m}"), *ids]

    def arkusze(self):
        z = self.dane

        def material(m):
            return " ".join(str(x) for x in (m["material"] or "(bez materiału)", m.get("grubosc"), m.get("jednostka") if m.get("grubosc") is not None else None, m.get("profil")) if x is not None)
        ark = [Arkusz("Obiekty", ["GUID", "Klasa IFC", "Nazwa", "Typ elementu", "Kondygnacja", "Kondygnacja z", "Struktura", "Materiały", "Status", "Obiekt nadrzędny", "Klasyfikacje", "Właściwości", "Rekord"],
                      ([o.uchwyt, o.typ, o.tekst, o.warstwa, o.miejsce, o.miejsce_z, " / ".join(o.struktura), "; ".join(map(material, o.materialy)), o.status, o.rodzic,
                        "; ".join(f"{k['system']}: {k['kod'] or ''} {k['nazwa'] or ''}".strip() for k in o.klasyfikacje), o.wlasciwosci or "", o.rekord] for o in z.obiekty),
                      [26, 24, 34, 28, 20, 16, 44, 40, 13, 26, 30, 60, 9]),
               self._tabela("Ilości", z.ilosci, [("uchwyt", "GUID", 26), ("typ", "Klasa IFC", 22), ("tekst", "Nazwa", 30), ("warstwa", "Typ elementu", 28), ("miejsce", "Kondygnacja", 20),
                                                ("zestaw", "Zestaw", 28), ("nazwa", "Ilość", 24), ("wartosc", "Wartość", 14), ("jednostka", "Jednostka", 11), ("zrodlo", "Źródło", 22), ("metoda", "Metoda", 30), ("opis", "Opis", 30), ("rekord", "Rekord", 9)]),
               self._tabela("Właściwości", z.wlasciwosci, [("uchwyt", "GUID", 26), ("typ", "Klasa IFC", 22), ("miejsce", "Kondygnacja", 20), ("zestaw", "Zestaw", 28), ("nazwa", "Właściwość", 28),
                                                          ("wartosc", "Wartość", 40), ("jednostka", "Jednostka", 12), ("typ_wartosci", "Typ danych", 24), ("opis", "Opis", 30), ("rekord", "Rekord", 9)]),
               self._tabela("Kondygnacje", z.kondygnacje, [("uchwyt", "GUID", 26), ("nazwa", "Kondygnacja", 30), ("rzedna", "Rzędna", 12), ("jednostka", "Jednostka", 11), ("elementy", "Elementy", 10)])]
        if self.ids:
            ark += [self._tabela("IDS wymagania", z.ids_wymagania, [("specyfikacja", "Specyfikacja", 40), ("wymaganie", "Wymaganie", 60), ("status", "Wynik", 13), (kontrola_ids.SPELNIA, "Spełnia", 10),
                                                                   (kontrola_ids.NIE, "Nie spełnia", 11), (kontrola_ids.NIE_DOTYCZY, "Nie dotyczy", 11), (kontrola_ids.NIEPEWNE, "Niepewne", 10), ("powod", "Uwagi", 50)]),
                    self._tabela("IDS elementy", z.ids, [("specyfikacja", "Specyfikacja", 36), ("wymaganie", "Wymaganie", 56), ("uchwyt", "GUID", 26), ("typ", "Klasa IFC", 22), ("tekst", "Nazwa", 30),
                                                        ("miejsce", "Kondygnacja", 20), ("status", "Wynik", 13), ("powod", "Powód", 60)])]
        return ark + [self._tabela("Spis rekordów", z.rekordy, [("klasa", "Klasa IFC", 40), ("w_pliku", "W pliku", 10), ("odczytane", "Odczytane", 11)])]

    @staticmethod
    def _tabela(nazwa, wiersze, pola):
        return Arkusz(nazwa, [p[1] for p in pola], ([w[p[0]] for p in pola] for w in wiersze), [p[2] for p in pola])

    def sekcje(self):
        z = self.dane
        s = [("Kondygnacje", ["Kondygnacja", "Rzędna", "Jednostka", "Elementy"], [[k["nazwa"], k["rzedna"], k["jednostka"], k["elementy"]] for k in z.kondygnacje], (1, 3))]
        if self.ids:
            pola = (kontrola_ids.SPELNIA, kontrola_ids.NIE, kontrola_ids.NIE_DOTYCZY, kontrola_ids.NIEPEWNE)
            s.append(("Kontrola IDS według wymagań", ["Specyfikacja", "Wymaganie", "Wynik", "Spełnia", "Nie spełnia", "Nie dotyczy", "Niepewne", "Powód"],
                      [[w["specyfikacja"], w["wymaganie"], w["status"], *(w[p] for p in pola), w["powod"]] for w in z.ids_wymagania], (3, 4, 5, 6)))
            zle = [w for w in z.ids if w["status"] == kontrola_ids.NIE]
            s.append((f"Elementy niespełniające wymagań IDS ({min(len(zle), 500)} z {len(zle)}; wszystkie w Excelu)", ["Wymaganie", "GUID", "Klasa IFC", "Nazwa", "Kondygnacja", "Powód"],
                      [[w["wymaganie"], w["uchwyt"], w["typ"], w["tekst"], w["miejsce"], w["powod"]] for w in zle[:500]], ()))
        return s

    def w_kopercie(self):
        return {"ids": self.ids or None}


def _gdzie(spis):
    """Zapis, na którym zatrzymał się czytnik; sam wyjątek odsyła tylko do dziennika."""
    m = re.search(r"token (.*) at offset (\d+)", ifcopenshell.get_log())
    if not m:
        return ""
    r = spis.w_miejscu(int(m[2]))
    return f"niepoprawny zapis „{m[1]}” w wierszu {spis.wiersz(int(m[2]))}" + (f", rekord #{r.nr} {r.klasa}" if r else "")


def _otworz(kopia, spis):
    """(model, dziennik czytnika). Dziennik jest wspólny dla procesu, więc najpierw go opróżniam."""
    ifcopenshell.get_log()
    try:
        m = ifcopenshell.open(str(kopia), ".ifc")
    except ifcopenshell.SchemaError as e:
        s = [x for x in ifcopenshell.ifcopenshell_wrapper.schema_names() if x.startswith("IFC")]
        raise BladCzytnika(f"schemat {surowy.SCHEMAT.search(spis.dane)[1].decode()} nie jest obsługiwany; program czyta: {', '.join(s)}") from e
    except Exception as e:
        raise BladCzytnika(f"nie udało się odczytać IFC: {_gdzie(spis) or 'błąd składni w pliku'} ({e})") from e
    return m, ifcopenshell.get_log()


def przetworz(plik, postep=lambda t: None, kodowanie=None, ids=None, licz_ilosci=False):
    """ids: plik wymagań .ids; licz_ilosci: policz z brył ilości, których w pliku nie ma."""
    plik = Path(plik).resolve()
    format = rozpoznaj(plik)
    if format == "ifcXML":
        raise BladCzytnika("ifcXML nie jest obsługiwany (ifcopenshell go nie czyta). Zapisz model jako IFC w postaci STEP (.ifc)")
    if format is None:
        raise BladCzytnika("to nie jest plik IFC")
    if ids:
        kontrola_ids.wczytaj(ids)  # błąd w IDS ma wyjść przed długim odczytem
    with kopia_robocza(plik, "model.dat") as (kat, kopia, skrot):
        if format == "ifcZIP":
            surowy.rozpakuj(kopia, kat / "model.ifc")
            kopia = kat / "model.ifc"
        postep("Spis rekordów IFC…")
        dane, uwagi = surowy.znaki(kopia, kodowanie)
        spis = surowy.Spis(dane)
        postep("Odczyt IFC…")
        model, dziennik = _otworz(kopia, spis)
        od = Odczyt(model, spis, dziennik)
        z = od.z
        z.program_zrodlowy = model.header.file_name.originating_system or ""
        z.data_zapisu = model.header.file_name.time_stamp or ""
        for kat_, powod in uwagi:
            z.zglos(kat_, powod, typ="PLIK")
        for o in z.obiekty:
            if "\ufffd" in f"{o.tekst}{o.wlasciwosci}{o.warstwa}{o.miejsce}{o.materialy}":
                od.zmien(o, NIEPEWNY)
                z.zglos("niepewny", "tekst zawiera znaki, których nie udało się odczytać", o)
        niepelny = ""
        for a, b in spis.szkody:
            niepelny = "uszkodzona struktura w środku"
            z.zglos("nieodczytany", f"uszkodzony fragment pliku ({b - a} bajtów): {spis.dane[a:a + 80].decode('ascii', 'replace')!r}", typ="PLIK", uchwyt=f"wiersz {spis.wiersz(a)}")
        if not spis.zakonczony:
            niepelny = "urwany, brak znacznika końca"
            z.zglos("nieodczytany", "plik jest urwany (brak END-ISO-10303-21): dalszej części modelu nie ma w pliku", typ="PLIK")
        bilans.zamknij(z, bilans_spisy(od), "GUID", niepelny)
        if licz_ilosci:
            geometria.policz(od, postep)
        opis_ids = kontrola_ids.sprawdz(od, ids, postep) if ids else {}
    return Wynik(plik.name, rw.teraz(), skrot, z, format, odcisk(plik) == skrot, ids=opis_ids, z_bryly=licz_ilosci)


def parametry(a):
    a.add_argument("--ids", metavar="PLIK", help="IFC: sprawdź model według wymagań IDS (.ids)")
    a.add_argument("--licz-ilosci", dest="licz_ilosci", action="store_true",
                   help="IFC: policz z geometrii ilości, których nie ma w pliku; zostaną oznaczone jako policzone")
