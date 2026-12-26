"""Przedmiar z rysunku lub modelu względem kosztorysu. Pozycje łączy wyłącznie plik mapy podany przez użytkownika."""
import collections
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import openpyxl

from kosztorys.model import liczba as liczba_k
from rdzen import wynik as rw
from rdzen.bilans import zamknij
from rdzen.model import NIEPEWNY, Obiekt, Zbior
from rdzen.zapis import Arkusz, zapisz_arkusze
from zestawienia import wspolne
from zestawienia.przedmiar import BEZ_UWAGI, DLUGOSC, DOCELOWE, POLE, SZTUKI as SZT, ZAGN, przedmiar
from zestawienia.wspolne import Blad, przelicz, slad, tekst, zaokr

ZGODNE, ROZNICA, BRAK_P, BRAK_K, NIE = "zgodne", "różnica", "brak w przedmiarze", "brak w kosztorysie", "nie do porównania"
BEZ_MAPY = "bez powiązania w mapie"
# Warunki mapy: pole mapy -> pole obiektu źródłowego przedmiaru
WARUNKI = {"warstwa": "warstwa", "typ": "typ", "nazwa": "nazwa", "miejsce": "miejsce", "zestaw": "zestaw"}
OPIS_POZ = ("pozycja", "lp", "podstawa", "opis", "jm", "ilosc")
KOLUMNY = {"pozycja": "Pozycja kosztorysu", "lp": "Lp.", "podstawa": "Podstawa", "opis": "Opis", "jm": "J.m.", "ilosc": "Ilość w kosztorysie", "wielkosc": "Wielkość", "warstwa": "Warstwa lub typ elementu",
           "typ": "Typ obiektu", "nazwa": "Nazwa (blok, ilość)", "miejsce": "Układ lub kondygnacja", "zestaw": "Zestaw", "atrybut": "Atrybut (NAZWA=wartość)", "mnoznik": "Mnożnik", "jednostka": "Jednostka"}
SZTUKI = {"szt", "sztuka", "sztuk", "sztuki"}


@dataclass
class Wiersz(Obiekt):
    """Jeden wynik porównania: pozycja kosztorysu albo pozycja przedmiaru bez odpowiednika."""
    wynik: str = ""
    lp: str = ""
    podstawa: str = ""
    kosztorys: Decimal | None = None
    przedmiar: Decimal | None = None
    jednostka: str = ""
    roznica: Decimal | None = None
    procent: Decimal | None = None
    adres: str = ""
    zrodla: list = field(default_factory=list)
    uwagi: list = field(default_factory=list)


@dataclass
class Zgodnosc(Zbior):
    parametry: dict = field(default_factory=dict)
    propozycje: list = field(default_factory=list)


class Wynik(wspolne.Wynik):
    POLECENIE = "zgodnosc"

    def liczby(self):
        return collections.Counter(o.wynik for o in self.dane.obiekty)

    def kod(self):
        return int(bool(set(self.liczby()) - {ZGODNE}) or super().kod())

    def wstep(self):
        n = self.liczby()
        w = [", ".join(f"{k}: {n[k]}" for k in (ZGODNE, ROZNICA, BRAK_P, BRAK_K, NIE, BEZ_MAPY) if n[k]) + "."]
        if zz := sum(o.wynik == ZGODNE and o.status == NIEPEWNY for o in self.dane.obiekty):
            w.append(f"UWAGA: wśród zgodnych jest {zz} z zastrzeżeniem (kolumna „Uwagi”), więc ich zgodność nie jest pewna.")
        if self.dane.propozycje:
            w.append(f"Propozycji powiązań do sprawdzenia przez człowieka: {len(self.dane.propozycje)}; NIE są użyte w porównaniu.")
        return w

    def podsumowanie(self):
        p, n = self.dane.parametry, self.liczby()
        return [*((k.capitalize(), f"{p[k]['plik']}, SHA-256 {p[k]['sha256']}") for k in ("przedmiar", "kosztorys")), ("Mapa powiązań", p["mapa"]), ("Kryterium zgodności", p["kryterium"]),
                *((k.capitalize(), n[k]) for k in (ZGODNE, ROZNICA, BRAK_P, BRAK_K, NIE, BEZ_MAPY))]

    def arkusze(self):
        d = self.dane
        return [Arkusz("Zgodność", ["Nr", "Wynik", "Adres w kosztorysie lub nr pozycji przedmiaru", "Lp.", "Podstawa", "Opis", "Dział", "Kosztorys", "Przedmiar", "Jednostka", "Różnica (kosztorys − przedmiar)", "Różnica % przedmiaru", "Uwagi", "Numery obiektów źródłowych"],
                       ([o.uchwyt, o.wynik, o.adres, o.lp, o.podstawa, o.tekst, o.miejsce, o.kosztorys, None if o.przedmiar is None else zaokr(o.przedmiar, 6), o.jednostka,
                         None if o.roznica is None else zaokr(o.roznica, 6), o.procent, "; ".join(o.uwagi), ", ".join(o.zrodla)] for o in d.obiekty), [7, 22, 24, 7, 22, 60, 28, 13, 13, 10, 16, 14, 60, 60]),
                _arkusz_propozycji(d.propozycje)]

    def sekcje(self):
        return [("Porównanie", ["Nr", "Wynik", "Lp.", "Opis", "Kosztorys", "Przedmiar", "Jednostka", "Różnica", "%", "Uwagi"],
                 [[o.uchwyt, o.wynik, o.lp, o.tekst, *("" if x is None else tekst(x) for x in (o.kosztorys, o.przedmiar)), o.jednostka, *("" if x is None else tekst(x) for x in (o.roznica, o.procent)), "; ".join(o.uwagi)] for o in self.dane.obiekty[:500]], (4, 5, 7, 8))]


def _arkusz_propozycji(p):
    return Arkusz("Propozycje (niepewne)", ["Pozycja kosztorysu", "Lp.", "Opis", "Pozycja przedmiaru", "Wielkość", "Warstwa lub typ elementu", "Typ obiektu", "Nazwa", "Ilość w przedmiarze", "Jednostka", "Dlaczego", "Status"],
                  ([x[k] for k in ("pozycja", "lp", "opis", "nr", "wielkosc", "warstwa", "typ", "nazwa", "ilosc", "jednostka", "dlaczego")] + ["PROPOZYCJA – niepotwierdzona, nieużyta"] for x in p), [22, 7, 60, 10, 16, 28, 20, 26, 14, 10, 50, 40])


# --- wejścia ---
def wczytaj_przedmiar(sciezka, **opcje):
    """Wynik polecenia przedmiar albo rysunek lub model, z którego przedmiar dopiero powstaje. Zwraca (źródła, pozycje, opis pochodzenia, {pominiete, podwojne})."""
    d, _ = wspolne.wczytaj(sciezka)
    if d["modul"] == wspolne.MODUL:
        if d.get("polecenie") != "przedmiar":
            raise Blad(f"to jest wynik polecenia „{d.get('polecenie')}”, a potrzebny jest przedmiar: {sciezka}")
        if any(v for v in opcje.values()):
            raise Blad("przedmiar jest już policzony; --jednostka, --uklad, --skala i --z-ukrytymi podaj przy poleceniu przedmiar")
        r = d["dane"]
        zr = [{**z, "wartosc": Decimal(z["wartosc"])} for z in r["zrodla"]]
        poz = [{**o, "ilosc": Decimal(o["ilosc"])} for o in r["obiekty"]]
        return zr, poz, {**r["parametry"]["źródło"], "zastrzeżenia": sum(p["kategoria"] != "informacja" for p in r["problemy"])}, {k: r[k] for k in ("pominiete", "podwojne")}
    w = przedmiar(d, **opcje).dane
    return w.zrodla, [vars(o) for o in w.obiekty], {**slad(d), "zastrzeżenia": sum(p.kategoria != "informacja" for p in w.problemy)}, {"pominiete": w.pominiete, "podwojne": w.podwojne}


def wczytaj_kosztorys(sciezka):
    d, _ = wspolne.wczytaj(sciezka)
    if d["modul"] != "kosztorys":
        raise Blad(f"to nie jest kosztorys: {sciezka} (moduł {d['modul']})")
    return [{**p, "ilosc": liczba_k(p["ilosc"])} for p in d["dane"]["pozycje"]], d


# --- mapa ---
def _napis(v):
    """Tekst z komórki: warstwa „0” wpisana jako liczba zostaje „0”."""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return "" if v is None else str(v).strip()


def wczytaj_mape(plik):
    """[{pola mapy jako tekst, nr}]; wiersze bez wielkości i warunków są w mapie puste."""
    plik = Path(plik)
    if not plik.is_file():
        raise Blad(f"nie ma pliku mapy: {plik}")
    try:
        if plik.suffix.lower() == ".json":
            wiersze = json.loads(plik.read_text("utf-8-sig"), parse_float=Decimal)["powiazania"]
            if not isinstance(wiersze, list) or not all(isinstance(w, dict) for w in wiersze):
                raise ValueError("„powiazania” ma być listą obiektów")
        else:
            wiersze = _mapa_xlsx(plik)
    except Blad:
        raise
    except Exception as e:
        raise Blad(f"nie da się odczytać mapy {plik.name}: {type(e).__name__}: {e}") from e
    wy = []
    for nr, w in enumerate(wiersze, 1):
        nr = w.pop("_wiersz", nr)
        if obce := set(w) - set(KOLUMNY):
            raise Blad(f"mapa, wpis {nr}: nieznane pola: {', '.join(map(str, sorted(obce)))}. Pola: {', '.join(KOLUMNY)}")
        w = {k: _napis(w.get(k)) for k in KOLUMNY}
        if not w["pozycja"] and not w["lp"]:
            raise Blad(f"mapa, wpis {nr}: brak pozycji kosztorysu (pozycja albo lp)")
        w["nr"], w["pusty"] = nr, not any(w[k] for k in ("wielkosc", "mnoznik", "atrybut", *WARUNKI))
        if not w["pusty"]:
            if not w["wielkosc"]:
                raise Blad(f"mapa, wpis {nr}: brak wielkości (np. sztuki, długość, pole)")
            if not any(w[k] for k in ("atrybut", *WARUNKI)):
                raise Blad(f"mapa, wpis {nr}: brak warunku na obiekty; podaj co najmniej jedno z pól: atrybut, {', '.join(WARUNKI)}")
            if w["atrybut"] and "=" not in w["atrybut"]:
                raise Blad(f"mapa, wpis {nr}: atrybut zapisz jako NAZWA=wartość")
            w["mnoznik_d"] = None
            if w["mnoznik"]:
                w["mnoznik_d"] = liczba_k(w["mnoznik"])
                if w["mnoznik_d"] is None or w["mnoznik_d"] <= 0:
                    raise Blad(f"mapa, wpis {nr}: mnożnik nie jest liczbą dodatnią: {w['mnoznik']}")
                if not w["jednostka"]:
                    raise Blad(f"mapa, wpis {nr}: przy mnożniku podaj jednostkę wyniku mnożenia (np. m2 dla długości × wysokości)")
        wy.append(w)
    return wy


def _mapa_xlsx(plik):
    with open(plik, "rb") as f:
        ks = openpyxl.load_workbook(f, data_only=True)
    a = ks["Mapa"] if "Mapa" in ks.sheetnames else ks.worksheets[0]
    w = list(a.iter_rows(values_only=True))
    odw = {v.lower(): k for k, v in KOLUMNY.items()} | {k: k for k in KOLUMNY}
    nag = [odw.get(_napis(v).lower(), _napis(v)) for v in (w[0] if w else ())]
    if "wielkosc" not in nag or not {"pozycja", "lp"} & set(nag):
        raise Blad(f"arkusz „{a.title}” nie wygląda na mapę: w pierwszym wierszu mają być nagłówki {', '.join(KOLUMNY.values())}")
    return [{**{k: v for k, v in zip(nag, x) if k}, "_wiersz": i} for i, x in enumerate(w[1:], 2) if any(_napis(v) for v in x)]


def wzor_mapy(plik, pozycje, poz_przedmiaru):
    """Pusta mapa z listą pozycji kosztorysu; warunki uzupełnia człowiek. Nie nadpisuje istniejącego pliku."""
    plik = Path(plik)
    if plik.exists():
        raise Blad(f"plik już istnieje, nie nadpisuję: {plik}")
    if plik.suffix.lower() not in (".json", ".xlsx"):
        raise Blad("wzór mapy zapisuję jako .xlsx albo .json")
    plik.parent.mkdir(parents=True, exist_ok=True)
    puste = [{**{k: "" for k in KOLUMNY}, "pozycja": p["uchwyt"], **{k: p[k] for k in ("lp", "podstawa", "opis", "jm")}, "ilosc": p["ilosc"]} for p in pozycje]
    prop = propozycje(pozycje, poz_przedmiaru)
    if plik.suffix.lower() == ".json":
        t = {"opis": "Uzupełnij wielkosc i co najmniej jeden warunek (" + ", ".join((*WARUNKI, "atrybut")) + "). Kilka wpisów z tą samą pozycją dodaje się. Mnożnik wymaga jednostki wyniku.",
             "powiazania": [{k: str(v) if isinstance(v, Decimal) else v or "" for k, v in w.items()} for w in puste],
             "propozycje_niepotwierdzone": [{k: str(v) if isinstance(v, Decimal) else v for k, v in x.items()} for x in prop]}
        plik.write_text(json.dumps(t, ensure_ascii=False, indent=1), "utf-8")
    else:
        pomoc = [["Wielkość", "Obowiązkowa: dokładnie taka jak w arkuszu „Pozycje przedmiaru”"], ["Warunki", "Co najmniej jeden: warstwa, typ, nazwa, układ/kondygnacja, zestaw albo atrybut. Wszystkie podane muszą pasować dokładnie; wielkość liter bez znaczenia"],
                 ["Kilka wierszy z tą samą pozycją", "Ilości się dodają"], ["Mnożnik", "Np. wysokość ściany; wtedy Jednostka to jednostka wyniku mnożenia. Mnożnik podaje użytkownik"], ["Jednostka", "Bez mnożnika niepotrzebna: ilości są przeliczane na j.m. kosztorysu"],
                 ["Propozycje", "Podobieństwo słów i ilości; nie są użyte, dopóki nie wpiszesz ich do arkusza „Mapa”"]]
        zapisz_arkusze([Arkusz("Mapa", list(KOLUMNY.values()), ([w[k] for k in KOLUMNY] for w in puste), [20, 7, 24, 60, 8, 14, 20, 28, 20, 26, 24, 24, 26, 10, 11]),
                        Arkusz("Pozycje przedmiaru", ["Nr", "Wielkość", "Warstwa lub typ elementu", "Typ obiektu", "Nazwa", "Układ lub kondygnacja", "Zestaw", "Ilość", "Jednostka", "Obiektów"],
                               ([p[k] for k in ("uchwyt", "wielkosc", "warstwa", "typ", "nazwa", "miejsce", "zestaw", "ilosc", "jednostka", "obiektow")] for p in poz_przedmiaru), [8, 22, 30, 22, 28, 24, 26, 14, 10, 10]),
                        _arkusz_propozycji(prop), Arkusz("Pomoc", ["Pole", "Opis"], pomoc, [32, 110])], plik)
    return len(puste), len(prop)


# --- propozycje ---
def _slowa(t):
    return {w[:5] for w in re.findall(r"[a-ząćęłńóśźż]{4,}", t.lower())}


def _jm(j):
    j = j.strip().rstrip(".").replace("²", "2").replace("³", "3").replace(" ", "")
    return "szt" if j.lower() in SZTUKI else "m" if j.lower() in ("mb", "m.b") else j


def _na(v, z, na):
    return v if z == _jm(na) else przelicz(v, z, _jm(na)) if na else None


def propozycje(pozycje, poz_przedmiaru, ile=3):
    """Najwyżej `ile` kandydatów na pozycję: zgodna jednostka oraz wspólne słowo albo ta sama ilość. Tylko podpowiedź."""
    wy = []
    for p in pozycje:
        kand = []
        for q in poz_przedmiaru:
            v = _na(q["ilosc"], q["jednostka"], p["jm"])
            if v is None:
                continue
            wsp = _slowa(p["opis"]) & _slowa(f"{q['warstwa']} {q['nazwa']} {q['typ']}".replace("_", " ").replace("-", " "))
            rowne = p["ilosc"] is not None and zaokr(v, 2) == zaokr(p["ilosc"], 2)
            if wsp or rowne:
                kand.append((-2 * len(wsp) - rowne, q["uchwyt"], q, "; ".join(filter(None, ("wspólny początek słowa: " + ", ".join(sorted(wsp)) if wsp else "", "ta sama ilość" if rowne else "")))))
        kand.sort(key=lambda k: (k[0], int(k[1][1:])))
        wy += [{"pozycja": p["uchwyt"], "lp": p["lp"], "opis": p["opis"], "nr": q["uchwyt"], **{k: q[k] for k in ("wielkosc", "warstwa", "typ", "nazwa", "ilosc", "jednostka")},
                "dlaczego": dl + (f" (kandydatów razem {len(kand)})" if len(kand) > ile else "")} for _, _, q, dl in kand[:ile]]
    return wy


# --- porównanie ---
def _pasuje(w, z):
    if z["wielkosc"].lower() != w["wielkosc"].lower() or any(w[k] and str(z[p]).lower() != w[k].lower() for k, p in WARUNKI.items()):
        return False
    if w["atrybut"]:
        k, _, v = w["atrybut"].partition("=")
        a = {x.lower(): (y or "").strip().lower() for x, y in z["atrybuty"].items()}
        return a.get(k.strip().lower()) == v.strip().lower()
    return True


def _pominiety(w, x):
    """Czy obiekt pominięty w przedmiarze pasowałby do wpisu mapy (atrybutów, zestawu i nazwy ilości spis pominiętych nie podaje)."""
    if (x["typ"] == "INSERT") != (w["wielkosc"].lower() in (SZT, ZAGN)) and not x["typ"].startswith("Ifc") or x["wielkosc"].lower() not in ("", w["wielkosc"].lower(), *(() if w["wielkosc"].lower() == SZT else ("ilości",))):
        return False
    war = [(w[k].lower(), str(x[k]).lower()) for k in ("warstwa", "typ", "miejsce", "nazwa") if w[k] and x.get(k)]
    return bool(war) and all(a == b for a, b in war)


def _pozycja_mapy(w, po_adresie, po_lp):
    """Pozycja kosztorysu, której dotyczy wpis mapy: po adresie, a bez niego po jedynym numerze."""
    if w["pozycja"]:
        return po_adresie.get(w["pozycja"])
    p = po_lp.get(w["lp"], [])
    if len(p) > 1:
        raise Blad(f"mapa, wpis {w['nr']}: numer {w['lp']} ma {len(p)} pozycji kosztorysu; podaj pole pozycja: {', '.join(x['uchwyt'] for x in p[:5])}")
    return p[0] if p else None


def porownaj(zrodla, poz_przedmiaru, pochodzenie, reszta, pozycje, koszt, mapa, nazwa_mapy, tolerancja=Decimal(0), miejsca=2):
    z = Zgodnosc("Warsztat zgodność", "1")
    znane = {x["wielkosc"].lower() for x in zrodla} | {SZT, ZAGN, DLUGOSC, POLE, *DOCELOWE}   # brak pól w rysunku to wynik, a nie błąd mapy
    pary = [x for x in reszta["podwojne"] if x["a"] != x["b"]]
    niepoliczone = [x for x in reszta["pominiete"] if x["powod"] not in BEZ_UWAGI]
    for w in mapa:
        if not w["pusty"] and w["wielkosc"].lower() not in znane:
            raise Blad(f"mapa, wpis {w['nr']}: w przedmiarze nie ma wielkości „{w['wielkosc']}”. Są: {', '.join(sorted({x['wielkosc'] for x in zrodla}))}")
        if not w["pusty"] and w["mnoznik_d"] is None and w["jednostka"] and any(_na(Decimal(1), x["jednostka"], w["jednostka"]) is None for x in zrodla if x["wielkosc"].lower() == w["wielkosc"].lower()):
            raise Blad(f"mapa, wpis {w['nr']}: jednostka „{w['jednostka']}” nie pasuje do wielkości „{w['wielkosc']}”; bez mnożnika zostaw ją pustą")
    po_adresie, po_lp = {p["uchwyt"]: p for p in pozycje}, collections.defaultdict(list)
    for p in pozycje:
        po_lp[p["lp"]].append(p)
    wpisy, uzyte, uzyte_w = collections.defaultdict(list), set(), collections.defaultdict(set)

    def nowy(wynik, **k):
        o = Wiersz(f"W{len(z.obiekty) + 1}", wynik, k.pop("warstwa", ""), k.pop("miejsce", ""), wynik=wynik, **k)
        z.obiekty.append(o)
        return o

    def niepewny(o, powod):
        o.uwagi.append(powod)
        o.status = NIEPEWNY
        z.zglos("niepewny", powod, o)
    obce = []
    for w in mapa:
        if w["pusty"]:
            continue
        p = _pozycja_mapy(w, po_adresie, po_lp)
        if p is None:
            obce.append(w)
        else:
            wpisy[p["uchwyt"]].append(w)
    for p in pozycje:
        dane = {"lp": p["lp"], "podstawa": p["podstawa"], "tekst": p["opis"], "miejsce": p["miejsce"], "adres": p["uchwyt"], "kosztorys": p["ilosc"], "jednostka": p["jm"]}
        ws = wpisy.get(p["uchwyt"])
        if not ws:
            nowy(BEZ_MAPY, **dane)
            continue
        # Adres wiersza zmienia się po wstawieniu pozycji, więc mapę sprawdzam też po treści.
        niezg = [f"{KOLUMNY[k]} „{w[k]}”" for w in ws for k in ("lp", "podstawa", "opis") if w["pozycja"] and w[k] and " ".join(w[k].split()) != " ".join(str(p[k]).split())]
        if niezg:
            niepewny(nowy(NIE, **dane), "mapa opisuje inną pozycję niż kosztorys pod tym adresem: " + "; ".join(dict.fromkeys(niezg)) + "; popraw mapę")
            continue
        suma, trafione, powody, uwagi, juz, watpliwe = Decimal(0), [], [], [], set(), []
        for w in ws:
            traf = [(i, x) for i, x in enumerate(zrodla) if _pasuje(w, x)]
            if not traf:
                (watpliwe if len(ws) > 1 else uwagi).append(f"wpis mapy {w['nr']} nie pasuje do żadnego obiektu")
            if n := sum(_pominiety(w, x) for x in niepoliczone):
                watpliwe.append(f"suma nie obejmuje obiektów pominiętych w przedmiarze, a pasujących do wpisu mapy {w['nr']}: {n}")
            for i, x in traf:
                if i in juz:
                    powody.append(f"obiekt {x['uchwyt']} pasuje do dwóch wpisów mapy tej pozycji")
                    continue
                juz.add(i)
                if w["mnoznik_d"] is not None:
                    v = _na(x["wartosc"] * w["mnoznik_d"], _jm(w["jednostka"]), p["jm"])
                else:
                    v = _na(x["wartosc"], x["jednostka"], p["jm"])
                if v is None:
                    powody.append(f"jednostki: przedmiar {w['jednostka'] if w['mnoznik_d'] is not None else x['jednostka']}, kosztorys {p['jm'] or 'brak'}")
                    continue
                suma += v
                trafione.append(x)
            if w["mnoznik_d"] is not None and traf:
                uwagi.append(f"wielkość „{w['wielkosc']}” pomnożona przez {w['mnoznik']} → {w['jednostka']} (mnożnik z mapy, podany przez użytkownika)")
        uzyte |= juz
        for i in juz:
            uzyte_w[i].add(p["lp"] or p["uchwyt"])
        # Różne ilości tego samego elementu (np. brutto i netto) nie sumują się do jednej pozycji.
        nazwy = collections.defaultdict(set)
        for x in trafione:
            nazwy[x["uchwyt"], x["wielkosc"]].add(" / ".join(filter(None, (x["zestaw"], x["nazwa"]))))
        if wiele_ilosci := [v for v in nazwy.values() if len(v) > 1]:
            powody.append(f"mapa łączy różne ilości tego samego elementu ({', '.join(sorted(set.union(*wiele_ilosci)))}); podaj w mapie nazwę ilości")
        ob = {(x["uchwyt"], x["jednostka"]) for x in trafione}
        if n := sum(all((u, j) in ob for u in (x["a"], x["b"])) for x in pary for j in [x["jednostka"] or "szt"]):
            watpliwe.append(f"możliwe podwójne policzenie wśród sumowanych obiektów: {n} (arkusz „Możliwe podwójne” przedmiaru)")
        nr_ob = list(dict.fromkeys(zrodla[i]["uchwyt"] for i in sorted(juz)))
        if not juz:
            o = nowy(BRAK_P, **dane, uwagi=uwagi)
        elif powody or p["ilosc"] is None:
            o = nowy(NIE, **dane, zrodla=nr_ob, uwagi=uwagi)
            for t in dict.fromkeys([*powody, *(["kosztorys nie podaje ilości"] if p["ilosc"] is None else [])]):
                niepewny(o, t)
        else:
            r = p["ilosc"] - suma
            zgodne = zaokr(p["ilosc"], miejsca) == zaokr(suma, miejsca) or abs(r) * 100 <= tolerancja * abs(suma)
            o = nowy(ZGODNE if zgodne else ROZNICA, **dane, przedmiar=suma, roznica=r, procent=zaokr(r * 100 / suma, 2) if suma else None, zrodla=nr_ob, uwagi=uwagi)
            if zgodne and r:
                o.uwagi.append("zgodne w granicach przyjętego kryterium; różnica niezerowa")
            if not suma:
                o.uwagi.append("przedmiar równy 0, procentu nie podano")
        for t in dict.fromkeys(watpliwe):
            niepewny(o, t)
        st = collections.Counter(x["status"] for x in trafione if x["status"] != "odczytany")
        if st:
            niepewny(o, "obiekty odczytane niepewnie lub częściowo: " + ", ".join(f"{a}: {b}" for a, b in st.items()))
        if p["status"] not in ("", "odczytany"):
            niepewny(o, f"pozycja kosztorysu ma status odczytu: {p['status']}")
    for w in obce:
        nowy(BRAK_K, tekst=w["opis"] or None, lp=w["lp"], podstawa=w["podstawa"], adres=w["pozycja"], uwagi=[f"wpis mapy {w['nr']} wskazuje pozycję, której nie ma w kosztorysie"])
    # Reszta przedmiaru: pozycje, których mapa nie objęła w całości
    wg = collections.defaultdict(list)
    for i, x in enumerate(zrodla):
        if i not in uzyte:
            wg[x["pozycja"]].append(x)
    for q in poz_przedmiaru:
        if x := wg.get(q["uchwyt"]):
            v = sum((y["wartosc"] for y in x), Decimal(0))
            czesc = "" if len(x) == q["obiektow"] else f"; dotyczy {len(x)} z {q['obiektow']} obiektów pozycji"
            nowy(BRAK_K, tekst=" / ".join(filter(None, (q["wielkosc"], q["nazwa"], q["warstwa"], q["typ"]))), miejsce=q["miejsce"], adres=q["uchwyt"], przedmiar=v, jednostka=q["jednostka"], zrodla=list(dict.fromkeys(y["uchwyt"] for y in x)),
                 uwagi=["pozycja przedmiaru nieobjęta mapą" + czesc])
    wiele = sorted({tuple(sorted(v)) for v in uzyte_w.values() if len(v) > 1})
    if wiele:
        z.zglos("informacja", "te same obiekty i wielkości są użyte w kilku pozycjach kosztorysu: " + "; ".join(" i ".join(x) for x in wiele[:10]) + (f" (razem zestawów {len(wiele)})" if len(wiele) > 10 else ""), typ="MAPA", ile=len(wiele))
    if pochodzenie["zastrzeżenia"]:
        z.zglos("ostrzeżenie", f"przedmiar ma zastrzeżenia (wpisów: {pochodzenie['zastrzeżenia']}), np. obiekty pominięte lub możliwe podwójne; sprawdź jego raport", typ="PRZEDMIAR")
    if not koszt["dane"]["bilans"].get("zgodny"):
        z.zglos("ostrzeżenie", "odczyt kosztorysu jest niepełny (bilans się nie zgadza)", typ="KOSZTORYS")
    if not mapa:
        z.zglos("ostrzeżenie", "nie podano mapy: żadnej pozycji nie porównano", typ="MAPA")
    bez = [p for p in pozycje if not wpisy.get(p["uchwyt"])]
    z.propozycje = propozycje(bez, poz_przedmiaru)
    z.parametry = {"przedmiar": pochodzenie, "kosztorys": slad(koszt), "mapa": nazwa_mapy or "brak", "kryterium": f"zgodne, gdy ilości są równe po zaokrągleniu do {miejsca} miejsc albo różnica nie przekracza {tolerancja}% przedmiaru"}
    z.jednostki = {"nazwa": "według j.m. pozycji kosztorysu"}
    zamknij(z, {"pozycje kosztorysu": (len(pozycje), sum(o.adres in po_adresie and o.wynik != BRAK_K for o in z.obiekty)),
                "wartości w przedmiarze": (len(zrodla), len(uzyte) + sum(len(x) for x in wg.values()))}, "numer")
    return Wynik(f"{pochodzenie['plik']} ↔ {koszt['plik']}", rw.teraz(), f"przedmiar: {pochodzenie['sha256']}, kosztorys: {koszt['sha256']}", z, "ZGODNOŚĆ")
