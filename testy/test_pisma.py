"""Dokumenty budowy: braki, ślad liczb, obmiar (DOCX i XLSX), szablony. Oczekiwane liczby policzone ręcznie w komentarzach."""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path

import docx
import openpyxl
from docx.oxml.ns import qn

import test_cad_dwg  # noqa: F401 – ustawia ścieżkę do kodu
from pisma import obmiar, rodzaje
from pisma.polecenie import main
from pisma.wartosci import Zrodlo
from rdzen import policz

W = Path(__file__).resolve().parent / "wzorce_pisma"
LO = next((p for p in (Path(r"C:/Program Files/LibreOffice/program/soffice.com"), Path(shutil.which("soffice") or "-")) if p.is_file()), None)
ZNAK = "DO UZUPEŁNIENIA"
NB = "\u00a0"


def tekst(plik):
    """Cały widoczny tekst DOCX czytany wprost z XML, niezależnie od kodu programu."""
    with zipfile.ZipFile(plik) as z:
        return "\n".join(re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", z.read(n).decode("utf-8"))) for n in z.namelist() if re.match(r"word/(document|header|footer|footnotes)\d*\.xml", n))


def pelne(rodzaj, **k):
    """Wzór wypełniony tekstem „x”, bez żadnego braku."""
    d = rodzaje.wzor(rodzaj)
    for p in rodzaje.pola(rodzaj):
        dana = {"data": "2026-12-20", "kwota": "1 zł", "liczba": 2}
        d[p.klucz] = [{q.klucz: dana.get(q.typ, "x") for q, _ in p.kolumny}] if p.kolumny else dana.get(p.typ, "x")
    if rodzaj == "obmiar":
        d["pozycje"] = [{"podstawa": "poz. 1", "opis": "x", "jm": "m3", "wiersze": [{"opis": "x", "dzialanie": "2*3"}]}]
    return {**d, **k}


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.f, self.wy = Path(t.name), []

    def uruchom(self, *argi):
        self.wy = []
        return main([str(a) for a in argi], self.wy.append)

    def ma(self, *slowa):
        for x in slowa:
            self.assertIn(x, "\n".join(self.wy))

    def plik(self, nazwa, d):
        (self.f / nazwa).write_text(d if isinstance(d, str) else json.dumps(d, ensure_ascii=False), "utf-8")
        return self.f / nazwa

    def utworz(self, d, kod=0):
        self.plik("d.json", d)
        for x in self.f.glob("d*.docx"):
            x.unlink()
        for x in (*self.f.glob("d*.xlsx"), *self.f.glob("d*_slad.json")):
            x.unlink()
        self.assertEqual(self.uruchom("utworz", self.f / "d.json"), kod, self.wy)
        return tekst(self.f / "d.docx"), json.loads((self.f / "d_slad.json").read_text("utf-8"))

    def wynik(self, obiekty, zgodny=True, modul="obcy"):
        f = self.f / "wynik"
        f.mkdir(exist_ok=True)
        (f / "dane.json").write_text(json.dumps({"schemat": 1, "modul": modul, "plik": "rys.dwg", "sha256": "ab" * 32, "dane": {
            "obiekty": [{"uchwyt": f"A{i}", "typ": "Pole", "warstwa": "S", "miejsce": "M", "status": "odczytany", "ukryty": False, "geometria": {}, "tekst": None, "wlasciwosci": {}, **o} for i, o in enumerate(obiekty)],
            "problemy": [], "jednostki": {"nazwa": "mm"}, "bilans": {"zgodny": zgodny}}}), "utf-8")
        return f


class Wzory(Baza):
    def test_kazdy_rodzaj(self):
        self.assertEqual(self.uruchom("wzor"), 0)
        self.assertEqual(len(self.wy), 8)
        for r in rodzaje.RODZAJE:
            with self.subTest(r):
                self.assertEqual(self.uruchom("wzor", r, "--wynik", self.f), 0)
                p = self.f / f"{r}.json"
                d = json.loads(p.read_text("utf-8"))
                for pole in rodzaje.pola(r):
                    self.assertIn(pole.klucz, d)
                    self.assertIn("wymagane" if pole.wymagane else "nieobowiązkowe", str(d["_opis"][pole.klucz]))
                self.assertTrue(d["_podstawa"])
                # Pusty wzór: dokument powstaje, a każde pole jest brakiem widocznym w dokumencie.
                self.assertEqual(self.uruchom("utworz", p), 1)
                t = tekst(self.f / f"{r}.docx")
                self.assertGreaterEqual(t.count(ZNAK), len(rodzaje.pola(r)))
                braki = json.loads((self.f / f"{r}_slad.json").read_text("utf-8"))["wykazy"]
                braki = next(v for k, v in braki.items() if k.startswith("Braki"))
                for pole in rodzaje.pola(r):
                    self.assertTrue(any(b.startswith(pole.klucz) for b in braki), pole.klucz)

    def test_wypelnione_bez_brakow(self):
        for r in rodzaje.RODZAJE:
            with self.subTest(r):
                t, _ = self.utworz(pelne(r))
                self.assertNotIn(ZNAK, t)
                self.assertIn(rodzaje.RODZAJE[r].tytul, t)

    def test_naglowek_tabeli_trzyma_sie_wiersza(self):
        self.utworz(pelne("koniecznosc"))
        t = docx.Document(self.f / "d.docx").tables[-2]  # ostatnia tabela to podpisy
        self.assertTrue(all(k.paragraphs[0].paragraph_format.keep_with_next for k in t.rows[0].cells))
        self.assertIsNotNone(t.rows[0]._tr.trPr.find(qn("w:tblHeader")))

    def test_szerokosci_tabel(self):
        for r in rodzaje.RODZAJE:
            for p in rodzaje.pola(r):
                if p.kolumny and p.klucz != "pozycje":
                    self.assertAlmostEqual(sum(s for _, s in p.kolumny), 16, msg=f"{r}.{p.klucz}")


class Braki(Baza):
    def test_puste_niepewne_i_nieznane(self):
        d = pelne("notatka", tresc="  ", dotyczy={"wartosc": "dach", "niepewne": True, "uwaga": "z pamięci"}, sporzadzil="nie dotyczy", adresat="nie dotyczy", nadmiar="zgubione?", data="2026-02-30")
        del d["miejsce"]
        t, s = self.utworz(d, 1)
        self.assertEqual(t.count(ZNAK), 5)
        self.assertIn("dach " + ZNAK, t)
        self.assertIn("2026-02-30 " + ZNAK, t)
        w = "\n".join(self.wy)
        for x in (": 5", "miejsce: puste", "tresc: puste", "dotyczy: z pamięci", "sporzadzil: pole wymagane", "data: nieczytelna", "Nieznane pola w danych (nie weszły do dokumentu): 1", "nadmiar"):
            self.assertIn(x, w)

    def test_wiersz_tabeli(self):
        d = pelne("odbior_zanikajacych", wady="nie stwierdzono", uczestnicy=[{"osoba": "Jan Próbny", "funkcja": "", "strona": "W", "tel": "1"}, {"osoba": "", "funkcja": "", "strona": ""}],
                  roboty=[{"opis": "a", "ilosc": "1.234,5", "jm": "m2", "uwagi": "x"}, {"opis": "zero", "ilosc": 0, "jm": "m2", "uwagi": "x"}], podpisy=["Inspektor", ""])
        t, s = self.utworz(d, 1)
        self.assertEqual(t.count(ZNAK), 1 + 3 + 1 + 1)
        w = "\n".join(self.wy)
        for x in ("uczestnicy[1].funkcja: puste", "uczestnicy[1].tel", "uczestnicy[2]: cały wiersz pusty", "roboty[1].ilosc: to nie jest liczba", "podpisy[2]: puste"):
            self.assertIn(x, w)
        self.assertNotIn("roboty[2]", w)

    def test_kwota_bez_waluty_i_znaki(self):
        t, _ = self.utworz(pelne("odbior_koncowy", wartosc=12500.5, ocena="a\u0001b"), 1)
        self.assertIn(f"12{NB}500,5 {ZNAK}", t)
        t, s = self.utworz(pelne("odbior_koncowy", wartosc={"wartosc": 1234567.895, "jednostka": "zł netto", "miejsca": 2}))
        self.assertIn(f"1{NB}234{NB}567,90{NB}zł netto", t)
        self.assertEqual(next(x for x in s["liczby"] if x["pole"] == "wartosc")["pochodzenie"], "podane przez użytkownika")

    def test_nie_nadpisuje(self):
        p = self.plik("d.json", pelne("notatka"))
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        for _ in range(3):
            self.assertEqual(self.uruchom("utworz", p), 0)
        self.assertEqual(sorted(x.name for x in self.f.glob("*.docx")), ["d.docx", "d_2.docx", "d_3.docx"])
        self.assertEqual(h, hashlib.sha256(p.read_bytes()).hexdigest())

    def test_bledne_uzycie(self):
        for zle in ("{", "[]", '{"rodzaj": "xyz"}', '{"rodzaj": "notatka", "numer": "1", "numer": "2"}', '{"rodzaj": "notatka", "numer": NaN}'):
            with self.subTest(zle):
                self.assertEqual(self.uruchom("utworz", self.plik("z.json", zle)), 2)
        self.assertEqual(self.uruchom("utworz", self.f / "brak.json"), 2)
        self.assertEqual(self.uruchom("wzor", "xyz"), 2)
        self.assertFalse(list(self.f.glob("*.docx")))


class Odwolania(Baza):
    def pole(self, v, kod=0):
        t, s = self.utworz(pelne("material", ilosc=v), kod)
        return t, next((x for x in s["liczby"] if x["pole"] == "ilosc"), None)

    def test_suma_z_przeliczeniem(self):
        f = self.wynik([{"geometria": {"pole": 1250000}}, {"geometria": {"pole": 2500000.5}}, {"typ": "Inny", "geometria": {"pole": 9}}])
        odw = {"z": "wynik", "lista": "obiekty", "filtry": {"typ": "Pole"}, "pole": "geometria.pole", "jednostka_zrodla": "mm2", "na": "m2", "miejsca": 2}
        t, s = self.pole({**odw, "dzialanie": "suma"})  # 1,25 + 2,5000005 = 3,7500005 m2
        self.assertIn(f"3,75{NB}m2", t)
        self.assertEqual((s["pochodzenie"], s["wartosc"], s["adresy"], s["trafien"]), ("skrypt", "3.7500005", ["A0", "A1"], 2))
        self.assertEqual(s["sha256_wyniku"], hashlib.sha256((f / "dane.json").read_bytes()).hexdigest())
        self.assertIn(f"1,25{NB}m2", self.pole({**odw, "dzialanie": "min"})[0])
        self.assertIn(f"2,50{NB}m2", self.pole({**odw, "dzialanie": "max"})[0])

    def test_ostrzezenia_rdzenia(self):
        """Trafienie bez liczby, pozycja niepewna i zły bilans muszą zostać w dokumencie jako „sprawdzić”."""
        for ob, zg, slowo in (([{"dl": 1, "jednostka": "m"}, {"jednostka": "m"}], True, "nie ma liczby"), ([{"dl": 1, "jednostka": "m", "status": "niepewny"}], True, "do sprawdzenia"),
                              ([{"dl": 1, "jednostka": "m"}], False, "bilans"), ([{"dl": 1}], True, "nie podaje jednostki")):
            with self.subTest(slowo):
                self.wynik(ob, zg)
                t, s = self.pole({"z": "wynik", "lista": "obiekty", "pole": "dl", "dzialanie": "suma"}, 1)
                self.assertIn(ZNAK + ": sprawdzić", t)
                self.assertIn(slowo, "\n".join(self.wy))
                self.assertTrue(s["uwagi"])

    def test_nie_do_policzenia(self):
        self.wynik([{"dl": 1, "jednostka": "m"}, {"dl": 2, "jednostka": "kg"}])
        dobre = {"z": "wynik", "lista": "obiekty", "pole": "dl", "dzialanie": "suma"}
        for zmiana, slowo in (({}, "różne jednostki"), ({"filtry": {"typ": "Nic"}}, "brak liczb"), ({"pole": "xx"}, "nie ma pola"), ({"lista": "xx"}, "nie ma listy"),
                              ({"z": "gdzie"}, "to nie jest wynik"), ({"dzialanie": "średnia"}, "dzialanie"), ({"filtry": {"kolor": 1}}, "filtry"), ({"sumuj": 1}, "nieznane klucze"),
                              ({"miejsca": 99, "filtry": {"uchwyt": "A0"}}, "miejsca")):
            with self.subTest(slowo):
                t, s = self.pole({**dobre, **zmiana}, 1)
                self.assertIn(slowo, "\n".join(self.wy))
                self.assertEqual(t.count(ZNAK), 1)

    def test_liczba_trafien_i_tekst(self):
        self.wynik([{}, {}, {"typ": "Inny"}])
        odw = {"z": "wynik", "lista": "obiekty", "dzialanie": "liczba"}
        t, s = self.pole({"tekst": "{n} szt. z {w}", "liczby": {"n": {**odw, "filtry": {"typ": "pole"}}, "w": odw}})
        self.assertIn("2 szt. z 3", t)
        self.assertIn("ze skryptu (choćby w części) 1,", "\n".join(self.wy))
        self.assertEqual(s["liczby"]["n"]["adresy"], ["A0", "A1"])
        t, _ = self.pole({"tekst": "{n} i {brak}", "liczby": {"n": 1, "x": 2}}, 1)
        self.assertIn(f"1 i [{ZNAK}]", t)

    def test_sztuki_z_polem_tekstowym(self):
        self.wynik([{}, {}])
        self.pole({"z": "wynik", "lista": "obiekty", "dzialanie": "liczba", "pole": "uchwyt"}, 1)
        self.assertIn("do liczenia sztuk usuń „pole”", "\n".join(self.wy))

    def test_wzor(self):
        self.wynik([{"dl": 2500, "jednostka": "mm"}, {"dl": 3, "jednostka": "m"}])
        a = {"z": "wynik", "lista": "obiekty", "filtry": {"uchwyt": "A0"}, "pole": "dl", "dzialanie": "suma"}
        t, s = self.pole({"wzor": "a*b", "dane": {"a": {**a, "na": "m"}, "b": "1,2"}, "jednostka": "m2", "miejsca": 1})
        self.assertIn(f"3,0{NB}m2", t)  # 2,5 * 1,2 = 3
        self.assertEqual((s["dane"]["a"]["pochodzenie"], s["dane"]["b"]["pochodzenie"]), ("skrypt", "podane przez użytkownika"))
        t, _ = self.pole({"wzor": "a+b", "dane": {"a": a, "b": {**a, "filtry": {"uchwyt": "A1"}}}, "jednostka": "m"}, 1)
        self.assertIn("miesza jednostki", "\n".join(self.wy))
        self.pole({"wzor": "a+c", "dane": {"a": 1}}, 1)

    def test_jednostka_ilosci_w_tabeli(self):
        self.wynik([{"dl": 2500, "jednostka": "mm"}])
        il = {"z": "wynik", "lista": "obiekty", "pole": "dl", "dzialanie": "suma", "na": "m"}
        t, _ = self.utworz(pelne("odbior_zanikajacych", roboty=[{"opis": "a", "ilosc": il, "jm": "", "uwagi": "x"}]))
        self.assertIn("2,5\nm\n", t.replace("\n\n", "\n"))
        self.utworz(pelne("odbior_zanikajacych", roboty=[{"opis": "a", "ilosc": il, "jm": "kg", "uwagi": "x"}]), 1)
        self.assertIn("inna niż w kolumnie Jm", "\n".join(self.wy))


class Obmiar(Baza):
    POZ = [{"podstawa": "poz. 1", "opis": "Ławy", "jm": "m3", "wiersze": [
        {"opis": "A", "dzialanie": "2×12,5×0,6×0,4"},       # 6
        {"opis": "B", "dzialanie": "3,333*0,55*0,4"},        # 0,73326 -> 0,73
        {"opis": "C", "dzialanie": "0,335*1"},               # 0,335 -> 0,34 (połówka w górę)
        {"opis": "otwór", "dzialanie": "-0,3^2*0,4"},        # -(0,09)*0,4 = -0,036 -> -0,04
        {"opis": "dzielenie", "dzialanie": "10:3-(1-0,5)"},  # 2,8333 -> 2,83
        {"opis": "wzór", "dzialanie": {"wzor": "a-b-c*(a-b)", "dane": {"a": 5, "b": "1,5", "c": -2}}}]}]  # 3,5+7 = 10,5
    WYNIKI = ["6.00", "0.73", "0.34", "-0.04", "2.83", "10.50"]
    RAZEM = "20.36"  # 6 + 0,73 + 0,34 - 0,04 + 2,83 + 10,5

    def test_docx_xlsx_i_slad(self):
        t, s = self.utworz(pelne("obmiar", pozycje=self.POZ))
        for x in ("6,00", "0,73", "0,34", "-0,04", "2,83", "10,50", "20,36"):
            self.assertIn(x, t)
        self.assertEqual([x["wynik_wiersza"] for x in s["liczby"] if "wynik_wiersza" in x], self.WYNIKI)
        self.assertEqual(next(x["wartosc"] for x in s["liczby"] if x["pole"] == "pozycje[1].razem"), self.RAZEM)
        war, form = (openpyxl.load_workbook(self.f / "d.xlsx", data_only=x)["Obmiar"] for x in (True, False))
        w = [(c.value, war[c.coordinate].value) for r in form.iter_rows() for c in r if isinstance(c.value, str) and c.value.startswith("=")]
        self.assertEqual(len(w), 7)
        self.assertIn("SUM(", w[0][0])
        self.assertEqual([Decimal(str(v)) for _, v in w], [Decimal(x) for x in (self.RAZEM, *self.WYNIKI)])

    @unittest.skipUnless(LO, "NOT_RUN: brak LibreOffice")
    def test_formuly_przeliczone_w_libreoffice(self):
        """Formuły bez zapisanych wartości przelicza obcy program; wynik ma być ten sam co na Decimal."""
        trudne = [("1,005*1", "1.01"), ("1,15*3-0,005", "3.45"), ("-2^2", "-4.00"), ("(-2)^2", "4.00"), ("2^3^2", "512.00"), ("8/2/2", "2.00"), ("8/(2/2)", "8.00"), ("9-(3-1)", "7.00"),
                  ("2*-3", "-6.00"), ("sqrt(2)*pi", "4.44"), ("abs(-1,5)", "1.50"), ("-(1+2)*3", "-9.00"), ("+".join(["0,1"] * 300), "30.00")]
        poz = [*self.POZ, {"podstawa": "2", "opis": "t", "jm": "m", "wiersze": [{"opis": "x", "dzialanie": a} for a, _ in trudne]}]
        _, s = self.utworz(pelne("obmiar", pozycje=poz))
        self.assertEqual([x["wynik_wiersza"] for x in s["liczby"] if "wynik_wiersza" in x], self.WYNIKI + [b for _, b in trudne])
        k = openpyxl.load_workbook(self.f / "d.xlsx")
        k.save(self.f / "bez.xlsx")  # openpyxl nie zapisuje policzonych wartości
        self.assertIsNone(openpyxl.load_workbook(self.f / "bez.xlsx", data_only=True)["Obmiar"]["F19"].value)
        r = subprocess.run([str(LO), f"-env:UserInstallation={(self.f / 'lo').as_uri()}", "--headless", "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir", str(self.f / "po"), str(self.f / "bez.xlsx")], capture_output=True, timeout=150)
        self.assertEqual(r.returncode, 0, r.stderr)
        a, b = (openpyxl.load_workbook(p, data_only=True)["Obmiar"] for p in (self.f / "d.xlsx", self.f / "po" / "bez.xlsx"))
        pary = [(a.cell(c.row, c.column).value, b.cell(c.row, c.column).value) for w in k["Obmiar"].iter_rows() for c in w if isinstance(c.value, str) and c.value.startswith("=")]
        self.assertEqual(len(pary), 6 + len(trudne) + 2)
        for x, y in pary:
            self.assertAlmostEqual(x, y, places=9)

    def test_nie_policzone_nie_daje_sumy(self):
        for zle, slowo in (("", "puste"), ("2x3", "niedozwolony"), ("min(2,3)", "niedozwolony"), ("1/0", "zero"), ("1 200*2", "nieczytelny"), ("1.234,5", "nieczytelny"), ("(" * 500 + "1" + ")" * 500, "nie policzono"), ("ok. 5", "niedozwolony")):
            with self.subTest(zle[:20]):
                t, s = self.utworz(pelne("obmiar", pozycje=[{"podstawa": "1", "opis": "x", "jm": "m2", "wiersze": [{"opis": "a", "dzialanie": "2*3"}, {"opis": "b", "dzialanie": zle}]}]), 1)
                self.assertIn(slowo, "\n".join(self.wy))
                self.assertIn("pozycje[1].razem: nie zsumowano", "\n".join(self.wy))
                self.assertFalse([x for x in s["liczby"] if x["pole"] == "pozycje[1].razem"])
                a = openpyxl.load_workbook(self.f / "d.xlsx", data_only=True)["Obmiar"]
                self.assertIn(ZNAK, [c.value for c in a["F"]])

    def test_dzialanie_z_wyniku(self):
        self.wynik([{"dl": 2500, "jednostka": "mm"}, {"dl": 1505, "jednostka": "mm"}])
        odw = {"z": "wynik", "lista": "obiekty", "pole": "dl", "dzialanie": "suma", "na": "m"}
        poz = [{"podstawa": "1", "opis": "x", "jm": "m", "wiersze": [{"opis": "a", "dzialanie": odw}, {"opis": "b", "dzialanie": "1"}]}]
        t, s = self.utworz(pelne("obmiar", pozycje=poz))  # 4,005 -> 4,01; + 1 = 5,01
        self.assertIn("5,01", t)
        self.assertIn("rys.dwg", t)
        poz[0]["jm"] = "m2"
        self.utworz(pelne("obmiar", pozycje=poz), 1)
        self.assertIn("inna niż jednostka pozycji", "\n".join(self.wy))

    def test_bez_miejsc(self):
        t, _ = self.utworz(pelne("obmiar", miejsca="", pozycje=[{"podstawa": "1", "opis": "x", "jm": "m", "wiersze": [{"opis": "a", "dzialanie": "0,125*0,125"}]}]), 1)
        self.assertIn("0,015625", t)
        self.assertIn("nie zaokrąglano", t)

    def test_formula_zgodna_z_oblicz(self):
        self.assertEqual(obmiar.formula("a-(b-c)", {"a": Decimal(1), "b": Decimal(-2), "c": Decimal(3)}), "1-((-2)-3)")
        self.assertEqual(obmiar.formula("-2**2", {}), "(-(2^2))")
        self.assertEqual(obmiar.formula("min(1,2)", {}), "MIN(1,2)")


class Szablon(Baza):
    DANE = {"numer": "UM/7 & <A>", "data": "20 grudnia", "kwota": {"wartosc": 1500, "jednostka": "zł", "miejsca": 2}, "inwestor": {"nazwa": "Inwestor {{numer}}", "nip": "0"},
            "roboty": [{"opis": "Wykop", "ilosc": {"wzor": "a*b", "dane": {"a": 2, "b": "2,5"}}, "jm": "m3"}, {"opis": "Zasyp\nręczny", "ilosc": "", "jm": "m3", "cena": 5}], "_uwaga": "pomijane"}

    def wypelnij(self, dane=None, kod=1):
        self.plik("s.json", dane or self.DANE)
        h = hashlib.sha256((W / "szablon.docx").read_bytes()).hexdigest()
        self.assertEqual(self.uruchom("wypelnij", W / "szablon.docx", self.f / "s.json"), kod, self.wy)
        self.assertEqual(h, hashlib.sha256((W / "szablon.docx").read_bytes()).hexdigest())
        return self.f / "szablon_s.docx"

    def test_wszystkie_miejsca(self):
        p = self.wypelnij()
        t = tekst(p)
        nr = "UM/7 &amp; &lt;A&gt;"
        for x in (f"Umowa {nr} z dnia 20 grudnia, kwota 1{NB}500,00{NB}zł.", f"Nagłówek {nr}", "Stopka 20 grudnia", f"Ramka {nr}", f"Przypis: {nr}", f"Pod tabelą {nr}", "Akapit z ramką 20 grudnia", "Inwestor {{numer}}"):
            self.assertIn(x, t)
        self.assertEqual(t.count("{{"), 2)  # uszkodzony znacznik i treść danych, której nie wolno rozwijać drugi raz
        w = "\n".join(self.wy)
        for x in ("Znaczniki nieznane: 1", "czego_nie_ma", "Znaczniki uszkodzone (zostały bez zmian): 1", "Pola niewykorzystane: 2", "inwestor.nip", "roboty.cena", "roboty[2].ilosc: puste"):
            self.assertIn(x, w)

    def test_wiersze_i_format(self):
        d = docx.Document(self.wypelnij())
        t = d.tables[0]
        self.assertEqual([[k.text for k in r.cells] for r in t.rows], [["Lp.", "Opis", "Ilość"], ["1", "Wykop", "5 m3"], ["2", "Zasyp\nręczny", ZNAK + " m3"]])
        for r in t.rows[1:]:
            self.assertEqual(r.cells[2].paragraphs[0].alignment, 2)
            self.assertTrue(next(x for x in r.cells[2].paragraphs[0].runs if x.text).bold)
        p = d.paragraphs[0]
        nr = next(r for r in p.runs if r.text.startswith("UM/7"))
        self.assertTrue(nr.bold)
        self.assertEqual(str(nr.font.color.rgb), "C00000")
        self.assertTrue(all(r.underline for r in p.runs if "grudnia" in r.text or "kwota" in r.text))
        zolte = [r.text for x in d.element.iter(qn("w:p")) for r in docx.text.paragraph.Paragraph(x, None).runs if r.font.highlight_color]
        self.assertEqual(len(zolte), 2)

    def test_zgodny_z_calkowitym_wypelnieniem(self):
        d = docx.Document()
        d.add_paragraph("{{a}}{{b}} {{a}}")
        d.save(self.f / "x.docx")
        self.assertEqual(self.uruchom("wypelnij", self.f / "x.docx", self.plik("s.json", {"a": "1", "b": "2"})), 0, self.wy)
        self.assertIn("12 1", tekst(self.f / "x_s.docx"))

    def test_lista_pusta_i_zdanie(self):
        for v, oczek in (([], ["–", ZNAK, "– –"]), ("nie stwierdzono", ["–", "nie stwierdzono", "– –"])):
            for x in self.f.glob("szablon_s*"):
                x.unlink()
            d = docx.Document(self.wypelnij({**self.DANE, "roboty": v}))
            self.assertEqual([k.text for k in d.tables[0].rows[1].cells], oczek)

    def test_zly_szablon(self):
        s = self.plik("s.json", {"a": 1})
        dobry = (W / "szablon.docx").read_bytes()
        for n, b in (("a.docx", b"to nie docx"), ("b.docx", dobry[:len(dobry) // 2]), ("c.docx", b"")):
            (self.f / n).write_bytes(b)
            with self.subTest(n):
                self.assertEqual(self.uruchom("wypelnij", self.f / n, s), 2, self.wy)
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("a.txt", "x")
        (self.f / "d.docx").write_bytes(b.getvalue())
        self.assertEqual(self.uruchom("wypelnij", self.f / "d.docx", s), 2)


class Podstepy(Baza):
    """Błędy, które wcześniej przechodziły po cichu (kod 0) albo przerywały program."""

    def dzialanie(self, v, kod=0, jm="m2", miejsca=2):
        """(wynik ze śladu, wartość zapisana w XLSX, formuła)."""
        t, s = self.utworz(pelne("obmiar", miejsca=miejsca, pozycje=[{"podstawa": "p", "opis": "x", "jm": jm, "wiersze": [{"opis": "a", "dzialanie": v}]}]), kod)
        a, b = (openpyxl.load_workbook(self.f / "d.xlsx", data_only=x)["Obmiar"]["E19"].value for x in (True, False))
        return t, next((x for x in s["liczby"] if "wynik_wiersza" in x), {}), a, b

    def ilosc(self, v, kod=0):
        t, s = self.utworz(pelne("material", ilosc=v), kod)
        return t, next(x for x in s["liczby"] if x["pole"] == "ilosc")

    def test_pozornie_wypelnione(self):
        for pole, v, slowo in (("tresc", "Umowa nr ........ z dnia ....", "niewypełnione miejsce"), ("tresc", "wg umowy ____/2026", "niewypełnione miejsce"), ("tresc", "\u200b\ufeff", "puste"),
                               ("sporzadzil", "-", "pole wymagane"), ("data", 20261220, "nieczytelna data"), ("data", True, "nieczytelna data"), ("data", {"wzor": "1+1"}, "data ma być tekstem")):
            with self.subTest(v):
                t, _ = self.utworz(pelne("notatka", **{pole: v}), 1)
                self.assertEqual(t.count(ZNAK), 1)
                self.ma(f"{pole}: {slowo}")
        self.utworz(pelne("notatka", tresc="Zwykły wielokropek... i pytanie?", adresat="-"))

    def test_kwota(self):
        for v in ("12 500,50", f"12{NB}500,50", "12.500,50", True):
            with self.subTest(v):
                t, _ = self.utworz(pelne("odbior_koncowy", wartosc=v), 1)
                self.assertEqual(t.count(ZNAK), 1)
        for v in ("12 500,50 zł", "100 €"):
            self.utworz(pelne("odbior_koncowy", wartosc=v))

    def test_okres_odwrocony(self):
        t, _ = self.utworz(pelne("obmiar", okres_od="2026-02-01", okres_do="31.01.2026"), 1)
        self.ma("okres_do: wcześniejszy niż początek okresu (01.02.2026)")
        self.assertIn("31.01.2026 " + ZNAK, t)
        self.utworz(pelne("obmiar", okres_od="2026-01-31", okres_do="2026-02-01"))

    def test_znak_komentarza(self):
        """Python uciąłby „2*3#4” do „2*3”."""
        for v in ("2*3#4", "2*3 # osie A-B", {"wzor": "2*3#+1"}):
            with self.subTest(v):
                _, s, a, _ = self.dzialanie(v, 1)
                self.assertEqual((s, a), ({}, ZNAK))
                self.ma("znak „#”")

    def test_miejsca_dzialania(self):
        """Inne „miejsca” w działaniu dawały 0,3333 obok formuły zaokrąglającej do 0,33 i podwójne zaokrąglenie."""
        _, s, a, b = self.dzialanie({"wzor": "1/3", "miejsca": 4}, 1)
        self.assertEqual((s["wynik_wiersza"], a, b), ("0.33", 0.33, "=ROUND(1/3,2)"))
        self.wynik([{"dl": 0.445, "jednostka": "m"}])
        odw = {"z": "wynik", "lista": "obiekty", "pole": "dl", "dzialanie": "suma"}
        _, s, a, _ = self.dzialanie({**odw, "miejsca": 2}, 1, "m", 1)  # 0,445 -> 0,4; przez 0,45 wyszłoby 0,5
        self.assertEqual((s["wynik_wiersza"], a), ("0.4", 0.4))
        self.ma("pominięto „miejsca” działania")
        self.dzialanie({**odw, "miejsca": 1}, 0, "m", 1)

    def test_liczby_powyzej_tysiaca(self):
        for v, w in ((1250.5, "1250.50"), ({"tekst": "{n}*2", "liczby": {"n": 12345}}, "24690.00"), ("1250*2", "2500.00")):
            with self.subTest(v):
                self.assertEqual(self.dzialanie(v)[1]["wynik_wiersza"], w)

    def test_slad_liczb_w_dzialaniu(self):
        self.wynik([{"dl": 3, "jednostka": "m"}, {"dl": 4, "jednostka": "m"}])
        _, s, _, _ = self.dzialanie({"tekst": "{n}*2", "liczby": {"n": {"z": "wynik", "lista": "obiekty", "dzialanie": "liczba"}}}, 0, "kpl.")
        self.assertEqual((s["wynik_wiersza"], s["dane"]["n"]["pochodzenie"], s["dane"]["n"]["adresy"]), ("4.00", "skrypt", ["A0", "A1"]))

    def test_jednostki_wzoru(self):
        mm = {"wartosc": 5000, "jednostka": "mm"}
        t, _, a, _ = self.dzialanie({"wzor": "a", "dane": {"a": mm}}, 1, "m")
        self.ma("nie przelicza jednostek")
        self.assertIn(f"5{NB}000,00 {ZNAK}", t.split("Razem poz.")[1])  # suma z działaniem do sprawdzenia też jest oznaczona
        self.assertEqual(self.dzialanie({"wzor": "a", "dane": {"a": {**mm, "na": "m"}}}, 0, "m")[2], 5)
        self.dzialanie({"wzor": "a*b", "dane": {"a": mm, "b": {"wartosc": 2, "jednostka": "m2"}}}, 1, "m3")
        self.ma("wzór miesza jednostki")
        self.assertEqual(self.dzialanie({"wzor": "a*b", "dane": {"a": {**mm, "na": "m"}, "b": {"wartosc": 2, "jednostka": "m2"}}}, 0, "m3")[2], 10)
        self.ilosc({"wzor": "a", "dane": {"a": {"wartosc": 5, "jednostka": "kg"}}, "jednostka": "t"}, 1)
        self.ma("nie przelicza jednostek")
        _, s = self.ilosc({"wartosc": 1250, "jednostka": "mm", "na": "m", "miejsca": 2})
        self.assertEqual((s["w_dokumencie"], s["wartosc"], s["jednostka"]), (f"1,25{NB}m", "1250", "mm"))

    def test_dane_wzoru_po_zaokragleniu(self):
        """Obmiar liczył z wartości sprzed zaokrąglenia, a inne pisma z zaokrąglonej: 2,345 -> 2,3; razy 10 = 23."""
        a = {"wartosc": "2,345", "jednostka": "m", "miejsca": 1}
        _, s, x, f = self.dzialanie({"wzor": "a*10", "dane": {"a": a}}, 0, "m")
        self.assertEqual((s["wynik_wiersza"], x, f), ("23.00", 23, "=ROUND(2.3*10,2)"))
        self.assertEqual((s["dane"]["a"]["wartosc"], s["dane"]["a"]["uzyto"]), ("2.345", "2.3"))
        self.assertEqual(self.ilosc({"wzor": "a*10", "dane": {"a": a}, "jednostka": "m"})[1]["w_dokumencie"], f"23{NB}m")

    def test_sztuki_jako_metry(self):
        self.wynik([{}, {}])
        odw = {"z": "wynik", "lista": "obiekty", "dzialanie": "liczba"}
        self.assertEqual(self.dzialanie(odw, 1, "m³")[2], ZNAK)
        self.assertEqual(self.dzialanie(odw, 0, "szt.")[2], 2)
        self.utworz(pelne("odbior_zanikajacych", roboty=[{"opis": "a", "ilosc": odw, "jm": "m2", "uwagi": "x"}]), 1)
        self.ma("roboty[1].ilosc: liczba sztuk")

    def test_przerwania(self):
        for v in ({"wzor": "a", "dane": [1]}, {"wzor": "1e999999*1e999999"}, {"wzor": "10**100*10**100"}):
            with self.subTest(v):
                self.assertEqual(self.dzialanie(v, 1)[2], ZNAK)
        self.assertIn("33333333333333333333.33", self.dzialanie({"wzor": "100000000000000000000/3"})[1]["wynik_wiersza"])
        t, _ = self.utworz(pelne("notatka", tresc={"tekst": "{a} szt. i {b}", "liczby": {"a": 7, "b": {"z": "gdzie", "lista": "x", "dzialanie": "liczba"}}}), 1)
        self.assertIn(f"7 szt. i [{ZNAK}]", t)

    def test_tresc_zamiast_listy(self):
        self.utworz(pelne("obmiar", pozycje="według załącznika"), 1)
        self.ma("pozycje: ma być listą pozycji")
        self.utworz(pelne("obmiar", pozycje=[{"podstawa": "1", "opis": "x", "jm": "m", "wiersze": "2*3"}]), 1)
        self.ma("pozycje[1].wiersze: ma być listą działań")

    def test_podejrzane_trafienia(self):
        odw = {"z": "wynik", "lista": "obiekty", "dzialanie": "liczba"}
        for ob, f, slowo in (([{}, {"ukryty": True}], {}, "ukryte lub niewidoczne: 1"), ([{}, {"miejsce": "blok: B"}], {}, "z definicji bloków, a nie wstawień: 1"), ([{"r": 1}, {"r": None}, {"r": "abc"}], {"pole": "r"}, "2 trafień nie ma liczby"),
                             ([{"ukryty": True}], {"filtry": {"niewidoczne": "nie"}}, "true albo false")):
            with self.subTest(slowo):
                self.wynik(ob)
                self.ma_sprawdzic(odw | f, slowo)
        self.wynik([{"miejsce": "blok: B"}])
        self.utworz(pelne("material", ilosc={"tekst": "{n} szt.", "liczby": {"n": {**odw, "filtry": {"miejsce": "blok: B"}}}}))

    def ma_sprawdzic(self, v, slowo):
        t, _ = self.utworz(pelne("material", ilosc={"tekst": "{n} szt.", "liczby": {"n": v}}), 1)
        self.assertIn(ZNAK, t)
        self.ma(slowo)

    def lista(self, nazwa, poz):
        p = self.wynik([]) / "dane.json"
        d = json.loads(p.read_text("utf-8"))
        d["dane"][nazwa] = poz
        d["modul"] = {"pozycje": "kosztorys", "ilosci": "bim"}[nazwa]
        p.write_text(json.dumps(d), "utf-8")
        return {"z": "wynik", "lista": nazwa, "dzialanie": "suma"}

    def test_ostrzezenia_przy_liczeniu_trafien(self):
        odw = {"z": "wynik", "lista": "obiekty", "dzialanie": "liczba"}
        for ob, zg, f, slowo in (([{}], False, {}, "bilans pliku nie zgadza się"), ([{}], True, {"typ": "Brak"}, "zero trafień"), ([{}, {"status": "niepewny"}], True, {}, "pozycje do sprawdzenia: 1")):
            with self.subTest(slowo):
                self.wynik(ob, zg)
                self.ma_sprawdzic({**odw, "filtry": f}, slowo)

    def test_uwagi_danych_wzoru_i_tekstu(self):
        self.wynik([{"dl": 1, "jednostka": "m", "status": "niepewny"}])
        self.ilosc({"wzor": "a*2", "dane": {"a": {"z": "wynik", "lista": "obiekty", "pole": "dl", "dzialanie": "suma"}}, "jednostka": "m"}, 1)
        self.ma("a: w wyniku są pozycje do sprawdzenia")
        self.ilosc({"tekst": "{n} szt.", "liczby": {"n": 1, "x": 2}}, 1)
        self.ma("liczba „x” nieużyta")

    def test_arkusz_obmiaru(self):
        """Zakres sumy, żółta suma niepewna, nieznane pola i ułamek okresowy bez zaokrąglania."""
        poz = [{"podstawa": "1", "opis": "a", "jm": "m", "cena": 5, "wiersze": [{"opis": "x", "dzialanie": "2/3", "kto": "ja"}, {"opis": "y", "dzialanie": {"wartosc": "1+1", "niepewne": True}}, {"opis": "z", "dzialanie": "3"}]},
               {"podstawa": "2", "opis": "b", "jm": "m", "wiersze": [{"opis": "x", "dzialanie": "4"}]}]
        t, _ = self.utworz(pelne("obmiar", miejsca="nie dotyczy", pozycje=poz), 1)
        self.ma("pozycje[1].cena", "pozycje[1].wiersze[1].kto")
        a, b = (openpyxl.load_workbook(self.f / "d.xlsx", data_only=x)["Obmiar"] for x in (False, True))
        self.assertEqual([(k.row, k.value) for k in a["F"] if str(k.value).startswith("=")], [(18, "=ROUND(SUM(E19:E21),12)"), (22, "=ROUND(SUM(E23:E23),12)")])
        self.assertEqual((b["E19"].value, b["F18"].value, b["F22"].value), (0.666666666667, 5.666666666667, 4))
        self.assertEqual((a["F18"].fill.fgColor.rgb, a["F22"].fill.fill_type), ("FFFFFF00", None))

    def test_dlugie_wykazy(self):
        self.wynik([{}] * 1003)
        n = {"tekst": "{n} szt.", "liczby": {"n": {"z": "wynik", "lista": "obiekty", "dzialanie": "liczba"}}}
        _, s = self.utworz(pelne("notatka", tresc=n, adresat="", **{f"nadmiar{i}": 1 for i in range(45)}), 1)
        self.ma("nie weszły do dokumentu): 45", "pokazano 40 z 45", "nadmiar39", "adresat: puste (nieobowiązkowe)")
        self.assertEqual(sum(len(v) for k, v in s["wykazy"].items() if k.startswith("Nieznane")), 45)
        x = next(x for x in s["liczby"] if x["pole"] == "tresc")["liczby"]["n"]
        self.assertEqual((x["trafien"], len(x["adresy"]), x["adresow_pominietych"]), (1003, 1000, 3))

    def test_kosztorys_cena_nie_w_metrach(self):
        odw = self.lista("pozycje", [{"uchwyt": "1", "jm": "m2", "ilosc": "2", "wartosc": "30.38"}])
        p = self.f / "wynik" / "dane.json"
        for waluta, kod, w in (("PLN", 0, (f"30,38{NB}PLN", "PLN")), (None, 1, ("30,38", ""))):
            d = json.loads(p.read_text("utf-8"))
            d["dane"]["jednostki"] = {"nazwa": waluta}
            p.write_text(json.dumps(d), "utf-8")
            s = self.ilosc({**odw, "pole": "wartosc"}, kod)[1]
            self.assertEqual((s["w_dokumencie"], s["jednostka"]), w)
        self.assertEqual(self.ilosc({**odw, "pole": "ilosc"})[1]["w_dokumencie"], f"2{NB}m2")

    def test_ifc_netto_i_brutto(self):
        odw = self.lista("ilosci", [{"uchwyt": "1", "zestaw": "Q", "nazwa": n, "wartosc": w, "jednostka": "m3"} for n, w in (("NetVolume", 2), ("GrossVolume", 3))]) | {"pole": "wartosc"}
        self.utworz(pelne("material", ilosc=odw), 1)
        self.ma("łączy różne wielkości (NetVolume, GrossVolume)")
        self.assertEqual(self.ilosc({**odw, "filtry": {"nazwa": "NetVolume"}})[1]["w_dokumencie"], f"2{NB}m3")

    def test_jednostka_uzytkownika_w_sladzie(self):
        self.wynik([{"dl": 5}])
        _, s = self.ilosc({"z": "wynik", "lista": "obiekty", "pole": "dl", "dzialanie": "suma", "jednostka_zrodla": "m"})
        self.assertEqual(s["jednostka_zrodla"], "m (podana przez użytkownika)")


class SurowySzablon(Baza):
    """Szablony składane wprost z XML, bez python-docx."""
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'

    def surowy(self, tresc, dane, kod=0, odnosnik=""):
        rel = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{}</Relationships>'
        typ = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
        for x in self.f.glob("s_d*"):
            x.unlink()
        with zipfile.ZipFile(self.f / "s.docx", "w") as z:
            z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                       '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
            z.writestr("_rels/.rels", rel.format(f'<Relationship Id="r1" Type="{typ}officeDocument" Target="word/document.xml"/>'))
            if odnosnik:
                z.writestr("word/_rels/document.xml.rels", rel.format(f'<Relationship Id="r2" Type="{typ}hyperlink" Target="{odnosnik}" TargetMode="External"/>'))
            z.writestr("word/document.xml", f"<w:document {self.W}><w:body>{tresc}<w:sectPr/></w:body></w:document>")
        self.assertEqual(self.uruchom("wypelnij", self.f / "s.docx", self.plik("d.json", dane)), kod, self.wy)
        with zipfile.ZipFile(self.f / "s_d.docx") as z:
            self.xml = z.read("word/document.xml").decode("utf-8")
        return re.sub(r"<[^>]+>", "", self.xml.replace("</w:p>", "|")).strip()

    @staticmethod
    def p(t):
        return f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>"

    def tab(self, *k):
        return "<w:tbl><w:tr>" + "".join(f"<w:tc>{x if x.startswith('<') else self.p(x)}</w:tc>" for x in k) + "</w:tr></w:tbl>"

    def test_znacznik_poza_tekstem(self):
        for tresc in ('<w:p><w:r><w:instrText>HYPERLINK "{{</w:instrText></w:r><w:r><w:instrText>a}}"</w:instrText></w:r></w:p>', "<w:p><m:oMath><m:r><m:t>{{a}}</m:t></m:r></m:oMath></w:p>",
                      '<w:p><w:r><w:drawing><x:docPr xmlns:x="u" descr="{{a}}"/></w:drawing></w:r></w:p>'):
            with self.subTest(tresc[:40]):
                self.surowy(self.p("{{a}}") + tresc, {"a": "1"}, 1)
                self.ma("poza zwykłym tekstem (pole, równanie, odnośnik, opis obrazu): 1")
        self.surowy(self.p("{{a}}"), {"a": "1"}, 1, "http://przyklad.test/%7b%7Ba%7D%7D")
        self.ma("poza zwykłym tekstem")
        self.assertEqual(self.surowy(self.p("{{a}}"), {"a": "1"}, 0, "http://przyklad.test/"), "1|")

    def test_kilka_znacznikow_w_rozbitych_wezlach(self):
        t = self.surowy("<w:p><w:r><w:t>x{{a}}y{{</w:t></w:r><w:ins w:id='1'><w:r><w:t>b</w:t><w:t>}}z{{a}}</w:t><w:tab/><w:t>K{{b}}</w:t></w:r></w:ins></w:p>", {"a": "1", "b": "2"})
        self.assertEqual(t, "x1y2z1K2|")
        self.surowy(self.p("{{{a}}}"), {"a": "1"}, 1)
        self.ma("Znaczniki uszkodzone")

    def test_nie_dotyczy_i_rodzaj(self):
        """We własnym szablonie program nie wie, co jest wymagane, a „rodzaj” może być polem użytkownika."""
        self.assertEqual(self.surowy(self.p("{{a}} {{rodzaj}}"), {"a": "nie dotyczy", "rodzaj": "dachowe"}), "nie dotyczy dachowe|")
        self.surowy(self.p("{{a}}"), {"a": "1", "rodzaj": "dachowe"}, 1)
        self.ma("Pola niewykorzystane: 1")
        self.surowy(self.p("{{a}}"), {"a": "1", "rodzaj": "notatka"})

    def test_pusta_lista_obok_pola(self):
        self.assertEqual(self.surowy(self.tab("{{numer}}", "{{r.lp}}"), {"numer": "7", "r": []}, 1), f"7|{ZNAK}|")
        self.assertNotIn("niewykorzystane", "\n".join(self.wy))

    def test_listy_w_zlym_miejscu(self):
        dane = {"r": [{"o": "A"}], "s": [{"x": "u"}]}
        self.surowy(self.tab("{{r.o}}", "{{s.x}}"), dane, 1)
        self.ma("wiersz tabeli łączy różne listy: r, s")
        self.assertIn(ZNAK, self.surowy(self.p("{{r.o}}"), {"r": [{"o": "A"}]}, 1))
        self.ma("r.o: pole listy działa tylko w wierszu tabeli")

    def test_zakladki_i_komentarz(self):
        self.surowy(self.tab('<w:p><w:bookmarkStart w:id="1" w:name="z"/><w:r><w:t>{{r.o}}</w:t></w:r><w:bookmarkEnd w:id="1"/></w:p>'), {"r": [{"o": "A"}, {"o": "B"}]})
        self.assertEqual(self.xml.count("bookmarkStart"), 1)  # powtórzona zakładka uszkadza dokument
        d = docx.Document()
        d.add_comment(d.add_paragraph("{{a}}").runs[0], "{{a}}")
        d.save(self.f / "k.docx")
        self.assertEqual(self.uruchom("wypelnij", self.f / "k.docx", self.plik("d.json", {"a": "1"})), 1)
        self.ma("/word/comments.xml: 1")

    def test_tabela_zagniezdzona(self):
        """Wiersz A pokazywał też liczby pozycji B."""
        dane = {"r": [{"o": "A", "i": 1}, {"o": "B", "i": 2}], "s": [{"x": "u"}, {"x": "v"}]}
        w = "<w:p/>"
        self.assertEqual(self.surowy(self.tab("{{r.o}}", self.tab("{{r.i}}") + w), {"r": dane["r"]}).replace("||", "|"), "A|1|B|2|")
        self.assertEqual(self.surowy(self.tab("{{r.o}}{{r.i}}", self.tab("{{s.x}}") + w), dane).replace("||", "|"), "A1|u|v|B2|u|v|")

    def test_kontrolka_powiazana(self):
        """Word po otwarciu zastąpiłby wartość treścią z powiązanego XML."""
        self.surowy('<w:sdt><w:sdtPr><w:tag w:val="{{a}}"/><w:showingPlcHdr/><w:dataBinding w:xpath="/x" w:storeItemID="{1}"/></w:sdtPr><w:sdtContent>' + self.p("{{a}}") + "</w:sdtContent></w:sdt>", {"a": "1"})
        self.assertNotIn("dataBinding", self.xml)
        self.assertNotIn("showingPlcHdr", self.xml)


class Uklad(Baza):
    @unittest.skipUnless(LO, "NOT_RUN: brak LibreOffice")
    def test_pdf(self):
        """Dużo wierszy: A4, nagłówek tabeli i numer na każdej stronie, polskie znaki."""
        import pypdfium2
        self.utworz(pelne("odbior_zanikajacych", roboty=[{"opis": f"Zażółć gęślą jaźń {i} " + "długi opis " * 8, "ilosc": 1, "jm": "m2", "uwagi": "x"} for i in range(60)]))
        r = subprocess.run([str(LO), f"-env:UserInstallation={(self.f / 'lo').as_uri()}", "--headless", "--convert-to", "pdf", "--outdir", str(self.f), str(self.f / "d.docx")], capture_output=True, timeout=150)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = pypdfium2.PdfDocument(self.f / "d.pdf")
        try:
            t = [d[i].get_textpage().get_text_bounded() for i in range(len(d))]
            self.assertGreater(len(t), 3)
            for i, x in enumerate(t, 1):
                self.assertIn(f"Strona {i} z {len(t)}", x)
                self.assertEqual([round(v) for v in d[i - 1].get_size()], [595, 842])
            for x in t:
                if "Zażółć gęślą jaźń" in x:
                    self.assertIn("Opis robót", x)
            self.assertIn("Kierownik budowy", t[-1])
        finally:
            d.close()


if __name__ == "__main__":
    unittest.main()
