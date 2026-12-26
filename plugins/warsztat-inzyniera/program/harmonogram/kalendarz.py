"""Czas pracy: dodawanie, odejmowanie i liczenie sekund roboczych w kalendarzu."""
import datetime as dt
from dataclasses import dataclass, field

DOBA = 86400
DNI = ("pn", "wt", "śr", "cz", "pt", "so", "nd")
MAX_DNI = 36600  # 100 lat; dalej kalendarz uznajemy za pozbawiony czasu pracy


class BladKalendarza(Exception):
    pass


@dataclass
class Kalendarz:
    nazwa: str
    dni: dict = field(default_factory=dict)       # 0 = poniedziałek -> [(od, do)] w sekundach doby
    wyjatki: dict = field(default_factory=dict)   # data -> okresy; pusta lista = wolne
    tygodnie: list = field(default_factory=list)  # (od, do, dni) – inny tydzień pracy w zakresie dat
    blad: str = ""                                # powód, dla którego nie wolno nim liczyć
    _sumy: dict = field(default_factory=dict, repr=False, compare=False)

    def okresy(self, d):
        if d in self.wyjatki:
            return self.wyjatki[d]
        for od, do, dni in self.tygodnie:
            if od <= d <= do and d.weekday() in dni:
                return dni[d.weekday()]
        return self.dni.get(d.weekday(), [])

    def _dni(self, t, krok):
        if self.blad:
            raise BladKalendarza(f"kalendarz „{self.nazwa}”: {self.blad}")
        d = t.date()
        for _ in range(MAX_DNI):
            pocz = dt.datetime.combine(d, dt.time())
            ok = [(pocz + dt.timedelta(seconds=a), pocz + dt.timedelta(seconds=b)) for a, b in self.okresy(d)]
            yield from ok if krok > 0 else reversed(ok)
            try:
                d += dt.timedelta(days=krok)
            except OverflowError:
                break
        raise BladKalendarza(f"kalendarz „{self.nazwa}” nie ma czasu pracy")

    def przesun(self, t, sek):
        """Chwila po (sek > 0) albo przed (sek < 0) t o tyle czasu pracy; 0 niczego nie zmienia."""
        zostalo = abs(sek)
        if not zostalo:
            return t
        for a, b in self._dni(t, 1 if sek > 0 else -1):
            a, b = (max(a, t), b) if sek > 0 else (a, min(b, t))
            ile = (b - a).total_seconds()
            if ile >= zostalo:
                return a + dt.timedelta(seconds=zostalo) if sek > 0 else b - dt.timedelta(seconds=zostalo)
            zostalo -= max(ile, 0)

    def w_przod(self, t):
        """Najbliższa chwila, od której można pracować."""
        return next(max(a, t) for a, b in self._dni(t, 1) if b > t)

    def w_tyl(self, t):
        """Ostatnia chwila pracy nie później niż t."""
        return next(min(b, t) for a, b in self._dni(t, -1) if a < t)

    def praca(self, a, b):
        """Sekundy robocze od a do b; ujemne, gdy b jest wcześniej."""
        if self.blad:
            raise BladKalendarza(f"kalendarz „{self.nazwa}”: {self.blad}")
        return self._narastajaco(b) - self._narastajaco(a)

    def _narastajaco(self, t):
        """Praca od umownej chwili do t; sumy dni są pamiętane, bo duży plan pyta o te same lata tysiące razy."""
        def doba(i):
            return sum(b - a for a, b in self.okresy(dt.date.fromordinal(i)))
        n, s = t.toordinal(), self._sumy
        if not s:
            s[n], self._zakres = 0, [n, n]
        z = self._zakres
        while z[1] < n:
            s[z[1] + 1] = s[z[1]] + doba(z[1])
            z[1] += 1
        while z[0] > n:
            z[0] -= 1
            s[z[0]] = s[z[0] + 1] - doba(z[0])
        sek = t.hour * 3600 + t.minute * 60 + t.second
        return s[n] + sum(max(0, min(b, sek) - a) for a, b in self.okresy(t.date()))

    def opis(self):
        def okr(o):
            return ", ".join(f"{a // 3600:02d}:{a % 3600 // 60:02d}-{b // 3600:02d}:{b % 3600 // 60:02d}" for a, b in o) or "wolne"
        return {"tydzień": {DNI[i]: okr(self.dni[i]) for i in sorted(self.dni)},
                "wyjątki": {d.isoformat(): okr(o) for d, o in sorted(self.wyjatki.items())},
                "inne_tygodnie": [{"od": od.isoformat(), "do": do.isoformat(), "tydzień": {DNI[i]: okr(d[i]) for i in sorted(d)}} for od, do, d in self.tygodnie],
                "błąd": self.blad}


CALODOBOWY = Kalendarz("całodobowy", {i: [(0, DOBA)] for i in range(7)})


def uloz(okresy):
    """Okresy pracy jednego dnia po kolei; nakładające się liczyłyby te same godziny dwa razy."""
    w = sorted(okresy)
    if any(a[1] > b[0] for a, b in zip(w, w[1:])):
        raise ValueError("okresy pracy nakładają się")
    return w


def okres(od, do):
    """(od, do) z godzin „HH:MM[:SS]”; 00:00 na końcu to północ, czyli 24:00."""
    def sek(s):
        s = s.strip()
        t = dt.datetime.strptime(s, "%I:%M %p").time() if s[-1:] in "Mm" else dt.time.fromisoformat(s.zfill(5))
        return t.hour * 3600 + t.minute * 60 + t.second
    a, b = sek(od), sek(do) or DOBA
    if b <= a:
        raise ValueError(f"okres pracy {od}-{do} przechodzi przez północ")
    return a, b
