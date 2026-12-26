"""Metoda ścieżki krytycznej z kalendarzami: niezależna kontrola dat i zapasów zapisanych w pliku.

Uproszczenia: zadanie nie dzieli się na części, a daty zadań zakończonych pochodzą z pliku.
Kody ograniczeń: start_od, koniec_od (nie wcześniej), start_do, koniec_do (nie później), start_sztywny, koniec_sztywny
(data zamiast powiązań), termin (tylko zapas)."""
import collections
from dataclasses import dataclass


@dataclass
class Daty:
    wczesny_start: object
    wczesny_koniec: object
    pozny_start: object = None
    pozny_koniec: object = None
    start_pozostalej: object = None  # najpóźniejszy start części niewykonanej
    zapas: int | None = None
    krytyczne: bool | None = None


def _obetnij(wezly, za, przed):
    """Usuwa kolejno węzły bez poprzedników; zwraca (kolejność, reszta)."""
    stopien = {n: sum(p in wezly for p in przed[n]) for n in wezly}
    kolejka, kol = collections.deque(n for n in wezly if not stopien[n]), []
    while kolejka:
        n = kolejka.popleft()
        kol.append(n)
        for m in za[n]:
            if m in stopien:
                stopien[m] -= 1
                if not stopien[m]:
                    kolejka.append(m)
    return kol, set(wezly) - set(kol)


def kolejnosc(wezly, pary):
    """(kolejność obliczeń, pętle). Przy pętlach kolejność jest niepełna; z pętli stykających się podaje rozłączne."""
    za, przed = collections.defaultdict(list), collections.defaultdict(list)
    for a, b in pary:
        za[a].append(b)
        przed[b].append(a)
    kol, reszta = _obetnij(dict.fromkeys(wezly), za, przed)
    petle = []
    while reszta:
        reszta = _obetnij(dict.fromkeys(sorted(reszta)), przed, za)[1]  # to samo od końca: zostają węzły pętli
        if not reszta:
            break
        droga, n = {}, min(reszta)
        while n not in droga:
            droga[n] = len(droga)
            n = next(m for m in za[n] if m in reszta)
        petla = list(droga)[droga[n]:]
        petle.append(petla)
        reszta = _obetnij(dict.fromkeys(sorted(reszta - set(petla))), za, przed)[1]
    return kol, petle


def policz(siec):
    """Zwraca ({id: Daty}, {projekt: koniec}, pętle, naruszone ograniczenia [(id, opis)])."""
    z = siec.zadania
    kol, petle = kolejnosc(z, [(l.pred, l.nast) for l in siec.lacza])
    if petle:
        return {}, {}, petle, []
    do, od = collections.defaultdict(list), collections.defaultdict(list)
    for l in siec.lacza:
        do[l.nast].append(l)
        od[l.pred].append(l)
    w, zle = {}, []
    for n in kol:
        w[n] = _wprzod(z[n], siec.projekty[z[n].projekt], do[n], w, lambda opis, n=n: zle.append((n, opis)))
    konce = {}
    for n, d in w.items():
        p = z[n].projekt
        konce[p] = max(konce.get(p, d.wczesny_koniec), d.wczesny_koniec)
    for n in reversed(kol):
        _wstecz(z[n], siec.projekty[z[n].projekt], siec.projekty[z[n].projekt].koniec or konce[z[n].projekt], od[n], w, z)
    _krytyczne(siec, w, do, konce)
    return w, konce, [], zle


def _z_powiazania(l, w):
    """Najwcześniejsza chwila, jaką powiązanie narzuca następnikowi: (czy dotyczy końca, chwila)."""
    p = w[l.pred]
    return l.typ[1] == "F", l.kal.przesun(p.wczesny_koniec if l.typ[0] == "F" else p.wczesny_start, l.zwloka)


def _wprzod(z, pr, lacza, w, naruszone):
    if z.koniec_rz:
        return Daty(z.start_rz or z.koniec_rz, z.koniec_rz)
    czas = z.pozostalo if z.start_rz and pr.od_daty_stanu else z.czas
    if z.start_rz and not pr.od_daty_stanu:
        return Daty(z.start_rz, z.kal.przesun(z.start_rz, czas))
    es = pr.start
    for koniec, t in (_z_powiazania(l, w) for l in lacza):
        es = max(es, z.kal.przesun(t, -czas) if koniec else t)
    if czas or z.start_na_poczatku_dnia:
        es = z.kal.w_przod(es)
    if z.start_rz:  # w toku: od daty stanu liczy się tylko część pozostała
        return Daty(z.start_rz, z.kal.przesun(es, czas))
    for kod, d in z.ograniczenia:
        s = z.kal.przesun(d, -czas) if kod.startswith("koniec") else d
        if kod.endswith("_od"):
            es = max(es, s)
        elif kod != "termin":
            if z.kal.praca(s, es) > 0:
                naruszone(f"ograniczenie „{kod}” {d:%Y-%m-%d %H:%M} jest wcześniejsze niż data wynikająca z powiązań i początku projektu")
                if pr.honoruj:
                    es = s
            if kod.endswith("_sztywny"):
                es = s
    if czas:
        es = z.kal.w_przod(es)
    return Daty(es, z.kal.przesun(es, czas))


def _wstecz(z, pr, koniec, lacza, w, zadania):
    d = w[z.ob.uchwyt]
    if z.koniec_rz:
        d.pozny_start, d.pozny_koniec, d.start_pozostalej = d.wczesny_start, d.wczesny_koniec, d.wczesny_koniec
        return
    czas = z.pozostalo if z.start_rz else z.czas
    lf = koniec
    for l in lacza:
        n = w[l.nast]
        if zadania[l.nast].koniec_rz or l.typ[0] == "S" and z.start_rz:
            continue  # tego powiązania nie da się już naruszyć
        t = l.kal.przesun(n.pozny_koniec if l.typ[1] == "F" else n.start_pozostalej, -l.zwloka)
        lf = min(lf, z.kal.przesun(t, czas) if l.typ[0] == "S" else t)
    for kod, t in z.ograniczenia:
        k = z.kal.przesun(t, czas) if kod.startswith("start") else t
        if kod.endswith("_sztywny"):
            lf = k
        elif not kod.endswith("_od"):
            lf = min(lf, k)
    if czas:
        lf = z.kal.w_tyl(lf)
    d.pozny_koniec = lf
    d.start_pozostalej = z.kal.przesun(lf, -czas)
    d.pozny_start = z.start_rz or d.start_pozostalej
    zk = z.kal.praca(d.wczesny_koniec, lf)
    zs = zk if z.start_rz else z.kal.praca(d.wczesny_start, d.pozny_start)
    d.zapas = {"koniec": zk, "start": zs, "mniejszy": min(zk, zs)}[pr.zapas]


def _krytyczne(siec, w, do, konce):
    """Według kryterium projektu: zapas nie większy od progu albo najdłuższa ścieżka (śledzona od końca projektu)."""
    z = siec.zadania
    najdl = [n for n, d in w.items() if siec.projekty[z[n].projekt].najdluzsza and not z[n].koniec_rz
             and z[n].kal.praca(d.wczesny_koniec, konce[z[n].projekt]) == 0]
    byly = set(najdl)
    while najdl:
        n = najdl.pop()
        for l in do[n]:
            koniec, t = _z_powiazania(l, w)
            if l.pred not in byly and not z[l.pred].koniec_rz and z[n].kal.praca(t, w[n].wczesny_koniec if koniec else w[n].wczesny_start) == 0:
                byly.add(l.pred)
                najdl.append(l.pred)
    for n, d in w.items():
        pr = siec.projekty[z[n].projekt]
        if not z[n].koniec_rz:
            d.krytyczne = n in byly if pr.najdluzsza else None if pr.prog is None else d.zapas <= pr.prog
