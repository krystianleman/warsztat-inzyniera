"""Odczyt PDF: kopia -> PDFium (treść) i pdfplumber (spis, tabele) -> porównanie -> bilans.
Położenia w mm na arkuszu od lewego górnego rogu strony. Skala rysunku nigdy nie jest stosowana."""
import collections
import difflib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from dokumenty import glowny, kontrolny, ocr as czytnik_ocr, surowy
from dokumenty.kontrolny import liczby, lista, napis, slownik
from rdzen import bilans, wynik as rw
from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, ODCZYTANY, STRUKTURA, Obiekt, Zbior
from rdzen.narzedzia import BladCzytnika, kopia_robocza, odcisk
from rdzen.zapis import Arkusz

FORMATY = {"PDF": "*.pdf"}
MM = 25.4 / 72
FORMATY_A = {"A0": (841, 1189), "A1": (594, 841), "A2": (420, 594), "A3": (297, 420), "A4": (210, 297), "A5": (148, 210)}  # ISO 216
DUZY_OBRAZ = 0.5  # część strony zajęta obrazem, od której nieodczytany obraz czyni odczyt strony częściowym
# Bity uprawnień: ISO 32000-1, tab. 22
ZAKAZY = {3: "drukowanie", 4: "zmiany treści", 5: "kopiowanie tekstu i grafiki", 6: "dodawanie adnotacji", 9: "wypełnianie formularzy",
          11: "składanie dokumentu", 12: "druk w wysokiej jakości"}


@dataclass
class Dokument(Zbior):
    metadane: dict = field(default_factory=dict)
    warstwy: list = field(default_factory=list)
    zakladki: list = field(default_factory=list)


@dataclass
class Wynik(rw.Wynik):
    MODUL = "dokumenty"
    ADRES, GRUPA, MIEJSCE = "Miejsce w PDF", "Warstwa PDF", "Strona"

    def typu(self, *typy):
        return [o for o in self.dane.obiekty if o.typ in typy]

    def uzupelnienie(self):
        s = self.typu("STRONA")
        w = [f"Stron: {len(s)}. Bez odczytanego tekstu: {sum(o.status == NIEODCZYTANY for o in s)}."]
        n = len(self.typu("TEKST_OCR"))
        if n:
            w.append(f"Wierszy z OCR: {n}. OCR myli cyfry i znaki, więc każdy wiersz trzeba porównać z rysunkiem.")
        return w + ["Położenia i rozmiary to mm na arkuszu, nie wymiary obiektu. Skali nie zastosowano do niczego."]

    def podsumowanie(self):
        roz = collections.Counter(tuple(o.geometria["rozmiar_mm"]) for o in self.typu("STRONA") if o.geometria.get("rozmiar_mm"))
        m = self.dane.metadane
        return [*super().podsumowanie(), ("Strony", len(self.typu("STRONA"))),
                ("Rozmiary stron w mm", "; ".join(f"{a:g} × {b:g}: {n}" for (a, b), n in roz.most_common(20)) or "nieznane"),
                ("Program źródłowy", " / ".join(x for x in (m.get("Creator"), m.get("Producer")) if x) or "nie podano"),
                ("Warstwy PDF", f"{len(self.dane.warstwy)}, w tym wyłączonych {sum(not w['widoczna'] for w in self.dane.warstwy)}"),
                *((n, len(self.typu(t))) for n, t in (("Tabele", "TABELA"), ("Obrazy", "OBRAZ"), ("Adnotacje", "ADNOTACJA"), ("Załączniki", "ZAŁĄCZNIK")))]

    def _strony(self):
        n = collections.Counter((o.miejsce, o.typ) for o in self.dane.obiekty)
        for o in self.typu("STRONA"):
            g = o.geometria
            yield [o.miejsce, *(g.get("rozmiar_mm") or ["", ""]), o.wlasciwosci.get("format", ""), n[o.miejsce, "TEKST"], n[o.miejsce, "TEKST_OCR"],
                   n[o.miejsce, "TABELA"], n[o.miejsce, "OBRAZ"], g.get("ścieżki", ""), o.status]
    KOL_STRON = ["Strona", "Szerokość mm", "Wysokość mm", "Format", "Napisy", "Wiersze OCR", "Tabele", "Obrazy", "Ścieżki rysunkowe", "Status"]

    def arkusze(self):
        def poz(o, i):
            r = o.geometria.get("ramka")
            return r[i] if r else ""
        tabele = self.typu("TABELA")
        szer = max((o.geometria["kolumny"] for o in tabele), default=1)
        return [
            Arkusz("Strony", self.KOL_STRON, self._strony(), [10, 14, 14, 18, 10, 12, 10, 10, 18, 14]),
            Arkusz("Teksty", [self.ADRES, "Strona", "Tekst", "Status", self.GRUPA, "X mm", "Y mm", "Kąt", "Wysokość pisma mm", "Niewidoczny", "Uwaga"],
                   ([o.uchwyt, o.miejsce, o.tekst, o.status, o.warstwa, poz(o, 0), poz(o, 1), o.geometria.get("kąt", ""), o.wlasciwosci.get("wysokość_mm", ""),
                     o.wlasciwosci.get("niewidoczny", ""), o.wlasciwosci.get("uwaga", "")] for o in self.typu("TEKST", "TEKST_OCR")),
                   [18, 9, 80, 12, 22, 9, 9, 7, 12, 18, 40]),
            Arkusz("Tabele", ["Tabela", "Strona", "Status", "Wiersz", *(f"K{i}" for i in range(1, szer + 1))],
                   ([o.uchwyt, o.miejsce, o.status, i, *w] for o in tabele for i, w in enumerate(o.wlasciwosci["komórki"], 1)), [16, 9, 12, 8] + [24] * szer),
            Arkusz("Inne", [self.ADRES, "Typ", "Strona", "Status", self.GRUPA, "Tekst", "Właściwości", "Geometria"],
                   ([o.uchwyt, o.typ, o.miejsce, o.status, o.warstwa, o.tekst, o.wlasciwosci or "", o.geometria or ""]
                    for o in self.dane.obiekty if o.typ not in ("STRONA", "TEKST", "TEKST_OCR", "TABELA") and o.status != STRUKTURA), [18, 16, 9, 12, 22, 60, 60, 50])]

    def sekcje(self):
        return [("Strony", self.KOL_STRON, self._strony(), (1, 2, 4, 5, 6, 7, 8))]


def rozpoznaj(plik):
    return "PDF" if surowy.jest_pdf(plik) else None


def _otworz(kopia, haslo, urwany):
    try:
        return pdfium.PdfDocument(kopia, password=haslo)
    except pdfium.PdfiumError as e:
        if e.err_code == pdfium_c.FPDF_ERR_PASSWORD:
            raise BladCzytnika("podane hasło nie otwiera pliku" if haslo else "plik jest chroniony hasłem; podaj je opcją --haslo") from e
        if e.err_code == pdfium_c.FPDF_ERR_SECURITY:
            raise BladCzytnika("plik jest zabezpieczony w sposób, którego program nie obsługuje (np. certyfikatem)") from e
        raise BladCzytnika(f"pliku PDF nie da się otworzyć: {'jest ' + urwany if urwany else 'jest uszkodzony'} ({e})") from e


class _Odczyt:
    """Jeden przebieg; trzyma oba czytniki i zbiera obiekty."""

    def __init__(self, pdf, kontrola, z, kat, z_ocr):
        self.pdf, self.kontrola, self.z, self.kat, self.z_ocr = pdf, kontrola, z, kat, z_ocr
        ukryte, jawne = ({w["nazwa"] for w in z.warstwy if w["widoczna"] == x} for x in (False, True))
        self.ukryte, self.sporne = ukryte - jawne, ukryte & jawne
        for n in sorted(self.sporne):
            z.zglos("niepewny", "kilka warstw ma tę samą nazwę, a tylko część jest włączona: nie wiadomo, które obiekty widać", typ="WARSTWA", warstwa=n)
        self.spis = {"obrazy": [0, 0], "adnotacje": [0, 0]}
        self.stop_ocr = ""

    def dodaj(self, *a, **k):
        o = Obiekt(*a, **k)
        self.z.obiekty.append(o)
        return o

    def mm(self, punkt):
        return [round(x * self.skala, 2) for x in punkt]

    @staticmethod
    def _na(warstwa, zbior):
        """Czy obiekt leży na warstwie ze zbioru, także zagnieżdżonej."""
        return any(w in zbior for w in (warstwa, *warstwa.split(glowny.ZAGNIEZDZENIE)))

    def strona(self, i):
        nr, z = str(i + 1), self.z
        self.adres = f"s. {nr}"
        ob = self.dodaj(self.adres, "STRONA", "", nr)
        self.skala = MM * self._jednostka(i, ob)
        try:
            s = glowny.czytaj(self.pdf, i)
        except pdfium.PdfiumError as e:
            ob.status = NIEODCZYTANY
            z.zglos("nieodczytany", f"nie udało się odczytać strony: {e}", ob)
            if self.kontrola:  # jej adnotacje też przepadły, więc bilans ma się nie zgadzać
                self.spis["adnotacje"][0] += len(self.kontrola.adnotacje(i))
            return
        rozmiar = [round(s.szer * self.skala, 1), round(s.wys * self.skala, 1)]
        ob.geometria = {"rozmiar_mm": rozmiar, "rozmiar_pt": [round(s.szer, 3), round(s.wys, 3)], "obrót": s.obrot,
                        "ścieżki": sum(k[0] for k in s.kreski.values()), "obrazy": len(s.obrazy)}
        etykieta = self.pdf.get_page_label(i)
        if etykieta and etykieta != nr:
            ob.wlasciwosci["numer_na_stronie"] = etykieta
        domyslny = bool(self.kontrola) and i in self.kontrola.bez_rozmiaru
        if domyslny:
            del ob.geometria["rozmiar_mm"], ob.geometria["rozmiar_pt"]
        f = "" if domyslny else next((n for n, (a, b) in FORMATY_A.items() if abs(min(rozmiar) - a) <= 2 and abs(max(rozmiar) - b) <= 2), "")
        if f:
            ob.wlasciwosci["format"] = f"{f} {'pionowo' if rozmiar[1] >= rozmiar[0] else 'poziomo'}"
        podejrzane, zle = self.kontrola.zasoby(i) if self.kontrola else (set(), [])
        teksty = self._teksty(s, nr, podejrzane)
        self._grafika(s, nr)
        self._status(s, ob, teksty, zle, i)
        if domyslny:
            ob.status = NIEPEWNY if ob.status == ODCZYTANY else ob.status
            z.zglos("niepewny", "plik nie podaje rozmiaru strony (MediaBox); położenia policzono jak dla strony 612 × 792 pt", ob)
        obrot = self.kontrola.atrybut(i, "Rotate") if self.kontrola else 0
        if isinstance(obrot, (int, float)) and obrot % 90:
            z.zglos("niepewny", f"błędny obrót strony ({obrot}°), dopuszczalne są wielokrotności 90°; przyjęto {s.obrot}°", ob)
        if self.kontrola:
            self._porownaj(s, ob, teksty, i)
            self._tabele(s, ob, teksty, i)
            self._adnotacje(ob, nr, i)
            self._skala_z_pliku(ob, nr, i)
            self.kontrola.zamknij_strone(i)
        else:
            self.spis["adnotacje"][0] += self._ile_adnotacji(i)[0]

    def _jednostka(self, i, ob):
        """UserUnit: wielkość punktu na dużych arkuszach (ISO 32000-1, 14.11.1); PDFium jej nie uwzględnia."""
        if not self.kontrola:
            return 1
        u = self.kontrola.atrybut(i, "UserUnit")
        if u is None:
            return 1
        if not isinstance(u, (int, float)) or u <= 0:
            self.z.zglos("niepewny", f"błędna wielkość punktu na stronie (UserUnit {u}); rozmiary liczone jak dla 1/72 cala", ob)
            return 1
        ob.wlasciwosci["UserUnit"] = u
        return u

    def _teksty(self, s, nr, podejrzane):
        wynik, powody = [], collections.Counter()
        grupy = [[x for x in g if x.srodek] for g in glowny.napisy(s.znaki)]
        litery = [[x for x in g if x.z.strip()] for g in grupy]
        styk = [glowny.nalozone(a[-1], b[0]) for a, b in zip(litery, litery[1:])]
        for n, g in enumerate(glowny.napisy(s.znaki), 1):
            pelne = grupy[n - 1]
            p, r = pelne[0], glowny.ramka_napisu(g)
            o = self.dodaj(f"{self.adres}, w. {n}", "TEKST", p.warstwa, nr, tekst=glowny.tresc(g), rodzic=self.adres,
                           geometria={"punkt": self.mm(p.punkt), "ramka": self.mm(r), "kąt": round(p.kat, 1) % 360},
                           wlasciwosci={"czcionka": p.czcionka, "wysokość_mm": round(p.wys * self.skala, 2)})
            wynik.append(o)
            ukryty = [t for t, jest in (("warstwa wyłączona", self._na(p.warstwa, self.ukryte)), ("tekst bez rysowania", p.niewidoczny),
                                        ("poza stroną", r[2] < 0 or r[3] < 0 or r[0] > s.szer or r[1] > s.wys),
                                        ("poza obszarem przycięcia", all(_poza(x.ramka, x.przyciecie) for x in pelne))) if jest]
            if ukryty:
                o.ukryty, o.wlasciwosci["niewidoczny"] = True, ", ".join(ukryty)
            zly = any(x.bez_mapy or x.z in "\ufffd\0\ufffe" or "\ue000" <= x.z <= "\uf8ff" or "\ud800" <= x.z <= "\udfff" for x in pelne)
            uwagi = [t for t, jest in (("znaki bez zapisanego odpowiednika w Unicode: litery mogą być błędne", zly),
                                       ("czcionka bez mapy znaków (ToUnicode): litery mogą być błędne", not zly and any(x.czcionka in podejrzane for x in pelne)),
                                       ("nie wiadomo, czy warstwa jest włączona (nazwa się powtarza)", self._na(p.warstwa, self.sporne)),
                                       ("napis nakłada się na sąsiedni: znaki mogą być pomieszane lub pominięte", any(styk[max(0, n - 2):n])),
                                       ("niewidoczna warstwa tekstowa, zwykle z OCR innego programu", p.niewidoczny)) if jest]
            if uwagi:
                o.status, o.wlasciwosci["uwaga"] = NIEPEWNY, "; ".join(uwagi)
                powody[p.warstwa, o.wlasciwosci["uwaga"]] += 1
        for (warstwa, powod), ile in powody.items():
            self.z.zglos("niepewny", f"{self.adres}: {powod}", typ="TEKST", warstwa=warstwa, ile=ile)
        return wynik

    def _grafika(self, s, nr):
        if s.kreski or s.cieniowania:
            self.dodaj(f"{self.adres}, wektory", "WEKTORY", "", nr, CZESCIOWY, rodzic=self.adres, geometria={
                "ścieżki": sum(k[0] for k in s.kreski.values()), "odcinki": sum(k[1] for k in s.kreski.values()), "cieniowania": s.cieniowania,
                "wg_warstw": {w: {"ścieżki": a, "odcinki": b} for w, (a, b) in s.kreski.items()}})
        for n, x in enumerate(s.obrazy, 1):
            self.dodaj(f"{self.adres}, obraz {n}", "OBRAZ", x["warstwa"], nr, CZESCIOWY, rodzic=self.adres, ukryty=self._na(x["warstwa"], self.ukryte),
                       geometria={"ramka": self.mm(x["ramka"])}, wlasciwosci={"piksele": x["piksele"], "zapis": x["zapis"]})

    def _status(self, s, ob, teksty, zle, i):
        """Czy strona ma warstwę tekstową i czy obrazy nie zasłaniają jej treści."""
        z, pole = self.z, s.szer * s.wys or 1
        udzial = min(1, sum(max(0, min(r[2], s.szer) - max(r[0], 0)) * max(0, min(r[3], s.wys) - max(r[1], 0)) for r in (x["ramka"] for x in s.obrazy)) / pole)
        widoczne = [o for o in teksty if not o.ukryty]
        tylko_ocr = any("bez rysowania" in o.wlasciwosci.get("niewidoczny", "") for o in teksty) and udzial >= DUZY_OBRAZ
        for t in zle:
            ob.status = CZESCIOWY
            z.zglos("częściowy", t, ob)
        if not teksty and not (s.obrazy or s.kreski or s.cieniowania):
            if not zle:
                z.zglos("informacja", "strona jest pusta", ob)
            return
        if tylko_ocr:
            ob.status = NIEPEWNY
            z.zglos("niepewny", "skan z niewidoczną warstwą tekstową (OCR innego programu): tekst porównaj z obrazem", ob)
            if self.z_ocr:
                self._ocr(ob, i, s, widoczne)
            return
        if widoczne and udzial < DUZY_OBRAZ:
            return
        if not widoczne:
            ob.status = NIEODCZYTANY
            powod = "brak widocznej warstwy tekstowej: " + (f"skan (obrazy zajmują {udzial:.0%} strony)" if udzial >= DUZY_OBRAZ else
                    "napisy mogły zostać zamienione na kreski (np. czcionki SHX) albo ich nie ma" if s.kreski else "tylko obrazy" if s.obrazy else "tekst jest, ale go nie widać")
        else:
            ob.status, powod = CZESCIOWY, f"obrazy zajmują {udzial:.0%} strony, a ich treści nie odczytano"
        if self.z_ocr and self._ocr(ob, i, s, widoczne):
            ob.status = NIEPEWNY
            z.zglos("niepewny", powod + "; tekst odczytany przez OCR", ob)
        else:
            z.zglos("nieodczytany" if ob.status == NIEODCZYTANY else "częściowy", powod + ("" if self.z_ocr else "; można użyć opcji --ocr"), ob)

    def _ocr(self, ob, i, s, teksty):
        """True, gdy OCR coś odczytał."""
        if self.stop_ocr:
            return False
        try:
            skala = glowny.rysuj(self.pdf, i, self.kat / "strona.png", czytnik_ocr.DPI, czytnik_ocr.MAX_PIKSELI)
            linie, kat = czytnik_ocr.czytaj(self.kat)
        except BladCzytnika as e:
            self.stop_ocr = str(e)
            self.z.zglos("nieodczytany", f"{e}. Skanów od tej strony nie czytano.", ob)
            return False
        n = znane = 0
        obrot = math.radians(kat or 0)
        for tekst, r in linie:
            # OCR podaje ramki po wyprostowaniu obrazu wokół środka; tu wracają na stronę
            rogi = [_obroc(x / skala - s.szer / 2, y / skala - s.wys / 2, obrot) for x, y in ((r[0], r[3]), (r[2], r[3]), (r[0], r[1]), (r[2], r[1]))]
            rogi = [(x + s.szer / 2, y + s.wys / 2) for x, y in rogi]
            r = self.mm(glowny.ramka(rogi))
            if any(_w(_srodek(r), o.geometria["ramka"]) and _podobne(tekst, o.tekst) for o in teksty):
                znane += 1  # ten napis jest już odczytany z warstwy tekstowej
                continue
            n += 1
            self.dodaj(f"{self.adres}, ocr {n}", "TEKST_OCR", "", ob.miejsce, NIEPEWNY, tekst=tekst, rodzic=self.adres,
                       geometria={"punkt": self.mm(rogi[0]), "ramka": r, "kąt": round(-(kat or 0), 1) % 360}, wlasciwosci={"uwaga": "OCR"})
        if znane:
            self.z.zglos("informacja", f"pominięto wierszy OCR zgodnych z warstwą tekstową: {znane}", ob)
        if n:
            self.z.zglos("niepewny", f"{self.adres}: tekst z OCR Windows ({czytnik_ocr.JEZYK}, {skala * 72:.0f} dpi"
                         + (f", tekst obrócony o {kat:.1f}°" if kat else "") + "); silnik nie podaje pewności odczytu", typ="TEKST_OCR", ile=n)
        else:
            self.z.zglos("informacja", "OCR nie znalazł na stronie nowego tekstu", ob)
        return bool(n)

    def _porownaj(self, s, ob, teksty, i):
        glowne = kontrolny.znaki(x.z for x in s.znaki if x.srodek)
        try:
            brak, nadmiar, cid, obrazy = self.kontrola.tresc(i, glowne)
        except Exception as e:  # pdfminer zgłasza błędy wielu typów
            self.z.zglos("niepewny", f"czytnik kontrolny nie odczytał strony ({type(e).__name__}): tekst bez porównania, tabel nie szukano", ob)
            self.spis["obrazy"] = None
            return
        ob.wlasciwosci["znaki"] = {"PDFium": glowne.total(), kontrolny.NAZWA: glowne.total() + brak.total() - nadmiar.total(), "bez_mapy": cid}

        def probka(c):
            return f"{c.total()} ({''.join(x for x, _ in c.most_common(20))})" if c else "0"
        if cid and not any(o.status == NIEPEWNY for o in teksty):
            self.z.zglos("niepewny", f"{cid} znaków nie ma według czytnika kontrolnego odpowiednika w Unicode", ob)
        if brak or nadmiar.total() > cid:  # znak bez mapy PDFium może podać jako literę, więc tyle nadmiaru jest wyjaśnione
            self.z.zglos("różnica", f"czytniki widzą różny tekst; znaki tylko w {kontrolny.NAZWA}: {probka(brak)}, tylko w PDFium: {probka(nadmiar)}",
                         ob, zrodlo=f"PDFium, {kontrolny.NAZWA}")
        if self.spis["obrazy"]:
            self.spis["obrazy"][0] += obrazy
            self.spis["obrazy"][1] += len(s.obrazy)

    def _tabele(self, s, ob, teksty, i):
        try:
            tabele = self.kontrola.tabele(i)
        except Exception as e:
            self.z.zglos("częściowy", f"nie udało się wyszukać tabel ({type(e).__name__}); ich tekst jest w napisach", ob)
            return
        if tabele is None:
            self.z.zglos("częściowy", "za dużo linii, żeby szukać tabel; ich tekst jest w napisach", ob)
            return
        n, grupy = 0, glowny.napisy(s.znaki) if tabele else []
        for ramka, wiersze, kontrolne in tabele:
            w_tabeli = [x for x in s.znaki if x.srodek and _w(x.srodek, ramka)]
            skryte = {id(x) for x in w_tabeli if self._na(x.warstwa, self.ukryte)}
            ukryta = bool(skryte) and all(id(x) in skryte or not x.z.strip() for x in w_tabeli)
            if ukryta:
                skryte = set()
            jawne = [x for x in s.znaki if id(x) not in skryte]
            komorki = self._komorki(jawne, wiersze)
            if sum(bool(t) for w in komorki for t in w) < 2 or sum(len(w) for w in komorki) < 2:
                continue  # ramka z jednym napisem to nie tabela
            n += 1
            o = self.dodaj(f"{self.adres}, tab. {n}", "TABELA", "", ob.miejsce, rodzic=self.adres, wlasciwosci={"komórki": komorki},
                           geometria={"ramka": self.mm(ramka), "wiersze": len(wiersze), "kolumny": max(len(w) for w in wiersze)})
            if ukryta:
                o.ukryty, o.wlasciwosci["niewidoczny"] = True, "warstwa wyłączona"
            puste = sum(k is None for w in wiersze for k in w)
            w_ramce = kontrolny.znaki(x.z for x in w_tabeli if id(x) not in skryte)
            w_komorkach = kontrolny.znaki(t for w in komorki for t in w if t)
            uwagi = [t for t, jest in (
                (f"komórki scalone lub nieregularne ({puste} pól siatki bez własnej komórki)", puste),
                ("część tekstu leży w obrysie tabeli, ale poza komórkami", w_ramce - w_komorkach),
                ("napis przecina linię między komórkami", self._przeciety(grupy, wiersze)),
                ("w komórkach pominięto tekst z warstw wyłączonych (jest w napisach)", skryte),
                ("czytniki inaczej przypisują tekst do komórek", not skryte and any(kontrolny.znaki([a or ""]) != kontrolny.znaki([b or ""])
                                                                      for w, v in zip(komorki, kontrolne) for a, b in zip(w, v)))) if jest]
            if any(x.status == NIEPEWNY and _w(_srodek(x.geometria["ramka"]), o.geometria["ramka"]) for x in teksty):
                uwagi.append("tabela zawiera tekst niepewny")
            if uwagi:
                o.status = NIEPEWNY
                self.z.zglos("niepewny", "; ".join(uwagi), o)

    @staticmethod
    def _przeciety(grupy, wiersze):
        """Czy sąsiednie litery jednego wyrazu trafiły do różnych komórek (np. scalonych bez usunięcia linii)."""
        pola = [r for w in wiersze for r in w if r]

        def pole(x):
            return next((i for i, r in enumerate(pola) if _w(x.srodek, r)), None)
        for g in grupy:
            for a, b in zip(g, g[1:]):
                if a.srodek and b.srodek and a.z.strip() and b.z.strip():
                    i, j = pole(a), pole(b)
                    if i != j and i is not None and j is not None:
                        return True
        return False

    @staticmethod
    def _komorki(znaki, wiersze):
        """Tekst komórek z czytnika głównego: znak należy do komórki, w której ma środek; None = brak komórki."""
        pola = [(i, j, r) for i, w in enumerate(wiersze) for j, r in enumerate(w) if r]
        tresc, ost = collections.defaultdict(list), None
        for x in znaki:
            if x.srodek:
                ost = next(((i, j) for i, j, r in pola if _w(x.srodek, r)), None)
            if ost:
                tresc[ost].append(x)
        return [[glowny.tresc(tresc[i, j]) if r else None for j, r in enumerate(w)] for i, w in enumerate(wiersze)]

    def _ile_adnotacji(self, i):
        """Liczba adnotacji według PDFium i przekształcenie na układ strony."""
        s = self.pdf[i]
        try:
            return max(0, pdfium_c.FPDFPage_GetAnnotCount(s)), glowny.na_strone(s, *s.get_size())
        finally:
            s.close()

    def _adnotacje(self, strona, nr, i):
        """Dopiski, odnośniki, pola formularzy. AutoCAD zapisuje tak napisy z czcionek SHX (autor „AutoCAD SHX Text”)."""
        ile, uklad = self._ile_adnotacji(i)
        self.spis["adnotacje"][0] += ile
        shx = False
        for n, a in enumerate(self.kontrola.adnotacje(i), 1):
            self.spis["adnotacje"][1] += 1
            rodzaj, r = napis(a.get("Subtype")), liczby(a.get("Rect"))
            wl = {"rodzaj": rodzaj, "autor": napis(a.get("T")), "zmieniono": napis(a.get("M")), "miara": napis(slownik(a.get("Measure")).get("R"))}
            tekst = napis(a.get("Contents")) or " ".join(re.sub(r"<[^>]*>", " ", napis(a.get("RC"))).split())
            if rodzaj == "Link":
                cel = slownik(a.get("A"))
                tekst = tekst or napis(cel.get("URI"))
                wl["działanie"] = napis(cel.get("S"))
                wl["plik"] = napis(slownik(cel.get("F")).get("UF") or slownik(cel.get("F")).get("F") or (cel.get("F") if not slownik(cel.get("F")) else None))
            if rodzaj == "Widget":
                wl["pole"], wart, rodzaj_pola = self._pole(a)
                wl["rodzaj_pola"], wl["stan"] = rodzaj_pola, napis(a.get("AS"))
                tekst = wart if rodzaj_pola != "Sig" else ""
                wl.pop("autor")
            o = self.dodaj(f"{self.adres}, adn. {n}", "ADNOTACJA", napis(slownik(a.get("OC")).get("Name")), nr, STRUKTURA if rodzaj == "Popup" else ODCZYTANY,
                           tekst=tekst or None, rodzic=self.adres, wlasciwosci={k: v for k, v in wl.items() if v})
            shx = shx or "SHX" in wl.get("autor", "")
            if len(r) == 4:
                o.geometria["ramka"] = self.mm(glowny.ramka([uklad(*r[:2]), uklad(*r[2:])]))
            flagi = a.get("F")
            o.ukryty = isinstance(flagi, int) and bool(flagi & 0b100010) or self._na(o.warstwa, self.ukryte)  # Hidden, NoView: tab. 165
            if o.ukryty:
                o.wlasciwosci["niewidoczny"] = "adnotacja ukryta"
            bez_tresci = not tekst and (rodzaj not in ("Link", "Popup", "Widget", "FileAttachment") or wl.get("rodzaj_pola") == "Sig")
            if not a or bez_tresci:
                o.status = CZESCIOWY if a else NIEODCZYTANY
                self.z.zglos("częściowy" if a else "nieodczytany", f"adnotacja {rodzaj} nie ma zapisanego tekstu: jej rysunku ani treści nie odczytano" if a else "adnotacji nie ma w pliku", o)
            if rodzaj == "FileAttachment":
                self.zalacznik(f"{self.adres}, zał. {n}", nr, "", slownik(a.get("FS")))
        if shx:
            self.z.zglos("informacja", "napisy z czcionek SHX są kreskami, a ich treść zapisano w adnotacjach", strona)

    @staticmethod
    def _pole(a):
        """Nazwa, wartość i rodzaj pola formularza; mogą być odziedziczone po polu nadrzędnym."""
        nazwy, wart, rodzaj = [], "", ""
        for _ in range(32):
            nazwy += [napis(a.get("T"))] if a.get("T") else []
            rodzaj = rodzaj or napis(a.get("FT"))
            wart = wart or ("" if rodzaj == "Sig" else napis(a.get("V")))
            a = slownik(a.get("Parent"))
            if not a:
                break
        return ".".join(reversed(nazwy)), wart, rodzaj

    def zalacznik(self, adres, miejsce, nazwa, opis):
        """Załącznik jest wykazany, ale nie czytany: może być dowolnym plikiem."""
        ef = slownik(opis.get("EF"))
        dane = slownik(ef.get("F") or ef.get("UF"))
        o = self.dodaj(adres, "ZAŁĄCZNIK", "", miejsce, NIEODCZYTANY, tekst=napis(opis.get("UF")) or napis(opis.get("F")) or nazwa, wlasciwosci={
            k: v for k, v in (("opis", napis(opis.get("Desc"))), ("typ_pliku", napis(dane.get("Subtype"))), ("bajtów", napis(slownik(dane.get("Params")).get("Size")))) if v})
        self.z.zglos("nieodczytany", "treści załącznika nie odczytano; zapisz go z przeglądarki PDF i odczytaj osobno", o)

    def _skala_z_pliku(self, strona, nr, i):
        """Skala zapisana przez program CAD w obszarach rysunku (VP/Measure, ISO 32000-1, 12.9). Tylko przepisana."""
        for n, v in enumerate(lista(self.kontrola.atrybut(i, "VP")), 1):
            v = slownik(v)
            m = slownik(v.get("Measure"))
            o = self.dodaj(f"{self.adres}, obszar {n}", "SKALA", "", nr, tekst=napis(m.get("R")) or None, rodzic=self.adres,
                           wlasciwosci={k: x for k, x in (("nazwa", napis(v.get("Name"))), ("rodzaj", napis(m.get("Subtype"))),
                                                          ("jednostka", napis([slownik(x).get("U") for x in lista(m.get("X"))]))) if x},
                           geometria={"BBox_pt": liczby(v.get("BBox"))})
            self.z.zglos("ostrzeżenie", "skala zapisana w pliku przez program źródłowy; nie sprawdzono jej z rysunkiem ani nie użyto" if o.tekst
                         else "obszar pomiarowy bez opisu skali", o)


def _srodek(r):
    return (r[0] + r[2]) / 2, (r[1] + r[3]) / 2


def _obroc(x, y, kat):
    """Obrót zgodny z zegarem w układzie z osią Y w dół."""
    return x * math.cos(kat) - y * math.sin(kat), x * math.sin(kat) + y * math.cos(kat)


def _podobne(a, b):
    """Czy OCR odczytał ten sam napis; samo położenie nie wystarcza (np. ukośny znak wodny obejmuje całą stronę)."""
    a, b = ("".join(x.casefold().split()) for x in (a, b or ""))
    return difflib.SequenceMatcher(None, a, b, False).ratio() >= 0.6


def _poza(r, p):
    """Czy ramka leży w całości poza prostokątem przycięcia."""
    return p is not None and (r[2] <= p[0] or r[0] >= p[2] or r[3] <= p[1] or r[1] >= p[3])


def _w(p, r):
    return r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]


def _o_pliku(pdf, z, haslo):
    """Metadane, zabezpieczenia, formularze i podpisy."""
    wer = pdf.get_version()
    z.metadane = {"wersja_pdf": f"{wer / 10:.1f}" if wer else "nieznana", **pdf.get_metadata_dict(skip_empty=True)}
    z.zakladki = [{"tytuł": b.get_title(), "poziom": b.level + 1, "strona": (d.get_index() + 1 if d and d.get_index() is not None else None)}
                  for b in pdf.get_toc() for d in [b.get_dest()]]
    if pdfium_c.FPDF_GetSecurityHandlerRevision(pdf) >= 0:
        u = pdfium_c.FPDF_GetDocUserPermissions(pdf)
        zakazy = [t for b, t in ZAKAZY.items() if not u >> (b - 1) & 1]
        z.metadane["zabezpieczenia"] = "ograniczenia: " + ", ".join(zakazy) if zakazy else "szyfrowanie bez ograniczeń"
        z.zglos("ostrzeżenie", f"plik jest zaszyfrowany; autor zabronił: {', '.join(zakazy)}. Sprawdź, czy wolno Ci użyć treści." if zakazy
                else "plik jest zaszyfrowany, bez ograniczeń użycia", typ="PLIK")
    elif haslo:
        z.zglos("informacja", "podano hasło, ale plik nie jest zaszyfrowany", typ="PLIK")
    if pdf.get_formtype() in (pdfium_c.FORMTYPE_XFA_FULL, pdfium_c.FORMTYPE_XFA_FOREGROUND):
        z.zglos("nieodczytany", "formularz XFA: jego właściwej treści nie ma na stronach i nie została odczytana", typ="PLIK")
    n = pdfium_c.FPDF_GetSignatureCount(pdf)
    if n > 0:
        z.zglos("informacja", f"podpisów cyfrowych: {n}; ważności nie sprawdzano", typ="PLIK")


def przetworz(plik, postep=lambda t: None, ocr=False, haslo=None):
    """ocr: strony bez tekstu czytać OCR Windows. haslo: do otwarcia pliku; nie trafia do wyniku."""
    plik = Path(plik).resolve()
    z = Dokument("PDFium", glowny.WERSJA, {"nazwa": "mm na arkuszu (1 punkt PDF = 1/72 cala)", "początek": "lewy górny róg strony, oś Y w dół",
                                           "wymiary_rzeczywiste": "nieznane, nie obliczano"})
    with kopia_robocza(plik, "dokument.pdf") as (kat, kopia, skrot), kontrolny.Dziennik() as dziennik:
        bajty = kopia.read_bytes()
        urwany, surowe = surowy.niepelny(bajty), surowy.strony(bajty)
        del bajty
        pdf = _otworz(kopia, haslo, urwany)
        try:
            kontrola = kontrolny.Dokument(kopia, haslo)
        except Exception as e:  # pdfminer zgłasza błędy wielu typów
            kontrola = None
            z.zglos("nieodczytany", f"czytnik kontrolny nie otworzył pliku ({type(e).__name__}): brak porównania tekstu, tabel, adnotacji i załączników; rozmiary liczone jak dla punktu 1/72 cala i niesprawdzone (przy braku w pliku PDFium podstawia 612 × 792 pt)", typ="PLIK")
        try:
            _calosc(pdf, kontrola, z, kat, ocr, haslo, urwany, surowe, postep)
        finally:
            if kontrola:
                kontrola.close()
            pdf.close()
        for (kat_wpisu, t), n in dziennik.wpisy.items():
            z.zglos(kat_wpisu, t, typ="PLIK", zrodlo="biblioteka", ile=n)
    return Wynik(plik.name, rw.teraz(), skrot, z, "PDF", odcisk(plik) == skrot)


def _calosc(pdf, kontrola, z, kat, z_ocr, haslo, urwany, surowe, postep):
    _o_pliku(pdf, z, haslo)
    ile, spis = len(pdf), {}
    if kontrola:
        z.warstwy = kontrola.warstwy()
        z.metadane = {**{k: v for k, v in kontrola.informacje().items() if v}, **z.metadane}
        spis["strony"] = len(kontrola.drzewo) + kontrola.braki, ile
        if kontrola.braki:
            z.zglos("niepewny", f"w spisie stron {kontrola.braki} wskazań prowadzi do brakujących obiektów", typ="PLIK")
        if surowe is not None and surowe - set(kontrola.drzewo):
            z.zglos("niepewny", f"w pliku jest {len(surowe - set(kontrola.drzewo))} stron spoza spisu stron (usunięte albo zgubione); nie odczytano ich", typ="PLIK")
        if len(kontrola.strony) != ile:
            z.zglos("różnica", f"PDFium widzi {ile} stron, a {kontrolny.NAZWA} {len(kontrola.strony)}; stron nie porównano, tabel i adnotacji nie odczytano, rozmiary liczone jak dla punktu 1/72 cala", typ="PLIK")
    o = _Odczyt(pdf, kontrola if kontrola and len(kontrola.strony) == ile else None, z, kat, z_ocr)
    for i in range(ile):
        postep(f"Strona {i + 1} z {ile}…")
        o.strona(i)
    if kontrola:
        zal = kontrola.zalaczniki()
        for n, (nazwa, opis) in enumerate(zal, 1):
            o.zalacznik(f"zał. {n}", "", nazwa, opis)
    else:
        zal = []
        if surowe is not None:
            spis["strony"] = len(surowe), ile
        else:
            z.zglos("niepewny", "liczby stron nie sprawdzono drugim sposobem", typ="PLIK")
    spis["załączniki"] = pdf.count_attachments(), len(zal)
    spis.update({k: tuple(v) for k, v in o.spis.items() if v})
    for typ, powod in (("WEKTORY", "rysunek z kresek: policzony, ale nie rozpoznano elementów ani wymiarów; do pomiarów użyj DWG, DXF lub IFC"),
                       ("OBRAZ", "zapisano położenie i rozmiar obrazu; jego treści nie odczytano")):
        for warstwa, n in collections.Counter(x.warstwa for x in z.obiekty if x.typ == typ).items():
            z.zglos("częściowy", powod, typ=typ, warstwa=warstwa, ile=n)
    if any(x.typ == "TABELA" for x in z.obiekty):
        z.zglos("informacja", "PDF nie zapisuje tabel: układ ustalono z linii siatki. Tabel bez linii nie wykryto; ich tekst jest w napisach.", typ="TABELA")
    bilans.zamknij(z, spis, "miejsce w PDF", urwany)


def parametry(a):
    a.add_argument("--ocr", action="store_true", help="PDF: strony bez warstwy tekstowej czytaj OCR Windows (wynik zawsze niepewny)")
    a.add_argument("--haslo", help="PDF: hasło do otwarcia pliku")
