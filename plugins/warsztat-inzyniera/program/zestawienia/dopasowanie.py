"""Dopasowanie rekordów dwóch wersji: najpierw po adresie, potem po treści. Czego nie da się rozstrzygnąć, jest opisane, a nie wybrane."""
import bisect
import collections
import math
import re
from dataclasses import dataclass, field
from decimal import Decimal

# Pola wskazujące inny rekord: przy zapisie pliku od nowa zmieniają się bez zmiany treści
ODWOLANIA = {"uchwyt", "rodzic", "rekord", "typ_elementu", "miejsce_z", "uchwyt_zadania", "obiekty_źródłowe", "blok_graficzny", "geometry", "atrybuty_bloku", "numer sekcji", "id"}
# Odwołania, których zmiana przy tym samym adresie obiektu jest zmianą treści
ISTOTNE = {("rodzic",), ("typ_elementu",), ("geometria", "blok")}
ANONIM = re.compile(r"(?:blok: )?\*[A-Za-z]\d+")          # numery bloków anonimowych CAD program nadaje sam
NUMER = re.compile(r"#\d+")
REKORD = re.compile(r"#\d+ Ifc\w+")            # samo „#12” w tekście to np. średnica pręta, więc nie jest tu odwołaniem
TRESC = {"tekst", "tekst_surowy", "atrybuty", "komórki"}  # treść wpisana przez człowieka nigdy nie jest odwołaniem
WIERSZOWY = re.compile(r"(w|s|str)\. ?\d|.*!\d+$|/|#\d|strona ")   # adres mówi o położeniu w pliku, a nie o tożsamości
KODY_UCHWYTOW = {5, 105, 1005, *range(320, 370), *range(390, 400), 480, 481}


def pusty(v):
    return v is None or v == [] or v == {}


def to_liczba(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def odwolanie(sciezka, v, o):
    """Czy wartość jest adresem innego rekordu albo numerem nadanym przez program."""
    if TRESC & set(sciezka[:2]):
        return False
    k = sciezka[-1] if isinstance(sciezka[-1], str) else next((x for x in reversed(sciezka) if isinstance(x, str)), "")
    if k in ODWOLANIA or k.endswith("_handle") or k == "opis" and o.get("typ") == "LEADER" or k == "blok" and o.get("typ") in ("MULTILEADER", "MLEADER"):
        return True
    if isinstance(v, str) and (ANONIM.fullmatch(v) or REKORD.fullmatch(v)):
        return True
    if sciezka[0] == "surowe" and len(sciezka) == 3 and sciezka[2] == 1:  # [kod DXF, wartość]
        kod = o["surowe"][sciezka[1]][0]
        return to_liczba(kod) and kod in KODY_UCHWYTOW
    return False


def liscie(v, o, sciezka=()):
    """(ścieżka, wartość) bez pustych; ten sam porządek niezależnie od kolejności pól w pliku."""
    if pusty(v):
        return
    if isinstance(v, dict):
        for k in sorted(v):
            yield from liscie(v[k], o, (*sciezka, k))
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from liscie(x, o, (*sciezka, i))
    else:
        yield sciezka, "@" if odwolanie(sciezka, v, o) else v


def _wybierz(o, pola):
    """Część rekordu; pole po kropkach. None, gdy ostatniego (rozstrzygającego) pola nie ma."""
    w = {}
    for p in pola:
        v = o
        for k in p.split("."):
            v = v.get(k) if isinstance(v, dict) else None
        w[p] = v
    return None if pusty(v) or v == "" else w


@dataclass
class Rek:
    o: dict
    adres: str
    staly: bool                                  # adres unikatowy i niezależny od położenia w pliku
    uwagi: list = field(default_factory=list)


class _Indeks:
    """Rekordy o tej samej treści nieliczbowej, uporządkowane po sumie liczb, żeby szukać z prawdziwą tolerancją, a nie po zaokrągleniu."""
    def __init__(self, reki, tol, pola=None):
        self.tol, self.reki, self.klucze, self.grupy = tol, reki, {}, collections.defaultdict(list)
        for i, r in enumerate(reki):
            o = _wybierz(r.o, pola) if pola else r.o
            if o is None:
                continue
            sz, li = [], []
            for s, v in liscie(o, r.o):
                if to_liczba(v):
                    li.append(v)
                    sz.append((s, None))
                else:
                    sz.append((s, type(v).__name__, v))
            self.klucze[i] = k = (tuple(sz), tuple(li), math.fsum(li))
            self.grupy[k[0]].append((k[2], i))
        for g in self.grupy.values():
            g.sort()

    def rowne(self, klucz):
        """Numery rekordów o tej samej treści co klucz z drugiego indeksu."""
        sz, li, s = klucz
        g = self.grupy.get(sz, ())
        luz = float(self.tol) * len(li) + 1e-9 * abs(s) + 1e-12
        w = []
        for i in range(bisect.bisect_left(g, (s - luz, -1)), len(g)):
            if g[i][0] > s + luz:
                break
            if all(bliskie(a, b, self.tol) for a, b in zip(li, self.klucze[g[i][1]][1])):
                w.append(g[i][1])
        return w


def bliskie(a, b, tol):
    return a == b or abs(Decimal(str(a)) - Decimal(str(b))) <= tol


@dataclass
class Para:
    a: Rek
    b: Rek
    jak: str
    po_adresie: bool
    jedyna: bool = True      # False: jeden z kilku jednakowych, wybrany dowolnie


def dopasuj(ra, rb, tol, etapy, slaby=None, tryb="auto"):
    """Zwraca (pary, zostało w A, zostało w B, opis trybu). etapy: [(nazwa, pola)] dla rekordów zmienionych, tylko gdy dopasowanie jest jedyne."""
    pary, wolne_a, wolne_b = [], dict(enumerate(ra)), dict(enumerate(rb))

    def wez(i, j, jak, adres=False, jedyna=True):
        pary.append(Para(wolne_a.pop(i), wolne_b.pop(j), jak, adres, jedyna))
    ia, ib = _Indeks(ra, tol), _Indeks(rb, tol)
    adr_b = {}
    for j, r in enumerate(rb):
        adr_b.setdefault(r.adres, []).append(j)
    ile_a = collections.Counter(r.adres for r in ra)
    trafienia = {i: ib.rowne(ia.klucze[i]) for i in range(len(ra))}
    stale = przesuniete = 0
    for i, r in enumerate(ra):
        ten = [j for j in trafienia[i] if j in wolne_b and rb[j].adres == r.adres]
        if ten:
            stale += r.staly
            wez(i, ten[0], "ten sam adres i treść", True)
        elif r.staly and trafienia[i]:
            przesuniete += 1
    # Adresy uznaję za trwałe, gdy więcej niezmienionych obiektów ma ten sam adres niż inny.
    po_adresie = tryb == "adres" or tryb == "auto" and stale >= przesuniete
    if po_adresie:
        for i, r in list(wolne_a.items()):
            j = adr_b.get(r.adres, [])
            if r.staly and ile_a[r.adres] == 1 and len(j) == 1 and j[0] in wolne_b and rb[j[0]].staly and rb[j[0]].o.get("typ") == r.o.get("typ"):
                wez(i, j[0], "adres", True)
    for i in list(wolne_a):
        j = next((j for j in trafienia[i] if j in wolne_b), None)
        if j is not None:
            wez(i, j, "treść (adres się zmienił)", jedyna=len(trafienia[i]) == 1 and len(ia.rowne(ib.klucze[j])) == 1)
    for wolne, ind, inne, reki in ((wolne_a, ia, ib, ra), (wolne_b, ib, ia, rb)):
        for i, r in wolne.items():
            if po_adresie and r.staly:  # trwały adres sam mówi, który obiekt doszedł lub ubył
                continue
            n, m = len(ind.rowne(ind.klucze[i])), len(inne.rowne(ind.klucze[i]))
            if m:
                r.uwagi.append(f"niejednoznaczne: w tej wersji {n} obiektów o identycznej treści, w drugiej {m}; nie wiadomo, którego z nich dotyczy różnica")
    for nazwa, pola in etapy:
        ka, kb = list(wolne_a), list(wolne_b)
        xa, xb = _Indeks([ra[i] for i in ka], tol, pola), _Indeks([rb[j] for j in kb], tol, pola)
        for x, k in xa.klucze.items():
            traf = xb.rowne(k)
            if not traf:
                continue
            zwrotne = xa.rowne(xb.klucze[traf[0]])
            if len(traf) == 1 and len(zwrotne) == 1:
                wez(ka[x], kb[traf[0]], nazwa)
            else:
                _kandydaci(ra[ka[x]], [rb[kb[t]] for t in traf], nazwa)
        for y, k in xb.klucze.items():
            traf = xa.rowne(k)
            if traf and kb[y] in wolne_b:
                _kandydaci(rb[kb[y]], [ra[ka[t]] for t in traf], nazwa)
    for i, r in list(wolne_a.items()):  # wiersz pliku: treść inna, ale w tym samym miejscu i nikt inny do niego nie pasuje
        j = adr_b.get(r.adres, [])
        if WIERSZOWY.match(r.adres) and ile_a[r.adres] == 1 and len(j) == 1 and j[0] in wolne_b and rb[j[0]].o.get("typ") == r.o.get("typ"):
            wez(i, j[0], "to samo miejsce w pliku")
    if slaby:
        ka, kb = list(wolne_a), list(wolne_b)
        xa, xb = _Indeks([ra[i] for i in ka], tol, slaby), _Indeks([rb[j] for j in kb], tol, slaby)
        for x, k in xa.klucze.items():
            traf = xb.rowne(k)
            if len(traf) == 1 and len(xa.rowne(k)) == 1:
                a, b = ra[ka[x]], rb[kb[traf[0]]]
                a.uwagi.append(f"możliwy odpowiednik w B: {b.adres} (jedyny taki typ w tym miejscu; niepotwierdzone)")
                b.uwagi.append(f"możliwy odpowiednik w A: {a.adres} (jedyny taki typ w tym miejscu; niepotwierdzone)")
    opis = {"sposób": "po adresie, potem po treści" if po_adresie else "po treści", "wybór": "podany przez użytkownika" if tryb != "auto" else "z liczby niezmienionych obiektów",
            "niezmienione_z_tym_samym_adresem": stale, "niezmienione_pod_innym_adresem": przesuniete}
    return pary, list(wolne_a.values()), list(wolne_b.values()), opis


def _kandydaci(r, inne, nazwa):
    r.uwagi.append(f"niejednoznaczne ({nazwa}): pasuje {len(inne)} – " + ", ".join(x.adres or "bez adresu" for x in inne[:5]) + (" …" if len(inne) > 5 else ""))


def roznice(a, b, tol, mapa, cele, po_adresie, numery_id=frozenset()):
    """(zmiany treści, zmiany samego zapisu): [(pole, było, jest)]. mapa: adres w A -> adres w B dla pewnych par, cele: zbiór tych drugich.
    numery_id: pary samych numerów z tych adresów (XER: „1001” i „2001” z TASK:1001 i TASK:2001)."""
    tresc, zapis = [], []

    def por(x, y, s):
        if pusty(x) and pusty(y):
            return
        if isinstance(x, dict) and isinstance(y, dict):
            for k in dict.fromkeys((*x, *y)):
                por(x.get(k), y.get(k), (*s, k))
            return
        if isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
            for i, (p, q) in enumerate(zip(x, y)):
                por(p, q, (*s, i))
            return
        if to_liczba(x) and to_liczba(y) and bliskie(x, y, tol) or type(x) is type(y) and x == y:
            return
        nazwa = "".join(f"[{k}]" if isinstance(k, int) else ("." if i else "") + str(k) for i, k in enumerate(s))
        proste = not isinstance(x, (dict, list)) and not isinstance(y, (dict, list))
        if proste and numery_id and mapa.get(x) == y:   # harmonogram: poprzednik, następnik, ścieżka krytyczna
            return
        if proste and str(s[-1]).endswith("_id") and (x, y) in numery_id:
            zapis.append((nazwa, x, y))
            return
        if proste and (odwolanie(s, x, a) or odwolanie(s, y, b)):
            if mapa.get(x) == y:
                return
            numery = isinstance(x, str) and isinstance(y, str) and NUMER.match(x) and NUMER.match(y)
            # Przy nowych adresach odwołanie jest zmienione, gdy wiadomo, że cel w A ma w B inny odpowiednik.
            inny_cel = x in mapa and y in cele
            if not ((po_adresie or inny_cel) and s in ISTOTNE and not numery):
                zapis.append((nazwa, x, y))
                return
        tresc.append((nazwa, x, y))
    por(a, b, ())
    return tresc, zapis
