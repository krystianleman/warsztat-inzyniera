"""MS Project XML (MSPDI), schemat http://schemas.microsoft.com/project.

Znaczenie pól: learn.microsoft.com/office-project/xml-data-interchange (mspdi_pj12.xsd), odczyt 2026-12-26.
Typy powiązań i kalendarz zwłoki (kalendarz następnika, także gdy jego czas trwania jest kalendarzowy): kod źródłowy MPXJ (RelationType, MicrosoftScheduler)."""
import collections
import datetime as dt
import re

from lxml import etree

from harmonogram import kalendarz as kl
from harmonogram.model import Czytnik, Harmonogram, Lacze, Pozycja, Projekt, Zadanie, data, godziny, liczba
from rdzen.model import CZESCIOWY, STRUKTURA
from rdzen.narzedzia import BladCzytnika

NS = "http://schemas.microsoft.com/project"
TYPY = {"Calendar": "Kalendarz", "Task": "Zadanie", "PredecessorLink": "Powiązanie", "Resource": "Zasób", "Assignment": "Przydział"}
LACZA = {"0": "FF", "1": "FS", "2": "SF", "3": "SS"}
OGRANICZENIA = {"1": ("jak najpóźniej", None), "2": ("musi się rozpocząć w dniu", "start_sztywny"),
                "3": ("musi się zakończyć w dniu", "koniec_sztywny"), "4": ("start nie wcześniej niż", "start_od"),
                "5": ("start nie później niż", "start_do"), "6": ("koniec nie wcześniej niż", "koniec_od"), "7": ("koniec nie później niż", "koniec_do")}
# DurationFormat i LagFormat: kod -> (jednostka, czas kalendarzowy); +32 = wartość szacowana
JEDNOSTKI = {3: ("min", False), 4: ("min", True), 5: ("h", False), 6: ("h", True), 7: ("d", False), 8: ("d", True),
             9: ("tydz.", False), 10: ("tydz.", True), 11: ("mies.", False), 12: ("mies.", True), 19: ("%", False), 20: ("%", True)}
KALENDARZOWE = {"d": 1440, "tydz.": 10080, "mies.": 43200}  # minut w jednostce czasu kalendarzowego
DATY = {"planowany_start": "Start", "planowany_koniec": "Finish", "rzeczywisty_start": "ActualStart", "rzeczywisty_koniec": "ActualFinish",
        "wczesny_start": "EarlyStart", "wczesny_koniec": "EarlyFinish", "pozny_start": "LateStart", "pozny_koniec": "LateFinish", "termin": "Deadline"}
RODZAJE_ZASOBU = {"0": "materiał", "1": "praca", "2": "koszt"}


def _parser(**k):
    return dict(remove_comments=True, remove_pis=True, resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True, **k)


def to_mspdi(poczatek):
    """Sam element główny; plik może być urwany dalej."""
    p = etree.XMLPullParser(events=("start",), **_parser())
    try:
        p.feed(poczatek)
    except etree.XMLSyntaxError:
        pass
    try:
        return next((e.tag == f"{{{NS}}}Project" for _, e in p.read_events()), False)
    except etree.XMLSyntaxError:
        return False


def _nazwa(e):
    return e.tag.rpartition("}")[2]


def _slownik(e, pomin=()):
    """Element z całą zawartością; powtórzone elementy dają listę, a tekst obok atrybutów lub elementów jest w „#tekst”."""
    w = {f"@{k}": v for k, v in e.attrib.items()}
    t = "".join([e.text or "", *(d.tail or "" for d in e)])
    if t.strip():
        w["#tekst"] = t
    for d in e:
        if isinstance(d.tag, str) and _nazwa(d) not in pomin:
            v = _slownik(d) if len(d) or d.attrib else d.text or ""
            n = _nazwa(d)
            w[n] = v if n not in w else (w[n] if isinstance(w[n], list) else [w[n]]) + [v]
    return w


def _lista(v):
    return v if isinstance(v, list) else [] if v in (None, "") else [v]


def _napis(v):
    """Tekst pola, także zapisanego z atrybutami."""
    return v.get("#tekst") if isinstance(v, dict) else v


def spis(dane):
    """Niezależne policzenie znaczników w surowym tekście: {element: (otwarte, zamknięte)}."""
    if dane[:2] in (b"\xff\xfe", b"\xfe\xff"):
        dane = dane.decode("utf-16", "replace").encode()
    dane = re.sub(rb"<!--.*?-->|<!\[CDATA\[.*?\]\]>", b"", dane, flags=re.S)
    n = collections.Counter(re.findall(rb"<(/?)(?:[\w.-]+:)?(Calendar|Task|PredecessorLink|Resource|Assignment)(?=[\s>])", dane))
    return {t: (n[b"", t.encode()], n[b"/", t.encode()]) for t in TYPY}


class _Czytnik(Czytnik):
    def __init__(self, dane, nazwa):
        super().__init__(Harmonogram(nazwa))
        self.niepelny = ""
        dane = self._znaki(dane)
        p = etree.XMLParser(recover=True, **_parser())
        try:
            self.k = etree.fromstring(dane, p)
        except etree.XMLSyntaxError as e:
            raise BladCzytnika(f"plik MS Project XML jest zbyt uszkodzony: {e}") from e
        if self.k is None or self.k.tag != f"{{{NS}}}Project":
            raise BladCzytnika("nie udało się odczytać pliku MS Project XML")
        self._encje()
        self.h.kodowanie = self.k.getroottree().docinfo.encoding or "UTF-8"
        bledy = [b for b in p.error_log if b.level >= 2]
        if bledy:
            opis = f"wiersz {bledy[0].line}: {bledy[0].message}"
            caly = re.search(r"</(?:[\w.-]+:)?Project\s*>\s*(<!--.*?-->\s*)*$", dane[-4000:].decode("utf-16" if dane[:2] in (b"\xff\xfe", b"\xfe\xff") else "latin-1", "replace"), re.S)
            self.niepelny = "uszkodzony zapis XML w środku" if caly else "urwany, brak znacznika końca"
            self.h.zglos("nieodczytany", f"plik jest {'uszkodzony' if caly else 'urwany'} ({opis}): części harmonogramu nie da się odczytać", typ="PLIK")
        self.spis = spis(dane)

    # --- pomocnicze ---
    def _znaki(self, dane):
        """Bajty spoza UTF-8 zatrzymałyby cały odczyt, więc stają się znakiem � i są zgłaszane."""
        m = re.match(rb"\s*<\?xml[^>]*?encoding\s*=\s*[\"']([\w.-]+)", dane.removeprefix(b"\xef\xbb\xbf"))
        if dane[:2] in (b"\xff\xfe", b"\xfe\xff") or m and m[1].lower() not in (b"utf-8", b"utf8"):
            return dane
        try:
            dane.decode("utf-8")
            return dane
        except UnicodeDecodeError as e:
            self.h.zglos("niepewny", f"plik ma bajty niezgodne z kodowaniem UTF-8 (pierwszy na pozycji {e.start}); błędne znaki zastąpiono przez �", typ="PLIK")
            return dane.decode("utf-8", "replace").encode()

    def _encje(self):
        """Encji z DOCTYPE nie rozwijamy (mogą wskazywać obce pliki); w tekście zostaje ich zapis."""
        self.z_encja, self.adresy = set(), set()
        for en in list(self.k.iter(etree.Entity)):
            r, p = en.getparent(), en.getprevious()
            t = en.text + (en.tail or "")
            if p is None:
                r.text = (r.text or "") + t
            else:
                p.tail = (p.tail or "") + t
            r.remove(en)
            self.z_encja.add(r)

    def dodaj(self, e, typ, uchwyt, pomin=(), nr=0):
        """nr: kolejność w pliku; wtedy uchwyt to przedrostek, a adres dopełnia UID, zanim powstanie pierwszy wpis."""
        o = Pozycja(uchwyt, typ, "", "", wlasciwosci=_slownik(e, pomin))
        self.h.obiekty.append(o)
        if nr:
            self._uid(o, uchwyt, nr)
        if "\ufffd" in str(o.wlasciwosci):
            self.niepewny(o, "tekst zawiera błędne znaki")
        if self.z_encja and any(x in self.z_encja for x in ([e] if pomin and typ == "Projekt" else e.iter())):
            self.niepewny(o, "tekst zawiera encję zdefiniowaną w DOCTYPE; nie rozwinięto jej, zostaje zapis &nazwa;")
        o.tekst = _napis(o.wlasciwosci.get("Name"))
        if isinstance(o.tekst, list):
            self.niepewny(o, "powtórzone pole Name")
            o.tekst = " | ".join(str(_napis(x)) for x in o.tekst)
        return o

    def pole(self, o, n):
        """Pole proste; powtórzone (uszkodzony plik) jest zgłaszane."""
        v = o.wlasciwosci.get(n)
        if isinstance(v, dict) and all(k[0] in "@#" for k in v):
            v = _napis(v)
        if isinstance(v, (list, dict)):
            self.niepewny(o, f"pole {n} ma nieoczekiwaną budowę")
            return None
        return v.strip() if v and v.strip() else None

    def data(self, o, n, z=None):
        """z: część pozycji (np. Baseline), gdy pole nie leży wprost w niej."""
        try:
            return data(self.pole(o, n) if z is None else _napis(z.get(n)))
        except (ValueError, TypeError, AttributeError) as e:
            self.niepewny(o, f"nieczytelna data w polu {n}: {e}")

    def liczba(self, o, n):
        s = self.pole(o, n)
        if s is None:
            return None
        try:
            return liczba(s)
        except ValueError:
            self.niepewny(o, f"nieczytelna liczba w polu {n}: {s[:60]}")

    def flaga(self, o, n):
        s = self.pole(o, n)
        if s not in (None, "0", "1", "true", "false"):
            self.niepewny(o, f"nieczytelna wartość w polu {n}: {s}")
        return {"1": True, "true": True, "0": False, "false": False}.get(s)

    def czas(self, o, n):
        """Sekundy z zapisu PT40H0M0S."""
        s = self.pole(o, n)
        if s is None:
            return None
        m = re.fullmatch(r"(-?)P(?:(\d{1,12})D)?(?:T(?:(\d{1,12})H)?(?:(\d{1,12})M)?(?:(\d{1,12}(?:\.\d+)?)S)?)?", s)
        if not m or s[-1] in "PT":
            self.niepewny(o, f"nieczytelny czas w polu {n}: {s[:60]}")
            return None
        d, g, mi, se = (float(x or 0) for x in m.groups()[1:])
        return round((d * 86400 + g * 3600 + mi * 60 + se) * (-1 if m[1] else 1))

    def jednostka(self, o, n):
        """(jednostka, czy czas kalendarzowy, czy szacowana) z DurationFormat lub LagFormat; None, gdy nie podano."""
        v = self.liczba(o, n)
        if v in (None, 21, 53):
            return None
        szac = v - 32 in JEDNOSTKI
        j = JEDNOSTKI.get(v - 32 if szac else v)
        if not j:
            self.niepewny(o, f"nieznana jednostka czasu {n}={v:g}")
            return None
        return (*j, szac)

    def w_jednostce(self, sek, j):
        """Czas w jednostce wskazanej w pliku; długość dnia, tygodnia i miesiąca pracy też pochodzi z pliku."""
        if sek is None:
            return None
        w = {"godziny": godziny(sek)}
        if j:
            jedn, kal, szac = j
            minut = {"min": 1, "h": 60}.get(jedn) or (KALENDARZOWE if kal else self.minut).get(jedn)
            w |= {"wartosc": round(sek / 60 / minut, 4) if minut else None, "jednostka": jedn, "kalendarzowy": kal, "szacowany": szac}
        return w

    # --- pozycje ---
    def buduj(self):
        h, k = self.h, self.k
        kontenery = {"Calendars": "Calendar", "Tasks": "Task", "Resources": "Resource", "Assignments": "Assignment"}
        p = self.p = self.dodaj(k, "Projekt", "Project", kontenery)
        p.tekst = self.pole(p, "Title") or self.pole(p, "Name")
        el = {t: [e for c in k.iterfind(f"{{{NS}}}{kon}") for e in c.iterfind(f"{{{NS}}}{t}")] for kon, t in kontenery.items()}
        for kon, t in kontenery.items():
            for c in k.iterfind(f"{{{NS}}}{kon}"):
                obce = [x for x in c if x.tag != f"{{{NS}}}{t}"]
                if obce or _slownik(c, (t,)).get("#tekst"):
                    h.zglos("nieodczytany", f"w części {kon} jest treść inna niż {t}: {', '.join(sorted({_nazwa(x) for x in obce})) or 'tekst'}", typ=kon, ile=len(obce) or 1)
        d = self.liczba(p, "MinutesPerDay")
        t, dm = self.liczba(p, "MinutesPerWeek"), self.liczba(p, "DaysPerMonth")
        self.minut = {"d": d, "tydz.": t, "mies.": d * dm if d and dm else None}
        if not (d and t and dm):
            self.niepewny(p, "plik nie podaje długości dnia, tygodnia lub miesiąca pracy; czasów w tych jednostkach nie przeliczono, podano godziny")
        h.jednostki = {"nazwa": "czasy PT…H…M…S i jednostka wyświetlania z DurationFormat; zwłoki i zapasy w 1/10 minuty",
                       "minut_w_dniu": d, "minut_w_tygodniu": t, "dni_w_miesiacu": dm, "waluta": self.pole(p, "CurrencyCode")}
        self.start = self.data(p, "StartDate")
        limit = self.liczba(p, "CriticalSlackLimit")
        self.prog = round(limit * d * 60) if limit is not None and d else 0 if limit == 0 else None
        p.plan = {"start": self.start, "koniec": self.data(p, "FinishDate"), "data_stanu": self.data(p, "StatusDate"),
                  "planowany_od_poczatku": self.flaga(p, "ScheduleFromStart"), "prog_zapasu_dni": limit}
        self.s.projekty[""] = Projekt(self.start, honoruj=self.flaga(p, "HonorConstraints") is not False, prog=self.prog, zapas="mniejszy")
        if not self.start:
            self.s.przeszkoda = "plik nie podaje daty rozpoczęcia projektu"
        elif p.plan["planowany_od_poczatku"] is None:
            self.niepewny(p, "plik nie podaje, czy planowano od początku, czy od końca (ScheduleFromStart); w kontroli CPM przyjęto od początku")
        elif p.plan["planowany_od_poczatku"] is False:
            self.s.przeszkoda = "projekt jest planowany od daty końca"
        self._kalendarze(el["Calendar"])
        zad = self._zadania(el["Task"])
        self._zasoby(el["Resource"], el["Assignment"])
        self._do_sieci(zad)
        for x in h.obiekty:
            x.miejsce = p.tekst or ""
        self._urwane()
        return self

    def _uid(self, o, prefiks, nr):
        o.uchwyt = f"{prefiks}:nr{nr}"
        u = self.pole(o, "UID")
        if u is None:
            self.niepewny(o, "brak UID; adresem jest kolejność w pliku")
        else:
            o.uchwyt = f"{prefiks}:{u}"
        if o.uchwyt in self.adresy:
            self.niepewny(o, "powtórzony UID: inne pozycje wskazują pierwszą z nich")
        self.adresy.add(o.uchwyt)

    def _kalendarze(self, elementy):
        self.kal, self.kal_ob, bazy = {}, {}, {}
        for nr, e in enumerate(elementy, 1):
            o = self.dodaj(e, "Kalendarz", "Calendar", nr=nr)
            u = o.uchwyt.partition(":")[2]
            b = self.pole(o, "BaseCalendarUID")
            k = kl.Kalendarz(o.tekst or o.uchwyt)
            try:
                self._okresy_kalendarza(o, k)
            except (ValueError, TypeError, AttributeError, KeyError) as x:
                k.blad = f"nieczytelny opis kalendarza ({x})"
                o.status = CZESCIOWY
                self.h.zglos("częściowy", k.blad, o)
            if u in self.kal:
                continue
            self.kal[u], self.kal_ob[u] = k, o
            if b not in (None, "-1", "0") or b == "0" and self.flaga(o, "IsBaseCalendar") is False:
                bazy[u] = b

        def polacz(u, byly=()):
            k, b = self.kal[u], bazy.pop(u, None)
            if b is None:
                return k
            if b not in self.kal or b in byly or b == u:
                k.blad = k.blad or f"kalendarz bazowy {b} nie istnieje w pliku albo wskazuje z powrotem"
                self.niepewny(self.kal_ob[u], k.blad)
                return k
            baza = polacz(b, (*byly, u))
            k.dni, k.wyjatki = {**baza.dni, **k.dni}, {**baza.wyjatki, **k.wyjatki}
            k.tygodnie, k.blad = k.tygodnie + baza.tygodnie, k.blad or baza.blad
            return k
        for u, k in self.kal.items():
            polacz(u)
            if len(k.dni) != 7 and not k.blad:
                k.blad = "nie opisano wszystkich dni tygodnia"
                self.niepewny(self.kal_ob[u], k.blad)
            self.kal_ob[u].plan = k.opis()

    def _okresy_kalendarza(self, o, k):
        def godz(d):
            if d.get("DayWorking") in ("0", "false"):
                return []
            ok = kl.uloz(kl.okres(x["FromTime"], x["ToTime"]) for x in _lista((d.get("WorkingTimes") or {}).get("WorkingTime")) if x.get("FromTime"))
            if not ok:
                raise ValueError("dzień roboczy bez godzin pracy")
            return ok

        def zakres(d):
            t = d.get("TimePeriod") or {}
            a, b = data(t.get("FromDate")), data(t.get("ToDate"))
            if not a or not b or b < a or (b - a).days > kl.MAX_DNI:
                raise ValueError("nieczytelny zakres dat wyjątku")
            return a.date(), b.date()
        dawne = []
        for d in _lista((o.wlasciwosci.get("WeekDays") or {}).get("WeekDay")):
            if d.get("DayType") == "0":
                dawne.append(d)
            else:
                k.dni[(int(d["DayType"]) + 5) % 7] = godz(d)
        for t in _lista((o.wlasciwosci.get("WorkWeeks") or {}).get("WorkWeek")):
            dni = _lista((t.get("WeekDays") or {}).get("WeekDay")) + _lista(t.get("WeekDay"))
            if dni:
                k.tygodnie.append((*zakres(t), {(int(d["DayType"]) + 5) % 7: godz(d) for d in dni}))
        # Project zapisuje te same wyjątki dwa razy: nowym sposobem i (dla starszych wersji) jako WeekDay z DayType 0
        nowe = _lista((o.wlasciwosci.get("Exceptions") or {}).get("Exception"))
        zakresy = [zakres(w) for w in nowe]
        for a, b in (zakres(w) for w in dawne if nowe):
            if not any(od <= a and b <= do for od, do in zakresy):
                self.niepewny(o, f"wyjątek {a} – {b} jest tylko w starszym zapisie (WeekDays), a nie w Exceptions; nie uwzględniono go")
        for w in nowe or dawne:
            od, do = zakres(w)
            rodzaj, krok = w.get("Type"), int(w.get("Period") or 1)
            if rodzaj in (None, "", "1", "7"):
                daty = [od + dt.timedelta(days=i) for i in range(0, (do - od).days + 1, max(krok, 1))]
            elif rodzaj == "2":  # co rok w tym samym dniu; Month od 0
                m, dz = int(w["Month"]) + 1, int(w["MonthDay"])
                daty = [x for x in (od + dt.timedelta(days=i) for i in range((do - od).days + 1)) if (x.month, x.day) == (m, dz)]
            else:
                self.pomin(o, f"wyjątek kalendarza „{w.get('Name') or od}” powtarzany według reguły Type={rodzaj}")
                continue
            k.wyjatki |= dict.fromkeys(daty, godz(w))

    def _zadania(self, elementy):
        przodkowie, zad, self.po_uid, bez_wbs, bez_rodzaju = [], [], {}, [], []
        for nr, e in enumerate(elementy, 1):
            o = self.dodaj(e, "Zadanie", "Task", ("PredecessorLink",), nr)
            u = o.uchwyt.partition(":")[2]
            if self.flaga(o, "IsNull"):
                o.typ, o.status = "Pusty wiersz", STRUKTURA
                continue
            self.po_uid.setdefault(u, o)
            o.warstwa = self.pole(o, "WBS") or ""
            if not o.warstwa:
                bez_wbs.append(o)
            poziom = self.liczba(o, "OutlineLevel")
            if poziom is not None:
                przodkowie = [x for x in przodkowie if x[0] < poziom]
                o.rodzic = przodkowie[-1][1] if przodkowie else ""
                przodkowie.append((poziom, o.uchwyt))
            j = self.jednostka(o, "DurationFormat")
            sek, poz = self.czas(o, "Duration"), self.czas(o, "RemainingDuration")
            if sek is not None and j is None:
                self.niepewny(o, "plik nie podaje jednostki czasu trwania; podano godziny")
            zap = {k: None if (v := self.liczba(o, n)) is None else {"godziny": godziny(v * 6), "zapis_0,1_min": v}
                   for k, n in (("zapas_calkowity", "TotalSlack"), ("zapas_swobodny", "FreeSlack"))}
            sumar, kamien = self.flaga(o, "Summary"), self.flaga(o, "Milestone")
            ukonczenie = self.liczba(o, "PercentComplete")
            baza = next((b for b in _lista(o.wlasciwosci.get("Baseline")) if isinstance(b, dict) and b.get("Number", "0") == "0"), None)
            og = self.pole(o, "ConstraintType")
            ogr = OGRANICZENIA.get(og, (og, None)) if og and og != "0" else None
            datao = self.data(o, "ConstraintDate")
            o.plan = {"numer": self.pole(o, "ID"), "rodzaj": "sumaryczne" if sumar else "kamień milowy" if kamien else "zadanie", "poziom": poziom,
                      **{k: self.data(o, n) for k, n in DATY.items()}, "czas_trwania": self.w_jednostce(sek, j), "pozostalo": self.w_jednostce(poz, j), **zap,
                      "postep_%": ukonczenie, "postep_fizyczny_%": self.liczba(o, "PhysicalPercentComplete"), "krytyczne": self.flaga(o, "Critical"),
                      "kalendarz": None, "ograniczenia": [{"rodzaj": ogr[0], "data": datao}] if ogr else [],
                      "plan_bazowy": {"start": self.data(o, "Start", baza), "koniec": self.data(o, "Finish", baza)} if baza else None}
            self.sprzecznosci(o, ukonczenie == 100, bool(ukonczenie) or None)
            if None in (sumar, kamien, poziom):
                bez_rodzaju.append(o)
            if self.flaga(o, "IsSubproject"):
                self.niepewny(o, f"zadanie zastępuje podprojekt z osobnego pliku ({self.pole(o, 'SubprojectName') or 'bez nazwy'}); jego zadań tu nie ma")
            kryt, zc = o.plan["krytyczne"], o.plan["zapas_calkowity"]
            if None not in (kryt, zc, self.prog) and not sumar and ukonczenie != 100 and kryt != (zc["godziny"] * 3600 <= self.prog):
                self.niepewny(o, f"sprzeczny zapis: pole Critical = {int(kryt)}, a zapas całkowity to {zc['godziny']} h przy progu {godziny(self.prog)} h")
            zad.append((o, e, sek, poz, j, ogr, datao, sumar or poziom == 0))
        self.h.zbiorczo("informacja", "plik nie podaje kodu WBS zadania", bez_wbs)
        self.h.zbiorczo("niepewny", "plik nie podaje pola Summary, Milestone albo OutlineLevel; rodzaj lub miejsce zadania może być inne", bez_rodzaju)
        nadrzedne = {o.rodzic for o, *_ in zad}
        for i, (o, *reszta, sumar) in enumerate(zad):
            if o.uchwyt in nadrzedne and not sumar:
                self.niepewny(o, "zadanie ma podrzędne, a plik nie oznacza go jako sumaryczne; potraktowano je jak sumaryczne")
                o.plan["rodzaj"], zad[i] = "sumaryczne", (o, *reszta, True)
        return zad

    def _zasoby(self, zasoby, przydzialy):
        self.zas, self.kal_zasobow = {}, collections.defaultdict(list)
        for nr, e in enumerate(zasoby, 1):
            o = self.dodaj(e, "Zasób", "Resource", nr=nr)
            u = o.uchwyt.partition(":")[2]
            if self.flaga(o, "IsNull"):
                o.status = STRUKTURA
            self.zas.setdefault(u, o)
            r, ku = self.pole(o, "Type"), self.pole(o, "CalendarUID")
            o.plan = {"rodzaj": RODZAJE_ZASOBU.get(r, r), "kalendarz": self.kal[ku].nazwa if ku in self.kal else None,
                      "maks_jednostek": self.liczba(o, "MaxUnits"), "praca_h": godziny(self.czas(o, "Work"))}
            if r is not None and r not in RODZAJE_ZASOBU:
                self.niepewny(o, f"nieznany rodzaj zasobu: {r}")
            if ku not in (None, "-1") and ku not in self.kal:
                self.niepewny(o, f"kalendarz o UID {ku} nie istnieje w pliku")
        for nr, e in enumerate(przydzialy, 1):
            o = self.dodaj(e, "Przydział", "Assignment", nr=nr)
            zu, ru = self.pole(o, "TaskUID"), self.pole(o, "ResourceUID")
            z, r = self.po_uid.get(zu), self.zas.get(ru)
            if z is None:
                self.niepewny(o, f"przydział do zadania o UID {zu}, którego nie ma w pliku")
            else:
                o.rodzic, o.warstwa = z.uchwyt, z.warstwa
            if r is None and ru not in ("-65535", "-1"):  # -65535 = przydział bez zasobu
                self.niepewny(o, f"przydział zasobu o UID {ru}, którego nie ma w pliku")
            o.tekst = r.tekst if r else None
            o.plan = {"zadanie": z.tekst if z else None, "zasob": o.tekst, "jednostki": self.liczba(o, "Units"), "start": self.data(o, "Start"), "koniec": self.data(o, "Finish"),
                      **{k: godziny(self.czas(o, n)) for k, n in (("praca_h", "Work"), ("praca_wykonana_h", "ActualWork"), ("praca_pozostala_h", "RemainingWork"))}}
            if z and r and r.plan["rodzaj"] == "praca":
                self.kal_zasobow[zu].append(self.pole(r, "CalendarUID"))

    def _do_sieci(self, zad):
        kp = self.pole(self.p, "CalendarUID")
        if kp not in self.kal:
            self.niepewny(self.p, f"kalendarz projektu {f'o UID {kp} nie istnieje w pliku' if kp else 'nie jest podany'}")
        poza, self.kal_zwloki = {}, {}
        for o, e, sek, poz, j, ogr, datao, sumar in zad:
            ku = self.pole(o, "CalendarUID")
            wlasny = ku not in (None, "-1")
            kal = self.kal.get(ku if wlasny else kp)
            if wlasny and kal is None:
                self.niepewny(o, f"kalendarz o UID {ku} nie istnieje w pliku")
            o.plan["kalendarz"] = kal.nazwa if kal else None
            if self.po_uid[o.uchwyt.partition(":")[2]] is not o:
                self.pomin(o, "zadanie z powtórzonym UID")
                continue
            if sumar:
                poza[o.uchwyt] = "zadania sumarycznego"
                if ogr:
                    self.pomin(o, f"ograniczenie „{ogr[0]}” zadania sumarycznego")
                continue
            if self.flaga(o, "ExternalTask"):
                poza[o.uchwyt] = "zadania z innego projektu"
                self.pomin(o, "zadanie z innego projektu")
                continue
            if self.flaga(o, "Active") is False:
                poza[o.uchwyt] = "zadania nieaktywnego"
                self.h.zglos("informacja", "zadanie nieaktywne: jest w pliku, ale nie wpływa na harmonogram", o)
                continue
            ogran = []
            if ogr:
                if ogr[1] and datao:
                    ogran.append((ogr[1], datao))
                else:
                    self.pomin(o, f"ograniczenie „{ogr[0]}”" + (" bez daty" if ogr[1] else ""))
            if o.plan["termin"]:
                ogran.append(("termin", o.plan["termin"]))
            if self.flaga(o, "Manual"):
                self.pomin(o, "zadanie planowane ręcznie (liczono je z powiązań)")
            if self.liczba(o, "LevelingDelay"):
                self.pomin(o, "opóźnienie z bilansowania zasobów")
            self.kal_zwloki[o.uchwyt] = kal
            if j and j[1]:
                kal = kl.CALODOBOWY
            elif not self.flaga(o, "IgnoreResourceCalendar"):
                inne = [self.kal[x] for x in self.kal_zasobow[self.pole(o, "UID")] if x in self.kal]
                if kal and any((x.dni, x.wyjatki, x.tygodnie) != (kal.dni, kal.wyjatki, kal.tygodnie) for x in inne):
                    self.pomin(o, "kalendarz zasobu inny niż kalendarz zadania")
            if kal is None or sek is None or sek < 0:
                poza[o.uchwyt] = "zadania bez kalendarza albo poprawnego czasu trwania"
                self.pomin(o, "zadanie bez kalendarza albo poprawnego czasu trwania")
                continue
            kon = o.plan["rzeczywisty_koniec"]
            self.s.zadania[o.uchwyt] = Zadanie(o, sek, kal, "", sek if poz is None else poz, o.plan["rzeczywisty_start"], kon, ogran)
        if self.pole(self.p, "HonorConstraints") is None and any(k.endswith(("_do", "_sztywny")) for z in self.s.zadania.values() for k, _ in z.ograniczenia):
            self.niepewny(self.p, "plik nie podaje, czy ograniczenia dat są silniejsze od powiązań (HonorConstraints); w kontroli CPM przyjęto, że tak")
        for o, e, *_ in zad:
            for nr, x in enumerate(e.iterfind(f"{{{NS}}}PredecessorLink"), 1):
                self._powiazanie(o, x, nr, poza)

    def _powiazanie(self, z, e, nr, poza):
        o = self.dodaj(e, "Powiązanie", f"{z.uchwyt}/PredecessorLink:{nr}")
        o.warstwa, o.rodzic = z.warstwa, z.uchwyt
        pu, t = self.pole(o, "PredecessorUID"), self.pole(o, "Type")
        obcy = self.flaga(o, "CrossProject")
        pop = None if obcy else self.po_uid.get(pu)
        typ = LACZA.get(t)
        if typ is None:
            self.niepewny(o, f"nieznany typ powiązania: {t}" if t else "plik nie podaje typu powiązania; w kontroli CPM przyjęto FS")
        zw, j = self.liczba(o, "LinkLag"), self.jednostka(o, "LagFormat")
        if zw is None:
            self.niepewny(o, "powiązanie bez zwłoki (LinkLag); w kontroli CPM przyjęto 0")
        if zw and j is None:
            self.niepewny(o, "zwłoka bez jednostki (LagFormat); w kontroli CPM przyjęto czas pracy")
        procent = bool(j and j[0] == "%")
        o.plan = {"poprzednik": pop.uchwyt if pop else f"Task:{pu}", "nastepnik": z.uchwyt, "typ": typ,
                  "zwloka": None if zw is None else {"wartosc": zw, "jednostka": "%", "kalendarzowy": j[1]} if procent else self.w_jednostce(zw * 6, j)}
        if obcy:
            self.pomin(o, f"powiązanie z innym projektem ({self.pole(o, 'CrossProjectName') or 'bez nazwy'})")
        elif pop is None:
            self.niepewny(o, f"powiązanie do nieistniejącego zadania (UID {pu})")
            self.s.pominiete.append(f"{o.uchwyt}: brak poprzednika")
        elif t and typ is None:
            self.s.pominiete.append(f"{o.uchwyt}: nieznany typ")
        else:
            zle = next((x for x in (pop.uchwyt, z.uchwyt) if x in poza), None)
            if zle:
                self.pomin(o, f"powiązanie {poza[zle]} {zle}")
                return
            a, b = self.s.zadania[pop.uchwyt], self.s.zadania[z.uchwyt]
            sek = round(a.czas * (zw or 0) / 100) if procent else round((zw or 0) * 6)
            calodobowa = j and j[1] or procent and a.kal is kl.CALODOBOWY  # procent czasu kalendarzowego to też czas kalendarzowy
            self.s.lacza.append(Lacze(o, pop.uchwyt, z.uchwyt, typ or "FS", sek, kl.CALODOBOWY if calodobowa else self.kal_zwloki[z.uchwyt] or b.kal))

    def _urwane(self):
        """Pozycja, której znacznik końca nie istnieje, mogła stracić dalsze pola albo koniec wartości."""
        for t, typ in TYPY.items():
            otw, zamk = self.spis[t]
            if otw > zamk:
                o = next((x for x in reversed(self.h.obiekty) if x.typ == typ), None)
                if o:
                    o.status = CZESCIOWY
                    self.h.zglos("częściowy", "zapis tej pozycji jest urwany: brakuje pól, a ostatnia wartość może być ucięta", o)


def czytaj(dane, nazwa="MSPDI (lxml)"):
    """(Harmonogram, Siec, spis, powód niepełności)."""
    c = _Czytnik(dane, nazwa).buduj()
    n = collections.Counter("Zadanie" if o.typ == "Pusty wiersz" else o.typ for o in c.h.obiekty)
    return c.h, c.s, {f"elementy {t}": (c.spis[t][0], n[typ]) for t, typ in TYPY.items()}, c.niepelny
