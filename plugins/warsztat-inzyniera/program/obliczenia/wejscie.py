"""Plik wejściowy obliczeń: JSON (UTF-8) ze znacznikiem formatu. Nie ma wartości domyślnych: brak pola wstrzymuje zadanie.

{"format": "warsztat-obliczenia", "wersja_formatu": 1,
 "jednostki": {"dlugosc": "m", "przekroj": "mm", "sila": "kN", "naprezenie": "MPa"},   wszystkie cztery wymagane
 "zadania": [ … ]}

dlugosc: współrzędne, położenie obciążeń, przemieszczenia; przekroj: wymiary przekroju (A i I w tej jednostce do potęgi 2 i 4).
Moment ma jednostkę sila·dlugosc, obciążenie ciągłe sila/dlugosc. Pole „opis” (tekst) wolno dodać wszędzie poza
wspolczynniki, gdzie każda nazwa jest przypadkiem obciążenia; każde inne nieznane pole wstrzymuje zadanie, bo mogłoby to być źle zapisane obciążenie. Komplet pól: tabela TYPY niżej.

przekroj        osie: y poziomo w prawo, z pionowo w górę; ksztalt.rodzaj: prostokat, kolo, rura, dwuteownik, ceownik, wielokat
rama            belka lub rama płaska w układzie X (w prawo), Y (w górę); siły ze znakiem, moment dodatni przeciwnie do zegara
zelbet_zginanie przekrój prostokątny pojedynczo zbrojony, jedna warstwa prętów, M_Ed rozciąga stronę ze zbrojeniem
Przykłady: testy/wzorce_obliczenia."""
import json
import math
import re

from rdzen.model import Obiekt
from rdzen.narzedzia import BladCzytnika

ZNACZNIK, WERSJA = "warsztat-obliczenia", 1
JEDNOSTKI = {"dlugosc": {"mm": 1e-3, "cm": 1e-2, "m": 1.0}, "przekroj": {"mm": 1e-3, "cm": 1e-2, "m": 1.0},
             "sila": {"N": 1e-3, "kN": 1.0, "MN": 1e3}, "naprezenie": {"kPa": 1.0, "MPa": 1e3, "GPa": 1e6}}  # na m, kN, kPa

L, D, N0, T, B, PKT = "liczba", "liczba dodatnia", "liczba nieujemna", "tekst", "true/false", "lista punktów [y, z]"
CALK = "liczba całkowita dodatnia"


class W(tuple):
    """Wybór z podanych wartości."""


class Lista(str):
    """Niepusta lista obiektów podanego typu."""


class Ob(str):
    """Obiekt podanego typu."""


TYPY = {
    "plik": {"format": T, "wersja_formatu": L, "jednostki": Ob("jednostki"), "zadania": Lista("zadanie")},
    "jednostki": {k: W(v) for k, v in JEDNOSTKI.items()},
    "zadanie:przekroj": {"nazwa": T, "ksztalt": Ob("ksztalt")},
    "ksztalt:prostokat": {"b": D, "h": D},
    "ksztalt:kolo": {"d": D},
    "ksztalt:rura": {"d": D, "t": D},
    "ksztalt:dwuteownik": {"h": D, "b": D, "tw": D, "tf": D, "r": N0},
    "ksztalt:ceownik": {"h": D, "b": D, "tw": D, "tf": D, "r": N0},
    "ksztalt:wielokat": {"punkty": PKT, "otwory": "lista otworów (może być pusta)"},
    "zadanie:rama": {"nazwa": T, "norma": W(("PN-EN 1990:2004", "PN-EN 1990:2025-10", "brak")), "materialy": Lista("material"),
                     "przekroje": Lista("przekroj_preta"), "wezly": Lista("wezel"), "podpory": Lista("podpora"), "prety": Lista("pret"),
                     "przypadki": Lista("przypadek"), "obciazenia": Lista("obciazenie"), "kombinacje": Lista("kombinacja")},
    "material": {"nazwa": T, "E": D},
    "przekroj_preta": {"nazwa": T, "A": D, "I": D},
    "wezel": {"nazwa": T, "x": L, "y": L},
    "podpora": {"wezel": T, "ux": B, "uy": B, "fi": B},
    "pret": {"nazwa": T, "od": T, "do": T, "material": T, "przekroj": T, "polaczenie_od": W(("sztywne", "przegub")), "polaczenie_do": W(("sztywne", "przegub"))},
    "przypadek": {"nazwa": T},
    "obciazenie:ciagle": {"przypadek": T, "pret": T, "kierunek": W("XY"), "q1": L, "q2": L, "x1": N0, "x2": D},
    "obciazenie:skupione": {"przypadek": T, "pret": T, "kierunek": W("XY"), "P": L, "x": N0},
    "obciazenie:wezlowe": {"przypadek": T, "wezel": T, "kierunek": W("XYM"), "P": L},
    "kombinacja": {"nazwa": T, "stan": W(("SGN", "SGU", "inna")), "wspolczynniki": Ob("wspolczynniki")},
    "zadanie:zelbet_zginanie": {"nazwa": T, "norma": W(("PN-EN 1992-1-1:2008",)), "b": D, "h": D, "klasa_betonu": T, "alfa_cc": D, "gamma_C": D,
                                "gamma_S": D, "fyk": D, "Es": D, "otulina": D, "strzemie": N0, "prety": Ob("prety_zbrojenia"), "M_Ed": N0, "kombinacja": T},
    "prety_zbrojenia": {"liczba": CALK, "srednica": D},
}
ROZROZNIA = {"zadanie": "typ", "ksztalt": "rodzaj", "obciazenie": "rodzaj"}


class Slownik(dict):
    """Obiekt JSON, który pamięta powtórzone klucze (zwykły odczyt zostawiłby po cichu ostatni)."""
    powtorzone = ()


def _slownik(pary):
    s = Slownik(pary)
    if len(s) != len(pary):
        klucze = [k for k, _ in pary]
        s.powtorzone = [k for i, k in enumerate(klucze) if k in klucze[:i]]
    return s


def _stala(x):
    raise BladCzytnika(f"plik zawiera wartość {x}, której JSON nie dopuszcza")


def tekst_pliku(surowe, kodowanie=None):
    """Zwraca (tekst, czy urwany w środku znaku)."""
    try:
        return surowe.decode(kodowanie or "utf-8-sig"), False
    except LookupError as e:
        raise BladCzytnika(f"nieznane kodowanie: {kodowanie}") from e
    except UnicodeDecodeError as e:
        if e.reason == "unexpected end of data":
            return surowe[:e.start].decode("utf-8-sig"), True
        raise BladCzytnika(f"plik nie jest w kodowaniu {kodowanie or 'UTF-8'} (bajt {e.start}); popraw plik albo wskaż --kodowanie") from e


def spis(tekst):
    """Spis z surowego tekstu, bez parsera JSON: (obiekty, pola, czy zostały niezamknięte nawiasy)."""
    t = re.sub(r'"(?:[^"\\]|\\.)*"?', "", tekst, flags=re.S)
    return t.count("{"), t.count(":"), t.count("{") + t.count("[") > t.count("}") + t.count("]")


def wczytaj(tekst, urwany=False):
    """Zwraca treść albo None, gdy plik urywa się przed końcem. Błąd składni w środku to BladCzytnika."""
    try:
        return json.loads(tekst, object_pairs_hook=_slownik, parse_constant=_stala)
    except json.JSONDecodeError as e:
        reszta = tekst[e.pos:].strip()
        if urwany or spis(tekst)[2] and (e.msg.startswith("Unterminated string") or len(reszta) < 8 and not re.search(r"[{}\[\]:,\"]", reszta)):
            return None
        raise BladCzytnika(f"błąd składni JSON w wierszu {e.lineno}, kolumnie {e.colno}: {e.msg}") from e
    except ValueError as e:  # Python odmawia liczb całkowitych powyżej 4300 cyfr
        raise BladCzytnika("plik zawiera liczbę o tysiącach cyfr: nie da się jej odczytać") from e
    except RecursionError as e:
        raise BladCzytnika("zbyt głęboko zagnieżdżony JSON") from e


def obiekty(tresc):
    """Każdy obiekt JSON jako Obiekt; adres to wskaźnik JSON, np. /zadania/0/prety/2. Zwraca {adres: Obiekt}, w kolejności pliku."""
    wynik = {}

    def idz(v, adres, nazwa, rodzic, grupa, miejsce):
        if isinstance(v, dict):
            if nazwa == "zadania":
                grupa, miejsce = str(v.get("typ", "")), str(v.get("nazwa", ""))
            proste = {k: x for k, x in v.items() if not _zlozone(x)}
            n = v.get("nazwa")
            wynik[adres] = Obiekt(adres, nazwa, grupa, miejsce, tekst=n if isinstance(n, str) else None, wlasciwosci=proste, rodzic=rodzic)
            for k, x in v.items():
                idz(x, f"{'' if adres == '/' else adres}/" + k.replace("~", "~0").replace("/", "~1"), k, adres, grupa, miejsce)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                idz(x, f"{adres}/{i}", nazwa, rodzic, grupa, miejsce)
    idz(tresc, "/", "plik", "", "", "")
    return wynik


def _zlozone(v):
    return isinstance(v, dict) or isinstance(v, list) and any(_zlozone(x) for x in v)


def jest_liczba(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e300 and math.isfinite(v)


def _punkty(v):
    return isinstance(v, list) and len(v) >= 3 and all(isinstance(p, list) and len(p) == 2 and all(map(jest_liczba, p)) for p in v)


PROSTE = {L: jest_liczba, D: lambda v: jest_liczba(v) and v > 0, N0: lambda v: jest_liczba(v) and v >= 0, T: lambda v: isinstance(v, str) and bool(v.strip()),
          B: lambda v: isinstance(v, bool), CALK: lambda v: jest_liczba(v) and v > 0 and v == int(v), PKT: _punkty,
          TYPY["ksztalt:wielokat"]["otwory"]: lambda v: isinstance(v, list) and all(map(_punkty, v))}


def bledy(v, typ, adres="/", plytko=False):
    """Lista (adres obiektu, opis) wszystkich braków naraz. plytko: bez wchodzenia w zadania."""
    if not isinstance(v, dict):
        return [(adres, f"w miejscu „{typ}” nie ma obiektu JSON")]
    w = [(adres, f"pole „{k}” podano więcej niż raz: nie wiadomo, która wartość obowiązuje") for k in getattr(v, "powtorzone", ())]
    if typ == "wspolczynniki":
        return w + [(adres, f"współczynnik „{k}”: wymagana liczba, jest {x!r}") for k, x in v.items() if not jest_liczba(x)]
    klucz = ROZROZNIA.get(typ)
    if klucz:
        warianty = [t.split(":")[1] for t in TYPY if t.startswith(typ + ":")]
        if v.get(klucz) not in warianty:
            return w + [(adres, f"pole „{klucz}”: {'brak' if klucz not in v else repr(v[klucz])}; dozwolone: {', '.join(warianty)}")]
        typ = f"{typ}:{v[klucz]}"
    pola = TYPY[typ]
    w += [(adres, f"nieznane pole „{k}”: program go nie uwzględni, więc nie liczy") for k in v if k not in pola and k not in (klucz, "opis")]
    if "opis" in v and not isinstance(v["opis"], str):
        w.append((adres, "pole „opis” ma być tekstem: danych z niego program nie uwzględni"))
    for k, wym in pola.items():
        a = f"{'' if adres == '/' else adres}/{k}"
        if k not in v:
            w.append((adres, f"brak pola „{k}” (wymagane: {', '.join(wym) if isinstance(wym, W) else str(wym)})"))
        elif isinstance(wym, Lista):
            if not isinstance(v[k], list) or not v[k]:
                w.append((adres, f"pole „{k}” ma być niepustą listą"))
            elif not (plytko and k == "zadania"):
                for i, x in enumerate(v[k]):
                    w += bledy(x, str(wym), f"{a}/{i}")
        elif isinstance(wym, Ob):
            w += bledy(v[k], str(wym), a)
        elif isinstance(wym, W):
            if v[k] not in wym:
                w.append((adres, f"pole „{k}”: jest {v[k]!r}, dozwolone: {', '.join(wym)}"))
        elif not PROSTE[wym](v[k]):
            w.append((adres, f"pole „{k}”: wymagana {wym}, jest {v[k]!r}" if wym not in (T, B) else f"pole „{k}”: wymagane {wym}, jest {v[k]!r}"))
    return w
