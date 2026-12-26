"""Zamknięcie bilansu: każdy obiekt z pliku musi być odczytany albo opisany w raporcie."""
import collections

from rdzen.model import NIEODCZYTANY, ODCZYTANY, STRUKTURA

# Wpis słabszej kategorii (informacja, ostrzeżenie) nie mówi, że obiektu brakuje, więc go nie rozlicza.
BRAKI = ("nieodczytany", "częściowy", "niepewny", "różnica")


def powtorzone(zbior, adres="adres"):
    """Zgłasza obiekty o tym samym adresie; drugi raz tego samego nie dopisuje."""
    powod = f"ten sam {adres} występuje więcej niż raz"
    juz = {p.uchwyt for p in zbior.problemy if p.powod == powod}
    ostatni = {o.uchwyt: o for o in zbior.obiekty if o.uchwyt}
    for u, n in collections.Counter(o.uchwyt for o in zbior.obiekty if o.uchwyt).items():
        if n > 1 and u not in juz:
            zbior.zglos("niepewny", powod, ostatni[u])


def zamknij(zbior, w_zrodle, adres="adres", niepelny=""):
    """w_zrodle: {nazwa spisu: ile}; spis ma być niezależny od czytnika. ile to:
    - liczba: porównywana z liczbą wszystkich obiektów wyniku,
    - para (w źródle, w wyniku): gdy spis obejmuje tylko część obiektów, np. same ściany,
    - None: spisu nie udało się zrobić.
    niepelny: powód, dla którego sam plik jest niekompletny (np. urwany); wtedy bilans nigdy nie jest zgodny."""
    powtorzone(zbior, adres)
    if not any(n is not None for n in w_zrodle.values()):
        zbior.zglos("niepewny", "brak niezależnego spisu obiektów: nie sprawdzono, czy odczyt jest kompletny", typ="BILANS")
    wpisy = [p for p in zbior.problemy if p.kategoria in BRAKI]

    def rozliczony(o, wpisy_o):
        return any(o.status != NIEODCZYTANY or p.kategoria == "nieodczytany" for p in wpisy_o)
    po_adresie, po_grupie = collections.defaultdict(list), collections.defaultdict(list)
    for p in wpisy:
        if p.uchwyt:
            po_adresie[p.uchwyt].append(p)
        else:
            po_grupie[p.typ, p.warstwa].append(p)
    bez_sladu = sum(1 for o in zbior.obiekty if o.status not in (ODCZYTANY, STRUKTURA) and not rozliczony(
        o, [p for p in po_adresie[o.uchwyt] if p.typ in ("", o.typ)] + po_grupie[o.typ, o.warstwa]))
    pary = {k: n for k, n in w_zrodle.items() if isinstance(n, tuple)}
    ubytek = max([0] + [n - len(zbior.obiekty) for k, n in w_zrodle.items() if n is not None and k not in pary])
    ubytek += sum(max(0, a - b) for a, b in pary.values())
    zbior.bilans = {**{k: {"w_źródle": n[0], "w_wyniku": n[1]} if k in pary else n for k, n in w_zrodle.items()},
                    "w_wyniku": len(zbior.obiekty), "wg_statusu": dict(collections.Counter(o.status for o in zbior.obiekty)),
                    "bez_śladu": bez_sladu + ubytek, "zgodny": not (bez_sladu or ubytek or niepelny)}
    if niepelny:
        zbior.bilans["niepełny_plik"] = niepelny
    if bez_sladu or ubytek:
        zbior.zglos("nieodczytany", "BILANS SIĘ NIE ZGADZA: część obiektów nie ma opisu w raporcie")
