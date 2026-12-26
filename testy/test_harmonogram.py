"""Harmonogramy XER, MSPDI i MPP. Daty oczekiwane policzono ręcznie; rachunek jest w opisie klas XerWzor i MspdiWzor.

Pliki wzorcowe napisano na podstawie opisu formatów; nie pochodzą z Primavery ani z MS Project."""
import datetime as dt
import json
import os
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TU = Path(__file__).resolve().parent
KOD = Path(os.environ.get("RELEASE_FOLDER_WERSJI") or max(TU.parent.glob("Warsztat inżyniera *")))
sys.path.insert(0, str(KOD))

import openpyxl

import main
from harmonogram import cpm, kalendarz, mpp, opoznienie, silnik
from rdzen import rejestr
from rdzen.narzedzia import BladCzytnika, odcisk
from rdzen.pytaj import pytaj

W = TU / "wzorce_harmonogram"
XER, XML = (W / "budowa.xer").read_bytes(), (W / "garaz.xml").read_bytes()


def d(s):
    return dt.datetime.strptime("2026-" + s, "%Y-%m-%d %H:%M")


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)

    def plik(self, dane, nazwa="plan.dat"):
        p = self.t / nazwa
        p.write_bytes(dane)
        return p

    def odczyt(self, dane, **k):
        return silnik.przetworz(self.plik(dane), **k)

    def ob(self, w, uchwyt):
        o = [x for x in w.dane.obiekty if x.uchwyt == uchwyt]
        self.assertEqual(len(o), 1, uchwyt)
        return o[0]

    def cpm(self, w, uchwyt):
        return self.ob(w, uchwyt).plan["cpm"]

    def powody(self, w, kat=None, uchwyt=None):
        return " | ".join(p.powod for p in w.dane.problemy if kat in (None, p.kategoria) and uchwyt in (None, p.uchwyt))

    def roznice(self, w):
        return self.powody(w, "różnica")


def xer(*zmiany, dane=XER):
    """Zmiany: (tabela, identyfikator albo None, pole, wartość); szuka rekordu po pierwszej kolumnie."""
    w = dane.decode("cp1250").split("\r\n")
    for tab, ident, pole, wart in zmiany:
        t = pola = None
        n = 0
        for i, x in enumerate(w):
            p = x.split("\t")
            if p[0] == "%T":
                t = p[1]
            elif p[0] == "%F":
                pola = p
            elif p[0] == "%R" and t == tab and ident in (None, p[1]):
                p[pola.index(pole)] = str(wart)
                w[i], n = "\t".join(p), n + 1
        assert n, (tab, ident)
    return "\r\n".join(w).encode("cp1250")


def dopisz(tabela, rekord, dane=XER):
    """Rekord dopisany zaraz po liście pól tabeli."""
    w = dane.decode("cp1250").split("\r\n")
    i = w.index("%T\t" + tabela) + 2
    return "\r\n".join(w[:i] + ["%R\t" + rekord] + w[i:]).encode("cp1250")


def xml(stare, nowe, dane=XML):
    s = dane.decode()
    assert stare in s, stare
    return s.replace(stare, nowe, 1).encode()


def w_zadaniu(uid, stare, nowe, dane=XML):
    s = dane.decode()
    a = s.index(f"<Task><UID>{uid}</UID>")
    b = s.index("</Task>", a) + 7
    assert stare in s[a:b], stare
    return (s[:a] + s[a:b].replace(stare, nowe, 1) + s[b:]).encode()


class XerWzor(Baza):
    """Praca pn-pt 08-16; 2026-01-05 to poniedziałek, 2026-01-06 (wtorek) jest wolny.
    A 16 h: pn 5 + śr 7. B 24 h po A: cz 8, pt 9, pn 12. C 8 h, SS A + 8 h: 5.01 16:00, czyli śr 7. D 16 h po B: wt 13, śr 14
    (po C + 16 h byłoby pt 9 16:00). E kamień milowy po D: 14.01 16:00.
    Wstecz: D 13-14, B 8-12, A 5-7, zapas 0. C musi skończyć 16 h przed 13.01 08:00: minus pn 12, minus pt 9 -> cz 8 16:00, zapas 8 h."""
    OCZ = {"TASK:1001": ("01-05 08:00", "01-07 16:00", 0, True), "TASK:1002": ("01-08 08:00", "01-12 16:00", 0, True),
           "TASK:1003": ("01-07 08:00", "01-07 16:00", 8, False), "TASK:1004": ("01-13 08:00", "01-14 16:00", 0, True),
           "TASK:1005": ("01-14 16:00", "01-14 16:00", 0, True)}

    def test_daty_i_sciezka(self):
        w = silnik.przetworz(W / "budowa.xer")
        for u, (a, b, z, k) in self.OCZ.items():
            with self.subTest(u):
                p = self.ob(w, u).plan
                self.assertEqual((p["planowany_start"], p["planowany_koniec"], p["zapas_calkowity"]["godziny"], p["krytyczne"]), (d(a), d(b), z, k))
                c = p["cpm"]
                self.assertEqual((c["wczesny_start"], c["wczesny_koniec"], c["zapas_calkowity_h"], c["krytyczne"]), (d(a), d(b), z, k))
        self.assertEqual((self.cpm(w, "TASK:1003")["pozny_start"], self.cpm(w, "TASK:1003")["pozny_koniec"]), (d("01-08 08:00"), d("01-08 16:00")))
        self.assertEqual(w.dane.sciezka["zadania"], ["TASK:1001", "TASK:1002", "TASK:1004", "TASK:1005"])
        self.assertEqual(w.dane.cpm["sciezka"], w.dane.sciezka["zadania"])
        self.assertEqual(self.roznice(w), "")
        self.assertTrue(w.dane.bilans["zgodny"])
        self.assertEqual(w.dane.bilans["w_wyniku"], 19)  # wiersze %R policzone w pliku wzorcowym

    def test_tresc(self):
        w = silnik.przetworz(W / "budowa.xer")
        a, c = self.ob(w, "TASK:1002"), self.ob(w, "TASK:1003")
        self.assertEqual((a.tekst, a.warstwa, a.miejsce, a.rodzic, a.plan["numer"], a.plan["rodzaj"]), ("Ławy żelbetowe", "HALA.1", "HALA", "PROJWBS:21", "B", "zadanie"))
        self.assertEqual(a.plan["czas_trwania"], {"wartosc": 24.0, "jednostka": "h", "godziny": 24.0})
        self.assertEqual((c.tekst, c.tekst_surowy), ('Przyłącze 1/2"', 'Przyłącze 1/2""'))
        l = self.ob(w, "TASKPRED:2")
        self.assertEqual((l.plan["poprzednik"], l.plan["nastepnik"], l.plan["typ"], l.plan["zwloka"]["godziny"]), ("TASK:1001", "TASK:1003", "SS", 8))
        k = self.ob(w, "CALENDAR:3").plan
        self.assertEqual((k["tydzień"]["pn"], k["tydzień"]["so"], k["wyjątki"], k["godzin_na_dzien"]), ("08:00-16:00", "wolne", {"2026-01-06": "wolne"}, 8))
        p = self.ob(w, "TASKRSRC:90")
        self.assertEqual((p.plan["zasob"], p.plan["zadanie"], p.plan["ilosc_planowana"]), ("Koparka gąsienicowa", "Roboty ziemne", 16))
        self.assertIn("nie podaje kodowania", self.powody(w, "niepewny"))
        self.assertEqual(self.ob(w, "UDFTYPE:w38").wlasciwosci["udf_type_label"], "Branża")
        self.assertIn("UDFTYPE", self.powody(w, "informacja"))

    def test_kodowanie(self):
        for kod in ("utf-8", "utf-8-sig", "utf-16"):
            with self.subTest(kod):
                w = self.odczyt(XER.decode("cp1250").encode(kod))
                self.assertEqual(self.ob(w, "TASK:1002").tekst, "Ławy żelbetowe")
                self.assertTrue(w.dane.bilans["zgodny"])
        self.assertEqual(self.ob(self.odczyt(XER.decode("cp1250").encode("cp852"), kodowanie="cp852"), "TASK:1002").tekst, "Ławy żelbetowe")
        with self.assertRaisesRegex(BladCzytnika, "nieznane kodowanie"):
            self.odczyt(XER, kodowanie="nie-ma")
        w = self.odczyt(XER.replace("Ściany".encode("cp1250"), b"\x81ciany"))
        self.assertIn("spoza kodowania", self.powody(w, "niepewny", "TASK:1004"))


class XerZmiany(Baza):
    def test_roznica_z_plikiem(self):
        w = self.odczyt(xer(("TASK", "1004", "early_start_date", "2026-01-14 08:00"), ("TASK", "1003", "total_float_hr_cnt", 0)))
        self.assertIn("wczesny_start w pliku 2026-01-14 08:00, policzony 2026-01-13 08:00", self.powody(w, "różnica", "TASK:1004"))
        self.assertIn("zapas całkowity w pliku 0 h, policzony 8 h; krytyczne w pliku: tak, policzone: nie", self.powody(w, "różnica", "TASK:1003"))
        self.assertEqual(self.ob(w, "TASK:1004").plan["wczesny_start"], d("01-14 08:00"))  # wartość z pliku zostaje
        self.assertEqual((w.dane.cpm["porownane"], w.dane.cpm["rozne"]), (5, 2))
        self.assertTrue(w.do_sprawdzenia())

    def test_ograniczenia(self):
        """D nie wcześniej niż cz 15.01: D 15-16, E 16.01 16:00, B zyskuje wt 13 i śr 14 = 16 h.
        D start nie później niż pn 12: daty wczesne bez zmian, ale D musi skończyć wt 13 -> zapas -8 h, B i A także -8 h; C: 12.01 minus 16 h = cz 8 08:00, zapas 0."""
        w = self.odczyt(xer(("TASK", "1004", "cstr_type", "CS_MSOA"), ("TASK", "1004", "cstr_date", "2026-01-15 08:00")))
        self.assertEqual((self.cpm(w, "TASK:1004")["wczesny_start"], self.cpm(w, "TASK:1005")["wczesny_koniec"], self.cpm(w, "TASK:1002")["zapas_calkowity_h"]), (d("01-15 08:00"), d("01-16 16:00"), 16))
        self.assertEqual(self.ob(w, "TASK:1004").plan["ograniczenia"], [{"rodzaj": "start nie wcześniej niż", "data": d("01-15 08:00")}])
        w = self.odczyt(xer(("TASK", "1004", "cstr_type", "CS_MSOB"), ("TASK", "1004", "cstr_date", "2026-01-12 08:00")))
        self.assertEqual([self.cpm(w, f"TASK:100{i}")["zapas_calkowity_h"] for i in (1, 2, 3, 4)], [-8, -8, 0, -8])
        self.assertEqual(self.cpm(w, "TASK:1004")["wczesny_start"], d("01-13 08:00"))
        self.assertIn("jest wcześniejsze niż data wynikająca z powiązań", self.powody(w, "niepewny", "TASK:1004"))
        # start obowiązkowy: pn 12.01 mimo powiązania, D kończy wt 13
        w = self.odczyt(xer(("TASK", "1004", "cstr_type", "CS_MANDSTART"), ("TASK", "1004", "cstr_date", "2026-01-12 08:00")))
        self.assertEqual(self.cpm(w, "TASK:1005")["wczesny_koniec"], d("01-13 16:00"))
        for kod in ("CS_ALAP", "CS_NOWE"):
            w = self.odczyt(xer(("TASK", "1003", "cstr_type", kod)))
            self.assertIn("kontrola CPM nie uwzględnia: ograniczenie", self.powody(w, "niepewny", "TASK:1003"))
            self.assertIn("Kontrola pomija 1 elementów", " ".join(w.wnioski()))

    def test_postep(self):
        """Data stanu pn 12.01: A i C zakończone, B w toku, zostało 16 h: pn 12, wt 13. D: śr 14, cz 15."""
        z = [("PROJECT", None, "last_recalc_date", "2026-01-12 08:00")]
        for i in ("1001", "1003"):
            z += [("TASK", i, "status_code", "TK_Complete"), ("TASK", i, "remain_drtn_hr_cnt", 0), ("TASK", i, "act_start_date", "2026-01-05 08:00"), ("TASK", i, "act_end_date", "2026-01-07 16:00")]
        z += [("TASK", "1002", "status_code", "TK_Active"), ("TASK", "1002", "remain_drtn_hr_cnt", 16), ("TASK", "1002", "act_start_date", "2026-01-08 08:00")]
        w = self.odczyt(xer(*z))
        self.assertEqual((self.cpm(w, "TASK:1002")["wczesny_start"], self.cpm(w, "TASK:1002")["wczesny_koniec"]), (d("01-08 08:00"), d("01-13 16:00")))
        self.assertEqual(self.cpm(w, "TASK:1005")["wczesny_koniec"], d("01-15 16:00"))
        self.assertAlmostEqual(self.ob(w, "TASK:1002").plan["postep_%"], 33.33)  # (24 - 16) / 24
        self.assertEqual((self.ob(w, "TASK:1001").plan["postep_%"], self.ob(w, "TASK:1001").plan["krytyczne"], self.cpm(w, "TASK:1001")["krytyczne"]), (100, False, None))
        self.assertIn("postęp policzony przez program", self.powody(w, "informacja"))

    def test_najdluzsza_sciezka(self):
        w = self.odczyt(xer(("PROJECT", None, "critical_path_type", "CT_DrivPath"), ("PROJECT", None, "plan_end_date", "2026-01-16 16:00"),
                            *(("TASK", i, "driving_path_flag", "Y") for i in ("1001", "1002", "1004"))))
        self.assertEqual(w.dane.cpm["sciezka"], ["TASK:1001", "TASK:1002", "TASK:1004", "TASK:1005"])
        self.assertEqual(self.cpm(w, "TASK:1001")["zapas_calkowity_h"], 16)  # wymagany koniec 2 dni później
        self.assertIn("krytyczne w pliku: nie, policzone: tak", self.powody(w, "różnica", "TASK:1005"))
        w = self.odczyt(xer(("PROJECT", None, "critical_path_type", "")))
        self.assertIn("kryterium zadań krytycznych: nie podano", self.powody(w, "niepewny"))
        self.assertFalse(w.dane.sciezka["znana"])
        self.assertIn("Plik nie podaje ścieżki krytycznej", " ".join(w.wnioski()))

    def test_petla(self):
        w = self.odczyt(dopisz("TASKPRED", "9\t1001\t1004\t7\t7\tPR_FS\t0"))
        t = self.powody(w, "niepewny")
        self.assertIn("pętla powiązań: TASK:1001 → TASK:1002 → TASK:1004 → TASK:1001", t)
        self.assertIn("w powiązaniach jest pętla", t)
        self.assertFalse(w.dane.cpm["wykonana"])
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_wskazania_donikad(self):
        w = self.odczyt(xer(("TASKPRED", "3", "pred_task_id", 7777), ("TASKRSRC", "90", "rsrc_id", 51), ("TASK", "1005", "wbs_id", 99)))
        self.assertIn("pred_task_id: wskazuje TASK:7777, którego nie ma w pliku", self.powody(w, "niepewny", "TASKPRED:3"))
        self.assertEqual(self.ob(w, "TASKPRED:3").status, "niepewny")
        self.assertIn("RSRC:51", self.powody(w, "niepewny", "TASKRSRC:90"))
        self.assertIn("PROJWBS:99", self.powody(w, "niepewny", "TASK:1005"))
        self.assertIn("(kontrola pomija część elementów planu", self.roznice(w))  # bez B->D zadanie D zaczyna się wcześniej

    def test_zle_wartosci(self):
        w = self.odczyt(xer(("TASK", "1002", "early_end_date", "12-sty-26"), ("TASK", "1003", "target_drtn_hr_cnt", "osiem"), ("TASK", "1001", "target_drtn_hr_cnt", "16,0"),
                            ("TASKPRED", "5", "pred_type", "PR_XX"), ("TASK", "1005", "task_type", "TT_Nowy"), ("TASK", "1004", "target_end_date", "2026-01-01 08:00")))
        self.assertIn("nieczytelna data w polu early_end_date: 12-sty-26", self.powody(w, "niepewny", "TASK:1002"))
        self.assertIsNone(self.ob(w, "TASK:1002").plan["wczesny_koniec"])
        self.assertIn("nieczytelna liczba w polu target_drtn_hr_cnt: osiem", self.powody(w, "niepewny", "TASK:1003"))
        self.assertEqual(self.ob(w, "TASK:1001").plan["czas_trwania"]["godziny"], 16)
        self.assertIn("przecinkiem dziesiętnym", self.powody(w, "informacja"))
        self.assertIn("nieznany typ powiązania: PR_XX", self.powody(w, "niepewny", "TASKPRED:5"))
        self.assertIn("nieznany rodzaj zadania: TT_Nowy", self.powody(w, "niepewny", "TASK:1005"))
        self.assertIn("sprzeczne daty: planowany_start", self.powody(w, "niepewny", "TASK:1004"))

    def test_kalendarz_uszkodzony(self):
        w = self.odczyt(XER.replace(b"(0||DaysOfWeek()(", b"(0||DaysOfWeek()"))
        self.assertIn("nieodczytane pole clndr_data", self.powody(w, "częściowy", "CALENDAR:3"))
        self.assertIn("nieodczytane pole clndr_data", w.dane.cpm["powod"])

    def test_loe_i_kalendarz_zasobu(self):
        w = self.odczyt(xer(("TASK", "1003", "task_type", "TT_LOE"), ("TASK", "1002", "task_type", "TT_Rsrc")))
        self.assertNotIn("cpm", self.ob(w, "TASK:1003").plan)
        self.assertIn("kontrola CPM nie liczy", self.powody(w, "informacja", "TASKPRED:2"))
        self.assertIn("kalendarz zasobu", self.powody(w, "niepewny", "TASK:1002"))

    def test_urwany(self):
        i = XER.index("Ściany".encode("cp1250")) + 3
        w = self.odczyt(XER[:i])
        self.assertIn("urwany", w.dane.bilans["niepełny_plik"])
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertEqual((self.ob(w, "TASK:1004").status, self.ob(w, "TASK:1004").tekst), ("częściowy", "Ści"))
        self.assertIn("PLIK JEST NIEPEŁNY", " ".join(w.wnioski()))
        w = self.odczyt(XER[:XER.index(b"%E")])
        self.assertIn("urwany", w.dane.bilans["niepełny_plik"])
        self.assertEqual(self.ob(w, "TASK:1004").status, "odczytany")

    def test_zlamany_rekord(self):
        w = self.odczyt(XER.replace(b"Roboty ziemne", b"Roboty\r\nziemne"))
        self.assertIn("bez znacznika %T/%F/%R", self.powody(w, "nieodczytany"))
        self.assertIn("wartości zamiast 25", self.powody(w, "częściowy", "TASK:1001"))
        w = self.odczyt(XER.replace(b"%R\t90\t", b"%R\t90\tdodatkowa\t"))
        self.assertIn("nadmiar", self.powody(w, "częściowy", "TASKRSRC:90"))

    def test_powtorzony_i_bez_pol(self):
        w = self.odczyt(dopisz("RSRC", "50\t3\tX\tDrugi\tRT_Labor"))
        self.assertIn("więcej niż raz", self.powody(w, "niepewny", "RSRC:50"))
        w = self.odczyt(XER.replace(b"%F\tudf_type_id\ttable_name\tudf_type_label\r\n", b""))
        self.assertIn("bez listy pól", self.powody(w, "nieodczytany"))
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_spis_wykrywa_zgubiony_rekord(self):
        w = self.odczyt(XER + b"%R\tpo koncu\r\n")
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertIn("po znaczniku końca", self.powody(w, "nieodczytany"))


class XerProby(Baza):
    """Błędy znalezione przy próbach zepsucia modułu."""
    def test_utf8_z_blednym_bajtem(self):
        """Jeden zły bajt albo litera ucięta na końcu nie może zamienić wszystkich polskich liter."""
        u = XER.decode("cp1250").encode("utf-8")
        i = u.index(b"Roboty")
        for dane in (u[:i] + b"\xff" + u[i:], u[:u.index("Ściany".encode()) + 1]):
            w = self.odczyt(dane)
            self.assertEqual((w.dane.kodowanie, self.ob(w, "TASK:1002").tekst), ("utf-8", "Ławy żelbetowe"))
            self.assertIn("ma błędne bajty (1)", self.powody(w, "niepewny"))
        self.assertIn("spoza kodowania", self.powody(self.odczyt(u[:i] + b"\xff" + u[i:]), "niepewny", "TASK:1001"))

    def test_naglowek_i_wiersze_cr(self):
        w = self.odczyt(XER.replace(b"\r\n", b"\r"))
        self.assertEqual((w.dane.naglowek[0], w.dane.naglowek[-1], len(w.zadania()), w.dane.bilans["zgodny"]), ("19.12", "PLN", 5, True))
        self.assertIn("19.12 | 2026-01-05", self.powody(w, "informacja"))

    def test_opcje_przeliczania(self):
        i, j = XER.index(b"%T\tSCHEDOPTIONS"), XER.index(b"%T\tPROJWBS")
        w = self.odczyt(XER[:i] + XER[j:])
        self.assertIn("nie podaje opcji przeliczania", self.powody(w, "informacja", "PROJECT:7"))
        self.assertNotIn("tabela SCHEDOPTIONS", self.powody(w))  # tabeli nie ma w pliku
        w = self.odczyt(xer(("SCHEDOPTIONS", None, "sched_float_type", "FT_XX"), ("SCHEDOPTIONS", None, "sched_retained_logic", "N")))
        self.assertIn("(sched_float_type): FT_XX", self.powody(w, "niepewny", "PROJECT:7"))
        self.assertIn("bez Retained Logic", self.powody(w, "niepewny", "PROJECT:7"))

    def test_okresy_nakladajace_sie(self):
        w = self.odczyt(XER.replace(b"(0||0(s|08:00|f|16:00)())", b"(0||0(s|08:00|f|16:00)())(0||1(s|12:00|f|18:00)())", 1))
        self.assertIn("okresy pracy nakładają się", self.powody(w, "częściowy", "CALENDAR:3"))
        self.assertFalse(w.dane.cpm["wykonana"])

    def test_wartosci_niemozliwe(self):
        w = self.odczyt(xer(("TASK", "1001", "target_drtn_hr_cnt", -16), ("TASK", "1001", "remain_drtn_hr_cnt", -16), ("TASK", "1002", "target_drtn_hr_cnt", "1e400")))
        self.assertIn("ujemny czas trwania: -16 h", self.powody(w, "niepewny", "TASK:1001"))
        self.assertNotIn("cpm", self.ob(w, "TASK:1001").plan)
        self.assertIn("nieczytelna liczba w polu target_drtn_hr_cnt: 1e400", self.powody(w, "niepewny", "TASK:1002"))

    def test_stan_sprzeczny_z_datami(self):
        w = self.odczyt(xer(("TASK", "1001", "act_start_date", "2026-01-05 08:00"), ("TASK", "1002", "status_code", "TK_Active"),
                            ("TASK", "1003", "status_code", "TK_Active"), ("TASK", "1003", "act_start_date", "2026-01-07 08:00")))
        self.assertIn("a zadanie nie jest rozpoczęte", self.powody(w, "niepewny", "TASK:1001"))
        self.assertIn("rozpoczęte bez daty", self.powody(w, "niepewny", "TASK:1002"))
        self.assertIn("jest po dacie stanu projektu 2026-01-05", self.powody(w, "niepewny", "TASK:1003"))

    def test_powtorzone_zadanie(self):
        """Drugi rekord 1001 (80 h) nie może zmienić planu zadania 1001 ani wejść do CPM."""
        r = next(x for x in XER.decode("cp1250").split("\r\n") if x.startswith("%R\t1001\t")).split("\t")[1:]
        r[9], r[12], r[13] = "Kopia", "80", "80"
        w = self.odczyt(XER.replace(b"%T\tTASKPRED", "\t".join(["%R", *r]).encode() + b"\r\n%T\tTASKPRED"))
        self.assertIn("powtórzony identyfikator", self.powody(w, "niepewny", "TASK:1001"))
        self.assertEqual([(o.tekst, "cpm" in o.plan) for o in w.zadania() if o.uchwyt == "TASK:1001"], [("Roboty ziemne", True), ("Kopia", False)])
        self.assertEqual(self.cpm(w, "TASK:1005")["wczesny_koniec"], d("01-14 16:00"))

    def test_data_w_czasie_wolnym(self):
        """B zaczyna cz 8.01 08:00; śr 7.01 16:00 to ta sama chwila pracy, ale inny zapis."""
        w = self.odczyt(xer(("TASK", "1002", "early_start_date", "2026-01-07 16:00")))
        self.assertEqual(self.roznice(w), "")
        self.assertIn("tylko o czas wolny od pracy; uznano je za zgodne (TASK:1002)", self.powody(w, "informacja"))

    def test_duze_liczby_i_dlugie_listy(self):
        w = self.odczyt(xer(("TASK", "1003", "target_drtn_hr_cnt", "12345.25")))
        a = next(x for x in w.arkusze() if x.nazwa == "Zadania")
        self.assertEqual(list(a.wiersze)[2][a.kolumny.index("Czas trwania")], "12345.25 h")
        w.dane.sciezka["zadania"] *= 300
        tytul, _, wiersze, _ = w.sekcje()[0]
        self.assertEqual((len(wiersze), "pierwsze 1000 z 1200" in tytul), (1000, True))

    def test_dwa_kalendarze_i_zwloka(self):
        """B w kalendarzu 6-14, 7 dni w tygodniu: po A (śr 7.01 16:00) cz 8, pt 9, so 10 do 14:00. D (pn-pt 8-16) po B: pn 12, wt 13; po C + 16 h: cz 8, pt 9 -> też pn 12.
        Zwłoka B->D 24 h całą dobę: nd 11.01 14:00, D bez zmian. Zwłoka 8 h w kalendarzu poprzednika: nd 11 14:00, bez zmian; w kalendarzu następnika albo projektu: pn 12 16:00, D wt 13-śr 14."""
        dni = "".join(f"(0||{i}()((0||0(s|06:00|f|14:00)())))" for i in range(1, 8))
        baza = xer(("TASK", "1002", "clndr_id", 4), dane=dopisz("CALENDAR", f"4\tN\tCiągły\t\t\tCA_Base\t8\t(0||CalendarData()((0||DaysOfWeek()({dni}))))"))
        for kod, zw, start in (("rcal_Predecessor", 0, "01-12"), ("rcal_24Hour", 24, "01-12"), ("rcal_Predecessor", 8, "01-12"), ("rcal_Successor", 8, "01-13"), ("rcal_ProjDefault", 8, "01-13")):
            with self.subTest(kod, zw=zw):
                w = self.odczyt(xer(("SCHEDOPTIONS", None, "sched_calendar_on_relationship_lag", kod), ("TASKPRED", "3", "lag_hr_cnt", zw), dane=baza))
                self.assertEqual((self.cpm(w, "TASK:1002")["wczesny_koniec"], self.cpm(w, "TASK:1004")["wczesny_start"]), (d("01-10 14:00"), d(start + " 08:00")))
        w = self.odczyt(xer(("SCHEDOPTIONS", None, "sched_calendar_on_relationship_lag", ""), ("TASKPRED", "3", "lag_hr_cnt", 8), dane=baza))
        self.assertIn("nie podaje kalendarza zwłok; do kontroli CPM przyjęto kalendarz poprzednika (TASKPRED:3)", self.powody(w, "niepewny"))


class XerReguly(Baza):
    """Każda reguła osobno; daty wzorca i kalendarz opisuje XerWzor."""
    def test_pozostale_ograniczenia(self):
        """D ma 16 h. Koniec pt 16.01 16:00 daje start cz 15.01. Koniec najpóźniej wt 13.01: daty bez zmian, brakuje 1 dnia = -8 h.
        C w dniu śr 7.01 (czyli jak we wzorcu), ale już bez zapasu."""
        for i, kod, dzien, start, zapas in (("1004", "CS_MEOA", "2026-01-16 16:00", "01-15 08:00", 0), ("1004", "CS_MANDFIN", "2026-01-16 16:00", "01-15 08:00", 0),
                                            ("1004", "CS_MEOB", "2026-01-13 16:00", "01-13 08:00", -8), ("1003", "CS_MSO", "2026-01-07 08:00", "01-07 08:00", 0),
                                            ("1003", "CS_MEO", "2026-01-07 16:00", "01-07 08:00", 0)):
            with self.subTest(kod):
                w = self.odczyt(xer(("TASK", i, "cstr_type", kod), ("TASK", i, "cstr_date", dzien)))
                c = self.cpm(w, "TASK:" + i)
                self.assertEqual((c["wczesny_start"], c["zapas_calkowity_h"]), (d(start), zapas))

    def test_kalendarz_dziedziczy_wyjatki(self):
        dni = "".join(f"(0||{i}()({'' if i in (1, 7) else '(0||0(s|08:00|f|16:00)())'}))" for i in range(1, 8))
        w = self.odczyt(xer(("TASK", "1001", "clndr_id", 4), dane=dopisz("CALENDAR", f"4\tN\tPochodny\t\t3\tCA_Base\t8\t(0||CalendarData()((0||DaysOfWeek()({dni}))))")))
        self.assertEqual(self.ob(w, "CALENDAR:4").plan["wyjątki"], {"2026-01-06": "wolne"})
        self.assertEqual(self.cpm(w, "TASK:1001")["wczesny_koniec"], d("01-07 16:00"))

    def test_sposoby_liczenia_postepu(self):
        w = self.odczyt(xer(("TASK", "1002", "complete_pct_type", "CP_Phys"), ("TASK", "1002", "phys_complete_pct", 35)))
        self.assertEqual(self.ob(w, "TASK:1002").plan["postep_%"], 35)
        dane = XER.replace(b"free_float_hr_cnt", b"act_work_qty").replace(b"driving_path_flag", b"remain_work_qty")
        w = self.odczyt(xer(("TASK", "1002", "complete_pct_type", "CP_Units"), ("TASK", None, "act_work_qty", 10), ("TASK", None, "remain_work_qty", 30), dane=dane))
        self.assertEqual(self.ob(w, "TASK:1002").plan["postep_%"], 25)  # 10 / (10 + 30)

    def test_pola_ktore_latwo_pomylic(self):
        w = self.odczyt(xer(("TASK", "1003", "free_float_hr_cnt", 5), ("TASKRSRC", "90", "act_reg_qty", 6), ("TASKRSRC", "90", "remain_qty", 10),
                            ("TASK", "1003", "late_start_date", "2026-01-08 09:00"), ("TASK", "1003", "late_end_date", "2026-01-08 15:00")))
        p = self.ob(w, "TASK:1003").plan
        self.assertEqual((p["zapas_swobodny"]["godziny"], p["zapas_calkowity"]["godziny"], p["pozny_start"], p["pozny_koniec"]), (5, 8, d("01-08 09:00"), d("01-08 15:00")))
        self.assertIn("pozny_start w pliku 2026-01-08 09:00, policzony 2026-01-08 08:00; pozny_koniec w pliku 2026-01-08 15:00, policzony 2026-01-08 16:00", self.roznice(w))
        p = self.ob(w, "TASKRSRC:90").plan
        self.assertEqual((p["ilosc_planowana"], p["ilosc_wykonana"], p["ilosc_pozostala"]), (16, 6, 10))

    def test_rodzaje_zadan(self):
        """Kamień milowy rozpoczęcia po D (śr 14.01 16:00) wypada na początku cz 15.01."""
        w = self.odczyt(xer(("TASK", "1005", "task_type", "TT_Mile"), ("TASK", "1003", "task_type", "TT_WBS")))
        self.assertEqual(self.cpm(w, "TASK:1005")["wczesny_start"], d("01-15 08:00"))
        self.assertNotIn("cpm", self.ob(w, "TASK:1003").plan)
        w = self.odczyt(xer(("TASK", "1002", "suspend_date", "2026-01-09 08:00"), dane=XER.replace(b"driving_path_flag", b"suspend_date")))
        self.assertIn("wstrzymanie zadania (suspend_date)", self.powody(w, "niepewny", "TASK:1002"))

    def test_zakonczony_nastepnik_nie_ogranicza(self):
        """Data stanu śr 7.01. B zakończone przed A; C (SS po B) śr 7, D po C + 16 h: pn 12, wt 13. A śr 7, cz 8 może czekać do końca wt 13: pt, pn, wt = 24 h."""
        w = self.odczyt(xer(("PROJECT", None, "last_recalc_date", "2026-01-07 08:00"), ("TASK", "1002", "status_code", "TK_Complete"), ("TASK", "1002", "act_start_date", "2026-01-05 08:00"),
                            ("TASK", "1002", "act_end_date", "2026-01-05 16:00"), ("TASKPRED", "2", "pred_task_id", 1002), ("TASKPRED", "2", "lag_hr_cnt", 0)))
        self.assertEqual((self.cpm(w, "TASK:1005")["wczesny_koniec"], self.cpm(w, "TASK:1001")["wczesny_koniec"], self.cpm(w, "TASK:1001")["zapas_calkowity_h"]),
                         (d("01-13 16:00"), d("01-08 16:00"), 24))

    def test_tolerancja(self):
        for czas, jest in (("15:00", True), ("15:59", False)):
            w = self.odczyt(xer(("TASK", "1002", "early_end_date", "2026-01-12 " + czas)))
            self.assertEqual("wczesny_koniec w pliku" in self.roznice(w), jest, czas)

    def test_oryginal_zmieniony_w_trakcie(self):
        with mock.patch.object(silnik, "odcisk", return_value="inny"):
            w = self.odczyt(XER)
        self.assertIn("oryginalny plik zmienił się", " ".join(w.wnioski()))


class MspdiWzor(Baza):
    """Praca pn-pt 08-12 i 13-17; start śr 2026-04-29, pt 1.05 jest wolny.
    Wykop 2 d: śr 29, cz 30. Ława 3 d po Wykopie: pn 4, wt 5, śr 6. Izolacja 1 d, FS Wykop + 1 d: zwłoka zużywa pn 4, więc wt 5.
    Dojrzewanie 3 dni kalendarzowe po Ławie: 6.05 17:00 -> so 9.05 17:00. Koniec: 9.05 17:00.
    Izolacja może skończyć najpóźniej pt 8.05 17:00, zapas śr, cz, pt = 24 h = 14400 dziesiątych minuty."""
    OCZ = {"Task:2": ("04-29 08:00", "04-30 17:00", 0, True), "Task:3": ("05-04 08:00", "05-06 17:00", 0, True), "Task:4": ("05-05 08:00", "05-05 17:00", 24, False),
           "Task:5": ("05-06 17:00", "05-09 17:00", 0, True), "Task:6": ("05-09 17:00", "05-09 17:00", 0, True)}

    def test_daty_i_sciezka(self):
        w = silnik.przetworz(W / "garaz.xml")
        for u, (a, b, z, k) in self.OCZ.items():
            with self.subTest(u):
                p = self.ob(w, u).plan
                self.assertEqual((p["planowany_start"], p["planowany_koniec"], p["zapas_calkowity"]["godziny"], p["krytyczne"]), (d(a), d(b), z, k))
                c = p["cpm"]
                self.assertEqual((c["wczesny_start"], c["wczesny_koniec"], c["zapas_calkowity_h"], c["krytyczne"]), (d(a), d(b), z, k))
        self.assertEqual(self.cpm(w, "Task:4")["pozny_koniec"], d("05-08 17:00"))
        self.assertEqual(w.dane.sciezka["zadania"], ["Task:2", "Task:3", "Task:5", "Task:6"])
        self.assertEqual((self.roznice(w), w.dane.bilans["zgodny"], w.do_sprawdzenia()), ("", True, False))
        self.assertEqual(w.dane.bilans["elementy PredecessorLink"], {"w_źródle": 5, "w_wyniku": 5})

    def test_tresc(self):
        w = silnik.przetworz(W / "garaz.xml")
        z = self.ob(w, "Task:4")
        self.assertEqual((z.tekst, z.warstwa, z.miejsce, z.rodzic), ("Izolacja", "1.3", "Garaż podziemny", "Task:1"))
        self.assertEqual(z.plan["czas_trwania"], {"godziny": 8.0, "wartosc": 1.0, "jednostka": "d", "kalendarzowy": False, "szacowany": True})
        self.assertEqual((self.ob(w, "Task:5").plan["czas_trwania"]["wartosc"], self.ob(w, "Task:5").plan["czas_trwania"]["kalendarzowy"]), (3, True))
        l = self.ob(w, "Task:4/PredecessorLink:1")
        self.assertEqual((l.plan["poprzednik"], l.plan["typ"], l.plan["zwloka"]["wartosc"], l.plan["zwloka"]["jednostka"]), ("Task:2", "FS", 1, "d"))
        self.assertEqual(self.ob(w, "Calendar:2").plan["tydzień"]["pn"], "08:00-12:00, 13:00-17:00")  # odziedziczone
        self.assertEqual(self.ob(w, "Calendar:1").plan["wyjątki"], {"2026-05-01": "wolne"})
        self.assertEqual((self.ob(w, "Assignment:1").plan["zasob"], self.ob(w, "Assignment:1").plan["praca_h"]), ("Brygada żelbetowa", 24))
        self.assertEqual(w.dane.jednostki["waluta"], "PLN")


class MspdiZmiany(Baza):
    def test_typy_powiazan(self):
        """Ława wobec Wykopu (29.04 08:00 - 30.04 17:00): SS -> 29.04. FF: koniec najwcześniej 30.04 17:00, start 3 dni wcześniej, ale nie przed początkiem projektu -> 29.04.
        FF + 3 d (14400): koniec pn 4, wt 5, śr 6.05 17:00 -> start 4.05. SF + 5 d (24000): 29, 30, 4, 5, 6 -> koniec 6.05 17:00, start 4.05."""
        for typ, lag, start in ((3, 0, "04-29"), (0, 0, "04-29"), (0, 14400, "05-04"), (2, 24000, "05-04")):
            with self.subTest(typ=typ, lag=lag):
                w = self.odczyt(w_zadaniu(3, "<Type>1</Type><CrossProject>0</CrossProject><LinkLag>0<", f"<Type>{typ}</Type><CrossProject>0</CrossProject><LinkLag>{lag}<"))
                self.assertEqual(self.cpm(w, "Task:3")["wczesny_start"], d(start + " 08:00"))

    def test_zwloki(self):
        """Izolacja po Wykopie (30.04 17:00): 2 dni kalendarzowe -> 2.05 17:00, start pn 4; 50% z 2 dni = 1 dzień -> wt 5; wyprzedzenie 1 dzień -> 30.04 08:00."""
        for lag, fmt, start in ((28800, 8, "05-04"), (50, 19, "05-05"), (-4800, 7, "04-30")):
            with self.subTest(fmt):
                w = self.odczyt(w_zadaniu(4, "<LinkLag>4800</LinkLag><LagFormat>7<", f"<LinkLag>{lag}</LinkLag><LagFormat>{fmt}<"))
                self.assertEqual(self.cpm(w, "Task:4")["wczesny_start"], d(start + " 08:00"))

    def test_ograniczenia_i_termin(self):
        """Izolacja musi się zacząć cz 7.05. Termin Ławy wt 5.05 17:00 daje jej zapas -8 h, a Wykopowi też -8 h."""
        w = self.odczyt(w_zadaniu(4, "<ConstraintType>0</ConstraintType>", "<ConstraintType>2</ConstraintType><ConstraintDate>2026-05-07T08:00:00</ConstraintDate>"))
        self.assertEqual((self.cpm(w, "Task:4")["wczesny_start"], self.cpm(w, "Task:4")["zapas_calkowity_h"]), (d("05-07 08:00"), 0))
        w = self.odczyt(w_zadaniu(3, "<ConstraintType>0</ConstraintType>", "<ConstraintType>0</ConstraintType><Deadline>2026-05-05T17:00:00</Deadline>"))
        self.assertEqual([self.cpm(w, f"Task:{i}")["zapas_calkowity_h"] for i in (2, 3)], [-8, -8])
        w = self.odczyt(w_zadaniu(4, "<ConstraintType>0<", "<ConstraintType>1<"))
        self.assertIn("nie uwzględnia: ograniczenie „jak najpóźniej”", self.powody(w, "niepewny", "Task:4"))

    def test_nieobslugiwane(self):
        for zmiana, slowo in (("<Manual>1</Manual>", "ręcznie"), ("<LevelingDelay>4800</LevelingDelay>", "bilansowania")):
            w = self.odczyt(w_zadaniu(4, "</Task>", zmiana + "</Task>"))
            self.assertIn(slowo, self.powody(w, "niepewny", "Task:4"))
        w = self.odczyt(w_zadaniu(4, "</Task>", "<Active>0</Active></Task>"))
        self.assertNotIn("cpm", self.ob(w, "Task:4").plan)
        w = self.odczyt(w_zadaniu(4, "<PredecessorUID>2<", "<PredecessorUID>1<"))
        self.assertIn("powiązanie zadania sumarycznego Task:1", self.powody(w, "niepewny", "Task:4/PredecessorLink:1"))
        w = self.odczyt(w_zadaniu(4, "<CrossProject>0<", "<CrossProject>1<"))
        self.assertIn("innym projektem", self.powody(w, "niepewny", "Task:4/PredecessorLink:1"))
        w = self.odczyt(xml("<ScheduleFromStart>1<", "<ScheduleFromStart>0<"))
        self.assertIn("planowany od daty końca", w.dane.cpm["powod"])
        w = self.odczyt(xml("<BaseCalendarUID>1</BaseCalendarUID>", "<BaseCalendarUID>1</BaseCalendarUID><WeekDays><WeekDay><DayType>2</DayType><DayWorking>0</DayWorking></WeekDay></WeekDays>"))
        self.assertIn("kalendarz zasobu inny", self.powody(w, "niepewny", "Task:3"))

    def test_kalendarze(self):
        w = self.odczyt(xml("<Type>1</Type><DayWorking>0</DayWorking></Exception>", "<Type>5</Type><DayWorking>0</DayWorking></Exception>"))
        self.assertIn("powtarzany według reguły Type=5", self.powody(w, "niepewny", "Calendar:1"))
        # co rok 1 maja przez 3 lata (Month liczony od 0)
        w = self.odczyt(xml("2026-05-01T23:59:00</ToDate></TimePeriod><Occurrences>1</Occurrences><Name>Święto Pracy</Name><Type>1</Type>",
                            "2028-12-31T23:59:00</ToDate></TimePeriod><Occurrences>3</Occurrences><Name>Święto Pracy</Name><Type>2</Type><Month>4</Month><MonthDay>1</MonthDay>"))
        self.assertEqual(sorted(self.ob(w, "Calendar:1").plan["wyjątki"]), ["2026-05-01", "2027-05-01", "2028-05-01"])
        # inny tydzień pracy: pn 4.05 wolny -> Ława wt 5, śr 6, cz 7
        w = self.odczyt(xml("</Exceptions>", "</Exceptions><WorkWeeks><WorkWeek><TimePeriod><FromDate>2026-05-04T00:00:00</FromDate><ToDate>2026-05-10T23:59:00</ToDate></TimePeriod><Name>x</Name>"
                            "<WeekDays><WeekDay><DayType>2</DayType><DayWorking>0</DayWorking></WeekDay></WeekDays></WorkWeek></WorkWeeks>"))
        self.assertEqual(self.cpm(w, "Task:3")["wczesny_koniec"], d("05-07 17:00"))
        w = self.odczyt(xml("<CalendarUID>1</CalendarUID>", "<CalendarUID>8</CalendarUID>"))
        self.assertIn("UID 8 nie istnieje", self.powody(w, "niepewny", "Project"))

    def test_petla_i_brak_zadania(self):
        w = self.odczyt(w_zadaniu(2, "</Task>", "<PredecessorLink><PredecessorUID>3</PredecessorUID><Type>1</Type></PredecessorLink></Task>"))
        self.assertIn("pętla powiązań: Task:2 → Task:3 → Task:2", self.powody(w, "niepewny"))
        w = self.odczyt(w_zadaniu(3, "<PredecessorUID>2<", "<PredecessorUID>88<"))
        self.assertIn("powiązanie do nieistniejącego zadania (UID 88)", self.powody(w, "niepewny", "Task:3/PredecessorLink:1"))

    def test_brak_danych_nie_dostaje_wartosci_domyslnych(self):
        w = self.odczyt(w_zadaniu(4, "<DurationFormat>39</DurationFormat>", "", w_zadaniu(3, "<Type>1</Type>", "", xml("<MinutesPerDay>480</MinutesPerDay>", ""))))
        self.assertIn("nie podaje jednostki czasu trwania", self.powody(w, "niepewny", "Task:4"))
        self.assertNotIn("wartosc", self.ob(w, "Task:4").plan["czas_trwania"])
        self.assertIsNone(self.ob(w, "Task:3").plan["czas_trwania"]["wartosc"])
        self.assertIn("nie podaje typu powiązania", self.powody(w, "niepewny", "Task:3/PredecessorLink:1"))
        self.assertIsNone(self.ob(w, "Task:3/PredecessorLink:1").plan["typ"])
        self.assertIn("długości dnia", self.powody(w, "niepewny", "Project"))
        self.assertIsNone(self.ob(w, "Task:4").plan["rzeczywisty_start"])

    def test_sprzeczna_flaga(self):
        w = self.odczyt(w_zadaniu(4, "<Critical>0<", "<Critical>1<"))
        self.assertIn("pole Critical = 1, a zapas całkowity to 24.0 h", self.powody(w, "niepewny", "Task:4"))
        self.assertIn("krytyczne w pliku: tak, policzone: nie", self.powody(w, "różnica", "Task:4"))

    def test_zle_wartosci(self):
        w = self.odczyt(w_zadaniu(4, "PT8H0M0S", "8 godzin", w_zadaniu(3, "<Finish>2026-05-06T17:00:00", "<Finish>2026-05-06T17:")))
        self.assertIn("nieczytelny czas w polu Duration", self.powody(w, "niepewny", "Task:4"))
        self.assertIn("nieczytelna data w polu Finish", self.powody(w, "niepewny", "Task:3"))

    def test_urwany_i_uszkodzony(self):
        w = self.odczyt(XML[:XML.index(b"<Finish>2026-05-05T17") + 15])
        self.assertIn("urwany", w.dane.bilans["niepełny_plik"])
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertEqual(self.ob(w, "Task:4").status, "częściowy")
        w = self.odczyt(xml("<Name>Izolacja</Name>", "<Name>Izolacja</Nam>"))
        self.assertIn("uszkodzony", w.dane.bilans["niepełny_plik"])
        self.assertFalse(w.dane.bilans["zgodny"])

    def test_bledne_znaki(self):
        w = self.odczyt(XML.replace(b"<Name>Izolacja<", b"<Name>Izo\xb3acja<"))
        self.assertEqual((self.ob(w, "Task:4").tekst, self.ob(w, "Task:4").status), ("Izo\ufffdacja", "niepewny"))
        self.assertIn("niezgodne z kodowaniem UTF-8", self.powody(w, "niepewny"))
        self.assertEqual(self.ob(self.odczyt(XML.decode().replace("UTF-8", "windows-1250").encode("cp1250")), "Task:3").tekst, "Ława")

    def test_utf16(self):
        s = XML.decode().replace('encoding="UTF-8"', 'encoding="UTF-16"')
        w = self.odczyt(s.encode("utf-16"))
        self.assertEqual((self.ob(w, "Task:3").tekst, w.dane.bilans["zgodny"]), ("Ława", True))

    def test_encja_zewnetrzna(self):
        tajne = self.plik(b"TAJNE", "tajne.txt")
        s = xml('standalone="yes"?>', f'standalone="yes"?><!DOCTYPE Project [<!ENTITY x SYSTEM "{tajne.as_uri()}">]>', xml("<Name>Izolacja<", "<Name>&x;<"))
        self.assertNotIn("TAJNE", json.dumps(self.odczyt(s).slownik(), default=str))


class MspdiProby(Baza):
    """Błędy znalezione przy próbach zepsucia modułu."""
    def test_tekst_z_komentarzem_atrybutem_i_encja(self):
        w = self.odczyt(xml("<Name>Izolacja<", "<Name>Izo<!-- x -->lacja<"))
        self.assertEqual((self.ob(w, "Task:4").tekst, self.ob(w, "Task:4").status), ("Izolacja", "odczytany"))
        w = self.odczyt(xml("<Name>Izolacja<", '<Name xml:space="preserve">Izolacja<'))
        self.assertEqual(self.ob(w, "Task:4").tekst, "Izolacja")
        w = self.odczyt(xml('standalone="yes"?>', 'standalone="yes"?><!DOCTYPE Project [<!ENTITY f "Budimex">]>', xml("<Name>Izolacja<", "<Name>Izo &f; lacja<")))
        self.assertEqual((self.ob(w, "Task:4").tekst, w.dane.bilans["zgodny"]), ("Izo &f; lacja", True))
        self.assertIn("encję", self.powody(w, "niepewny", "Task:4"))
        w = self.odczyt(w_zadaniu(4, "</Task>", "<Notes>uwaga <b>pilna</b> ogon</Notes></Task>"))
        self.assertEqual(self.ob(w, "Task:4").wlasciwosci["Notes"], {"#tekst": "uwaga  ogon", "b": "pilna"})

    def test_adres_wpisu_o_blednym_znaku(self):
        w = self.odczyt(XML.replace(b"<Name>Izolacja<", b"<Name>Izo\xb3acja<"))
        self.assertIn("błędne znaki", self.powody(w, "niepewny", "Task:4"))
        self.assertTrue(w.dane.bilans["zgodny"], w.dane.bilans)

    def test_sumaryczne_bez_oznaczenia(self):
        w = self.odczyt(w_zadaniu(1, "<Summary>1</Summary>", ""))
        self.assertIn("nie oznacza go jako sumaryczne", self.powody(w, "niepewny", "Task:1"))
        self.assertEqual((self.ob(w, "Task:1").plan["rodzaj"], "cpm" in self.ob(w, "Task:1").plan), ("sumaryczne", False))
        self.assertIn("nie podaje pola Summary", self.powody(self.odczyt(w_zadaniu(4, "<Summary>0</Summary>", "")), "niepewny"))

    def test_inne_projekty(self):
        w = self.odczyt(w_zadaniu(4, "</Task>", "<IsSubproject>1</IsSubproject><SubprojectName>droga.mpp</SubprojectName></Task>", w_zadaniu(2, "</Task>", "<ExternalTask>1</ExternalTask></Task>")))
        self.assertIn("podprojekt z osobnego pliku (droga.mpp)", self.powody(w, "niepewny", "Task:4"))
        self.assertIn("zadanie z innego projektu", self.powody(w, "niepewny", "Task:2"))
        self.assertNotIn("cpm", self.ob(w, "Task:2").plan)

    def test_obca_tresc_wsrod_zadan(self):
        self.assertIn("w części Tasks jest treść inna niż Task: Zadanie", self.powody(self.odczyt(xml("</Tasks>", "<Zadanie><UID>9</UID></Zadanie></Tasks>")), "nieodczytany"))
        self.assertIn("inna niż Task: tekst", self.powody(self.odczyt(xml("</Tasks>", "luzem</Tasks>")), "nieodczytany"))

    def test_kalendarze_starszy_zapis_i_nakladanie(self):
        w = self.odczyt(xml("<FromDate>2026-05-01T00:00:00</FromDate><ToDate>2026-05-01T23:59:00</ToDate>", "<FromDate>2026-05-04T00:00:00</FromDate><ToDate>2026-05-04T23:59:00</ToDate>"))
        self.assertIn("2026-05-04 – 2026-05-04 jest tylko w starszym zapisie", self.powody(w, "niepewny", "Calendar:1"))
        w = self.odczyt(xml("<FromTime>13:00:00<", "<FromTime>11:00:00<"))
        self.assertIn("nakładają się", self.powody(w, "częściowy", "Calendar:1"))

    def test_przyjete_ustawienia_sa_zgloszone(self):
        w = self.odczyt(xml("<ScheduleFromStart>1</ScheduleFromStart>", "", w_zadaniu(4, "<LinkLag>4800</LinkLag>", "")))
        self.assertIn("ScheduleFromStart", self.powody(w, "niepewny", "Project"))
        self.assertIn("bez zwłoki (LinkLag)", self.powody(w, "niepewny", "Task:4/PredecessorLink:1"))
        bez = xml("<HonorConstraints>1</HonorConstraints>", "")
        self.assertNotIn("HonorConstraints", self.powody(self.odczyt(bez)))  # bez ograniczeń nic nie zmienia
        w = self.odczyt(w_zadaniu(4, "<ConstraintType>0</ConstraintType>", "<ConstraintType>5</ConstraintType><ConstraintDate>2026-05-06T08:00:00</ConstraintDate>", bez))
        self.assertIn("HonorConstraints", self.powody(w, "niepewny", "Project"))

    def test_wartosci_niemozliwe(self):
        w = self.odczyt(w_zadaniu(4, "PT8H0M0S", "-PT8H0M0S", w_zadaniu(3, "<LinkLag>0<", "<LinkLag>1e999<", w_zadaniu(5, "PT72H0M0S", "PT" + "9" * 400 + "H0M0S"))))
        self.assertIn("ujemny czas trwania: -8 h", self.powody(w, "niepewny", "Task:4"))
        self.assertIn("nieczytelna liczba w polu LinkLag", self.powody(w, "niepewny", "Task:3/PredecessorLink:1"))
        self.assertIn("nieczytelny czas w polu Duration", self.powody(w, "niepewny", "Task:5"))
        w = self.odczyt(w_zadaniu(4, "<PercentComplete>0<", "<PercentComplete>150<"))
        self.assertIn("poza zakresem 0–100%: 150", self.powody(w, "niepewny", "Task:4"))
        self.assertIn("rozpoczęte bez daty", self.powody(w, "niepewny", "Task:4"))

    def test_powtorzony_uid_i_rodzaj_zasobu(self):
        kopia = "<Task><UID>2</UID><Name>Kopia</Name><WBS>9</WBS><OutlineLevel>2</OutlineLevel><Summary>0</Summary><Milestone>0</Milestone><Duration>PT80H0M0S</Duration><DurationFormat>7</DurationFormat></Task>"
        w = self.odczyt(xml("</Tasks>", kopia + "</Tasks>", xml("<Name>Brygada żelbetowa</Name><Type>1<", "<Name>Brygada żelbetowa</Name><Type>7<")))
        self.assertIn("powtórzony UID", self.powody(w, "niepewny", "Task:2"))
        self.assertEqual([(o.tekst, "cpm" in o.plan) for o in w.zadania() if o.uchwyt == "Task:2"], [("Wykop", True), ("Kopia", False)])
        self.assertEqual(self.cpm(w, "Task:6")["wczesny_koniec"], d("05-09 17:00"))
        self.assertIn("nieznany rodzaj zasobu: 7", self.powody(w, "niepewny", "Resource:1"))

    def test_plan_bazowy(self):
        w = self.odczyt(w_zadaniu(4, "</Task>", "<Baseline><Number>0</Number><Start>2026-05-04T08:00:00</Start><Finish>kiedyś</Finish></Baseline></Task>"))
        self.assertEqual(self.ob(w, "Task:4").plan["plan_bazowy"], {"start": d("05-04 08:00"), "koniec": None})
        self.assertIn("nieczytelna data w polu Finish: kiedyś", self.powody(w, "niepewny", "Task:4"))


class MspdiReguly(Baza):
    """Każda reguła osobno; daty wzorca i kalendarz opisuje MspdiWzor."""
    def test_pozostale_ograniczenia(self):
        """Izolacja (1 dzień, wt 5.05) może skończyć najpóźniej pt 8.05: przesunięta na cz 7.05 ma 8 h zapasu; „musi” i „nie później” na jej dacie."""
        for kod, dzien, start, zapas in ((4, "07T08", "05-07", 8), (3, "07T17", "05-07", 0), (6, "07T17", "05-07", 8), (7, "06T17", "05-05", 8), (5, "06T08", "05-05", 8)):
            with self.subTest(kod):
                w = self.odczyt(w_zadaniu(4, "<ConstraintType>0<", f"<ConstraintDate>2026-05-{dzien}:00:00</ConstraintDate><ConstraintType>{kod}<"))
                self.assertEqual((self.cpm(w, "Task:4")["wczesny_start"], self.cpm(w, "Task:4")["zapas_calkowity_h"]), (d(start + " 08:00"), zapas))

    def test_ograniczenie_kontra_powiazanie(self):
        """Start nie później niż pn 4.05, a z powiązań wynika wt 5.05: silniejsze ograniczenie -> 4.05, silniejsze powiązanie -> 5.05 i zapas -8 h."""
        dane = w_zadaniu(4, "<ConstraintType>0<", "<ConstraintDate>2026-05-04T08:00:00</ConstraintDate><ConstraintType>5<")
        self.assertEqual(self.cpm(self.odczyt(dane), "Task:4")["wczesny_start"], d("05-04 08:00"))
        c = self.cpm(self.odczyt(xml("<HonorConstraints>1<", "<HonorConstraints>0<", dane)), "Task:4")
        self.assertEqual((c["wczesny_start"], c["zapas_calkowity_h"]), (d("05-05 08:00"), -8))

    def test_jednostki(self):
        """Dzień 480 min, tydzień 2400 min, miesiąc 20 dni; jednostki kalendarzowe: tydzień 168 h, miesiąc 30 dni = 720 h."""
        for kod, czas, ile, jedn in ((3, "PT8H", 480, "min"), (5, "PT8H", 8, "h"), (9, "PT80H", 2, "tydz."), (11, "PT80H", 0.5, "mies."), (10, "PT168H", 1, "tydz."), (12, "PT720H", 1, "mies.")):
            with self.subTest(kod):
                w = self.odczyt(w_zadaniu(4, "<Duration>PT8H0M0S</Duration><DurationFormat>39<", f"<Duration>{czas}</Duration><DurationFormat>{kod}<"))
                p = self.ob(w, "Task:4").plan["czas_trwania"]
                self.assertEqual((p["wartosc"], p["jednostka"]), (ile, jedn))

    def test_pola_ktore_latwo_pomylic(self):
        """2400 dziesiątych minuty = 4 h; próg 3 dni po 480 min = 24 h, czyli tyle, ile zapas Izolacji."""
        w = self.odczyt(w_zadaniu(4, "<FreeSlack>0<", "<FreeSlack>2400<", xml("<ActualWork>PT0H", "<ActualWork>PT9H", xml("<CriticalSlackLimit>0<", "<CriticalSlackLimit>3<"))))
        self.assertEqual((self.ob(w, "Task:4").plan["zapas_swobodny"]["godziny"], self.ob(w, "Assignment:1").plan["praca_wykonana_h"], self.cpm(w, "Task:4")["krytyczne"]), (4, 9, True))

    def test_wyjatki_co_kilka_dni_i_nieobslugiwane(self):
        stare = "2026-05-01T23:59:00</ToDate></TimePeriod><Occurrences>1</Occurrences><Name>Święto Pracy</Name><Type>1<"
        w = self.odczyt(xml(stare, "2026-05-06T23:59:00</ToDate></TimePeriod><Name>x</Name><Period>2</Period><Type>7<"))
        self.assertEqual(sorted(self.ob(w, "Calendar:1").plan["wyjątki"]), ["2026-05-01", "2026-05-03", "2026-05-05"])
        for t in (3, 4, 6, 8):
            w = self.odczyt(xml(stare, stare[:-2] + f"{t}<"))
            self.assertIn(f"Type={t}", self.powody(w, "niepewny", "Calendar:1"))
        # tydzień pracy obejmujący tylko pn 4.05: ostatni dzień zakresu też się liczy
        w = self.odczyt(xml("</Exceptions>", "</Exceptions><WorkWeeks><WorkWeek><TimePeriod><FromDate>2026-05-04T00:00:00</FromDate><ToDate>2026-05-04T23:59:00</ToDate></TimePeriod>"
                            "<WeekDays><WeekDay><DayType>2</DayType><DayWorking>0</DayWorking></WeekDay></WeekDays></WorkWeek></WorkWeeks>"))
        self.assertEqual(self.cpm(w, "Task:3")["wczesny_start"], d("05-05 08:00"))

    def test_zwloka_przed_zadaniem_kalendarzowym(self):
        """Zwłoka 1 dnia pracy po Ławie (śr 6.05 17:00) liczy się w kalendarzu Dojrzewania, choć jego czas jest kalendarzowy: cz 7.05 17:00.
        Koniec po Dojrzewaniu (so 9.05 17:00): 50% z 3 dni kalendarzowych to 36 h zegarowych -> pn 11.05 05:00."""
        w = self.odczyt(w_zadaniu(5, "<LinkLag>0<", "<LinkLag>4800<"))
        self.assertEqual(self.cpm(w, "Task:5")["wczesny_start"], d("05-07 17:00"))
        w = self.odczyt(w_zadaniu(6, "<LinkLag>0</LinkLag><LagFormat>7<", "<LinkLag>50</LinkLag><LagFormat>19<"))
        self.assertEqual(self.cpm(w, "Task:6")["wczesny_start"], d("05-11 05:00"))

    def test_kalendarz_nastepnika(self):
        """Izolacja w kalendarzu bez wtorków: zwłoka 1 dnia po Wykopie zużywa pn 4.05, więc śr 6.05 08:00. Wykop bez poniedziałków: zwłoka nadal liczy pn, bo to kalendarz następnika -> wt 5.05."""
        bez = lambda n: xml("</Calendars>", f"<Calendar><UID>5</UID><Name>Bez dnia {n}</Name><IsBaseCalendar>0</IsBaseCalendar><BaseCalendarUID>1</BaseCalendarUID><WeekDays><WeekDay><DayType>{n}</DayType><DayWorking>0</DayWorking></WeekDay></WeekDays></Calendar></Calendars>")
        self.assertEqual(self.cpm(self.odczyt(w_zadaniu(4, "<CalendarUID>-1<", "<CalendarUID>5<", bez(3))), "Task:4")["wczesny_start"], d("05-06 08:00"))
        self.assertEqual(self.cpm(self.odczyt(w_zadaniu(2, "<CalendarUID>-1<", "<CalendarUID>5<", bez(2))), "Task:4")["wczesny_start"], d("05-05 08:00"))

    def test_w_toku(self):
        """Wykop zaczęty cz 30.04 trwa 2 dni: 30.04 i pn 4.05 (pt 1.05 wolny); Ława od wt 5.05."""
        w = self.odczyt(w_zadaniu(2, "<PercentComplete>0<", "<ActualStart>2026-04-30T08:00:00</ActualStart><PhysicalPercentComplete>20</PhysicalPercentComplete><PercentComplete>50<"))
        self.assertEqual((self.cpm(w, "Task:2")["wczesny_koniec"], self.cpm(w, "Task:3")["wczesny_start"]), (d("05-04 17:00"), d("05-05 08:00")))
        self.assertEqual((self.ob(w, "Task:2").plan["postep_%"], self.ob(w, "Task:2").plan["postep_fizyczny_%"]), (50, 20))

    def test_pusty_wiersz(self):
        w = self.odczyt(xml("</Tasks>", "<Task><UID>8</UID><ID>8</ID><IsNull>1</IsNull></Task></Tasks>"))
        self.assertEqual((self.ob(w, "Task:8").typ, len(w.zadania()), w.dane.bilans["zgodny"]), ("Pusty wiersz", 7, True))


def ole(*katalogi):
    """Najmniejszy plik złożony (OLE, sektory 512 B): nagłówek, tablica FAT, spis z podanymi katalogami w katalogu głównym."""
    def wpis(nazwa, typ, prawy, dziecko):
        n = nazwa.encode("utf-16-le")
        return n.ljust(64, b"\0") + struct.pack("<HBB3I", len(n) + 2, typ, 1, 0xFFFFFFFF, prawy, dziecko) + b"\0" * 36 + struct.pack("<IQ", 0, 0)
    n = len(katalogi)
    dk = wpis("Root Entry", 5, 0xFFFFFFFF, 1) + b"".join(wpis(k, 1, i + 1 if i < n else 0xFFFFFFFF, 0xFFFFFFFF) for i, k in enumerate(katalogi, 1))
    dk = dk.ljust(512, b"\0")
    g = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 16 + struct.pack("<5H", 62, 3, 0xFFFE, 9, 6) + b"\0" * 10 + struct.pack("<5I", 1, 1, 0, 4096, 0xFFFFFFFE) + struct.pack("<3I", 0, 0xFFFFFFFE, 0)
    g += struct.pack("<109I", 0, *[0xFFFFFFFF] * 108)
    assert len(g) == 512 and len(dk) == 512
    return g + struct.pack("<128I", 0xFFFFFFFD, 0xFFFFFFFE, *[0xFFFFFFFF] * 126) + dk


class Mpp(Baza):
    def test_rozpoznanie(self):
        for k in ("   114", "   112", "   19", "   1"):
            self.assertEqual(silnik.rozpoznaj(self.plik(ole("Inne", k))), "MPP")
        self.assertIsNone(silnik.rozpoznaj(self.plik(ole("ObjectPool", "WordDocument"))))
        for dane in (ole("   114")[:600], ole("   114")[:100], b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            self.assertIsNone(silnik.rozpoznaj(self.plik(dane)))

    def test_duzy_plik(self):
        """Spis katalogów w sektorze 14000 opisuje dopiero 110. tablica FAT, której numer jest w sektorze DIFAT (111)."""
        maly = ole("   114")
        n = bytearray(maly[:512])
        struct.pack_into("<I", n, 48, 14000)
        struct.pack_into("<2I", n, 68, 111, 1)
        struct.pack_into("<109I", n, 76, *range(109))
        fat = bytearray(b"\xfe\xff\xff\xff" * 128 * 111)
        difat = struct.pack("<128I", 109, 110, *[0xFFFFFFFF] * 125, 0xFFFFFFFE)
        struct.pack_into("<I", fat, 14000 * 4, 14001)  # pierwszy sektor spisu jest pusty, katalog jest w drugim
        spis = maly[1024:1536]
        dane = bytes(n) + bytes(fat) + difat + bytes(512 * (14000 - 112)) + spis[:128] + bytes(384) + spis[128:256].ljust(512, b"\0")
        dane = bytearray(dane)
        struct.pack_into("<I", dane, 512 * 14001 + 76, 4)  # dziecko katalogu głównego: wpis 4, czyli początek drugiego sektora
        self.assertEqual(silnik.rozpoznaj(self.plik(bytes(dane))), "MPP")

    def test_bez_javy(self):
        with mock.patch.object(mpp, "java", return_value=None), self.assertRaisesRegex(BladCzytnika, "Zapisz jako > Format XML"):
            self.odczyt(ole("   114"))
        with mock.patch.object(mpp, "java", return_value="java"), mock.patch.object(mpp, "biblioteki", return_value=None), self.assertRaisesRegex(BladCzytnika, "brak biblioteki mpxj"):
            self.odczyt(ole("   114"))

    def test_przebieg_z_atrapa_javy(self):
        """Tylko polecenie i dalsza droga wyniku; samej Javy ani mpxj ten test nie uruchamia."""
        polecenia = []

        def atrapa(p, cwd):
            polecenia.append([str(x) for x in p])
            Path(p[-1]).write_bytes(XML)
            return 0, ""
        with mock.patch.object(mpp, "java", return_value="java"), mock.patch.object(mpp, "uruchom", atrapa):
            w = self.odczyt(ole("   114"))
        self.assertIn("org.mpxj.sample.MpxjConvert", polecenia[0])
        self.assertEqual((w.format, w.dane.czytnik, len(w.dane.cpm["sciezka"])), ("MPP", "mpxj (Java) i lxml", 4))
        self.assertIn("nie sprawdzono, czy odczyt jest kompletny", self.powody(w, "niepewny"))
        with mock.patch.object(mpp, "java", return_value="java"), mock.patch.object(mpp, "uruchom", return_value=(1, "Conversion Error")), self.assertRaisesRegex(BladCzytnika, "Conversion Error"):
            self.odczyt(ole("   114"))

    @unittest.skipUnless(mpp.java() and mpp.biblioteki(), "brak Javy: mpxj NOT_RUN")
    def test_prawdziwa_java(self):
        self.assertIn(b"schemas.microsoft.com/project", mpp.na_xml(self.plik(XML, "projekt.xml"), self.t / "."))


class Kalendarz(unittest.TestCase):
    K = kalendarz.Kalendarz("k", {**{i: [(8 * 3600, 16 * 3600)] for i in range(5)}, 5: [], 6: []})

    def test_przesuniecia(self):
        pt, pn = d("01-09 16:00"), d("01-12 08:00")  # piątek i poniedziałek
        self.assertEqual((self.K.w_przod(pt), self.K.w_tyl(pn), self.K.praca(pt, pn)), (pn, pt, 0))
        self.assertEqual((self.K.przesun(pt, 3600), self.K.przesun(pn, -3600), self.K.przesun(pt, 0)), (d("01-12 09:00"), d("01-09 15:00"), pt))
        self.assertEqual((self.K.praca(pn, d("01-09 12:00")), self.K.praca(d("01-08 12:00"), d("01-12 12:00"))), (-4 * 3600, 16 * 3600))
        self.assertEqual(kalendarz.CALODOBOWY.przesun(d("01-05 17:00"), 48 * 3600), d("01-07 17:00"))
        self.assertEqual(kalendarz.CALODOBOWY.przesun(d("01-07 00:00"), -24 * 3600), d("01-06 00:00"))

    def test_okres(self):
        self.assertEqual((kalendarz.okres("08:00", "00:00"), kalendarz.okres("8:00 AM", "4:30 PM")), ((28800, 86400), (28800, 59400)))
        with self.assertRaises(ValueError):
            kalendarz.okres("22:00", "06:00")
        with self.assertRaises(kalendarz.BladKalendarza):
            kalendarz.Kalendarz("pusty").w_przod(d("01-05 08:00"))

    def test_petle(self):
        kol, petle = cpm.kolejnosc("abcdef", ["ab", "bc", "cb", "cd", "ee"])
        self.assertEqual((sorted(map("".join, petle)), "a" in kol, "d" in kol), (["bc", "e"], True, False))
        self.assertEqual(cpm.kolejnosc("abc", ["ab", "ab", "bc"]), (["a", "b", "c"], []))


class Opoznienie(Baza):
    """Ławy (B) o 2 dni robocze: start cz 8 -> pn 12, koniec 12.01 -> śr 14.01; Ściany (D) cz 15, pt 16; Odbiór 16.01 16:00.
    Przyłącze (C) ma 8 h zapasu: 1 dzień nie zmienia końca, a 2 dni: C pt 9 (śr 7 + 16 h), D po C + 16 h zwłoki = wt 13 16:00, czyli śr 14, cz 15."""
    def licz(self, *a, dane=XER):
        wy = []
        kod = opoznienie.main([str(self.plik(dane)), *a], wy.append)
        w = [json.loads(x) for x in wy if x.startswith("{")]
        return kod, w[0] if w else None, {x["zadanie"]: x for x in w[1:]}, " ".join(x for x in wy if not x.startswith("{"))

    def test_lawy(self):
        for kto in ("TASK:1002", "task:1002", "B", "Ławy żelbetowe", "ławy"):
            for sposob in ("start", "czas"):
                with self.subTest(kto, sposob=sposob):
                    kod, g, z, t = self.licz(kto, "--dni", "2", "--sposob", sposob)
                    self.assertEqual((kod, g["zadanie"], g["opóźnienie_h_pracy"]), (0, "TASK:1002", 16), t)
                    self.assertEqual([(k["przed"], k["po"], k["przesunięcie_dni_kalendarzowych"]) for k in g["koniec"]], [("2026-01-14 16:00", "2026-01-16 16:00", 2)])
                    self.assertEqual(z["TASK:1002"]["start_po"], "2026-01-12 08:00" if sposob == "start" else "2026-01-08 08:00")
                    self.assertEqual((z["TASK:1002"]["koniec_po"], z["TASK:1004"]["start_po"]), ("2026-01-14 16:00", "2026-01-15 08:00"))
                    self.assertEqual(set(z), {"TASK:1002", "TASK:1004", "TASK:1005"})
        self.assertEqual(self.licz("B", "--godziny", "16")[1]["koniec"], self.licz("B", "--dni", "2")[1]["koniec"])

    def test_zapas(self):
        g = self.licz("C", "--dni", "1")[1]
        self.assertEqual((g["zapas_całkowity_przed_h"], g["koniec"][0]["zmienił_się"]), (8, False))
        self.assertEqual(self.licz("C", "--dni", "2")[1]["koniec"][0]["po"], "2026-01-15 16:00")

    def test_termin_i_pominiete(self):
        kod, _, _, t = self.licz("B", "--dni", "1", dane=xer(("TASK", "1004", "cstr_type", "CS_MSOB"), ("TASK", "1004", "cstr_date", "2026-01-13 08:00")))
        self.assertEqual(kod, 1)
        self.assertIn("naruszone: TASK:1004", t)
        self.assertIn("ujemny zapas", t)
        kod, _, _, t = self.licz("B", "--dni", "1", dane=xer(("TASK", "1003", "cstr_type", "CS_ALAP")))
        self.assertEqual(kod, 1)
        self.assertIn("obliczenie pomija 1 elementów", t)

    def test_odmowy(self):
        gotowe = xer(("TASK", "1001", "status_code", "TK_Complete"), ("TASK", "1001", "act_start_date", "2026-01-05 08:00"), ("TASK", "1001", "act_end_date", "2026-01-07 16:00"))
        w_toku = xer(("TASK", "1002", "status_code", "TK_Active"), ("TASK", "1002", "act_start_date", "2026-01-08 08:00"))
        petla = dopisz("TASKPRED", "9\t1001\t1004\t7\t7\tPR_FS\t0")
        for dane, kto, ma in ((gotowe, "A", "zakończone"), (w_toku, "B", "już rozpoczęte"), (petla, "B", "pętla"), (XER, "nie ma", "nie ma zadania"), (XER, "e", "pasuje do"), (b"cos", "A", "to nie jest harmonogram")):
            if kto == "e":
                dane = xer(("TASK", "1005", "task_code", "Z"))  # „e” jest wtedy tylko fragmentem nazw
            with self.subTest(ma):
                kod, g, _, t = self.licz(kto, "--dni", "2", dane=dane)
                self.assertEqual((kod, g), (2, None))
                self.assertIn(ma, t)
        for x in ("0", "-1", "abc"):
            with self.subTest(x), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                self.licz("B", f"--dni={x}")

    def test_mspdi(self):
        """Ława +1 dzień roboczy: wt 5, śr 6, cz 7; dojrzewanie 3 doby: 7.05 17:00 -> 10.05 17:00."""
        kod, g, _, t = self.licz("Task:3", "--dni", "1", dane=XML)
        self.assertEqual((kod, g["koniec"][0]["przed"], g["koniec"][0]["po"]), (0, "2026-05-09 17:00", "2026-05-10 17:00"), t)


class Calosc(Baza):
    def setUp(self):
        super().setUp()
        m = mock.patch.object(rejestr, "MODULY", ("cad", "harmonogram"))
        m.start()
        self.addCleanup(m.stop)

    def w(self, *a):
        with mock.patch("builtins.print") as p:
            kod = main.wiersz([*map(str, a), "--wynik", str(self.t / "wy")])
        return kod, " ".join(str(c.args[0]) for c in p.call_args_list)

    def q(self, *a):
        wy = []
        pytaj([str(max((self.t / "wy").iterdir())), *a], wy.append)
        return wy

    def test_obce_pliki(self):
        for dane in (b"", b"ERMHDR", b"ERMHDR;1", b"<Project/>", b'<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003"/>', b"<?xml version='1.0'?><a>http://schemas.microsoft.com/project</a>",
                     b'<x:a xmlns:x="http://schemas.microsoft.com/project"/>', b"PK\x03\x04", b'{"Project":1}', b"%PDF-1.7"):
            with self.subTest(dane):
                self.assertIsNone(silnik.rozpoznaj(self.plik(dane)))

    def test_wiersz_zapis_pytaj(self):
        p = self.plik(XER, "hala.xer")
        przed = odcisk(p)
        kod, t = self.w(p)
        self.assertEqual((kod, odcisk(p)), (0, przed), t)
        self.assertIn("Ścieżka krytyczna według pliku: 4 zadań", t)
        f = max((self.t / "wy").iterdir())
        a = openpyxl.load_workbook(f / "tabele.xlsx")["Zadania"]
        w = [dict(zip([c.value for c in a[1]], [c.value for c in r])) for r in a.iter_rows(min_row=2)]
        self.assertEqual((len(w), w[1]["Nazwa"], w[1]["Planowany start"], w[1]["Czas trwania [h]"], w[1]["Krytyczne w pliku"], w[2]["CPM: zapas [h]"]), (5, "Ławy żelbetowe", d("01-08 08:00"), 24, "tak", 8))
        h = (f / "raport.html").read_text("utf-8")
        self.assertIn("Ścieżka krytyczna policzona metodą CPM (kontrola)", h)
        self.assertIn("z 4 trafień", self.q("krytyczne")[-1])
        self.assertIn("z 5 trafień", self.q("powiazania")[-1])
        x = json.loads(self.q("zadania", "--uchwyt", "task:1003")[0])
        self.assertEqual((x["plan"]["wczesny_start"], x["plan"]["zapas_calkowity"]["godziny"]), ("2026-01-07T08:00:00", 8))
        self.assertIn("z 1 trafień", self.q("zadania", "--szukaj", "żelbetowe")[-1])
        s = json.loads(self.q("podsumowanie")[0])
        self.assertEqual((s["kontrola_cpm"]["zgodne"], s["sciezka_krytyczna_z_pliku"]["zadania"][0], s["kodowanie"]), (5, "TASK:1001", "cp1250"))

    def test_kody_wyjscia(self):
        self.assertEqual(self.w(self.plik(XML, "a.xml"))[0], 0)
        self.assertEqual(self.w(self.plik(XML[:3000], "b.xml"))[0], 1)
        with mock.patch.object(mpp, "java", return_value=None):
            kod, t = self.w(self.plik(ole("   114"), "c.mpp"))
        self.assertEqual(kod, 2)
        self.assertIn("wymaga Javy", t)
        kod, t = self.w(self.plik(XML, "d.xml"), "--kodowanie", "cp1250")
        self.assertEqual(kod, 2)
        self.assertIn("tylko dla XER", t)

    def test_urwanie_w_dowolnym_miejscu(self):
        """Żadne ucięcie nie daje nieopisanego wyjątku ani zgodnego bilansu."""
        koniec = {"xer": XER.index(b"%E"), "xml": len(XML) - 12}
        for nazwa, dane in (("xer", XER), ("xml", XML)):
            for i in range(200, koniec[nazwa], 131):
                p = self.plik(dane[:i])
                if silnik.rozpoznaj(p) is None:
                    continue
                with self.subTest(nazwa, i=i):
                    w = silnik.przetworz(p)
                    self.assertFalse(w.dane.bilans["zgodny"])
                    self.assertEqual(w.dane.bilans["bez_śladu"], 0, w.dane.bilans)

    def test_puste_harmonogramy(self):
        w = self.odczyt(b"ERMHDR\t19.12\r\n%E\r\n")
        self.assertEqual((w.dane.obiekty, w.dane.cpm["powod"]), ([], "brak zadań do policzenia"))
        w = self.odczyt(b'<Project xmlns="http://schemas.microsoft.com/project"/>')
        self.assertEqual([o.typ for o in w.dane.obiekty], ["Projekt"])
        silnik.Wynik.podsumowanie(w)

    def test_zrodla_wzorcow(self):
        """Liczba pozycji we wzorcach policzona innym sposobem niż w module."""
        self.assertEqual(sum(x.startswith("%R") for x in XER.decode("cp1250").splitlines()), 19)
        self.assertEqual(len(re.findall("</Task>", XML.decode())), 7)


if __name__ == "__main__":
    unittest.main()
