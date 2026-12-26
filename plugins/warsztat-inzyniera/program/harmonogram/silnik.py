"""Harmonogramy: kopia -> czytnik (XER, MSPDI, MPP) -> ścieżka krytyczna z pliku -> kontrola CPM -> bilans."""
from dataclasses import asdict
from pathlib import Path

from harmonogram import cpm, mpp, mspdi, xer
from harmonogram.kalendarz import BladKalendarza
from harmonogram.model import godziny, napis
from rdzen import bilans
from rdzen import wynik as rw
from rdzen.model import STRUKTURA
from rdzen.narzedzia import BladCzytnika, kopia_robocza, odcisk
from rdzen.zapis import Arkusz

FORMATY = {"XER": "*.xer", "MSPDI": "*.xml", "MPP": "*.mpp"}
Z_KODOWANIEM = ("XER",)
TOLERANCJA = 60  # s; pliki podają godziny w zaokrągleniu


def rozpoznaj(plik):
    with open(plik, "rb") as f:
        pocz = f.read(65536)
    if xer.to_xer(pocz):
        return "XER"
    if mspdi.to_mspdi(pocz):
        return "MSPDI"
    return "MPP" if mpp.to_mpp(plik) else None


class Wynik(rw.Wynik):
    MODUL = "harmonogram"
    ADRES, GRUPA, MIEJSCE = "Adres w pliku", "WBS", "Projekt"

    def zadania(self):
        return [o for o in self.dane.obiekty if o.typ == "Zadanie"]

    def uzupelnienie(self):
        s, c = self.dane.sciezka, self.dane.cpm
        w = [f"Ścieżka krytyczna według pliku: {len(s['zadania'])} zadań ({s['kryterium']})." if s["znana"] else f"Plik nie podaje ścieżki krytycznej ({s['kryterium']})."]
        if not c["wykonana"]:
            w.append(f"Kontroli metodą CPM nie wykonano: {c['powod']}.")
        else:
            w.append(f"Kontrola metodą CPM (wartości policzone przez program): porównano {c['porownane']} z {c['policzone']} zadań, zgodnych {c['zgodne']}, z różnicami {c['rozne']}."
                     + (f" Kontrola pomija {len(c['pominiete'])} elementów, więc część różnic może wynikać z tego." if c["pominiete"] else ""))
        return w

    def podsumowanie(self):
        c, zad = self.dane.cpm, self.zadania()
        projekty = [o for o in self.dane.obiekty if o.typ == "Projekt"]

        def zakres(a, b):
            od, do = [x for o in zad if (x := o.plan.get(a))], [x for o in zad if (x := o.plan.get(b))]
            return f"{min(od):%Y-%m-%d %H:%M} – {max(do):%Y-%m-%d %H:%M}" if od and do else "brak danych"
        return [*super().podsumowanie(), ("Kodowanie tekstu", self.dane.kodowanie), ("Projekty", ", ".join(o.tekst or o.uchwyt for o in projekty)),
                ("Zadania / powiązania", f"{len(zad)} / {sum(o.typ == 'Powiązanie' for o in self.dane.obiekty)}"),
                ("Daty planowane w pliku", zakres("planowany_start", "planowany_koniec")), ("Daty wczesne w pliku", zakres("wczesny_start", "wczesny_koniec")),
                ("Koniec policzony metodą CPM", ", ".join(f"{v:%Y-%m-%d %H:%M}" for v in c["koniec"].values()) if c["wykonana"] else f"nie policzono: {c['powod']}"),
                ("Zadania krytyczne: w pliku / policzone", f"{len(self.dane.sciezka['zadania']) if self.dane.sciezka['znana'] else 'nie podano'} / {len(c['sciezka']) if c['wykonana'] and c['kryterium_znane'] else 'nie ustalono'}")]

    def arkusze(self):
        def lista(typ):
            return [o for o in self.dane.obiekty if o.typ == typ]

        def czas(v):
            return "" if not v else f"{napis(v['wartosc'])} {v['jednostka']}{'?' if v.get('szacowany') else ''}{' (kalend.)' if v.get('kalendarzowy') else ''}" if v.get("wartosc") is not None else f"{napis(v['godziny'])} h"

        def g(v):
            return v and v.get("godziny")
        kol = [("numer", "Numer"), ("rodzaj", "Rodzaj"), ("planowany_start", "Planowany start"), ("planowany_koniec", "Planowany koniec"), ("rzeczywisty_start", "Rzeczywisty start"),
               ("rzeczywisty_koniec", "Rzeczywisty koniec"), ("wczesny_start", "Wczesny start"), ("wczesny_koniec", "Wczesny koniec"), ("pozny_start", "Późny start"), ("pozny_koniec", "Późny koniec"), ("termin", "Termin"),
               ("postep_%", "Postęp %"), ("krytyczne", "Krytyczne w pliku"), ("kalendarz", "Kalendarz")]
        pc = [("wczesny_start", "CPM: wczesny start"), ("wczesny_koniec", "CPM: wczesny koniec"), ("zapas_calkowity_h", "CPM: zapas [h]"), ("krytyczne", "CPM: krytyczne")]
        zad = ([o.uchwyt, o.warstwa, o.tekst, *(o.plan.get(k) for k, _ in kol), czas(o.plan.get("czas_trwania")), g(o.plan.get("czas_trwania")), g(o.plan.get("pozostalo")),
                g(o.plan.get("zapas_calkowity")), g(o.plan.get("zapas_swobodny")), "; ".join(f"{x['rodzaj']} {x['data'] or ''}".strip() for x in o.plan.get("ograniczenia", [])),
                *((o.plan.get("cpm") or {}).get(k) for k, _ in pc), o.rodzic, o.status] for o in self.zadania())
        nazwy = {o.uchwyt: o.tekst for o in self.zadania()}
        inne = {"Zadanie", "Powiązanie", "Zasób", "Przydział", "Kalendarz"}
        return [
            Arkusz("Zadania", ["Adres", "WBS", "Nazwa", *(n for _, n in kol), "Czas trwania", "Czas trwania [h]", "Pozostało [h]", "Zapas całkowity [h]", "Zapas swobodny [h]", "Ograniczenia",
                               *(n for _, n in pc), "Nadrzędne", "Status"], zad, [16, 16, 50, 12, 18, *[17] * 9, 10, 11, 20, 13, 11, 11, 11, 11, 34, 17, 17, 11, 11, 16, 13]),
            Arkusz("Powiązania", ["Adres", "Poprzednik", "Nazwa poprzednika", "Następnik", "Nazwa następnika", "Typ", "Zwłoka", "Status"],
                   ([o.uchwyt, o.plan.get("poprzednik"), nazwy.get(o.plan.get("poprzednik")), o.plan.get("nastepnik"), nazwy.get(o.plan.get("nastepnik")), o.plan.get("typ"), czas(o.plan.get("zwloka")), o.status]
                    for o in lista("Powiązanie")), [26, 16, 50, 16, 50, 7, 14, 13]),
            Arkusz("Zasoby", ["Adres", "Nazwa", "Dane", "Status"], ([o.uchwyt, o.tekst, o.plan, o.status] for o in lista("Zasób")), [16, 40, 70, 13]),
            Arkusz("Przydziały", ["Adres", "Zadanie", "Zasób", "Dane", "Status"], ([o.uchwyt, o.plan.get("zadanie"), o.plan.get("zasob"), {k: v for k, v in o.plan.items() if k not in ("zadanie", "zasob")}, o.status]
                                                                              for o in lista("Przydział")), [16, 40, 30, 70, 13]),
            Arkusz("Kalendarze", ["Adres", "Nazwa", "Tydzień", "Wyjątki", "Inne", "Status"],
                   ([o.uchwyt, o.tekst, o.plan.get("tydzień"), o.plan.get("wyjątki"), {k: v for k, v in o.plan.items() if k not in ("tydzień", "wyjątki") and v}, o.status] for o in lista("Kalendarz")), [16, 30, 70, 70, 40, 13]),
            Arkusz("Pozostałe", ["Adres", "Typ", "Tekst", "Pola z pliku", "Status"], ([o.uchwyt, o.typ, o.tekst, o.wlasciwosci or o.surowe, o.status] for o in self.dane.obiekty
                                                                             if o.typ not in inne and o.status != STRUKTURA), [20, 22, 40, 90, 13])]

    def sekcje(self):
        po = {o.uchwyt: o for o in self.zadania()}
        w = []
        for tytul, lista, pola in (("Ścieżka krytyczna według pliku", self.dane.sciezka["zadania"], lambda o: o.plan),
                                   ("Ścieżka krytyczna policzona metodą CPM (kontrola)", self.dane.cpm.get("sciezka", []), lambda o: o.plan.get("cpm") or {})):
            if len(lista) > 1000:
                tytul += f" – pierwsze 1000 z {len(lista)} zadań, wszystkie są w Excelu"
            w.append((tytul, ["Adres", "WBS", "Nazwa", "Wczesny start", "Wczesny koniec"],
                      [[u, po[u].warstwa, po[u].tekst, _d(pola(po[u]).get("wczesny_start")), _d(pola(po[u]).get("wczesny_koniec"))] for u in lista[:1000]], ()))
        return w

    def w_kopercie(self):
        return {"sciezka_krytyczna_z_pliku": self.dane.sciezka, "kontrola_cpm": self.dane.cpm}


def _d(x):
    return f"{x:%Y-%m-%d %H:%M}" if x else ""


def _sciezka(h):
    """Ścieżka krytyczna wprost z pliku: flaga albo zapas przy progu podanym w pliku."""
    zad = [o for o in h.obiekty if o.typ == "Zadanie" and o.plan.get("rodzaj") != "sumaryczne"]
    kr = [o for o in zad if o.plan.get("krytyczne")]
    kr.sort(key=lambda o: str(o.plan.get("wczesny_start") or o.plan.get("planowany_start") or "9999"))
    znana = any(o.plan.get("krytyczne") is not None for o in zad)
    kryt = sorted({o.plan["kryterium_krytycznosci"] or "brak kryterium" for o in h.obiekty if "kryterium_krytycznosci" in o.plan}) or ["pole Critical"]
    h.sciezka = {"znana": znana, "kryterium": ", ".join(kryt), "zadania": [o.uchwyt for o in kr]}
    if zad and not znana:
        h.zglos("niepewny", "plik nie zawiera danych o ścieżce krytycznej (flagi albo zapasu z progiem)", typ="ŚCIEŻKA KRYTYCZNA")
    else:
        h.zbiorczo("informacja", "zadania bez informacji, czy są krytyczne", [o for o in zad if znana and o.plan.get("krytyczne") is None])


def _kontrola(h, s):
    """Wynik CPM trafia do osobnych pól; wartości z pliku nigdy nie zmienia."""
    h.cpm = {"wykonana": False, "powod": s.przeszkoda, "pominiete": s.pominiete}

    def koniec(powod):
        h.cpm["powod"] = powod
        h.zglos("niepewny", f"kontroli ścieżki krytycznej metodą CPM nie wykonano: {powod}", typ="ŚCIEŻKA KRYTYCZNA")
    # Pętle zgłaszamy zawsze, także gdy samej kontroli nie da się zrobić.
    petle = cpm.kolejnosc(s.zadania, [(l.pred, l.nast) for l in s.lacza])[1]
    for p in petle:
        h.zglos("niepewny", f"pętla powiązań: {' → '.join([*p, p[0]])}", s.zadania[p[0]].ob)
    if s.przeszkoda or petle or not s.zadania:
        return koniec(s.przeszkoda or ("w powiązaniach jest pętla" if petle else "brak zadań do policzenia"))
    try:
        w, konce, _, zle = cpm.policz(s)
    except (BladKalendarza, OverflowError) as e:
        return koniec(str(e))
    for u, opis in zle:
        h.zglos("niepewny", opis, s.zadania[u].ob)
    porownane, rozne, bez_danych, inny_zapis = 0, 0, [], {}
    for u, d in w.items():
        z = s.zadania[u]
        plan = z.ob.plan
        plan["cpm"] = {**{k: v for k, v in asdict(d).items() if k.startswith(("wcz", "poz"))}, "zapas_calkowity_h": godziny(d.zapas), "krytyczne": d.krytyczne}
        if z.koniec_rz:
            continue  # daty zakończonego zadania pochodzą z pliku, nie ma czego kontrolować
        por, r = False, []
        for pole in ("wczesny_start", "wczesny_koniec", "pozny_start", "pozny_koniec"):
            if z.start_rz and pole.endswith("start"):
                continue
            a, b = plan.get(pole), getattr(d, pole)
            if a:
                por = True
                if abs(z.kal.praca(a, b)) > TOLERANCJA:  # koniec dnia i początek następnego to ta sama chwila pracy
                    r.append(f"{pole} w pliku {_d(a)}, policzony {_d(b)}")
                elif abs((a - b).total_seconds()) > TOLERANCJA:
                    inny_zapis[u] = z.ob
        zap = plan.get("zapas_calkowity")
        if zap:
            por = True
            if abs(zap["godziny"] * 3600 - d.zapas) > TOLERANCJA:
                r.append(f"zapas całkowity w pliku {napis(zap['godziny'])} h, policzony {napis(godziny(d.zapas))} h")
        if None not in (plan.get("krytyczne"), d.krytyczne) and plan["krytyczne"] != d.krytyczne:
            por = True
            r.append(f"krytyczne w pliku: {'tak' if plan['krytyczne'] else 'nie'}, policzone: {'tak' if d.krytyczne else 'nie'}")
        porownane += por
        if not por:
            bez_danych.append(z.ob)
        if r:
            rozne += 1
            h.zglos("różnica", "kontrola CPM: " + "; ".join(r) + (" (kontrola pomija część elementów planu, patrz wpisy „nie uwzględnia”)" if s.pominiete else ""), z.ob)
    h.zbiorczo("informacja", "data w pliku różni się od policzonej tylko o czas wolny od pracy; uznano je za zgodne", list(inny_zapis.values()))
    h.zbiorczo("niepewny", "plik nie zawiera dat wczesnych, późnych ani zapasu; nie ma z czym porównać wyniku CPM", bez_danych)
    kr = sorted((u for u, d in w.items() if d.krytyczne), key=lambda u: w[u].wczesny_start)
    h.cpm |= {"wykonana": True, "powod": "", "policzone": len(w), "porownane": porownane, "zgodne": porownane - rozne, "rozne": rozne,
              "koniec": konce, "kryterium_znane": any(d.krytyczne is not None for d in w.values()), "sciezka": kr}


def przetworz(plik, postep=lambda t: None, kodowanie=None):
    plik = Path(plik).resolve()
    fmt = rozpoznaj(plik)
    if kodowanie and fmt != "XER":
        raise BladCzytnika("kodowanie można wskazać tylko dla XER; w plikach MS Project jest ono zapisane")
    with kopia_robocza(plik, "projekt." + ("mpp" if fmt == "MPP" else "dat")) as (kat, kopia, skrot):
        postep(f"Odczyt {fmt}…")
        if fmt == "XER":
            h, s, spis, niepelny = xer.czytaj(kopia.read_bytes(), kodowanie)
        elif fmt == "MSPDI":
            h, s, spis, niepelny = mspdi.czytaj(kopia.read_bytes())
        elif fmt == "MPP":
            h, s, _, niepelny = mspdi.czytaj(mpp.na_xml(kopia, kat), "mpxj (Java) i lxml")
            spis = {"zadania w MPP": None}  # spis z XML liczyłby wynik mpxj, a nie plik źródłowy
            h.zglos("niepewny", "wartości pochodzą z zamiany MPP na XML przez mpxj; pól pustych w MPP nie da się odróżnić od uzupełnionych przez mpxj", typ="PLIK")
        else:
            raise BladCzytnika("to nie jest harmonogram XER, MS Project XML ani MPP")
    postep("Kontrola ścieżki krytycznej…")
    _sciezka(h)
    _kontrola(h, s)
    bilans.zamknij(h, spis, "adres w pliku", niepelny)
    w = Wynik(plik.name, rw.teraz(), skrot, h, fmt, odcisk(plik) == skrot)
    w.siec = s  # do polecenia opoznienie; do dane.json nie trafia
    return w


def parametry(a):
    """Moduł nie ma własnych opcji; --kodowanie jest wspólne."""


def stan():
    return "MPP: " + ("mpxj i Java są" if mpp.java() and mpp.biblioteki() else "niedostępne, brak " + " i ".join(n for n, j in (("Javy", mpp.java()), ("mpxj", mpp.biblioteki())) if not j))
