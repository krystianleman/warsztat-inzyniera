"""Długości i pola z geometrii CAD: wzory ścisłe dla odcinków i łuków kołowych. Czego nie da się policzyć dokładnie, zwraca powód."""
import itertools
import math
from decimal import Decimal
from typing import NamedTuple

from rdzen.policz import PI
from zestawienia.wspolne import dec

LIMIT_KRAWEDZI = 5000
KAT = 5.0   # stopnie: łuk na cięciwy tylko przy sprawdzaniu przecięć, nigdy do wyniku


class Odc(NamedTuple):
    """Odcinek albo łuk: a, b końce (x, y, z); dla łuku środek, promień, kąt początkowy i ze znakiem kąt łuku w radianach."""
    a: tuple
    b: tuple
    s: tuple = None
    r: float = 0.0
    k0: float = 0.0
    kat: float = 0.0


class Miara(NamedTuple):
    dlugosc: Decimal | None
    pole: Decimal | None
    odcinki: list
    metoda: str
    braki: list            # [(wielkość, powód)]


def _d(v):
    return dec(float(v))


def _cieciwa(a, b):
    return sum(((_d(y) - _d(x)) ** 2 for x, y in zip(a, b)), Decimal(0)).sqrt()


def _wybrzuszenie(a, b, w):
    """Łuk polilinii: wybrzuszenie = tg(kąt/4), dodatnie przeciwnie do wskazówek zegara."""
    c = math.dist(a[:2], b[:2])
    kat = 4 * math.atan(w)
    r = c * (1 + w * w) / (4 * abs(w))
    h = c * (1 - w * w) / (4 * w)      # odległość środka od cięciwy, ze znakiem
    sx = (a[0] + b[0]) / 2 - h * (b[1] - a[1]) / c
    sy = (a[1] + b[1]) / 2 + h * (b[0] - a[0]) / c
    return Odc(tuple(a), tuple(b), (sx, sy), r, math.atan2(a[1] - sy, a[0] - sx), kat)


def _dl_wybrz(a, b, w):
    """Długość łuku wprost z cięciwy i wybrzuszenia, bez zaokrągleń środka."""
    w = _d(w)
    return _cieciwa(a, b) * (1 + w * w) / (4 * abs(w)) * _d(abs(4 * math.atan(float(w))))


def _pole_luku(a, b, w):
    """Pole odcinka koła nad cięciwą, ze znakiem wybrzuszenia."""
    r = _cieciwa(a, b) * (1 + _d(w) ** 2) / (4 * abs(_d(w)))
    k = 4 * math.atan(float(w))
    return r * r / 2 * (_d(k) - _d(math.sin(k)))


def lancuch(punkty, wybrz, zamkniety, plasko=True):
    """(odcinki, długość, pole ze znakiem albo None). Odcinki o zerowej długości pomijane."""
    pary = list(zip(punkty, punkty[1:], wybrz)) + ([(punkty[-1], punkty[0], wybrz[len(punkty) - 1])] if zamkniety and len(punkty) > 1 else [])
    odc, dl, pole = [], Decimal(0), Decimal(0)
    for a, b, w in pary:
        if a == b:
            continue
        odc.append(_wybrzuszenie(a, b, w) if w and plasko else Odc(tuple(a), tuple(b)))
        dl += _dl_wybrz(a, b, w) if w else _cieciwa(a, b)
        # Punkt odniesienia w pierwszym wierzchołku: przy współrzędnych geodezyjnych nie traci się cyfr.
        ax, ay, bx, by = (_d(p[i]) - _d(punkty[0][i]) for p in (a, b) for i in (0, 1))
        pole += (ax * by - bx * ay) / 2 + (_pole_luku(a, b, w) if w else 0)
    return odc, dl, pole


# --- kontrola obrysu ---
def _na_ciecia(odc):
    p = []
    for o in odc:
        p.append(o.a[:2])
        if o.s is not None:
            n = max(2, math.ceil(abs(math.degrees(o.kat)) / KAT))
            p += [(o.s[0] + o.r * math.cos(o.k0 + o.kat * i / n), o.s[1] + o.r * math.sin(o.k0 + o.kat * i / n)) for i in range(1, n)]
    return list(zip(p, p[1:] + p[:1]))


def _odl(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    m = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / m)) if m else 0.0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _strona(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _stykaja(e, f, eps):
    (a, b), (c, d) = e, f
    if _strona(a, b, c) * _strona(a, b, d) < 0 and _strona(c, d, a) * _strona(c, d, b) < 0:
        return True
    return min(_odl(c, a, b), _odl(d, a, b), _odl(a, c, d), _odl(b, c, d)) <= eps


def przeszkoda(petle):
    """Powód, dla którego pole nie byłoby jednoznaczne: obrys przecina się lub styka sam ze sobą albo z innym obrysem."""
    kr = [(min(e[0][0], e[1][0]), max(e[0][0], e[1][0]), n, i, e) for n, p in enumerate(petle) for i, e in enumerate(p)]
    if len(kr) > LIMIT_KRAWEDZI:
        return f"obrys ma {len(kr)} krawędzi, a przecięcia sprawdzane są do {LIMIT_KRAWEDZI}"
    x = [v for k in kr for v in k[:2]]
    y = [p[1] for k in kr for p in k[4]]
    eps = 1e-9 * max(max(x) - min(x), max(y) - min(y))
    czynne = []
    for k in sorted(kr, key=lambda k: k[0]):
        czynne = [c for c in czynne if c[1] >= k[0] - eps]
        for c in czynne:
            if c[2] == k[2]:
                n, r = len(petle[k[2]]), abs(c[3] - k[3])
                if r in (1, n - 1):  # sąsiednie krawędzie mają wspólny punkt; sprawdzam tylko cofnięcie się po sobie
                    if n == 2:
                        return "obrys nie zamyka żadnego pola"
                    dalsze = [(p, k[4]) for p in c[4] if p not in k[4]] + [(p, c[4]) for p in k[4] if p not in c[4]]
                    if all(_odl(p, *kraw) > eps for p, kraw in dalsze):
                        continue
                    return "obrys cofa się po własnej krawędzi"
            if _stykaja(c[4], k[4], eps):
                return "obrys przecina się lub styka sam ze sobą" if c[2] == k[2] else "granice przecinają się lub stykają"
        czynne.append(k)
    return ""


def _w_srodku(p, petla):
    w = False
    for (x1, y1), (x2, y2) in petla:
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1) + x1:
            w = not w
    return w


# --- typy obiektów ---
def _os_z(o):
    """1, -1 (oglądany od spodu) albo None, gdy obiekt leży poza płaszczyzną XY."""
    x, y, z = o["wlasciwosci"].get("extrusion") or (0, 0, 1)
    return None if abs(x) > 1e-12 or abs(y) > 1e-12 else 1 if z > 0 else -1


def _linia(o, g):
    odc = Odc(tuple(g["początek"]), tuple(g["koniec"]))
    return Miara(_cieciwa(odc.a, odc.b), None, [odc], "odległość końców" + (" w przestrzeni (różne Z)" if odc.a[2] != odc.b[2] else ""), [])


def _okrag(o, g):
    r = _d(g["promień"])
    s, z = g["środek"], g["środek"][2]
    odc = Odc((s[0] + g["promień"], s[1], z), (s[0] + g["promień"], s[1], z), tuple(s[:2]), g["promień"], 0.0, 2 * math.pi)
    if _os_z(o) is None:
        return Miara(2 * PI * r, PI * r * r, [], "2πr; πr² (poza płaszczyzną XY)", [])
    return Miara(2 * PI * r, PI * r * r, [odc], "2πr; πr²", [])


def _luk(o, g):
    r, stopnie = _d(g["promień"]), (_d(g["kąt_końcowy"]) - _d(g["kąt_początkowy"])) % 360
    stopnie = stopnie + 360 if stopnie <= 0 else stopnie
    znak, odc = _os_z(o), []
    if znak:
        a, s = g["początek"], g["środek"]
        odc = [Odc(tuple(a), tuple(g["koniec"]), tuple(s[:2]), g["promień"], math.atan2(a[1] - s[1], a[0] - s[0]), znak * math.radians(float(stopnie)))]
    return Miara(r * stopnie * PI / 180, None, odc, "promień × kąt", [])


def _polilinia(o, g):
    if o["typ"] == "POLYLINE" and g.get("rodzaj") not in ("AcDb2dPolyline", "AcDb3dPolyline"):
        return "siatka lub powierzchnia: długości i pola nie liczono"
    pkt = [tuple(p) for p in g["punkty"]]
    if len(pkt) < 2:
        return "polilinia ma mniej niż dwa punkty"
    znak = _os_z(o)
    plaska = o["typ"] == "LWPOLYLINE" or g["rodzaj"] == "AcDb2dPolyline"
    w = list(g.get("wybrzuszenia") or []) if plaska else []
    w = [(x or 0) * (znak or 1) for x in w] + [0] * (len(pkt) - len(w))
    odc, dl, pole = lancuch(pkt, w, g["zamknięta"], znak is not None)
    if not odc:
        return "wszystkie punkty polilinii są w jednym miejscu"
    m = "suma odcinków i łuków" if any(w) else "suma odcinków"
    if not plaska:
        return Miara(dl, None, odc, m + " w przestrzeni", [("pole", "polilinia przestrzenna")] if g["zamknięta"] else [])
    if znak is None:
        return Miara(dl, None, [], m, [("pole", "obiekt poza płaszczyzną XY")] if g["zamknięta"] else [])
    if not g["zamknięta"]:
        return Miara(dl, None, odc, m, [("pole", "początek i koniec się stykają, ale polilinia nie jest oznaczona jako zamknięta")] if len(odc) > 2 and pkt[0] == pkt[-1] else [])
    p = przeszkoda([_na_ciecia(odc)])
    return Miara(dl, None if p else abs(pole), odc, m + ("" if p else "; pole ze współrzędnych wierzchołków"), [("pole", p)] if p else [])


def _elipsa(o, g):
    obrot = g["parametr_końcowy"] - g["parametr_początkowy"]
    pelna = abs(abs(obrot) - 2 * math.pi) < 1e-9 or obrot == 0
    if not pelna:
        return "długości łuku elipsy nie da się podać wzorem ścisłym"
    a = sum((_d(x) ** 2 for x in g["oś_główna"]), Decimal(0)).sqrt()
    return Miara(None, PI * a * a * _d(g["stosunek_osi"]), [], "πab", [("długość", "długości elipsy nie da się podać wzorem ścisłym")])


def _krawedzie(krawedzie):
    """Granica z krawędzi jako łańcuch punktów i wybrzuszeń albo powód (napis)."""
    pkt, wyb, konce = [], [], []
    for k in krawedzie:
        if k["rodzaj"] == "LineEdge":
            a, b, w = tuple(k["start"][:2]), tuple(k["end"][:2]), 0.0
        elif k["rodzaj"] == "ArcEdge":  # kąty zawsze przeciwnie do zegara, kierunek osobno
            t = (k["end_angle"] - k["start_angle"]) % 360 or 360.0
            a, b = ((k["center"][0] + k["radius"] * math.cos(math.radians(x)), k["center"][1] + k["radius"] * math.sin(math.radians(x))) for x in (k["start_angle"], k["end_angle"]))
            if t >= 360:  # pełny okrąg: dwa półkola
                b = (2 * k["center"][0] - a[0], 2 * k["center"][1] - a[1])
                if len(krawedzie) > 1:
                    return "pełny okrąg razem z innymi krawędziami w jednej granicy"
                return [(*a, 0.0), (*b, 0.0)], [1.0, 1.0]
            w = math.tan(math.radians(t) / 4)
            if not k["ccw"]:
                a, b, w = b, a, -w
        else:
            return "granica zawiera krzywą, której pola nie da się podać wzorem ścisłym"
        pkt.append((*a, 0.0))
        wyb.append(w)
        konce.append(b)
    if len(pkt) < 2:
        return "granica jest niepełna"
    eps = 1e-6 * max(max(p[i] for p in pkt) - min(p[i] for p in pkt) for i in (0, 1))
    if any(math.dist(b, pkt[(i + 1) % len(pkt)][:2]) > eps for i, b in enumerate(konce)):
        return "krawędzie granicy nie tworzą zamkniętego obrysu w kolejności zapisu"
    return pkt, wyb


def _kreskowanie(o, g):
    znak = _os_z(o)
    if znak is None:
        return "obiekt poza płaszczyzną XY"
    petle, pola = [], []
    for gr in g["granice"]:
        if gr["flagi"] & 8:
            return "granica z ramki tekstu: pole zależy od czcionki"
        if gr["rodzaj"] == "polilinia":
            pkt, wyb = [(p[0], p[1], 0.0) for p in gr["punkty"]], [(x or 0) * znak for x in gr["wybrzuszenia"]]
            if len(pkt) > 1 and pkt[0] == pkt[-1]:
                pkt, wyb = pkt[:-1], wyb[:-1]
            if len(pkt) < 2:
                return "granica jest niepełna"
        else:
            k = _krawedzie(gr["krawędzie_w_układzie_obiektu"])
            if isinstance(k, str):
                return k
            pkt, wyb = k
        odc, _, pole = lancuch(pkt, wyb, True)
        if len(odc) < 2:
            return "granica jest niepełna"
        petle.append(_na_ciecia(odc))
        pola.append(abs(pole))
    if not petle:
        return "kreskowanie bez zapisanych granic"
    if p := przeszkoda(petle):
        return p
    styl = o["wlasciwosci"].get("hatch_style")
    if len(petle) > 1 and styl not in (0, 1, 2):
        return "plik nie podaje sposobu traktowania wysp"
    glab = [sum(_w_srodku(p[0][0], q) for q in petle if q is not p) for p in petle]
    znaki = {0: lambda n: (-1) ** n, 1: lambda n: (1, -1)[n] if n < 2 else 0, 2: lambda n: int(n == 0)}[styl if len(petle) > 1 else 0]
    m = "pole ze współrzędnych granicy" + (f"; granic {len(petle)}, wyspy według stylu {styl}" if len(petle) > 1 else "")
    return Miara(None, sum((a * znaki(n) for a, n in zip(pola, glab)), Decimal(0)), [], m, [])


LICZONE = {"LINE": _linia, "CIRCLE": _okrag, "ARC": _luk, "LWPOLYLINE": _polilinia, "POLYLINE": _polilinia, "ELLIPSE": _elipsa, "HATCH": _kreskowanie, "MPOLYGON": _kreskowanie}


def zmierz(o):
    """Miara obiektu w jednostkach rysunku albo powód (napis), dla którego jej nie ma."""
    g = o["geometria"]
    if not g:
        return "geometrii nie odczytano"
    try:
        return LICZONE[o["typ"]](o, g)
    except (KeyError, TypeError, ValueError, IndexError, ArithmeticError, OverflowError) as e:
        return f"geometria jest niepełna lub błędna ({type(e).__name__})"


# --- nakładanie się ---
LIMIT_PAR = 100_000
KOMORKA = math.pi / 3142   # ok. 0,001 rad: odcinki o większej różnicy kierunku nie są równoległe


def nalozone(obiekty, tol):
    """obiekty: [(numer, odcinki)]. Wspólne części odcinków i łuków różnych obiektów: ({(a, b): długość wspólna}, czy przerwano na limicie)."""
    pary, proste, luki = {}, {}, {}
    if not any(od for _, od in obiekty):
        return pary, False
    x0, y0 = (min(o.a[i] for _, od in obiekty for o in od) for i in (0, 1))

    def dodaj(n, m, d):
        k = (min(n, m), max(n, m))
        pary[k] = pary.get(k, 0.0) + d
    for n, od in obiekty:
        for o in od:
            if o.s is not None:
                _luk_wspolny(n, o, luki, x0, y0, tol, dodaj)
                if len(pary) > LIMIT_PAR:
                    return pary, True
            elif math.dist(o.a[:2], o.b[:2]) > tol:
                kier = math.atan2(o.b[1] - o.a[1], o.b[0] - o.a[0]) % math.pi
                proste.setdefault(int(kier / KOMORKA) % 3142, []).append((n, o))
    for k in proste:
        # Zamiatanie w poprzek kierunku: kandydatem jest tylko odcinek o zbliżonym przesunięciu.
        kat = (k + 1) * KOMORKA
        sx, sy = -math.sin(kat), math.cos(kat)
        w = []
        for sasiad, lista in enumerate((proste[k], proste.get((k + 1) % 3142, ()))):
            for n, o in lista:
                r = sorted((p[0] - x0) * sx + (p[1] - y0) * sy for p in (o.a, o.b))
                w.append((*r, len(w), sasiad, n, o))
        czynne = []
        for x in sorted(w):
            czynne = [c for c in czynne if c[1] >= x[0] - tol]
            for c in czynne:
                if c[4] != x[4] and not (c[3] and x[3]) and (d := _wspolne(c[5], x[5], tol)):
                    dodaj(c[4], x[4], d)
            czynne.append(x)
            if len(pary) > LIMIT_PAR:
                return pary, True
    return pary, False


def _wspolne(o, p, tol):
    """Długość wspólnej części dwóch prawie równoległych odcinków albo 0."""
    if math.dist(o.a, o.b) < math.dist(p.a, p.b):
        o, p = p, o   # rzutuję krótszy na dłuższy
    d = math.dist(o.a, o.b)
    u = [(y - x) / d for x, y in zip(o.a, o.b)]
    t = [sum((q - x) * y for q, x, y in zip(k, o.a, u)) for k in (p.a, p.b)]
    od, do = max(0.0, min(t)), min(d, max(t))
    if do - od <= tol:
        return 0.0
    for s in (od, do):
        z = (s - t[0]) / (t[1] - t[0])
        if math.dist([x + s * y for x, y in zip(o.a, u)], [x + z * (y - x) for x, y in zip(p.a, p.b)]) > tol:
            return 0.0
    return do - od


def _luk_wspolny(n, o, luki, x0, y0, tol, dodaj):
    kl = [math.floor(v / (2 * tol)) for v in (o.s[0] - x0, o.s[1] - y0, o.r)]
    od, do = sorted((o.k0, o.k0 + o.kat))
    for d in itertools.product((-1, 0, 1), repeat=3):
        for m, p, a, b in luki.get(tuple(x + y for x, y in zip(kl, d)), ()):
            if m != n and math.dist(p.s, o.s) <= tol and abs(p.r - o.r) <= tol and abs(p.a[2] - o.a[2]) <= tol:
                w = sum(max(0.0, min(b + t, do) - max(a + t, od)) for t in (-4 * math.pi, -2 * math.pi, 0, 2 * math.pi, 4 * math.pi)) * o.r
                if w > tol:
                    dodaj(n, m, w)
    luki.setdefault(tuple(kl), []).append((n, o, od, do))
