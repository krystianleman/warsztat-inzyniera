"""Wartości z pliku danych: teksty, daty, liczby z odwołań i wzorów. Każda ma ślad, a pusta lub niepewna trafia do braków."""
import argparse
import ast
import contextlib
import datetime
import decimal
import hashlib
import io
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

from rdzen import policz, rejestr
from rdzen.pytaj import POLA, filtry, wczytaj, wybierz

ZNAK = "DO UZUPEŁNIENIA"
SPRAWDZ = ZNAK + ": sprawdzić"
PUSTE = re.compile(r"[\s.…_?\u00ad\u200b-\u200f\u2060\ufeff]*|do uzupełnienia", re.I)  # także znaki, których nie widać
LUKA = re.compile(r"\.{4,}|…{2,}|_{3,}|\?{3,}|do uzupełnienia", re.I)  # niewypełnione miejsce w środku tekstu
NIE_DOTYCZY = ("nie dotyczy", "n/d", "nd", "nd.", "n.d.", "-", "–", "—")
NIEDOZWOLONE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")  # tych znaków XML nie zapisze
MAX_ADRESOW = 1000
KLUCZE = {"z": {"z", "lista", "filtry", "pole", "dzialanie", "na", "jednostka_zrodla", "miejsca"},
          "wzor": {"wzor", "dane", "jednostka", "miejsca"}, "tekst": {"tekst", "liczby"}, "wartosc": {"wartosc", "jednostka", "na", "miejsca"}}


class Wartosc(NamedTuple):
    tekst: str = ""
    brak: str = ""                  # napis wyróżniony w dokumencie
    liczba: Decimal | None = None
    jednostka: str = ""
    powod: str = ""


def napis(x):
    """Liczba po polsku: przecinek i twarda spacja co trzy cyfry."""
    if x.adjusted() > 30 or x.as_tuple().exponent < -30:
        raise ValueError("liczba poza zakresem dokumentu")
    return format(x, ",f").replace(",", "\u00a0").replace(".", ",")


def zaokr(x, miejsca):
    """Bez podanych miejsc: dokładnie, a ułamek okresowy do 12 miejsc."""
    if miejsca is None:
        with decimal.localcontext(prec=80):
            return Decimal(policz._tekst(x if x == x.to_integral() else x.quantize(Decimal("1e-12"), decimal.ROUND_HALF_UP).normalize()))
    if isinstance(miejsca, bool) or not isinstance(miejsca, int) or not 0 <= miejsca <= 12:
        raise ValueError("miejsca: liczba całkowita od 0 do 12")
    with decimal.localcontext(prec=80):
        return policz._zaokr(x, miejsca) + 0


def specjalny(v):
    """Rodzaj zapisu wartości w postaci słownika albo None."""
    return next((k for k in KLUCZE if k in v), None) if isinstance(v, dict) else None


def fizyczna(j):
    """Jednostka z tabeli rdzenia (m, m2, kg…), czyli nie sztuki ani komplety."""
    return any(policz._norm(j) in t for t in policz.JEDNOSTKI.values())


def _rozne(jednostki):
    """Jednostki, które bez przeliczenia dają zły wynik: ta sama wielkość (kg i t) albo różna podstawa długości (mm i m2)."""
    jj, dl = sorted({policz._norm(j) for j in jednostki if j}), policz.JEDNOSTKI["długość"]
    podstawa = {j: j if j in dl else j[:-1] for j in jj if j in dl or j[-1] in "23" and j[:-1] in dl}
    if len(set(podstawa.values())) > 1:
        return list(podstawa)
    return next(([j for j in jj if j in t] for t in policz.JEDNOSTKI.values() if len({t[j] for j in jj if j in t}) > 1), [])


def wczytaj_dane(plik):
    def pary(p):
        d = dict(p)
        if len(d) != len(p):
            raise ValueError("powtórzony klucz: " + ", ".join(sorted({k for k, _ in p if [x for x, _ in p].count(k) > 1})))
        return d

    def stala(x):
        raise ValueError(f"niedozwolona liczba: {x}")
    surowe = Path(plik).read_bytes()
    d = json.loads(surowe.decode("utf-8-sig"), parse_float=Decimal, parse_constant=stala, object_pairs_hook=pary)
    if not isinstance(d, dict):
        raise ValueError("plik danych ma zawierać obiekt {…}")
    return d, hashlib.sha256(surowe).hexdigest()


class Zrodlo:
    """Zamienia wartości z danych na tekst i zbiera ślad liczb oraz braki."""

    def __init__(self, folder):
        self.folder, self.slad, self.braki = Path(folder), [], []

    def brak(self, adres, powod, wymagane=True):
        self.braki.append({"pole": adres, "powod": powod, **({"nieobowiązkowe": True} if wymagane is False else {})})

    def wartosc(self, v, adres, typ="tekst", wymagane=True, zapisz=True):
        """wymagane=None: nie wiadomo (własny szablon), więc „nie dotyczy” jest zwykłą treścią."""
        slad = {}
        try:
            w = self._wartosc(v, typ, slad)
        except (ValueError, RecursionError, MemoryError, decimal.DecimalException) as e:
            slad = {}
            w = Wartosc("", ZNAK, powod=(str(e) if isinstance(e, ValueError) else "") or f"nie da się policzyć ({type(e).__name__})")
        if wymagane and not w.powod and w.tekst.strip().lower() in NIE_DOTYCZY:
            w = w._replace(brak=SPRAWDZ, powod=f"pole wymagane, a wpisano „{w.tekst.strip()}”")
        if w.powod and zapisz:
            self.brak(adres, w.powod, wymagane)
        if slad or re.search(r"\d", w.tekst):
            self.slad.append({"pole": adres, "w_dokumencie": w.tekst, **(slad or {"pochodzenie": "podane przez użytkownika"})})
        return w

    def _wartosc(self, v, typ, slad):
        rodzaj = specjalny(v)
        if isinstance(v, (list, dict)) and not rodzaj:
            if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                return self._wartosc("\n".join(v), typ, slad)
            raise ValueError("puste" if not v else "nieobsługiwany zapis wartości")
        if not rodzaj:
            w = self._prosta(v, typ)
        else:
            obce = set(v) - KLUCZE[rodzaj] - {"niepewne", "uwaga"}
            if obce:
                raise ValueError(f"nieznane klucze wartości: {', '.join(sorted(obce))}")
            w = {"z": self._z, "wzor": self._wzor, "tekst": self._tekst, "wartosc": self._reczna}[rodzaj](v, typ, slad)
            if v.get("niepewne") and w.tekst:
                w = w._replace(brak=SPRAWDZ, powod="; ".join(x for x in (w.powod, str(v.get("uwaga") or "oznaczone jako niepewne")) if x))
        if typ == "liczba" and w.tekst and w.liczba is None:
            return w._replace(brak=SPRAWDZ, powod="to nie jest liczba w jednoznacznym zapisie")
        if typ == "data" and rodzaj not in (None, "wartosc") and not w.powod:
            return w._replace(brak=SPRAWDZ, powod="data ma być tekstem RRRR-MM-DD")
        # Także zapis, którego rdzeń nie czyta jako liczby („12 500,50”).
        if typ == "kwota" and re.search(r"\d", w.tekst) and not w.jednostka and not re.search(r"[^\W\d_]|[€$£%]", w.tekst) and not w.powod:
            return w._replace(brak=SPRAWDZ, powod="liczba bez jednostki")
        return w

    def _prosta(self, v, typ):
        if v is None:
            return Wartosc("", ZNAK, powod="puste")
        if typ == "data" and isinstance(v, (bool, int, Decimal)) or typ == "kwota" and isinstance(v, bool):
            return Wartosc(str(v), SPRAWDZ, powod="nieczytelna data (zapis RRRR-MM-DD)" if typ == "data" else "to nie jest kwota")
        if isinstance(v, bool):
            return Wartosc("tak" if v else "nie")
        if isinstance(v, (int, Decimal)):
            return Wartosc(napis(Decimal(v)), liczba=Decimal(v))
        if not isinstance(v, str):
            raise ValueError("nieobsługiwany zapis wartości")
        if PUSTE.fullmatch(v):
            return Wartosc("", ZNAK, powod="puste")
        if NIEDOZWOLONE.search(v):
            return Wartosc(NIEDOZWOLONE.sub("\ufffd", v), SPRAWDZ, powod="niedozwolone znaki sterujące zastąpiono znakiem \ufffd")
        v = v.replace("\r\n", "\n").replace("\r", "\n")
        if typ == "data":
            for f in ("%Y-%m-%d", "%d.%m.%Y"):
                with contextlib.suppress(ValueError):
                    return Wartosc(f"{datetime.datetime.strptime(v.strip(), f):%d.%m.%Y}")
            return Wartosc(v) if v.strip().lower() == "nie dotyczy" else Wartosc(v, SPRAWDZ, powod="nieczytelna data (zapis RRRR-MM-DD)")
        luka = LUKA.search(v)
        return Wartosc(v, SPRAWDZ if luka else "", policz.liczba(v) if typ in ("liczba", "kwota") else None, powod=f"niewypełnione miejsce w tekście: {luka[0][:20]}" if luka else "")

    def _reczna(self, v, typ, slad):
        w = self._prosta(v["wartosc"], typ)
        j, na = str(v.get("jednostka") or ""), str(v.get("na") or "")
        if not w.tekst:
            return w
        x = policz.liczba(v["wartosc"]) if j or na or "miejsca" in v else w.liczba
        if (j or na or "miejsca" in v) and x is None:
            raise ValueError(f"to nie jest liczba w jednoznacznym zapisie: {w.tekst}")
        if x is None:
            return w
        slad.update(pochodzenie="podane przez użytkownika", wartosc=str(x), jednostka=j, **({"miejsca": v["miejsca"]} if "miejsca" in v else {}))
        if na:
            with decimal.localcontext(prec=50):
                x, j = x * policz.mnoznik(j, na), na
            slad["przeliczono"] = f"na {na}: {policz._tekst(x)} (rdzen.policz.mnoznik)"
        y = zaokr(x, v.get("miejsca")) if "miejsca" in v or na else x
        return w._replace(tekst=f"{napis(y)}\u00a0{j}".rstrip("\u00a0"), liczba=y, jednostka=j)

    def _tekst(self, v, typ, slad):
        w, liczby = self._prosta(v["tekst"], "tekst"), v.get("liczby") or {}
        if not isinstance(liczby, dict):
            raise ValueError("„liczby” mają być słownikiem")
        czesci, uwagi = {}, [w.powod] if w.powod else []
        for k, x in liczby.items():
            s = {}
            try:
                cz = self._wartosc(x, "tekst", s)
            except (ValueError, decimal.DecimalException) as e:  # reszta zdania zostaje w dokumencie
                s, cz = {}, Wartosc("", ZNAK, powod=str(e) or type(e).__name__)
            czesci[k] = cz.tekst or f"[{ZNAK}]"
            slad.setdefault("liczby", {})[k] = {"w_dokumencie": cz.tekst, **(s or {"pochodzenie": "podane przez użytkownika"})}
            uwagi += [f"{k}: {cz.powod}"] if cz.powod else []
        nazwy = re.findall(r"\{([^{}]*)\}", w.tekst)
        uwagi += [f"brak liczby „{n}”" for n in nazwy if n not in czesci] + [f"liczba „{k}” nieużyta w tekście" for k in czesci if k not in nazwy]
        t = re.sub(r"\{([^{}]*)\}", lambda m: czesci.get(m[1], f"[{ZNAK}]"), w.tekst)
        if slad:
            slad["pochodzenie"] = "tekst podany przez użytkownika, liczby według wykazu"
        return Wartosc(t, (w.brak or SPRAWDZ) if uwagi else "", powod="; ".join(uwagi))

    def _wzor(self, v, typ, slad):
        dane, uwagi, jedn, opis = {}, [], {}, {}
        if not isinstance(v["wzor"], str) or not v["wzor"].strip():
            raise ValueError("puste")
        if "#" in v["wzor"]:  # dla Pythona „#” zaczyna komentarz, więc reszta wzoru zniknęłaby po cichu
            raise ValueError("niedozwolony znak „#” we wzorze")
        if not isinstance(v.get("dane") or {}, dict):
            raise ValueError("„dane” wzoru mają być słownikiem {nazwa: liczba}")
        for k, x in (v.get("dane") or {}).items():
            s = {}
            w = self._wartosc(x, "liczba", s)
            if w.liczba is None:
                raise ValueError(f"brak liczby „{k}” we wzorze: {w.powod}")
            dane[k], jedn[k] = w.liczba, w.jednostka
            opis[k] = {"uzyto": str(w.liczba), "jednostka_uzyta": w.jednostka, **(s or {"pochodzenie": "podane przez użytkownika"})}  # po przeliczeniu i zaokrągleniu
            uwagi += [f"{k}: {w.powod}"] if w.powod else []
        # Wymiaru całego wzoru program nie sprawdza, tylko mieszanie jednostek bez przeliczenia.
        j = str(v.get("jednostka") or "")
        if zle := _rozne(jedn.values()):
            raise ValueError(f"wzór miesza jednostki: {', '.join(zle)}; przelicz je przez „na”")
        if zle := _rozne([*jedn.values(), j]):
            uwagi.append(f"wzór nie przelicza jednostek danych na jednostkę wyniku ({', '.join(zle)}); przelicz dane przez „na”")
        wynik = policz.oblicz(v["wzor"], dane)
        y = zaokr(wynik, v.get("miejsca"))
        slad.update(pochodzenie="skrypt", metoda="rdzen.policz.oblicz", wzor=v["wzor"], dane=opis, wartosc=str(zaokr(wynik, None)), miejsca=v.get("miejsca"),
                    jednostka=j + " (podana, niesprawdzona)" if j else "")
        return Wartosc(f"{napis(y)}\u00a0{j}".rstrip("\u00a0"), SPRAWDZ if uwagi else "", y, j, "; ".join(uwagi))

    def _z(self, v, typ, slad):
        co, pole, f = v.get("dzialanie"), v.get("pole"), v.get("filtry") or {}
        if co not in ("suma", "liczba", "min", "max"):
            raise ValueError("„dzialanie” ma być jednym z: suma, liczba, min, max")
        if not v.get("lista") or (co != "liczba" and not pole):
            raise ValueError("odwołanie wymaga pól „lista” i „pole”")
        if not isinstance(f, dict) or set(f) - {*POLA, "uchwyt", "szukaj", "niewidoczne"}:
            raise ValueError(f"filtry: dozwolone {', '.join((*POLA, 'uchwyt', 'szukaj', 'niewidoczne'))}")
        if co == "liczba" and v.get("na"):
            raise ValueError("liczba sztuk nie ma jednostki do przeliczenia („na”)")
        if not isinstance(f.get("niewidoczne", False), bool):
            raise ValueError("filtr „niewidoczne” ma być true albo false")
        cel = self.folder / str(v["z"])
        argi = [str(cel), str(v["lista"]), *(f"--{k}={x}" for k, x in f.items() if k != "niewidoczne"), *(["--niewidoczne"] if f.get("niewidoczne") else [])]
        bledy, wiersze = io.StringIO(), []
        try:
            with contextlib.redirect_stderr(bledy):
                p = argparse.ArgumentParser(prog="odwołanie", allow_abbrev=False)
                filtry(p)
                a = p.parse_args(argi)
                d = wczytaj(a.folder, p)
                r = d["dane"]
                _, traf = wybierz(a, p, r, rejestr.pytania(d.get("modul")), (pole,) if pole else ())
                if co != "liczba":
                    policz.policz([*argi, f"--pole={pole}", *([f"--z={v['jednostka_zrodla']}"] if v.get("jednostka_zrodla") else []), *([f"--na={v['na']}"] if v.get("na") else [])], wiersze.append)
        except SystemExit:
            raise ValueError(re.sub(r"^.*?error: ", "", bledy.getvalue().strip().splitlines()[-1])) from None
        # O ukrytych i blokach ostrzega niżej ta funkcja, bo dotyczy to także działania „liczba”.
        uwagi = [w.removeprefix("# UWAGA: ") for w in wiersze if w.startswith("# UWAGA") and "obiekty ukryte" not in w and "z definicji bloków" not in w]
        if co == "liczba":
            if pole:
                wszystkie = len(traf)
                traf = [o for o in traf if policz.liczba(policz._pole(o, pole)) is not None]
                uwagi += [f"{wszystkie - len(traf)} trafień nie ma liczby w polu „{pole}” i nie weszło do wyniku; do liczenia sztuk usuń „pole”"] if wszystkie > len(traf) else []
            x, j, dod = Decimal(len(traf)), "", {}
            statusy = sum(o.get("status") not in (None, "odczytany") for o in traf)
            uwagi += [f"wśród trafień są pozycje do sprawdzenia: {statusy}"] if statusy else []
            uwagi += [] if r["bilans"].get("zgodny") else ["bilans pliku nie zgadza się, więc wynik może być niepełny"]
            uwagi += [] if traf else ["zero trafień"]
        else:
            grupy = [json.loads(w) for w in wiersze if w.startswith("{")][:-1]
            if len({g.get("nazwa") for g in grupy}) > 1:
                raise ValueError(f"wybór łączy różne wielkości ({', '.join(str(g.get('nazwa')) for g in grupy[:6])}); zawęź filtrem „nazwa”")
            if len(grupy) != 1:
                raise ValueError("brak liczb do policzenia" if not grupy else "pozycje mają różne jednostki: " + "; ".join(f"{g['jednostka']}: {g['pozycji']} poz." for g in grupy))
            x, j, dod = Decimal(grupy[0][co]), grupy[0]["jednostka"], {k: grupy[0][k] for k in ("pozycji", "przeliczono") if k in grupy[0]}
            if j == "nieustalona":
                j, uwagi = "", [*uwagi, "wynik nie podaje jednostki; podaj ją w „jednostka_zrodla”"]
        if ukryte := sum(bool(o.get("niewidoczny")) for o in traf) if not f.get("niewidoczne") else 0:
            uwagi.append(f"wśród trafień są obiekty ukryte lub niewidoczne: {ukryte}")
        if f.get("niewidoczne") and not rejestr.jest(d.get("modul")):
            uwagi.append(f"brak modułu „{d.get('modul')}”, więc filtr „niewidoczne” może pominąć obiekty")
        if bloki := sum(str(o.get("miejsce", "")).startswith("blok:") for o in traf) if not {"miejsce", "uchwyt"} & set(f) else 0:
            uwagi.append(f"wśród trafień są obiekty z definicji bloków, a nie wstawień: {bloki}; zawęź przez „miejsce”")
        y = zaokr(x, v.get("miejsca"))
        plik = cel / "dane.json" if cel.is_dir() else cel
        adresy = [str(o.get("uchwyt") or "?") for o in traf]
        slad.update(pochodzenie="skrypt", metoda=f"rdzen.policz: {co}", wynik=str(plik.resolve()), sha256_wyniku=hashlib.sha256(plik.read_bytes()).hexdigest(), plik=d.get("plik", ""), sha256_pliku=d.get("sha256", ""),
                    lista=v["lista"], filtry=f, pole_wyniku=pole, wartosc=str(x), jednostka=j, miejsca=v.get("miejsca"), trafien=len(traf), adresy=adresy[:MAX_ADRESOW], **dod,
                    **({"jednostka_zrodla": f"{v['jednostka_zrodla']} (podana przez użytkownika)"} if v.get("jednostka_zrodla") else {}),
                    **({"adresow_pominietych": len(adresy) - MAX_ADRESOW} if len(adresy) > MAX_ADRESOW else {}), **({"uwagi": uwagi} if uwagi else {}))
        return Wartosc(f"{napis(y)}\u00a0{j}".rstrip("\u00a0"), SPRAWDZ if uwagi else "", y, j, "; ".join(uwagi))
