"""Obliczenia pomocnicze: plik JSON -> kontrola danych -> zadania -> wyniki z założeniami, metodą i normą. Schemat pliku: wejscie.py."""
import json
import re
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

from obliczenia import normy, przekroje, ramy, wejscie, zelbet
from obliczenia.wspolne import DOPISEK, BrakDanych, Jednostki
from rdzen import bilans
from rdzen import wynik as rw
from rdzen.model import NIEODCZYTANY, Zbior
from rdzen.narzedzia import BladCzytnika, kopia_robocza, odcisk
from rdzen.zapis import Arkusz

FORMAT = "OBLICZENIA"
FORMATY = {FORMAT: "*.json"}
Z_KODOWANIEM = (FORMAT,)
LICZ = {"przekroj": przekroje.policz, "rama": ramy.policz, "zelbet_zginanie": zelbet.policz}
BIBLIOTEKI = ("sectionproperties", "PyNiteFEA")
_POCZATEK = re.compile(rb'(?:\xef\xbb\xbf)?\s*\{\s*"format"\s*:\s*"' + wejscie.ZNACZNIK.encode() + b'"')


def rozpoznaj(plik):
    """Tylko JSON, którego główne pole „format” to nasz znacznik; plik urwany poznaje, gdy znacznik jest na początku."""
    with open(plik, "rb") as f:
        glowa = f.read(4096)
        if _POCZATEK.match(glowa):
            return FORMAT
        if not re.match(rb"(?:\xef\xbb\xbf)?\s*\{", glowa):
            return None
        tresc = glowa + f.read()
    if wejscie.ZNACZNIK.encode() not in tresc:
        return None
    try:
        d = json.loads(tresc.decode("utf-8-sig", "replace"))
    except (ValueError, RecursionError):
        return None
    return FORMAT if d.get("format") == wejscie.ZNACZNIK else None


@dataclass
class Obliczenia(Zbior):
    wyniki: list = field(default_factory=list)      # liczby policzone przez program, z adresem danych, z których wynikają
    obliczenia: list = field(default_factory=list)  # metoda, norma i założenia każdego zadania
    normy: list = field(default_factory=list)


def _wersja(b):
    try:
        return metadata.version(b)
    except metadata.PackageNotFoundError:
        return "wersja nieznana"


def _liczba(v):
    """Do raportu HTML: 6 cyfr znaczących; pełne wartości są w Excelu i dane.json."""
    return "" if v is None else f"{v:.6g}"


class Wynik(rw.Wynik):
    MODUL = "obliczenia"
    ADRES, GRUPA, MIEJSCE = "Adres w pliku", "Rodzaj zadania", "Zadanie"

    def _policzone(self):
        ile = sum(o["status"] == "policzone" for o in self.dane.obliczenia)
        return f"{ile} z {len(self.dane.obliczenia)}"

    def do_sprawdzenia(self):
        return super().do_sprawdzenia() or bool(self.liczba("nieodczytany", "ostrzeżenie"))

    def wstep(self):
        return [DOPISEK + ".", f"Zadania policzone: {self._policzone()}."]

    def uzupelnienie(self):
        return [f"{p.warstwa}: {p.powod}" for p in self.dane.problemy if any(s in p.powod for s in ("NOŚNOŚĆ PRZEKROCZONA", "RÓWNOWAGA NIESPEŁNIONA", "NIESTATECZNY"))]

    def podsumowanie(self):
        w = super().podsumowanie()
        uzyte = sorted({o["norma"] for o in self.dane.obliczenia if o["norma"]})
        return [("ZASTRZEŻENIE", DOPISEK), ("Zadania policzone", self._policzone()), ("Liczba wyników", len(self.dane.wyniki)),
                ("Normy użyte w obliczeniach", "; ".join(uzyte) or "brak"), ("Stan norm sprawdzono", normy.SPRAWDZONO), *w]

    def arkusze(self):
        d = self.dane
        return [
            Arkusz("Wyniki", ["Zadanie", "Element", "Kombinacja", "Wielkość", "Wartość", "Jednostka", "x od początku pręta", "Opis", "Norma", "Metoda", self.ADRES, "Zastrzeżenie"],
                   ([w["miejsce"], w["element"], w["kombinacja"], w["typ"], w["wartosc"], w["jednostka"], w["x"], w["opis"], w["norma"], w["metoda"], w["uchwyt"], DOPISEK]
                    for w in d.wyniki), [24, 14, 16, 14, 16, 12, 14, 60, 30, 60, 26, 60]),
            Arkusz("Założenia", ["Zadanie", "Rodzaj", "Stan", "Norma", "Metoda", "Założenie", "Zastrzeżenie"],
                   ([o["miejsce"], o["warstwa"], o["status"], o["norma"], o["metoda"], z, DOPISEK] for o in d.obliczenia for z in o["zalozenia"] or [""]), [24, 18, 16, 30, 50, 90, 60]),
            Arkusz("Normy", ["Norma", "Edycja", "Stan", "Źródło", "Sprawdzono"], d.normy, [32, 12, 80, 50, 12]),
            *super().arkusze()]

    def sekcje(self):
        d = self.dane
        s = [(f"{o['miejsce'] or o['uchwyt']}: {o['status']}. {DOPISEK}", ["Element", "Kombinacja", "Wielkość", "Wartość", "Jednostka", "x", "Opis"],
              [[w["element"], w["kombinacja"], w["typ"], _liczba(w["wartosc"]), w["jednostka"], _liczba(w["x"]), w["opis"]] for w in d.wyniki if w["uchwyt_zadania"] == o["uchwyt"]], (3, 5))
             for o in d.obliczenia]
        return s + [("Założenia, metody i normy", ["Zadanie", "Norma", "Metoda", "Założenie"], [[o["miejsce"], o["norma"], o["metoda"], z] for o in d.obliczenia for z in o["zalozenia"]], ()),
                    ("Stan norm", ["Norma", "Edycja", "Stan", "Źródło", "Sprawdzono"], d.normy, ())]

    def w_kopercie(self):
        return {"zastrzeżenie": DOPISEK}


def _zglos_braki(z, ob, braki, baza=""):
    """Każdy brak przy obiekcie, którego dotyczy; gdy tam nie ma obiektu, przy najbliższym nadrzędnym."""
    for adres, opis in braki:
        a = baza + adres or "/"
        while a not in ob:
            a = a.rpartition("/")[0] or "/"
        ob[a].status = NIEODCZYTANY
        z.zglos("nieodczytany", opis, ob[a])


def _zadanie(z, ob, zad, adres, wspolne_bledy, j):
    wpis = {"uchwyt": adres, "typ": "zadanie", "status": "nie policzone", "warstwa": "", "miejsce": "", "norma": "", "metoda": "", "zalozenia": [],
            "zastrzeżenie": DOPISEK}
    z.obliczenia.append(wpis)
    if adres not in ob:  # element listy nie jest obiektem JSON
        _zglos_braki(z, ob, wejscie.bledy(zad, "zadanie", adres))
        return
    o = ob[adres]
    wpis.update(warstwa=o.warstwa, miejsce=o.miejsce)
    braki = wejscie.bledy(zad, "zadanie", adres)
    _zglos_braki(z, ob, braki)
    r = None
    if not braki and not wspolne_bledy:
        try:
            r = LICZ[zad["typ"]](zad, j)
        except BrakDanych as e:
            _zglos_braki(z, ob, e.braki, adres)
        except Exception as e:  # błąd biblioteki nie może zabrać wyników innych zadań
            z.zglos("nieodczytany", f"obliczenie przerwane: {type(e).__name__}: {e}", o)
    if r is None:
        o.status = NIEODCZYTANY
        z.zglos("nieodczytany", "ZADANIA NIE POLICZONO: powody w pozostałych wpisach", o)
        return
    wpis.update(status="policzone", norma=r.norma, metoda=r.metoda, zalozenia=r.zalozenia)
    wsp = {"uchwyt_zadania": adres, "warstwa": o.warstwa, "miejsce": o.miejsce, "status": "policzony", "norma": r.norma, "metoda": r.metoda, "zastrzeżenie": DOPISEK}
    z.wyniki += [{"uchwyt": adres + w.pop("adres"), **w, **wsp} for w in r.wyniki]
    for kat, opis, a in r.uwagi:
        z.zglos(kat, opis, ob[adres + a])
    z.zglos("informacja", f"{len(r.wyniki)} wyników policzył program (nie ma ich w pliku); założenia w arkuszu „Założenia”", o)


def _mieszane(z):
    g = {o["norma"]: normy.generacja(o["norma"]) for o in z.obliczenia if normy.generacja(o["norma"])}
    if len(set(g.values())) > 1:
        z.zglos("niepewny", f"plik miesza Eurokody 1. i 2. edycji ({', '.join(sorted(g))}); PKN zaleca ich nie mieszać", typ="NORMY")
    for n in g:
        z.zglos("ostrzeżenie" if g[n] == 1 else "informacja", f"{n}: {normy.NORMY[n][1]} (sprawdzono {normy.SPRAWDZONO}: {normy.NORMY[n][2]})", typ="NORMY")


def przetworz(plik, postep=lambda t: None, kodowanie=None):
    plik = Path(plik).resolve()
    with kopia_robocza(plik, "obliczenia.json") as (_, kopia, skrot):
        tekst, urwany = wejscie.tekst_pliku(kopia.read_bytes(), kodowanie)
    z = Obliczenia("obliczenia", ", ".join(f"{b} {_wersja(b)}" for b in BIBLIOTEKI), normy=normy.tabela())
    tresc = wejscie.wczytaj(tekst, urwany)
    n_ob, n_pol, _ = wejscie.spis(tekst)
    if tresc is None:
        ob = wejscie.obiekty({})
        z.obiekty = list(ob.values())
        _zglos_braki(z, ob, [("/", f"plik jest urwany: z {n_ob} zaczętych obiektów niczego nie policzono, bo brakująca część mogła zmienić wynik")])
        bilans.zamknij(z, {"obiekty_json": n_ob}, niepelny="urwany przed końcem")
        return Wynik(plik.name, rw.teraz(), skrot, z, FORMAT, odcisk(plik) == skrot)
    if not isinstance(tresc, dict) or tresc.get("format") != wejscie.ZNACZNIK:
        raise BladCzytnika(f"to nie jest plik obliczeń: pole „format” ma mieć wartość „{wejscie.ZNACZNIK}”")
    if tresc.get("wersja_formatu") != wejscie.WERSJA or isinstance(tresc["wersja_formatu"], bool):
        raise BladCzytnika(f"wersja_formatu: jest {tresc.get('wersja_formatu', 'brak')}, ten program czyta wersję {wejscie.WERSJA}")
    ob = wejscie.obiekty(tresc)
    z.obiekty = list(ob.values())
    bledy = wejscie.bledy(tresc, "plik", plytko=True)
    _zglos_braki(z, ob, bledy)
    j = None
    if not bledy:
        j = Jednostki(tresc["jednostki"])
        z.jednostki = {"nazwa": ", ".join(f"{k}: {tresc['jednostki'][k]}" for k in wejscie.JEDNOSTKI), **tresc["jednostki"]}
    zadania = tresc.get("zadania") if isinstance(tresc.get("zadania"), list) else []
    nazwy = set()
    for i, zad in enumerate(zadania):
        postep(f"Zadanie {i + 1} z {len(zadania)}…")
        _zadanie(z, ob, zad, f"/zadania/{i}", bledy, j)
        n = zad.get("nazwa") if isinstance(zad, dict) else None
        if isinstance(n, str) and n in nazwy:
            z.zglos("niepewny", f"nazwa zadania „{n}” powtarza się; rozróżniaj wyniki po adresie", ob[f"/zadania/{i}"])
        nazwy.add(n if isinstance(n, str) else None)
    _mieszane(z)
    pola = sum(len(d) + len(d.powtorzone) for d in _slowniki(tresc))
    bilans.zamknij(z, {"obiekty_json": (n_ob, len(z.obiekty)), "pola_json": (n_pol, pola)})
    return Wynik(plik.name, rw.teraz(), skrot, z, FORMAT, odcisk(plik) == skrot)


def _slowniki(v):
    if isinstance(v, dict):
        yield v
    for x in v.values() if isinstance(v, dict) else v if isinstance(v, list) else ():
        yield from _slowniki(x)


def parametry(a):
    """Brak własnych opcji: wszystkie dane są w pliku."""


def stan():
    return "Obliczenia: " + ", ".join(f"{b} {_wersja(b)}" for b in BIBLIOTEKI)
