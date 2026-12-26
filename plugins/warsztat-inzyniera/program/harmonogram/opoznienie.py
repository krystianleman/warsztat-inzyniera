"""Skutek opóźnienia jednego zadania: ta sama sieć policzona metodą CPM przed zmianą i po niej. Pliku nie zmienia."""
import argparse
import collections
import json
from dataclasses import replace

from harmonogram import cpm, silnik
from harmonogram.kalendarz import BladKalendarza
from harmonogram.model import godziny
from rdzen.narzedzia import BladCzytnika
from rdzen.policz import liczba

SPOSOBY = {"start": "zadanie zaczyna się później, czas trwania bez zmian", "czas": "zadanie trwa dłużej, start bez zmian"}


def znajdz(siec, tekst):
    """Zadanie po adresie, numerze, pełnej nazwie albo jej fragmencie; gdy pasuje kilka, wybiera użytkownik."""
    t = tekst.strip().lower()
    zad = [z.ob for z in siec.zadania.values()]
    for pasuje in (lambda o: o.uchwyt.lower() == t, lambda o: str(o.plan.get("numer") or "").lower() == t, lambda o: (o.tekst or "").lower() == t,
                   lambda o: bool(t) and t in (o.tekst or "").lower()):
        traf = [o for o in zad if pasuje(o)]
        if len(traf) == 1:
            return traf[0].uchwyt
        if traf:
            raise ValueError(f"„{tekst}” pasuje do {len(traf)} zadań; podaj adres: " + "; ".join(f"{o.uchwyt} {o.tekst}" for o in traf[:20]) + (" …" if len(traf) > 20 else ""))
    raise ValueError(f"nie ma zadania „{tekst}” wśród liczonych metodą CPM (podsumowania i LOE nie są liczone)")


def dzien_pracy(kal):
    """Sekundy pracy w zwykłym dniu roboczym; różne długości dni nie pozwalają zamienić dni na godziny."""
    if kal.blad:
        raise BladKalendarza(f"kalendarz „{kal.nazwa}”: {kal.blad}")
    dl = {s for dni in (kal.dni, *(d for _, _, d in kal.tygodnie)) for o in dni.values() if (s := sum(b - a for a, b in o))}
    if len(dl) != 1:
        raise ValueError(f"dni robocze w kalendarzu „{kal.nazwa}” mają różną długość; podaj opóźnienie przez --godziny")
    return dl.pop()


def policz(siec, uchwyt, sek, sposob):
    """((daty, końce, naruszenia) przed, to samo po)."""
    z = siec.zadania[uchwyt]
    if z.koniec_rz:
        raise ValueError("zadanie jest zakończone, więc nie może się już opóźnić")
    if z.start_rz and sposob == "start":
        raise ValueError("zadanie jest już rozpoczęte; użyj --sposob czas")
    w, konce, petle, zle = cpm.policz(siec)
    if petle:
        raise ValueError("w powiązaniach jest pętla")
    if sposob == "czas":
        nowe = replace(z, czas=z.czas + sek, pozostalo=z.pozostalo + sek)
    else:
        nowe = replace(z, ograniczenia=[*z.ograniczenia, ("start_od", z.kal.przesun(w[uchwyt].wczesny_start, sek))])
    w2, konce2, _, zle2 = cpm.policz(replace(siec, zadania={**siec.zadania, uchwyt: nowe}))
    return (w, konce, zle), (w2, konce2, zle2)


def main(argi, pisz=print):
    p = argparse.ArgumentParser(prog="opoznienie", description="Nowe daty po opóźnieniu jednego zadania, policzone metodą CPM w kalendarzach z pliku")
    p.add_argument("plik", help="harmonogram XER, MS Project XML albo MPP (plik, nie folder wyniku)")
    p.add_argument("zadanie", help="adres (np. TASK:1002), numer albo nazwa zadania")
    ile = p.add_mutually_exclusive_group(required=True)
    ile.add_argument("--dni", help="opóźnienie w dniach roboczych kalendarza zadania")
    ile.add_argument("--godziny", help="opóźnienie w godzinach pracy kalendarza zadania")
    p.add_argument("--sposob", choices=SPOSOBY, default="start", help="; ".join(f"{k}: {v}" for k, v in SPOSOBY.items()) + " (domyślnie start)")
    p.add_argument("--kodowanie", help="kodowanie XER, gdy plik podaje błędne")
    p.add_argument("--limit", type=int, default=50, help="ile przesuniętych zadań wypisać")
    a = p.parse_args(argi)
    podane = a.dni if a.dni is not None else a.godziny
    n = liczba(podane)
    if n is None or n <= 0:
        p.error(f"opóźnienie musi być liczbą dodatnią: {podane}")
    try:
        wynik = silnik.przetworz(a.plik, kodowanie=a.kodowanie)
        c, siec = wynik.dane.cpm, wynik.siec
        if not c["wykonana"]:
            raise ValueError(f"metody CPM nie da się zastosować: {c['powod']}")
        u = znajdz(siec, a.zadanie)
        z = siec.zadania[u]
        sek = n * (3600 if a.dni is None else dzien_pracy(z.kal))
        if sek != int(sek):
            raise ValueError("opóźnienie nie jest całkowitą liczbą sekund")
        sek = int(sek)
        (w, konce, zle), (w2, konce2, zle2) = policz(siec, u, sek, a.sposob)
    except (ValueError, BladCzytnika, BladKalendarza, OverflowError, OSError) as e:
        pisz(f"BŁĄD: nie policzono: {e}")
        return 2

    def d(x):
        return f"{x:%Y-%m-%d %H:%M}"
    projekty = {pr: next((o.tekst for o in wynik.dane.obiekty if o.typ == "Projekt" and pr and o.uchwyt.endswith(f":{pr}")), None) or pr for pr in konce}
    pisz(json.dumps({"plik": wynik.nazwa, "zadanie": u, "nazwa": z.ob.tekst, "opóźnienie": f"{podane} {'dni roboczych' if a.dni is not None else 'h pracy'}", "opóźnienie_h_pracy": godziny(sek),
                     "sposób": SPOSOBY[a.sposob], "kalendarz_zadania": z.kal.nazwa, "zapas_całkowity_przed_h": godziny(w[u].zapas),
                     "koniec": [{"projekt": projekty[pr], "przed": d(konce[pr]), "po": d(konce2[pr]), "przesunięcie_dni_kalendarzowych": (konce2[pr].date() - konce[pr].date()).days,
                                 "zmienił_się": konce[pr] != konce2[pr]} for pr in konce],
                     "metoda": "CPM policzony dwa razy: przed opóźnieniem i po nim; obie daty są policzone przez program, nie odczytane z pliku"}, ensure_ascii=False))
    zmienione = sorted((k for k in w if (w[k].wczesny_start, w[k].wczesny_koniec) != (w2[k].wczesny_start, w2[k].wczesny_koniec)), key=lambda k: (w2[k].wczesny_start, k))
    for k in zmienione[:max(a.limit, 0)]:
        pisz(json.dumps({"zadanie": k, "nazwa": siec.zadania[k].ob.tekst, "start_przed": d(w[k].wczesny_start), "start_po": d(w2[k].wczesny_start),
                         "koniec_przed": d(w[k].wczesny_koniec), "koniec_po": d(w2[k].wczesny_koniec), "zapas_po_h": godziny(w2[k].zapas), "krytyczne_po": w2[k].krytyczne}, ensure_ascii=False))
    pisz(f"# przesuniętych zadań: {len(zmienione)} z {len(w)}, pokazano {min(len(zmienione), max(a.limit, 0))}")
    uwagi = []
    if c["rozne"] or c["porownane"] < c["policzone"]:
        uwagi.append(f"daty wyjściowe policzone przez program potwierdzono plikiem dla {c['zgodne']} z {c['policzone']} zadań, z różnicami {c['rozne']}; nowe daty mają tę samą niepewność")
    if c["pominiete"]:
        uwagi.append(f"obliczenie pomija {len(c['pominiete'])} elementów planu: " + "; ".join(c["pominiete"][:5]) + (" …" if len(c["pominiete"]) > 5 else ""))
    if not wynik.dane.bilans["zgodny"]:
        uwagi.append("bilans pliku nie zgadza się, więc sieć zadań może być niepełna")
    nowe = [f"{siec.zadania[k].ob.uchwyt}: {opis}" for (k, opis), i in (collections.Counter(zle2) - collections.Counter(zle)).items() for _ in range(i)]
    uwagi += [f"po opóźnieniu naruszone: {x}" for x in nowe]
    ujemne = [k for k in w2 if (w2[k].zapas or 0) < 0 <= (w[k].zapas or 0)]
    if ujemne:
        uwagi.append(f"po opóźnieniu {len(ujemne)} zadań ma ujemny zapas, czyli nie dotrzymuje terminu lub ograniczenia z pliku: {', '.join(ujemne[:10])}" + (" …" if len(ujemne) > 10 else ""))
    for x in uwagi:
        pisz(f"# UWAGA: {x}")
    pisz("# Nie uwzględniono dostępności zasobów ani działań naprawczych (np. skracania dalszych robót).")
    return 1 if uwagi else 0
