"""Kosztorysy: ATH (tekst, ZIP) i XLSX. Oczekiwane wartości policzono ręcznie, arkusze zapisuje xlsxwriter (czyta openpyxl)."""
import datetime
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

import openpyxl
import xlsxwriter
from openpyxl.comments import Comment

import test_cad_dwg  # noqa: F401 – ustawia ścieżkę do kodu
import main
from kosztorys import silnik
from kosztorys.model import liczba, zaokr
from rdzen import rejestr
from rdzen.narzedzia import BladCzytnika, odcisk
from rdzen.pytaj import pytaj

W = Path(__file__).resolve().parent / "wzorce_kosztorys"
PRZYKLAD = (W / "przyklad.ath").read_bytes()
G = "[KOSZTORYS ATHENASOFT]\r\nwf=4\r\n"
NAG = ["Lp.", "Podstawa", "Opis robót", "J.m.", "Ilość", "Cena jedn. [zł]", "Wartość [zł]"]


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)

    def plik(self, d, nazwa="a.dat"):
        p = self.t / nazwa
        p.write_bytes(d.encode("cp1250") if isinstance(d, str) else d)
        return p

    def czytaj(self, d, **k):
        return silnik.przetworz(self.plik(d), **k)

    def zip(self, **pliki):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            for n, d in pliki.items():
                z.writestr(n.replace("__", "."), d)
        return b.getvalue()

    def xlsx(self, *arkusze):
        """arkusz = (nazwa, wiersze); krotka w komórce to (formuła, zapisana wartość)."""
        p = self.t / "a.xlsx"
        ks = xlsxwriter.Workbook(p)
        for nazwa, wiersze in arkusze:
            a = ks.add_worksheet(nazwa)
            for i, w in enumerate(wiersze):
                for j, v in enumerate(w):
                    if isinstance(v, tuple):
                        a.write_formula(i, j, v[0], None, v[1])
                    elif v is not None:
                        a.write(i, j, v)
        ks.close()
        return p

    def kosztorys(self, *wiersze, nag=NAG, tytul="KOSZTORYS OFERTOWY"):
        return silnik.przetworz(self.xlsx(("Arkusz1", [[tytul], nag, *wiersze])))


def powody(w, kat=None):
    return [p.powod for p in w.dane.problemy if kat in (None, p.kategoria)]


def ma(w, kat, fragment):
    return any(fragment in p for p in powody(w, kat))


class Liczby(unittest.TestCase):
    def test_zapis(self):
        for v, o in (("1 234,56", "1234.56"), ("1.234,56", "1234.56"), ("1,234.56", "1234.56"), ("0,31", "0.31"), ("12.50 zł", "12.50"), (0.1, "0.1"),
                     (7, "7"), ("1\u00a0000", "1000"), ("-3", "-3"), ("1e30", "1e30")):
            self.assertEqual(liczba(v), D(o), v)
        for v in ("", "abc", "1 2", "12*3", "1,2,3", True, None, float("nan"), "1e999", "٣", "2 m"):
            self.assertIsNone(liczba(v), v)

    def test_zaokraglenie(self):
        self.assertEqual([zaokr(D(x)) for x in ("2.345", "2.335", "-2.345", "1e40")], [D("2.35"), D("2.34"), D("-2.35"), D("1e40")])


class Ath(Baza):
    def test_pozycje(self):
        w = silnik.przetworz(W / "przyklad.ath")
        self.assertEqual(w.format, "ATH")
        p = w.dane.pozycje
        self.assertEqual([(x["lp"], x["podstawa"], x["jm"], x["ilosc"], x["cena"], x["miejsce"]) for x in p], [
            ("1", "KNR 2-15 0403-01", "m", D(50), D("26.88"), "1 INSTALACJA C.O. / 1.1 Rurociągi"),
            ("2", "KNR 2-15 0411-04", "szt.", D(2), D("83.89"), "1 INSTALACJA C.O. / 1.2 Zawory"),
            ("3", "kalk. własna", "szt.", D(2), D("15.19"), "1 INSTALACJA C.O. / 1.2 Zawory"),
            ("4", "", "m2", D("28.13"), D(0), "2 MALOWANIE")])
        self.assertEqual([x["wartosc_wyliczona"] for x in p], [D("1344.00"), D("167.78"), D("30.38"), None])
        self.assertEqual(p[3]["opis"], "Malowanie ścian")
        # Wiersz pozycji w pliku: numer liczony niezależnie, z bajtów.
        self.assertEqual(p[0]["uchwyt"], f"w. {PRZYKLAD[:PRZYKLAD.index(b'[POZYCJA]')].count(b'\n') + 1}")
        self.assertTrue(w.dane.bilans["zgodny"])
        self.assertEqual(w.dane.bilans["sekcje"], PRZYKLAD.count(b"["))
        self.assertEqual(w.dane.bilans["pola"]["w_źródle"], PRZYKLAD.count(b"="))
        self.assertFalse(powody(w, "różnica"))
        self.assertTrue(ma(w, "ostrzeżenie", "niewyceniona"))
        self.assertTrue(ma(w, "niepewny", "przyjęto cp1250"))
        self.assertIn("Sumy kosztorysu nie podano", " ".join(w.wnioski()))

    def test_nieznane_zachowane(self):
        w = self.czytaj(G + "[POZYCJA]\r\nna=a\r\njm=m\r\nob=1\r\nxq=77\t8\r\nciąg dalszy\r\n[DZIWNA 3]\r\nab=5\r\n")
        po, dz = w.dane.obiekty[1:]
        self.assertEqual((po.status, po.surowe), ("częściowy", ["xq=77\t8", "ciąg dalszy"]))
        self.assertEqual((dz.typ, dz.warstwa, dz.status, dz.surowe), ("Sekcja nieznana", "DZIWNA", "nieodczytany", ["ab=5"]))
        self.assertEqual(w.dane.bilans["pola"], {"w_źródle": 6, "w_wyniku": 6})  # wf, na, jm, ob, xq, ab
        self.assertTrue(ma(w, "częściowy", "pole xq") and ma(w, "częściowy", "bez nazwy pola") and ma(w, "nieodczytany", "[DZIWNA]"))
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_sprzeczne(self):
        w = self.czytaj(G + "[POZYCJA]\r\nna=a\r\njm=m\r\nob=10\r\nkj=1\t2\r\nwn=5\r\ncj=9.99\r\n[PRZEDMIAR]\r\nwo=4\t1\t2*2\r\nwo=5\t1\t5\r\n")
        self.assertTrue(ma(w, "różnica", "9.99 nie wynika ze składników w pliku (3.50)"))
        self.assertTrue(ma(w, "różnica", "9 różni się od ilości pozycji 10"))
        self.assertIsNone(w.dane.pozycje[0]["wartosc_wyliczona"])

    def test_braki_w_pozycji(self):
        w = self.czytaj(G + "[POZYCJA]\r\nna=a\r\nna=b\r\nob=dwa\r\ncj=5\r\n[POZYCJA]\r\nna=c\r\njm=m\r\n")
        self.assertTrue(ma(w, "częściowy", "ilości nie da się odczytać jako liczby: dwa") and ma(w, "częściowy", "nie ma ilości"))
        self.assertTrue(ma(w, "niepewny", "nie ma jednostki") and ma(w, "niepewny", "więcej niż raz") and ma(w, "niepewny", "nie dało się sprawdzić"))
        self.assertIn("na=b", w.dane.obiekty[1].surowe)
        self.assertEqual([p["status"] for p in w.dane.pozycje], ["częściowy"] * 2)

    def test_urwany(self):
        for koniec, niepelny in (("[POZ", True), ("na", True), ("na=Row", False)):
            w = self.czytaj(G + "[POZYCJA]\r\nob=1\r\n" + koniec)
            self.assertEqual("niepełny_plik" in w.dane.bilans, niepelny, koniec)
            self.assertEqual(w.dane.bilans["zgodny"], not niepelny)
            self.assertTrue(any("urwany" in x for x in powody(w)))
        w = self.czytaj((G + "[POZYCJA]\r\nob=1\r\n").encode() + bytes(20))
        self.assertIn("puste bajty", w.dane.bilans["niepełny_plik"])

    def test_kodowanie(self):
        t = G + "[POZYCJA]\r\nna=Żółta ściana\r\n"
        for k in ("cp852", "utf-8", "cp1250"):
            self.assertEqual(self.czytaj(t.encode(k), kodowanie=k).dane.pozycje[0]["opis"], "Żółta ściana")
        self.assertEqual(self.czytaj(t.encode("utf-8")).dane.pozycje[0]["opis"], "Żółta ściana")
        self.assertEqual(self.czytaj(t.encode("utf-8-sig")).dane.pozycje[0]["opis"], "Żółta ściana")
        with self.assertRaisesRegex(BladCzytnika, "nieznane kodowanie"):
            self.czytaj(t, kodowanie="cp9999")
        with self.assertRaisesRegex(BladCzytnika, "nie da się odczytać"):
            self.czytaj(t, kodowanie="utf-8")
        w = self.czytaj(G.encode() + b"[POZYCJA]\r\nna=a\x81b\r\n")
        self.assertTrue(ma(w, "niepewny", "spoza przyjętego kodowania"))

    def test_konce_wierszy(self):
        for k in (b"\n", b"\r"):
            w = self.czytaj(PRZYKLAD.replace(b"\r\n", k))
            self.assertEqual((len(w.dane.pozycje), w.dane.bilans["zgodny"]), (4, True))

    def test_pusty(self):
        w = self.czytaj(G)
        self.assertTrue(ma(w, "niepewny", "nie znaleziono żadnej pozycji"))


    def test_braki_struktury(self):
        w = self.czytaj(G + "[ELEMENT 1]\r\nnu=1\r\n[POZYCJA]\r\nna=a\r\njm=m\r\nob=28\r\n[PRZEDMIAR]\r\nwo=28\t2\t14\r\n[PRZEDMIAR]\r\n")
        for x in ("dział nie ma nazwy", "pozycja nie ma numeru", "inna niż 1", "żadnego wyliczenia"):
            self.assertTrue(ma(w, "niepewny", x), x)
        self.assertFalse(ma(self.czytaj(PRZYKLAD), "niepewny", "inna niż 1"))

    def test_przedmiar_po_obcej_sekcji(self):
        w = self.czytaj(G + "[POZYCJA]\r\nnu=1\r\nna=a\r\njm=m\r\nob=2\r\n[INNA]\r\nab=1\r\n[PRZEDMIAR]\r\nwo=2\t1\t2\r\n")
        self.assertEqual(w.dane.obiekty[-1].rodzic, "")
        self.assertTrue(ma(w, "niepewny", "nie ma przed sobą pozycji"))

    def test_koniec_dos(self):
        w = self.czytaj(PRZYKLAD.rstrip() + b"\r\n\x1a")
        self.assertTrue(w.dane.bilans["zgodny"] and ma(w, "informacja", "0x1A"))
        self.assertFalse(ma(w, "częściowy", "bez nazwy pola"))


class AthZip(Baza):
    def test_tekst_w_archiwum(self):
        w = self.czytaj(self.zip(kosztorys__ath=PRZYKLAD, dane__bin=b"\1\2\3"))
        self.assertEqual((w.format, len(w.dane.pozycje), w.dane.bilans["zgodny"]), ("ATH (ZIP)", 4, True))
        self.assertTrue(w.dane.pozycje[0]["uchwyt"].startswith("kosztorys.ath!w. "))
        self.assertTrue(ma(w, "nieodczytany", "nieznana zawartość pliku w archiwum (3 bajtów)"))
        self.assertEqual(w.dane.bilans["pliki w archiwum"], {"w_źródle": 2, "w_wyniku": 2})

    def test_xml(self):
        x = '<?xml version="1.0"?><!-- <a> --><K autor="Athenasoft"><P n="1">opis</P>reszta<P n="2"/></K>'
        w = self.czytaj(self.zip(k__xml=x))
        el = [o for o in w.dane.obiekty if o.typ == "Element XML"]
        self.assertEqual([(o.warstwa, o.tekst, o.wlasciwosci, o.surowe) for o in el],
                         [("K", None, {"autor": "Athenasoft"}, ["reszta"]), ("P", "opis", {"n": "1"}, None), ("P", None, {"n": "2"}, None)])
        self.assertEqual(w.dane.bilans["elementy XML"], {"w_źródle": 3, "w_wyniku": 3})
        self.assertTrue(w.dane.bilans["zgodny"])
        self.assertTrue(ma(w, "niepewny", "układ XML w archiwum ATH nie jest opisany"))
        w = self.czytaj(self.zip(k__xml=x[:-6]))
        self.assertIn("XML", w.dane.bilans["niepełny_plik"])
        w = self.czytaj(self.zip(k__xml=x.replace("<K", "<!DOCTYPE K><K")))
        self.assertTrue(ma(w, "nieodczytany", "DOCTYPE"))

    def test_uszkodzone(self):
        d = self.zip(k__ath=PRZYKLAD)
        for zly in (d[:len(d) // 2], d[:500] + b"\xff" * 20 + d[520:]):
            self.assertEqual(silnik.rozpoznaj(self.plik(zly)), "ATH (ZIP)")
            with self.assertRaisesRegex(BladCzytnika, "urwane, uszkodzone"):
                self.czytaj(zly)


class Xlsx(Baza):
    P1 = [1, "KNR 2-01 0310-03", "Wykopy", "m3", 12.5, 80.1, 1001.25]
    P2 = [2, "KNR 2-02 0101-01", "Beton", "m3", 3, 0.335, 1.01]     # 1,005 -> 1,01
    P3 = [3, "kalk. własna", "Tynk", "m2", 100, 45, 4500]

    def test_pelny(self):
        w = self.kosztorys([1, None, "ROBOTY ZIEMNE"], self.P1, self.P2, ["Razem dział: ROBOTY ZIEMNE", *[None] * 5, 1002.26],
                           [2, None, "TYNKI"], self.P3, ["Razem dział: TYNKI", *[None] * 5, 4500], ["Wartość kosztorysu", *[None] * 5, 5502.26])
        self.assertEqual([(p["lp"], p["ilosc"], p["cena"], p["wartosc"], p["miejsce"], p["status"]) for p in w.dane.pozycje], [
            ("1", D("12.5"), D("80.1"), D("1001.25"), "1 ROBOTY ZIEMNE", "odczytany"), ("2", D(3), D("0.335"), D("1.01"), "1 ROBOTY ZIEMNE", "odczytany"),
            ("3", D(100), D(45), D(4500), "2 TYNKI", "odczytany")])
        self.assertEqual([(s["wynik"], s["wyliczona"]) for s in w.dane.sumy], [("zgodna", D("1002.26")), ("zgodna", D("4500.00")), ("zgodna", D("5502.26"))])
        self.assertEqual([d["wartosc_wyliczona"] for d in w.dane.dzialy], [D("1002.26"), D(4500)])
        self.assertEqual(w.dane.problemy, [])
        self.assertEqual((w.dane.jednostki["nazwa"], w._sumy_arkuszy(), w.dane.bilans["zgodny"]), ("PLN", {"Arkusz1": D("5502.26")}, True))
        self.assertEqual(w.dane.bilans["wiersze"], {"w_źródle": 10, "w_wyniku": 10})
        self.assertEqual(w.dane.bilans["komórki"]["w_źródle"], 1 + 7 + 2 + 7 + 7 + 2 + 2 + 7 + 2 + 2)

    def test_bledy_rachunku(self):
        w = self.kosztorys(["I", None, "ZIEMNE"], [*self.P1[:6], 1001.52], self.P2, ["Razem", *[None] * 5, 999], ["Ogółem", *[None] * 5, 7])
        self.assertTrue(ma(w, "różnica", "ilość × cena = 1001.25, a wartość w pliku to 1001.52"))
        self.assertTrue(ma(w, "różnica", "suma w pliku 999 nie zgadza się z pozycjami (dział I ZIEMNE: suma pozycji 1002.53"))
        self.assertTrue(ma(w, "różnica", "suma w pliku 7 nie"))

    def test_poddzialy(self):
        w = self.kosztorys(["1", None, "A", None, None, None, 5502.26], ["1.1", None, "B"], self.P1, self.P2, ["1.2", None, "C"], self.P3,
                           ["Razem dział 1.2", *[None] * 5, 4500], ["Razem dział 1", *[None] * 5, 5502.26])
        self.assertEqual([s["wynik"] for s in w.dane.sumy], ["zgodna"] * 3)
        self.assertEqual([p["miejsce"] for p in w.dane.pozycje], ["1 A / 1.1 B"] * 2 + ["1 A / 1.2 C"])

    def test_formuly(self):
        w = self.kosztorys([*self.P1[:6], ("=E3*F3", 1001.25)], [*self.P2[:6], ("=E4*F4", "")], ["Razem", *[None] * 5, ("=SUM(G3:G4)", 1002.26)])
        self.assertEqual([p["wartosc"] for p in w.dane.pozycje], [D("1001.25"), None])
        self.assertEqual(w.dane.obiekty[2].wlasciwosci["formuły"], {"G3": "=E3*F3"})
        self.assertEqual(w.dane.sumy[0]["wynik"], "nie sprawdzono")
        # openpyxl zapisuje formuły bez wyniku.
        ks = openpyxl.Workbook()
        for x in (["PRZEDMIAR"], NAG, [*self.P1[:4], "=2*3", 5, "=E3*F3"]):
            ks.active.append(x)
        ks.save(self.t / "b.xlsx")
        w = silnik.przetworz(self.t / "b.xlsx")
        self.assertTrue(ma(w, "częściowy", "formuła bez zapisanej wartości (E3, G3)"))
        p = w.dane.pozycje[0]
        self.assertEqual((p["ilosc"], p["wartosc"], p["wartosc_wyliczona"], p["status"], w.dane.bilans["zgodny"]), (None, None, None, "częściowy", True))

    def test_niejednoznaczne_kolumny(self):
        w = self.kosztorys([*self.P1, 7], nag=[*NAG, "Wartość"])
        self.assertTrue(ma(w, "niepewny", "nie wiadomo, która kolumna to wartość: Wartość [zł] [G], Wartość [H]"))
        self.assertIsNone(w.dane.pozycje[0]["wartosc"])
        self.assertEqual(w.dane.obiekty[2].wlasciwosci["Wartość"], 7)
        w = self.kosztorys([*self.P1[:6], 1231.54, 1001.25, "x"], nag=[*NAG[:6], "Wartość brutto", "Wartość netto", "Uwagi"])
        self.assertEqual(w.dane.pozycje[0]["wartosc"], D("1001.25"))
        self.assertTrue(ma(w, "ostrzeżenie", "nierozpoznanym nagłówku: Uwagi [I]"))

    def test_braki(self):
        w = self.kosztorys([1, "KNR 1", "a", None, 2, 3, 6], [2, "KNR 1", "b", "m", "dwa", 3, 6], [2, "KNR 1", "c", "m", 1, 3], [1.1, "KNR 1", "d", "m", 1, 0, 0],
                           [None, None, "dopisek"], ["Podatek VAT 23%", *[None] * 5, 1.38], [5, None, "e", "m", 1, "#REF!", 1])
        self.assertTrue(ma(w, "niepewny", "bez pola j.m.") and ma(w, "częściowy", "ilość nie jest liczbą: dwa") and ma(w, "ostrzeżenie", "podana jest policzona"))
        self.assertTrue(ma(w, "niepewny", "końcowe zero") and ma(w, "ostrzeżenie", "niewyceniona") and ma(w, "niepewny", "dopisek") and ma(w, "niepewny", "podatek"))
        self.assertTrue(ma(w, "niepewny", "numer 2 powtarza się") and ma(w, "częściowy", "błąd Excela: #REF!"))
        self.assertEqual(w.dane.pozycje[2]["wartosc_wyliczona"], D("3.00"))
        self.assertEqual(w._sumy_arkuszy(), {"Arkusz1": None})
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_wydruk_przedmiaru(self):
        w = self.kosztorys([1, "KNR 2-01", "Wykopy", "m3"], [None, None, "2*3", "m3", 6], [None, None, "4", "m3", 4], [None, None, None, None, "RAZEM", 10],
                           [2, "KNR 2-02", "Beton", "m3"], [None, None, "5", "m3", 5], [None, None, None, None, "RAZEM", 6],
                           nag=["Lp.", "Podstawa", "Opis i wyliczenia", "j.m.", "Poszcz.", "Razem"], tytul="PRZEDMIAR")
        self.assertEqual([p["ilosc"] for p in w.dane.pozycje], [D(10), D(6)])
        self.assertTrue(ma(w, "różnica", "suma wyliczeń 5 różni się od RAZEM 6"))
        self.assertTrue(ma(w, "niepewny", "nie podaje waluty"))

    def test_inne_arkusze_nie_gina(self):
        p = self.xlsx(("Kosztorys", [NAG, self.P1]), ("Materiały", [["Zestawienie materiałów"], ["Lp.", "Nazwa", "J.m.", "Ilość", "Cena", "Wartość"], [1, "Cement", "t", 1, 2, 2]]),
                      ("Pusty", []))
        w = silnik.przetworz(p)
        self.assertEqual(len(w.dane.pozycje), 1)
        self.assertEqual(w.liczba("nieodczytany"), 3)
        self.assertTrue(ma(w, "informacja", "arkusz jest pusty") and w.dane.bilans["zgodny"])

    def test_ukryte_scalone_komentarz(self):
        p = self.t / "a.xlsx"
        ks = xlsxwriter.Workbook(p)
        a = ks.add_worksheet("K")
        for i, x in enumerate((NAG, [1, None, "DZIAL"], self.P1)):
            a.write_row(i, 0, x)
        a.merge_range(1, 0, 1, 6, "Dział 1. ROBOTY")
        a.set_row(2, None, None, {"hidden": True})
        a.set_column(4, 5, None, None, {"hidden": True})
        a.write_comment(2, 2, "uwaga kosztorysanta")
        ks.close()
        w = silnik.przetworz(p)
        ob = w.dane.obiekty[-1]
        self.assertTrue(ob.ukryty)
        self.assertEqual(ob.wlasciwosci["komentarz C3"], "uwaga kosztorysanta")
        self.assertEqual((w.dane.dzialy[0]["nr"], ob.miejsce), ("1", "Dział 1. ROBOTY"))
        self.assertTrue(ma(w, "ostrzeżenie", "ukrytych kolumnach: Ilość, Cena jedn. [zł]"))

    def test_pozycja_nie_udaje_dzialu(self):
        w = self.kosztorys([1, None, "Naprawa po zysk", None, 5, 2, 10], [2, None, "Rusztowanie"])
        self.assertEqual([o.typ for o in w.dane.obiekty[2:]], ["Wiersz opisowy", "Dział"])
        self.assertEqual(w.liczba("niepewny"), 3)
        self.assertTrue(ma(w, "niepewny", "dział bez pozycji") and ma(w, "niepewny", "nie znaleziono żadnej pozycji"))

    def zmien_xml(self, p, stare, nowe):
        """Zmiana surowego XML pierwszego arkusza."""
        q = self.t / "z.xlsx"
        with zipfile.ZipFile(p) as a, zipfile.ZipFile(q, "w") as b:
            for i in a.infolist():
                d = a.read(i)
                if i.filename.endswith("sheet1.xml"):
                    self.assertIn(stare, d)
                    d = d.replace(stare, nowe)
                b.writestr(i.filename, d)
        return q

    def test_mnoznik_i_brutto(self):
        w = self.kosztorys(self.P1[:5] + [1], nag=[*NAG[:5], "Wartość brutto [tys. zł]"])
        self.assertTrue(ma(w, "niepewny", "„Wartość brutto [tys. zł]” podaje mnożnik") and ma(w, "ostrzeżenie", "kwotą brutto"))
        self.assertTrue(ma(w, "ostrzeżenie", "rachunku ilość × cena nie sprawdzono"))
        self.assertTrue(ma(self.kosztorys(self.P1, tytul="KOSZTORYS, kwoty w tys. zł"), "niepewny", "mnożnik „tys”"))
        self.assertFalse(ma(self.kosztorys(self.P1, tytul="KOSZTORYS do 5 mln zł"), "niepewny", "mnożnik"))

    def test_waluta(self):
        bez = ["Cena" if "Cena" in x else "Wartość" if "Wart" in x else x for x in NAG]
        self.assertEqual(self.kosztorys(self.P1, nag=bez, tytul="KOSZTORYS w EUR").dane.jednostki["nazwa"], "EUR")
        ks = openpyxl.Workbook()
        for x in (bez, self.P1):
            ks.active.append(x)
        ks.active["F2"].number_format = "[$$-409]#,##0.00"
        ks.save(self.t / "b.xlsx")
        self.assertEqual(silnik.przetworz(self.t / "b.xlsx").dane.jednostki["nazwa"], "USD")

    def test_wartosc_bez_ceny(self):
        w = self.kosztorys([*self.P1[:5], None, 777])
        self.assertEqual(w.dane.pozycje[0]["status"], "niepewny")
        self.assertTrue(ma(w, "niepewny", "nie ma ceny jednostkowej"))

    def test_trzy_cyfry_w_tekscie(self):
        w = self.kosztorys([1, "KNR 1", "a", "m", "1.500"], nag=NAG[:5], tytul="PRZEDMIAR")
        self.assertTrue(ma(w, "niepewny", "może też rozdzielać tysiące"))
        w = self.kosztorys([1, "KNR 1", "a", "m", "1,500", 2, 3])  # rachunek potwierdza 1,5
        self.assertFalse(ma(w, "niepewny", "tysiące"))

    def test_rozne_numeracje_dzialow(self):
        w = self.kosztorys(["I", None, "BUD"], [1, None, "Ziemne"], self.P1, [2, None, "Mury"], self.P2, ["Razem I", *[None] * 5, 1002.26],
                           ["II", None, "SAN"], [1, None, "Rury"], self.P3)
        self.assertEqual([p["miejsce"] for p in w.dane.pozycje], ["I BUD / 1 Ziemne", "I BUD / 2 Mury", "II SAN / 1 Rury"])
        self.assertEqual([(s["wynik"], s["dotyczy"]) for s in w.dane.sumy], [("zgodna", "dział I BUD")])
        self.assertTrue(ma(w, "niepewny", "ze zmiany rodzaju numeracji"))
        w = self.kosztorys(*[y for x in "ABCD" for y in ([x, None, "Dz" + x], self.P1)])  # C i D to też cyfry rzymskie
        self.assertEqual([d["miejsce"] for d in w.dane.dzialy], ["A DzA", "B DzB", "C DzC", "D DzD"])
        w = self.kosztorys([1, "45111200-0", "Roboty ziemne"], self.P1)
        self.assertEqual(w.dane.pozycje[0]["miejsce"], "1 Roboty ziemne")

    def test_sumy_stron(self):
        w = self.kosztorys([1, None, "A"], self.P1, ["Suma strony 1", *[None] * 5, 1001.25], NAG, ["Z przeniesienia", *[None] * 5, 1001.25], self.P2,
                           ["Razem", *[None] * 5, 1002.26], self.P3)
        self.assertEqual([p["miejsce"] for p in w.dane.pozycje], ["1 A", "1 A", ""])
        self.assertEqual([s["wynik"] for s in w.dane.sumy], ["nie sprawdzono", "nie sprawdzono", "zgodna"])
        self.assertTrue(ma(w, "niepewny", "suma strony") and ma(w, "niepewny", "po wierszu sumy"))
        self.assertEqual([p["status"] for p in w.dane.pozycje], ["odczytany", "odczytany", "niepewny"])

    def test_zestawienie_pod_kosztorysem(self):
        w = self.kosztorys(self.P1, ["Razem", *[None] * 5, 1001.25], ["Zestawienie materiałów"], ["Lp.", "Nazwa", "J.m.", "Ilość", "Cena", "Wartość"],
                           [1, "Cement", "t", 2, 10, 20], ["KOSZTORYS DODATKOWY"], NAG, self.P2)
        self.assertEqual([p["opis"] for p in w.dane.pozycje], ["Wykopy", "Beton"])
        self.assertEqual(w.liczba("nieodczytany"), 3)
        self.assertTrue(w.dane.bilans["zgodny"])
        self.assertIn("Cement", w.dane.obiekty[6].wlasciwosci.values())

    def test_ukryty_wiersz_i_dwa_arkusze(self):
        p = self.xlsx(("A", [NAG, self.P1]), ("B", [NAG, self.P2]))
        w = silnik.przetworz(self.zmien_xml(p, b'<row r="2"', b'<row hidden="1" r="2"'))
        self.assertTrue(ma(w, "ostrzeżenie", "wiersz jest ukryty"))
        s = dict(w.podsumowanie())
        self.assertEqual([v for k, v in s.items() if "arkusz „" in k], [D("1001.25"), D("1.01")])

    def test_pod_scaleniem(self):
        p = self.zmien_xml(self.xlsx(("K", [["KOSZTORYS", 123], NAG, self.P1])), b"</sheetData>", b'</sheetData><mergeCells count="1"><mergeCell ref="A1:C1"/></mergeCells>')
        w = silnik.przetworz(p)
        self.assertEqual(w.dane.obiekty[0].wlasciwosci["wartości pod scaleniem"], {"B1": 123})
        self.assertTrue(ma(w, "niepewny", "B1 = 123") and w.dane.bilans["zgodny"])

    def test_wymiar_i_daleki_wiersz(self):
        p = self.xlsx(("K", [NAG, self.P1]))
        w = silnik.przetworz(self.zmien_xml(p, b'<dimension ref="A1:G2"/>', b'<dimension ref="A1"/>'))
        self.assertEqual(len(w.dane.pozycje), 1)
        p = self.zmien_xml(p, b"</sheetData>", b'<row r="1048576"><c r="C1048576"><v>5</v></c></row></sheetData>')
        with mock.patch("openpyxl.worksheet.worksheet.Worksheet.iter_rows", side_effect=AssertionError("tworzy milion wierszy")):
            self.assertEqual(silnik.przetworz(p).dane.obiekty[-1].uchwyt, "K!1048576")

    def test_komentarze_bez_wartosci(self):
        ks = openpyxl.Workbook()
        for x in (NAG, [*self.P1[:6], "=E2*F2"]):
            ks.active.append(x)
        for adres in ("G2", "H2", "C9"):
            ks.active[adres].comment = Comment("uwaga " + adres, "x")
        ks.save(self.t / "b.xlsx")
        w = silnik.przetworz(self.t / "b.xlsx")
        self.assertEqual([w.dane.obiekty[1].wlasciwosci.get("komentarz " + x) for x in ("G2", "H2")], ["uwaga G2", "uwaga H2"])
        self.assertTrue(ma(w, "ostrzeżenie", "komentarz w pustym wierszu: uwaga C9"))

    def test_suma_wartosci_nieokraglonych(self):
        """0,335 + 0,335: osobno 0,34 + 0,34 = 0,68, razem 0,67. Obie sumy są poprawne, 0,66 nie."""
        for suma, wynik in ((0.68, "zgodna"), (0.67, "zgodna"), (0.66, "niezgodna")):
            w = self.kosztorys([1, "KNR 1", "a", "m", 1, 0.335, 0.335], [2, "KNR 1", "b", "m", 1, 0.335, 0.335], ["Razem", *[None] * 5, suma])
            self.assertEqual(w.dane.sumy[0]["wynik"], wynik, suma)

    def test_rzadkie_wpisy(self):
        p = self.t / "a.xlsx"
        ks = xlsxwriter.Workbook(p)
        a, b, c = ks.add_worksheet("K"), ks.add_worksheet("Ukryty"), ks.add_chartsheet("Wykres")
        a.write_row(0, 0, [*NAG[:6], "Wartość [EUR]"])
        a.write_row(1, 0, self.P1)
        a.write_datetime(1, 0, datetime.datetime(2026, 1, 2), ks.add_format({"num_format": "d.m"}))
        b.write(0, 0, "x")
        b.hide()
        w = ks.add_chart({"type": "line"})
        w.add_series({"values": "=K!$G$2:$G$2"})
        c.set_chart(w)
        ks.close()
        w = silnik.przetworz(p)
        for kat, x in (("niepewny", "Excel zamienił na datę"), ("ostrzeżenie", "arkusz jest ukryty"), ("nieodczytany", "arkusza z wykresem"),
                       ("ostrzeżenie", "zawiera rysunki, wykresy"), ("niepewny", "różne waluty: EUR, PLN")):
            self.assertTrue(ma(w, kat, x), x)
        self.assertIsNone(w.dane.jednostki["nazwa"])

    def test_zmiana_oryginalu(self):
        p = self.plik(G)
        w = silnik.przetworz(p, postep=lambda t: p.write_bytes(b"inne"))
        self.assertFalse(w.oryginal_nietkniety)

    def test_ubytek_wykryty(self):
        with mock.patch("kosztorys.arkusz._spis", return_value=(4, 16, False)):
            w = self.kosztorys(self.P1)
        self.assertEqual((w.dane.bilans["zgodny"], w.dane.bilans["bez_śladu"]), (False, 2))


class Rozpoznanie(Baza):
    def test_obce(self):
        tab = ["Lp.", "Nazwa towaru", "J.m.", "Ilość", "Cena", "Wartość"]
        for nazwa, wiersze in (("Arkusz1", [["Imię", "Kwota"], ["Jan", 5]]), ("Faktura", [["Faktura VAT 1/2026 do kosztorysu"], tab, [1, "Gwoździe", "kg", 1, 2, 2]]),
                               ("Zam2", [["Dotyczy: kosztorys 12/2026"], tab, [1, "Gwoździe", "kg", 1, 2, 2]]), ("Magazyn", [tab, [1, "Rura", "m", 3, 4, 12]]), ("Zam", [["Zamówienie wg kosztorysu 5"], ["Lp.", "Opis", "Jm", "Ilość", "Podstawa"], [1, "x", "m", 1, 23]]),
                               ("Kosztorys", [["Kosztorys"], ["tekst", "KNR 2-01"]])):
            with self.subTest(nazwa):
                self.assertIsNone(silnik.rozpoznaj(self.xlsx((nazwa, wiersze))))
        for d in (b"", b"PK", b"PK\3\4", b"{}", b"<xml>athenasoft</xml>", b"x [KOSZTORYS ATHENASOFT]", b"[KOSZTORYS]\r\nna=1", self.zip(a__xml="<a/>"), self.zip(a__txt="athenasoft"),
                  self.zip(a__ath=PRZYKLAD, b__pdf=b"%PDF-1.7"), self.zip(mimetype="x", c__xml="<a>athenasoft</a>")):
            with self.subTest(d[:30]):
                self.assertIsNone(silnik.rozpoznaj(self.plik(d)))
        with self.assertRaises(BladCzytnika):
            self.czytaj(b"{}")

    def test_wzorce_innych_modulow(self):
        for p in (W.parent / "wzorce").iterdir():
            if p.is_file():
                self.assertIsNone(silnik.rozpoznaj(p), p.name)

    def test_nasze(self):
        self.assertEqual(silnik.rozpoznaj(self.plik(G)), "ATH")
        self.assertEqual(silnik.rozpoznaj(self.plik(b"\xef\xbb\xbf" + G.encode())), "ATH")
        p = self.xlsx(("Arkusz1", [NAG, Xlsx.P1]))
        self.assertEqual(silnik.rozpoznaj(p), "XLSX")
        d = p.read_bytes()
        self.assertIsNone(silnik.rozpoznaj(self.plik(d[:len(d) // 2])))
        with self.assertRaisesRegex(BladCzytnika, "tylko dla ATH"):
            silnik.przetworz(p, kodowanie="cp1250")


class CalyPrzebieg(Baza):
    def setUp(self):
        super().setUp()
        l = mock.patch.object(rejestr, "MODULY", ("cad", "kosztorys"))
        l.start()
        self.addCleanup(l.stop)

    def w(self, *a):
        with mock.patch("builtins.print") as d:
            kod = main.wiersz([*map(str, a), "--wynik", str(self.t / "wy")])
        return kod, " ".join(str(c.args[0]) for c in d.call_args_list)

    def q(self, *a):
        wy = []
        pytaj([str(max((self.t / "wy").iterdir(), key=lambda p: p.stat().st_mtime_ns)), *a], wy.append)
        return wy

    def test_ath(self):
        p = self.plik(PRZYKLAD, "k.ath")
        skrot = odcisk(p)
        self.assertEqual(self.w(p, "--kodowanie", "cp1250")[0], 0)
        self.assertEqual(odcisk(p), skrot)
        x = [json.loads(t) for t in self.q("pozycje")[:-1]]
        self.assertEqual([t["cena"] for t in x], ["26.88", "83.89", "15.19", "0"])
        self.assertIn("z 1 trafień", self.q("pozycje", "--miejsce", "2 malowanie")[-1])
        self.assertIn("z 2 trafień", self.q("zasoby")[-1])
        self.assertIn('"nz=0,31"', " ".join(self.q("surowe")))
        self.assertEqual(json.loads(self.q("podsumowanie")[0])["pozycji"], 4)
        f = next((self.t / "wy").iterdir())
        ks = openpyxl.load_workbook(f / "tabele.xlsx", read_only=True)
        self.assertEqual([r[9] for r in ks["Pozycje"].iter_rows(min_row=2, values_only=True)], [1344, 167.78, 30.38, None])
        ks.close()
        self.assertIn("Świetlica w Żółwinie", (f / "dane.json").read_text("utf-8"))
        self.assertIn("Malowanie ścian", (f / "raport.html").read_text("utf-8"))

    def test_xlsx_i_kody(self):
        p = self.xlsx(("K", [NAG, Xlsx.P1, ["Razem", *[None] * 5, 1001.25]]))
        kod, t = self.w(p)
        self.assertEqual(kod, 0)
        self.assertIn("zgodne z pozycjami 1, niezgodne 0", t)
        self.assertIn('"wynik": "zgodna"', self.q("sumy")[0])
        self.assertEqual(self.w(self.plik(G + "[POZ", "u.ath"))[0], 1)
        kod, t = self.w(self.plik(b"cos", "x.ath"))
        self.assertEqual(kod, 2)
        self.assertIn("ATH (ZIP), XLSX", t)

    def test_pytania_sa(self):
        self.assertIsNotNone(importlib.util.find_spec("kosztorys.pytania"))


if __name__ == "__main__":
    unittest.main()
