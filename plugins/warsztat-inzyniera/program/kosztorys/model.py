"""Zbiór kosztorysu i rachunki: wyłącznie Decimal, zaokrąglenie do groszy połówką w górę."""
import collections
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Context, Decimal

from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, ODCZYTANY, Zbior

GROSZ = Decimal("0.01")
_CTX = Context(prec=200, rounding=ROUND_HALF_UP)
_WAGA = {ODCZYTANY: 0, NIEPEWNY: 1, CZESCIOWY: 2, NIEODCZYTANY: 3}


def zaokr(d):
    return d.quantize(GROSZ, context=_CTX)


def liczba(v):
    """Decimal albo None. W tekście przecinek i kropka to znak dziesiętny, a gdy są oba – ostatni z nich."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float, Decimal)):
        t = repr(v) if isinstance(v, float) else str(v)
    elif isinstance(v, str):
        t = re.sub(r"(?i)\s*(zł|pln|eur|€)\.?$", "", v.strip())
        if re.fullmatch(r"[+-]?\d{1,3}([ \u00a0\u202f]\d{3})+([.,]\d+)?", t):
            t = re.sub(r"[ \u00a0\u202f]", "", t)
        if re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+,\d+", t):
            t = t.replace(".", "")
        elif re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+\.\d+", t):
            t = t.replace(",", "")
        t = t.replace(",", ".")
        if not re.fullmatch(r"[+-]?\d+(\.\d*)?([eE][+-]?\d{1,3})?", t, re.ASCII):
            return None
    else:
        return None
    try:
        d = Decimal(t)
    except ArithmeticError:
        return None
    return d if d.is_finite() and abs(d.adjusted()) <= 40 else None


@dataclass
class Kosztorys(Zbior):
    """pozycje, działy i sumy powtarzają treść obiektów w postaci gotowej do liczenia (kwoty i ilości jako Decimal)."""
    pozycje: list = field(default_factory=list)
    dzialy: list = field(default_factory=list)
    sumy: list = field(default_factory=list)
    kolumny: list = field(default_factory=list)   # XLSX: jak zrozumiano nagłówki tabel

    def __post_init__(self):
        self._grupy = collections.Counter()
        self.ile_pol = 0  # ATH: przeczytane pola, do bilansu

    def grupa(self, kategoria, powod, ob=None, typ="", warstwa=""):
        """Jeden wpis na wiele jednakowych przypadków; do raportu trafia w zakoncz()."""
        self._grupy[kategoria, powod, ob.typ if ob else typ, ob.warstwa if ob else warstwa] += 1

    def uwaga(self, ob, status, kategoria, powod, grupowo=False):
        """Wpis do raportu razem ze zmianą statusu; status nigdy się nie poprawia."""
        if _WAGA[status] > _WAGA.get(ob.status, 0):
            ob.status = status
        if grupowo:
            self.grupa(kategoria, powod, ob)
        else:
            self.zglos(kategoria, powod, ob)

    def pozycja(self, ob, **pola):
        p = {"uchwyt": ob.uchwyt, "miejsce": ob.miejsce, "lp": "", "podstawa": "", "opis": "", "jm": "", "ilosc": None, "cena": None,
             "wartosc": None, "wartosc_wyliczona": None, **pola, "status": ""}
        self.pozycje.append(p)
        return p

    def zakoncz(self):
        for (kat, powod, typ, warstwa), n in self._grupy.items():
            self.zglos(kat, powod, typ=typ, warstwa=warstwa, ile=n)
        self._grupy.clear()
        statusy = {o.uchwyt: o.status for o in self.obiekty}
        for p in self.pozycje:
            p["status"] = statusy[p["uchwyt"]]
