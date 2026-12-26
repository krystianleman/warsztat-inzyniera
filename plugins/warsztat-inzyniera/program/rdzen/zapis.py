"""Zapis wyniku: JSON (wszystko), Excel (tabele), HTML (raport do czytania)."""
import collections
import datetime
import decimal
import html
import json
from pathlib import Path
from typing import NamedTuple

import xlsxwriter

from rdzen import PROGRAM, WERSJA
from rdzen.model import STRUKTURA
from rdzen.narzedzia import BladCzytnika

KOLEJNOSC = ["nieodczytany", "różnica", "niepewny", "częściowy", "ostrzeżenie", "pomocniczy", "informacja"]
OPISY = {"nieodczytany": "Nieodczytane", "różnica": "Różnice między odczytami", "niepewny": "Niepewne",
         "częściowy": "Odczytane częściowo", "ostrzeżenie": "Ostrzeżenia", "informacja": "Informacje",
         "pomocniczy": "Nieodczytane obiekty pomocnicze (niegraficzne)"}
MAX_WIERSZY = 1_048_575
MAX_KOMORKA = 32_767
MAX_HTML = 1000


class Arkusz(NamedTuple):
    nazwa: str
    kolumny: list
    wiersze: object   # dowolna sekwencja wierszy
    szerokosci: list


def posortowane(problemy):
    return sorted(problemy, key=lambda p: KOLEJNOSC.index(p.kategoria) if p.kategoria in KOLEJNOSC else 99)


def do_json(v):
    """Wartość w typach JSON. Nieznany typ to błąd, a nie napis: str() po cichu ucina np. duże tablice numpy."""
    if v is None or isinstance(v, (bool, int)):
        return v
    if isinstance(v, float):  # nieskończoność i NaN nie istnieją w JSON
        return str(float(v)) if v != v or v in (float("inf"), float("-inf")) else float(v)
    if isinstance(v, str):
        return v.encode("utf-8", "replace").decode("utf-8")
    if isinstance(v, dict):
        return {do_json(str(k)): do_json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset)):
        return [do_json(x) for x in v]
    if hasattr(v, "tolist"):  # numpy
        return do_json(v.tolist())
    if isinstance(v, (datetime.date, datetime.time)):
        return v.isoformat()
    if isinstance(v, (decimal.Decimal, Path)):
        return str(v)
    raise TypeError(f"typu {type(v).__name__} nie da się zapisać w dane.json; moduł ma go zamienić na zwykły")


def zapisz_json(wynik, plik):
    with open(plik, "w", encoding="utf-8") as f:
        json.dump(do_json(wynik.slownik()), f, ensure_ascii=False, indent=1, allow_nan=False)


def komorka(v):
    """Wartość do komórki: liczby i daty zostają liczbami i datami, reszta jest tekstem."""
    if hasattr(v, "tolist"):
        v = v.tolist()
    if isinstance(v, decimal.Decimal):
        v = float(v)
    if isinstance(v, datetime.date) and getattr(v, "tzinfo", None) is None:
        return v
    if isinstance(v, bool):
        return "tak" if v else "nie"
    if v is None:
        return ""
    if isinstance(v, (int, float)):
        return v if v == v and abs(v) != float("inf") else str(v)
    if not isinstance(v, str):
        v = do_json(v)
        v = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    v = v.encode("utf-8", "replace").decode("utf-8")
    return v if len(v) <= MAX_KOMORKA else v[:MAX_KOMORKA - 40] + " … [ucięte, pełna treść w JSON]"


def zapisz_arkusze(arkusze, plik):
    """Dowolny zestaw arkuszy; używany też przez zestawienia spoza odczytu (przedmiar, porównania)."""
    ks = xlsxwriter.Workbook(plik, {"strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False})
    nag = ks.add_format({"bold": True, "bg_color": "#DDE6EE", "border": 1, "text_wrap": True, "valign": "top"})
    zaw = ks.add_format({"text_wrap": True, "valign": "top"})
    dzien, chwila = ks.add_format({"num_format": "yyyy-mm-dd"}), ks.add_format({"num_format": "yyyy-mm-dd hh:mm"})
    for nazwa, kolumny, wiersze, szer in arkusze:
        a = ks.add_worksheet(nazwa)
        for i, (k, s) in enumerate(zip(kolumny, szer, strict=True)):
            a.set_column(i, i, s)
            a.write_string(0, i, k, nag)
        n = 0
        for n, w in enumerate(wiersze, 1):
            if n > MAX_WIERSZY - 1:
                a.write_string(n, 0, "UWAGA: lista ucięta (limit Excela). Pełne dane w pliku JSON.")
                break
            for i, v in enumerate(w):
                v = komorka(v)
                f = chwila if isinstance(v, datetime.datetime) else dzien if isinstance(v, datetime.date) else zaw if szer[i] >= 50 else None
                a.write(n, i, v, f)
        a.freeze_panes(1, 0)
        if n:
            a.autofilter(0, 0, n, len(kolumny) - 1)
    ks.close()


def zapisz_excel(wynik, plik):
    wspolne = [
        Arkusz("Podsumowanie", ["Pozycja", "Wartość"], wynik.podsumowanie(), [38, 90]),
        Arkusz("Raport", ["Kategoria", "Typ", wynik.ADRES, wynik.GRUPA, "Powód", "Źródło", "Ile"],
               ([OPISY.get(p.kategoria, p.kategoria), p.typ, p.uchwyt, p.warstwa, p.powod, p.zrodlo, p.ile]
                for p in posortowane(wynik.dane.problemy)), [24, 22, 10, 24, 90, 22, 7])]
    zapisz_arkusze(wspolne + list(wynik.arkusze()), plik)


CSS = """
:root{color-scheme:light}
body{font:15px/1.5 "Segoe UI",sans-serif;color:#1d2730;background:#fff;max-width:1180px;margin:0 auto;padding:28px 24px 60px}
h1{font-size:25px;margin:0 0 2px;overflow-wrap:anywhere}h2{font-size:18px;margin:34px 0 10px}p{margin:6px 0}
.szary{color:#5a6772}.stan{border:1px solid #c7d0d8;padding:14px 16px;margin:18px 0;border-radius:6px}
.zle{background:#fdeeee;border-color:#d99}.uwaga{background:#fff7e3;border-color:#dcc27a}.ok{background:#eef8f0;border-color:#9cc9a6}
.tab{overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{text-align:left;vertical-align:top;padding:6px 10px;border-bottom:1px solid #dfe5ea}
th{background:#f1f4f7;font-weight:600}td.l,th.l{text-align:right;font-variant-numeric:tabular-nums}td.p{overflow-wrap:anywhere;min-width:260px}
summary{cursor:pointer;font-weight:600;padding:8px 0}details{border-top:1px solid #dfe5ea}
"""


def zapisz_html(wynik, plik):
    r = wynik.dane

    def e(x):
        return html.escape(str(komorka(x)))

    def tabela(kol, wiersze, liczby=()):
        n = "".join(f'<th{" class=l" if i in liczby else ""}>{e(k)}</th>' for i, k in enumerate(kol))
        w = "".join("<tr>" + "".join(f'<td class="{"l" if i in liczby else "p" if kol[i] == "Powód" else ""}">{e(v)}</td>'
                                     for i, v in enumerate(x)) + "</tr>" for x in wiersze)
        return f'<div class=tab><table><thead><tr>{n}</tr></thead><tbody>{w}</tbody></table></div>'

    grupy = collections.defaultdict(list)
    for p in r.problemy:
        grupy[p.kategoria].append(p)
    klasa = "zle" if grupy["nieodczytany"] or not r.bilans.get("zgodny") else "uwaga" if wynik.do_sprawdzenia() else "ok"
    cz = [f"<h1>{e(wynik.nazwa)}</h1><p class=szary>Raport programu {PROGRAM} {WERSJA}, {e(wynik.data)}</p>",
          f'<div class="stan {klasa}">' + "".join(f"<p>{e(z)}</p>" for z in wynik.wnioski()) + "</div>",
          "<h2>Podsumowanie</h2>", tabela(["Pozycja", "Wartość"], wynik.podsumowanie()), "<h2>Co wymaga uwagi</h2>"]
    if not r.problemy:
        cz.append("<p>Brak wpisów.</p>")
    for k in KOLEJNOSC + sorted(set(grupy) - set(KOLEJNOSC)):
        g = grupy.get(k)
        if not g:
            continue
        uc = f"<p>Pokazano {MAX_HTML} z {len(g)} wpisów. Wszystkie są w pliku Excel, arkusz „Raport”.</p>" if len(g) > MAX_HTML else ""
        cz.append(f'<details{" open" if k in ("nieodczytany", "różnica") else ""}><summary>{e(OPISY.get(k, k))}: {len(g)}</summary>{uc}'
                  + tabela(["Typ", wynik.ADRES, wynik.GRUPA, "Powód", "Źródło", "Ile"],
                           ([p.typ, p.uchwyt, p.warstwa, p.powod, p.zrodlo, p.ile] for p in g[:MAX_HTML]), (5,)) + "</details>")
    typy = collections.Counter((o.typ, o.status) for o in r.obiekty if o.status != STRUKTURA)
    cz += ["<h2>Obiekty według typu</h2>", tabela(["Typ", "Status", "Liczba"], ([t, s, n] for (t, s), n in typy.most_common()), (2,))]
    for tytul, kol, wiersze, liczby in wynik.sekcje():
        cz += [f"<h2>{e(tytul)}</h2>", tabela(kol, wiersze, liczby)]
    with open(plik, "w", encoding="utf-8") as f:
        f.write(f'<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f"<title>{e(wynik.nazwa)} – raport</title><style>{CSS}</style></head><body>{''.join(cz)}</body></html>")


def nowy_folder(baza, nazwa):
    """Zawsze nowy folder; nigdy nie nadpisuje istniejącego."""
    try:
        Path(baza).mkdir(parents=True, exist_ok=True)
    except (FileExistsError, NotADirectoryError) as e:
        raise BladCzytnika(f"to nie jest folder na wyniki: {baza}") from e
    cel, i = Path(baza) / nazwa, 2
    while True:
        try:
            cel.mkdir()
            return cel
        except FileExistsError:
            cel, i = Path(baza) / f"{nazwa}_{i}", i + 1


def zapisz(wynik, plik, folder=None, postep=lambda t: None):
    """Komplet wyników w nowym folderze: domyślnie obok pliku źródłowego."""
    plik = Path(plik).resolve()
    cel = nowy_folder(folder or plik.parent, f"{plik.stem}_odczyt_{datetime.datetime.now():%Y-%m-%d_%H%M%S}")
    postep("Zapis wyników…")
    zapisz_json(wynik, cel / "dane.json")
    zapisz_excel(wynik, cel / "tabele.xlsx")
    zapisz_html(wynik, cel / "raport.html")
    wynik.folder = str(cel)
    return cel
