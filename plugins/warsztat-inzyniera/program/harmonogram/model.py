"""Model harmonogramu i sieć do kontroli CPM."""
import datetime as dt
import re
from dataclasses import dataclass, field

from rdzen.model import NIEPEWNY, ODCZYTANY, Obiekt, Zbior


@dataclass
class Pozycja(Obiekt):
    """`wlasciwosci` to pola wprost z pliku, `plan` to te same dane w jednakowym układzie dla każdego formatu."""
    plan: dict = field(default_factory=dict)


@dataclass
class Harmonogram(Zbior):
    kodowanie: str = ""
    naglowek: list = field(default_factory=list)  # pola wiersza ERMHDR (tylko XER)
    sciezka: dict = field(default_factory=dict)   # ścieżka krytyczna według pliku
    cpm: dict = field(default_factory=dict)       # wynik kontroli, wartości policzone przez program

    def zbiorczo(self, kategoria, powod, obiekty):
        """Jeden wpis o wielu obiektach; adresy pierwszych podaje w treści."""
        if obiekty:
            lista = ", ".join(o.uchwyt for o in obiekty[:5]) + ("…" if len(obiekty) > 5 else "")
            self.zglos(kategoria, f"{powod} ({lista})", typ=obiekty[0].typ, ile=len(obiekty))


# --- sieć do CPM; czasy w sekundach pracy ---
@dataclass
class Zadanie:
    ob: Pozycja
    czas: int
    kal: object
    projekt: str
    pozostalo: int = 0
    start_rz: dt.datetime | None = None
    koniec_rz: dt.datetime | None = None
    ograniczenia: list = field(default_factory=list)  # (kod, data); kody opisuje cpm.py
    start_na_poczatku_dnia: bool = False              # kamień milowy rozpoczęcia


@dataclass
class Lacze:
    ob: Pozycja
    pred: str
    nast: str
    typ: str       # FS, SS, FF, SF
    zwloka: int
    kal: object    # kalendarz, w którym liczy się zwłokę


@dataclass
class Projekt:
    start: dt.datetime
    koniec: dt.datetime | None = None   # wymagany koniec
    od_daty_stanu: bool = False         # P6: pozostała część zadania liczona od daty stanu
    honoruj: bool = False               # MS Project: ograniczenie „nie później niż” silniejsze od powiązań
    prog: int | None = None             # zapas, do którego zadanie jest krytyczne; None = nie podano
    najdluzsza: bool = False            # P6: krytyczne = najdłuższa ścieżka
    zapas: str = "koniec"               # start | koniec | mniejszy


@dataclass
class Siec:
    projekty: dict = field(default_factory=dict)
    zadania: dict = field(default_factory=dict)
    lacza: list = field(default_factory=list)
    pominiete: list = field(default_factory=list)  # czego kontrola nie uwzględnia
    przeszkoda: str = ""                           # dlaczego kontroli nie da się zrobić


def data(s):
    """Data z pliku albo None, gdy zapis jest pusty; ValueError, gdy nieczytelny."""
    s = (s or "").strip()
    if not s:
        return None
    if not re.fullmatch(r"\d{4}-\d\d-\d\d([ T]\d\d:\d\d(:\d\d(\.\d+)?)?)?", s):
        raise ValueError(s)
    return dt.datetime.fromisoformat(s)


def liczba(s):
    """Liczba z pliku; ValueError także dla zapisu, który nie mieści się w zakresie (np. 1e400)."""
    if not re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", s) or abs(float(s)) > 1e15:
        raise ValueError(s)
    return float(s)


def napis(x):
    """Liczba bez zbędnych zer; samo :g ucina do 6 cyfr."""
    return f"{x:.12g}"


def godziny(sekundy):
    return None if sekundy is None else round(sekundy / 3600, 4)


class Czytnik:
    """Wspólna część czytników: h = to, co odczytano, s = sieć do kontroli CPM."""
    def __init__(self, h):
        self.h, self.s = h, Siec()

    def niepewny(self, o, powod):
        if o.status == ODCZYTANY:
            o.status = NIEPEWNY
        self.h.zglos("niepewny", powod, o)

    def pomin(self, o, powod):
        """Element, którego kontrola CPM nie uwzględnia."""
        self.s.pominiete.append(f"{o.uchwyt}: {powod}")
        self.h.zglos("niepewny", f"kontrola CPM nie uwzględnia: {powod}", o)

    def sprzecznosci(self, o, zakonczone, rozpoczete):
        """Zapis w pliku, który sam sobie przeczy; rozpoczete: True, False albo None (plik tego nie rozstrzyga)."""
        p = o.plan
        for x, opis in (("czas_trwania", "czas trwania"), ("pozostalo", "pozostały czas")):
            if p.get(x) and p[x]["godziny"] < 0:
                self.niepewny(o, f"ujemny {opis}: {napis(p[x]['godziny'])} h")
        if p.get("postep_%") is not None and not 0 <= p["postep_%"] <= 100:
            self.niepewny(o, f"postęp poza zakresem 0–100%: {napis(p['postep_%'])}")
        if rozpoczete and not (p.get("rzeczywisty_start") or p.get("rzeczywisty_koniec")):
            self.niepewny(o, "zadanie rozpoczęte bez daty rzeczywistego startu")
        if rozpoczete is False and p.get("rzeczywisty_start"):
            self.niepewny(o, "jest data rzeczywistego startu, a zadanie nie jest rozpoczęte")
        for x in ("planowany", "rzeczywisty", "wczesny", "pozny"):
            a, b = p.get(x + "_start"), p.get(x + "_koniec")
            if a and b and a > b:
                self.niepewny(o, f"sprzeczne daty: {x}_start {a} jest po {x}_koniec {b}")
        if zakonczone and not p.get("rzeczywisty_koniec"):
            self.niepewny(o, "zadanie zakończone bez daty rzeczywistego końca")
        if p.get("rzeczywisty_koniec") and not zakonczone:
            self.niepewny(o, "jest data rzeczywistego końca, a zadanie nie jest zakończone")
        if p.get("rzeczywisty_koniec") and not p.get("rzeczywisty_start"):
            self.niepewny(o, "jest data rzeczywistego końca bez daty rozpoczęcia")
