"""Indeks folderu: rozliczenie, odświeżanie, awarie procesów, wyszukiwanie. Treść plików i liczby trafień wpisane tutaj."""
import collections
import datetime
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path
from unittest import mock

import openpyxl

import test_cad_dwg
from biuro import skoroszyt
from indeks import baza, polecenie, przebieg, pracownik, wpisy
from rdzen.policz import policz
from rdzen.pytaj import pytaj
from test_biuro import p, r, wz

TU = Path(__file__).resolve().parent


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.f, self.dane = Path(t.name) / "budowa", Path(t.name) / "dane"
        self.f.mkdir()
        sr = mock.patch.dict(os.environ, {"WARSZTAT_DANE": str(self.dane)})
        sr.start()
        self.addCleanup(sr.stop)

    def plik(self, nazwa, tresc):
        x = self.f / nazwa
        x.parent.mkdir(parents=True, exist_ok=True)
        x.write_bytes(tresc if isinstance(tresc, bytes) else tresc.encode("utf-8"))
        return x

    def polecenie(self, *argi):
        wy = []
        kod = polecenie.main([str(a) for a in argi], wy.append)
        return kod, "\n".join(wy)

    def indeks(self, **k):
        return przebieg.odswiez(self.f, procesy=1, **k)

    def szukaj(self, *argi):
        kod, wy = self.polecenie("szukaj", self.f, *argi)
        w = wy.split("\n")
        return kod, [json.loads(x) for x in w if x.startswith("{")], "\n".join(x for x in w if not x.startswith("{"))

    def adresy(self, *argi):
        return [(x["plik"], x["adres"]) for x in self.szukaj(*argi)[1]]


class Przebieg(Baza):
    def test_rozliczenie_kazdego_pliku(self):
        self.plik("a.txt", "beton")
        self.plik("pod/b.docx", wz.docx(p(r("stal"))))
        self.plik("obraz.docx", wz.pelny_docx())            # ma obraz i równanie, więc częściowo
        self.plik("stary.doc", wz.ole("WordDocument"))
        self.plik("foto.jpg", b"\xff\xd8\xff\xe0abc")
        self.plik("urwany.xlsx", wz.xlsx({"A": "<sheetData/>"})[:200])
        self.plik("pusty.pdf", b"")
        self.plik("~$b.docx", b"x")
        with zipfile.ZipFile(self.f / "paczka.zip", "w") as z:
            z.writestr("rys/K-77.dwg", "x")
            z.writestr("opis.exe", "x")
        kod, wy = self.polecenie(self.f, "--procesy", "2")
        self.assertEqual(kod, 1)
        self.assertIn("Znaleziono 9 = przeczytano 2 + częściowo 1 + nieodczytane 3 + pominięte 3", wy)
        for x in ("nieznany format pliku [foto.jpg]", "zapisz jako DOCX [stary.doc]", "uszkodzony lub urwany", "plików 2, w tym dokumentów 1", "pusty plik (0 bajtów) [pusty.pdf]", "plik blokady Office"):
            self.assertIn(x, wy)
        kod, traf, opis = self.szukaj("K-77")
        self.assertEqual([(x["plik"], x["typ"], x["fragment"]) for x in traf], [("paczka.zip", "nazwa w archiwum", "rys/K-77.dwg")])
        self.assertIn("nieprzeszukane w całości: 5 z 9 plików (przeszukane tylko częściowo: 1, nieodczytane: 3, archiwa bez rozpakowania: 1)", opis)

    def test_odswiezanie(self):
        a, b, c = self.plik("a.txt", "alfa"), self.plik("b.txt", "bravo"), self.plik("c.txt", "charlie")
        self.assertEqual(self.indeks()["przebieg"]["nowe"], 3)
        w = self.indeks()
        self.assertEqual((w["przebieg"]["bez zmian"], w["przeczytane_teraz"]), (3, 0))
        a.write_text("delta!", "utf-8")
        b.unlink()
        (self.f / "pod").mkdir()
        c.rename(self.f / "pod/c.txt")
        self.plik("d.txt", "echo")
        w = self.indeks()
        self.assertEqual({k: v for k, v in w["przebieg"].items() if v}, {"nowe": 1, "zmienione": 1, "przeniesione": 1, "usunięte": 1})
        self.assertEqual(w["przeczytane_teraz"], 2)  # przeniesionego nie czyta drugi raz
        self.assertEqual((self.adresy("alfa"), self.adresy("bravo"), self.adresy("charlie"), self.adresy("delta")), ([], [], [("pod/c.txt", "w. 1")], [("a.txt", "w. 1")]))
        self.assertEqual(self.adresy("pod/c.txt"), [("pod/c.txt", "nazwa pliku")])
        self.assertEqual(len(list((w["miejsce"] / "wyniki").iterdir())), 3)
        (self.f / "d.txt").rename(self.f / "e.txt")  # inna nazwa: jest zapisana w wyniku, więc czyta od nowa
        self.assertEqual((w := self.indeks())["przeczytane_teraz"], 1)
        self.assertEqual(w["przebieg"]["przeniesione"], 1)

    def test_odcisk(self):
        a = self.plik("a.txt", "alfa")
        self.indeks()
        s = a.stat()
        os.utime(a, ns=(s.st_atime_ns, s.st_mtime_ns + 10**10))  # sam czas, ta sama treść
        self.assertEqual(self.indeks()["przeczytane_teraz"], 0)
        s = a.stat()
        a.write_text("beta", "utf-8")
        os.utime(a, ns=(s.st_atime_ns, s.st_mtime_ns))           # ta sama długość i czas, inna treść
        self.assertEqual(self.indeks()["przeczytane_teraz"], 0)
        self.assertEqual(self.indeks(sprawdz_odciski=True)["przeczytane_teraz"], 1)
        self.assertEqual(self.adresy("beta"), [("a.txt", "w. 1")])

    def test_zmiana_wersji(self):
        self.plik("a.docx", wz.docx(p(r("x1y"))))
        self.plik("a.dxf", (TU / "wzorce/example_r12.dxf").read_bytes())
        self.indeks()
        self.addCleanup(przebieg.sygnatura.cache_clear)
        przebieg.sygnatura.cache_clear()
        prawdziwy = przebieg._skrot_kodu
        with mock.patch.object(przebieg, "_skrot_kodu", lambda m: "inny" if m == "biuro" else prawdziwy(m)):
            stary = przebieg.sygnatura("cad", "DXF"), przebieg.sygnatura("biuro", "DOCX")
        przebieg.sygnatura.cache_clear()
        self.assertEqual(stary[0], przebieg.sygnatura("cad", "DXF"))        # moduł pytany wcześniej nie zależy od biura
        self.assertNotEqual(stary[1], przebieg.sygnatura("biuro", "DOCX"))
        przebieg.sygnatura.cache_clear()
        with mock.patch.object(przebieg, "WERSJA", "9.9"):
            w = self.indeks()
        self.assertEqual((w["przebieg"]["inna wersja programu"], w["przeczytane_teraz"]), (2, 2))

    def test_wyniki_dla_pytaj_i_policz(self):
        self.plik("a.xlsx", wz.xlsx({"D": '<sheetData><row r="1"><c r="A1"><v>1.1</v></c><c r="A2"><v>2.2</v></c></row></sheetData>'}))
        self.indeks()
        kod, wy = self.polecenie("stan", self.f, "--plik", "a.xlsx")
        folder = json.loads(wy.split("\n")[0])["wynik"]
        w = []
        pytaj([folder, "podsumowanie"], w.append)
        self.assertEqual(json.loads(w[0])["plik"], "a.xlsx")
        w.clear()
        policz([folder, "komorki", "--pole", "wartość"], w.append)
        self.assertEqual(json.loads(w[0])["suma"], "3.3")

    def test_baza_poza_folderem(self):
        self.plik("a.txt", "x")
        self.assertEqual(self.polecenie(self.f, "--baza", self.f / "x")[0], 2)
        self.assertFalse((self.f / "x").exists())
        kod, _ = self.polecenie(self.f, "--baza", self.dane / "inna")
        self.assertEqual((kod, len(list((self.dane / "inna/indeksy").iterdir()))), (0, 1))
        self.assertEqual(self.polecenie("szukaj", self.f, "x")[0], 2)  # w miejscu domyślnym indeksu nie ma
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": r"Q:\L"}):
            os.environ.pop("WARSZTAT_DANE")
            if sys.platform == "win32":
                self.assertEqual(baza.folder_danych(), Path(r"Q:\L\warsztat-inzyniera"))

    def test_wlasne_wyniki_i_brak_folderu(self):
        self.plik("a_odczyt_2026-12-26_101112/dane.json", "{}")
        for r in ("przedmiar", "rewizje", "zgodnosc"):
            self.plik(f"a_{r}_2026-12-26_101112/{r}.xlsx", "x")
        self.assertEqual(self.indeks()["rozliczenie"]["pominięte"], 4)
        shutil.rmtree(self.f)
        kod, wy = self.polecenie(self.f)  # np. odłączony dysk: nie wolno uznać plików za usunięte
        self.assertEqual((kod, "nie ma folderu" in wy), (2, True))
        self.assertIn("niedostępny", self.polecenie("szukaj", self.f, "dane")[1])


class Awarie(Baza):
    """Podmieniony pracownik: zawiesza się, ginie albo kończy pracę według nazwy pliku."""
    KOD = ("import os, sys, time, subprocess\nfrom indeks import pracownik\nstary = pracownik.czytaj\n"
           "def czytaj(plik, cel):\n    n = os.path.basename(plik)\n"
           "    if n.startswith('wisi'):\n        q = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], stdin=subprocess.DEVNULL)\n"
           "        open(plik + '.pid', 'w').write(str(q.pid)); time.sleep(120)\n"
           "    if n.startswith('ginie'): os._exit(7)\n    print('śmieci na wyjściu')\n    return stary(plik, cel)\n"
           "pracownik.czytaj = czytaj\npracownik.main()\n")

    def z_podmiana(self):
        prawdziwy = subprocess.Popen
        def popen(argi, *a, **k):
            return prawdziwy([sys.executable, "-X", "utf8", "-B", "-c", self.KOD] if "indeks.pracownik" in argi else argi, *a, **k)
        return mock.patch.object(przebieg.subprocess, "Popen", popen)

    def test_zawieszony_i_martwy_proces(self):
        import psutil
        for i in range(4):
            self.plik(f"ok{i}.txt", f"dobry {i}")
        self.plik("wisi.txt", "abc")
        self.plik("ginie.txt", "abc")
        with self.z_podmiana():
            w = self.indeks(limit_s=12)
        self.assertEqual((w["rozliczenie"]["przeczytano"], w["rozliczenie"]["nieodczytane"], w["zgodne"]), (4, 2, True))
        powody = {x[3]: x[1] for x in w["powody"]}
        self.assertIn("limit czasu 12 s", powody["wisi.txt"])
        self.assertIn("nagle się zakończył, kod 7", powody["ginie.txt"])
        time.sleep(1)
        self.assertFalse(psutil.pid_exists(int((self.f / "wisi.txt.pid").read_text())))  # program potomny też zamknięty
        self.assertFalse((w["miejsce"] / "tmp").exists())
        (self.f / "wisi.txt.pid").unlink()
        w = self.indeks()  # nieudane próbuje jeszcze raz, udanych nie czyta
        self.assertEqual((w["przebieg"]["ponowione"], w["przeczytane_teraz"], w["rozliczenie"]["przeczytano"]), (2, 2, 6))

    def test_przerwanie_i_wznowienie(self):
        for i in range(5):
            self.plik(f"p{i}.txt", f"tekst {i}")
        prawdziwy, ile = przebieg._zapisz, collections.Counter()

        def zapisz(*a):
            if ile["n"] == 2:
                raise KeyboardInterrupt
            ile["n"] += 1
            prawdziwy(*a)
        with mock.patch.object(przebieg, "_zapisz", zapisz):
            w = self.indeks()
        self.assertTrue(w["przerwano"])
        self.assertEqual((w["rozliczenie"]["przeczytano"], w["rozliczenie"]["oczekuje"], w["znaleziono"]), (2, 3, 5))
        kod, _, opis = self.szukaj("nieistniejące")
        self.assertEqual(kod, 1)
        self.assertIn("TO NIE JEST PEWNA ODPOWIEDŹ", opis)
        self.assertIn("nie dobiegło końca", opis)
        w = self.indeks()
        self.assertEqual((w["przeczytane_teraz"], w["rozliczenie"]["przeczytano"], w["przerwano"]), (3, 5, False))
        self.assertEqual(len(self.szukaj("tekst")[1]), 5)

    def test_smierc_programu_nie_zostawia_sierot(self):
        import psutil
        self.plik("wisi.txt", "abc")
        kod = self.KOD
        g = subprocess.Popen([sys.executable, "-X", "utf8", "-B", "-c", "import sys, subprocess, json\n"
                              "p = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', '-c', sys.argv[1]], stdin=subprocess.PIPE, encoding='utf-8')\n"
                              "p.stdin.write(json.dumps({'plik': sys.argv[2], 'cel': sys.argv[3]}) + '\\n'); p.stdin.flush(); print(p.pid, flush=True); p.wait()",
                              kod, str(self.f / "wisi.txt"), str(self.dane / "c")], stdout=subprocess.PIPE, cwd=test_cad_dwg.KOD)
        pid = int(g.stdout.readline())
        for _ in range(100):
            if (self.f / "wisi.txt.pid").is_file() and (self.f / "wisi.txt.pid").read_text():
                break
            time.sleep(0.2)
        potomny = int((self.f / "wisi.txt.pid").read_text())
        pracownicy = [psutil.Process(pid), *(x for x in psutil.Process(pid).children(recursive=True) if x.pid != potomny and potomny not in [y.pid for y in x.parents()])]
        for x in psutil.Process(g.pid).children() + [psutil.Process(g.pid)]:
            if x.pid != pid:
                x.kill()
        g.wait()
        g.stdout.close()
        _, zywe = psutil.wait_procs(pracownicy, timeout=15)
        with mock.patch("sys.stderr"):
            for x in [*zywe, *([psutil.Process(potomny)] if psutil.pid_exists(potomny) else [])]:
                for y in x.children(recursive=True) + [x]:
                    y.kill()
        self.assertEqual([x for x in zywe if x.is_running() and "sleep" not in " ".join(x.cmdline())], [])

    def test_dwa_przebiegi_naraz(self):
        self.plik("a.txt", "x")
        with przebieg.blokada(baza.miejsce(self.f)):
            kod, wy = self.polecenie(self.f)
        self.assertEqual((kod, "przez inny proces" in wy), (2, True))
        self.assertEqual(self.polecenie(self.f)[0], 0)

    def test_uszkodzona_baza(self):
        m = baza.miejsce(self.f)
        m.mkdir(parents=True)
        (m / "indeks.db").write_bytes(b"to nie jest baza" * 100)
        kod, wy = self.polecenie("szukaj", self.f, "x")
        self.assertEqual((kod, "uszkodzona" in wy), (2, True))


class Szukanie(Baza):
    def setUp(self):
        super().setUp()
        self.plik("opis.txt", "Ława żelbetowa K-12/3 z betonu C25/30\nSłup K-12/30, rzędna 112,5\nPow. 45 m² oraz Ø16\nzelbet bez ogonków\n100% _x_ \"cudzysłów\"\nbeton „architektoniczny”\n")
        self.plik("rys/tom.docx", wz.docx(p(r("Beton  ") + r("architektoniczny")) + p(r("Płyta")) + p('<w:del w:id="1" w:author="A"><w:r><w:delText>stara klasa C16/20</w:delText></w:r></w:del>')))
        self.indeks()

    def test_ogonki_i_fragmenty(self):
        self.assertEqual(self.adresy("żelbet"), [("opis.txt", "w. 1"), ("opis.txt", "w. 4")])
        self.assertEqual(self.adresy("ZELBET"), self.adresy("żelbet"))
        self.assertEqual(self.adresy("żelbet", "--dokladnie"), [("opis.txt", "w. 1")])
        self.assertEqual(self.adresy("lawa"), [("opis.txt", "w. 1")])  # ł → l
        self.assertEqual(self.adresy("elbeto"), [("opis.txt", "w. 1")])
        self.assertEqual(self.szukaj("lawa")[1][0]["fragment"], "Ława żelbetowa K-12/3 z betonu C25/30")

    def test_numery_i_krotkie(self):
        self.assertEqual(self.adresy("K-12/3"), [("opis.txt", "w. 1"), ("opis.txt", "w. 2")])
        self.assertEqual(self.adresy("K-12/3", "--cale"), [("opis.txt", "w. 1")])
        self.assertEqual(self.adresy("k–12/30"), [("opis.txt", "w. 2")])  # inna kreska
        self.assertEqual(self.adresy("m2"), [("opis.txt", "w. 3")])       # dwa znaki, m² w pliku
        self.assertEqual(self.adresy("45"), [("opis.txt", "w. 3")])
        self.assertEqual(self.adresy("z", "K-12/3"), [("opis.txt", "w. 1"), ("opis.txt", "w. 2")])  # „rzędna”
        self.assertEqual(self.adresy("%"), [("opis.txt", "w. 5")])        # znaki wzorców są zwykłymi znakami
        self.assertEqual(self.adresy('"cudz'), [("opis.txt", "w. 5")])

    def test_liczby(self):
        self.assertEqual(self.adresy("112.5"), [("opis.txt", "w. 2")])
        self.assertEqual(self.adresy("12,5"), [("opis.txt", "w. 2")])
        self.assertEqual(self.adresy("12,5", "--cale"), [])
        self.assertEqual(self.adresy("112", "--cale"), [])

    def test_slowa_i_fraza(self):
        self.assertEqual(self.adresy("beton architektoniczny"), [("opis.txt", "w. 6"), ("rys/tom.docx", "ak. 1")])
        self.assertEqual(self.adresy("--fraza", "beton architektoniczny"), [("rys/tom.docx", "ak. 1")])  # dwa odstępy w pliku
        kod, traf, opis = self.szukaj("Płyta", "architektoniczny")
        self.assertEqual((kod, traf), (0, []))
        self.assertIn("w różnych miejscach, ma 1 plików: rys/tom.docx", opis)

    def test_filtry_i_liczby(self):
        self.assertEqual(self.adresy("beton", "--plik", "RYS"), [("rys/tom.docx", "ak. 1")])
        self.assertEqual([x["typ"] for x in self.szukaj("C16/20")[1]], ["Usunięto"])
        self.assertEqual(self.adresy("beton", "--typ", "wiersz"), [("opis.txt", "w. 1"), ("opis.txt", "w. 6")])
        self.assertEqual(self.adresy("beton", "--modul", "biuro", "--od", "2"), [("rys/tom.docx", "ak. 1")])
        kod, traf, opis = self.szukaj("beton", "--limit", "1")
        self.assertIn("trafień 3 w 2 plikach; pokazano 1 z 3 (od 0); dalej: --od 1", opis)
        self.assertEqual(self.szukaj("beton", "--policz", "plik")[1], [{"plik": "opis.txt", "trafien": 2}, {"plik": "rys/tom.docx", "trafien": 1}])
        for zle in (("--modul", "cda"), ("--typ", "Akpit"), ("--plik", "brak.pdf")):
            self.assertEqual(self.szukaj("beton", *zle)[0], 2)
        kod, wy = self.polecenie("szukaj", self.f / "rys", "beton")  # podfolder korzysta z indeksu folderu wyżej
        self.assertIn("trafień 1 w 1 plikach", wy)

    def test_nie_znaleziono(self):
        kod, _, opis = self.szukaj("asfalt")
        self.assertEqual(kod, 0)
        self.assertIn("nie znaleziono; przeszukano w całości wszystkie pliki", opis)
        self.plik("nowy.txt", "asfalt")
        kod, _, opis = self.szukaj("asfalt")
        self.assertEqual(kod, 1)
        self.assertIn("nowe 1, zmienione 0, usunięte 0", opis)
        self.assertNotIn("nie znaleziono", opis)
        (self.f / "nowy.txt").unlink()
        self.plik("skan.jpg", b"\xff\xd8")
        self.indeks()
        kod, _, opis = self.szukaj("asfalt")
        self.assertEqual(kod, 1)
        self.assertIn("TO NIE JEST PEWNA ODPOWIEDŹ", opis)
        self.assertIn("skan.jpg", opis)

    def test_komorka_w_duzym_arkuszu(self):
        """W układzie wierszami adres trafienia nadal wskazuje komórkę, a fraza nie łączy dwóch komórek."""
        self.plik("d.xlsx", wz.xlsx({"Zest": '<sheetData><row r="7"><c r="B7" t="inlineStr"><is><t>pręt fi 12</t></is></c><c r="C7" t="inlineStr"><is><t>stal B500SP</t></is></c></row></sheetData>'}))
        with mock.patch.object(skoroszyt, "LIMIT_KOMOREK", 1):  # w tym procesie, bez pracownika
            w = pracownik.czytaj(self.f / "d.xlsx", self.dane / "c")
        x = [json.loads(t) for t in (self.dane / "c/wpisy.jsonl").read_text("utf-8").split("\n") if t]
        wiersz = next(t for t in x if t[2] == "Wiersz")
        self.assertEqual((w["stan"], wiersz[0], wiersz[1].split(wpisy.CZESC), wiersz[6].split(wpisy.CZESC)), ("przeczytano", "Zest!7", ["Zest!B7", "Zest!C7"], ["pręt fi 12", "stal B500SP"]))
        self.indeks()
        m = baza.miejsce(self.f)
        b = sqlite3.connect(m / "indeks.db")
        nr = b.execute("SELECT id FROM pliki WHERE sciezka='d.xlsx'").fetchone()[0]
        b.isolation_level = None
        baza.wyczysc(b, nr)
        baza.dopisz(b, nr, x)
        b.close()
        self.assertEqual(self.adresy("B500"), [("d.xlsx", "Zest!C7")])
        self.assertEqual(self.adresy("pret", "stal"), [("d.xlsx", "Zest!B7, Zest!C7")])
        self.assertEqual(self.adresy("--fraza", "12 stal"), [])


    def test_caly_wiersz_w_duzym_arkuszu(self):
        """Formuły, PRAWDA/FAŁSZ i wszystkie pasujące komórki, a przy --cale adres tej właściwej."""
        c = "".join(f'<c r="{k}7"{" t=\"b\"" if k == "D" else ""}><v>{v}</v></c>' for k, v in (("A", 112), ("B", 12), ("C", 12), ("D", 1)))
        c += '<c r="E7"><f>SUMIF(Magazyn!A1,1)</f><v>5</v></c>'
        pl = self.plik("d.xlsx", wz.xlsx({"Z": f'<sheetData><row r="7">{c}</row></sheetData>'}))
        with mock.patch.object(skoroszyt, "LIMIT_KOMOREK", 1):
            pracownik.czytaj(pl, self.dane / "c")
        self.indeks()
        b = baza.otworz(baza.miejsce(self.f))
        nr = b.execute("SELECT id FROM pliki WHERE sciezka='d.xlsx'").fetchone()[0]
        baza.wyczysc(b, nr)
        baza.dopisz(b, nr, [json.loads(t) for t in (self.dane / "c/wpisy.jsonl").read_text("utf-8").split("\n") if t])
        b.close()
        self.assertEqual(self.adresy("SUMIF"), [("d.xlsx", "Z!E7")])
        self.assertEqual(self.adresy("prawda"), [("d.xlsx", "Z!D7")])
        x = self.szukaj("12", "--cale", "--plik", "d.xlsx", "--typ", "wiersz")[1]
        self.assertEqual([(t["adres"], t["miejsc_w_trafieniu"]) for t in x], [("Z!B7, Z!C7", 2)])

    def test_ligatury_srednica_daty_i_liczby(self):
        self.plik("l.txt", "proﬁl ⌀20 z dnia 2026-02-01\nodbiór 3.02.2026\n")
        self.indeks()
        for q, nr in (("profil", 1), ("Ø20", 1), ("1.02.2026", 1), ("01.02.2026", 1), ("2026-02-03", None)):
            self.assertEqual(self.adresy(q), [("l.txt", f"w. {nr}")] if nr else [], q)
        self.assertIn("12,50 zł to 12.5", self.szukaj("777,50")[2])

    def test_tresc_sprzed_zmian(self):
        a = 'w:author="A"'
        self.plik("z.docx", wz.docx(p(r("Termin: ") + f'<w:del w:id="1" {a}><w:r><w:delText>14</w:delText></w:r></w:del><w:ins w:id="2" {a}>{r("21")}</w:ins>' + r(" dni od odbioru"))))
        self.indeks()
        for q in ("Termin: 14 dni", "Termin: 21 dni"):
            self.assertEqual(self.adresy("--fraza", q), [("z.docx", "ak. 1")])
        self.assertEqual(self.adresy("--fraza", "1421"), [])

    def test_filtr_typu_obejmuje_kazdy_zapis(self):
        b = baza.otworz(baza.miejsce(self.f))
        nr = b.execute("SELECT id FROM pliki WHERE sciezka='opis.txt'").fetchone()[0]
        baza.wyczysc(b, nr)
        baza.dopisz(b, nr, [(f"x{i}", None, t, "", "", 0, "tynk", "tynk") for i, t in enumerate(("Pozycja", "pozycja"))])
        b.close()
        self.assertEqual(len(self.adresy("tynk", "--typ", "POZYCJA")), 2)


class Uczciwosc(Baza):
    """Zachowania, których zepsucia nie wykrywał żaden test."""
    def test_lacze_do_folderu_jest_zgloszone(self):
        obcy = self.f.parent / "obcy"
        obcy.mkdir()
        (obcy / "x.txt").write_text("ukryta treść", "utf-8")
        self.plik("a.txt", "a")
        if sys.platform == "win32":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(self.f / "lacze"), str(obcy)], capture_output=True, check=True)
        else:
            os.symlink(obcy, self.f / "lacze")
        kod, wy = self.polecenie(self.f)
        self.assertEqual((kod, "1 folderów lub łączy nie sprawdzono" in wy and "lacze (łącze" in wy, "Znaleziono 1 =" in wy), (1, True, True))
        kod, _, opis = self.szukaj("ukryta")  # wszystkie pliki przeczytane, a mimo to odpowiedź nie jest pewna
        self.assertEqual((kod, "TO NIE JEST PEWNA ODPOWIEDŹ" in opis), (1, True))

    def test_stara_tresc_zmienionego_pliku_nie_wraca(self):
        a = self.plik("a.txt", "stara")
        self.indeks()
        a.write_text("nowa treść", "utf-8")
        with mock.patch.object(przebieg, "_zapisz", side_effect=KeyboardInterrupt):
            self.assertTrue(self.indeks()["przerwano"])
        self.assertEqual(self.adresy("stara"), [])

    def test_niepewne_i_niezgodny_bilans(self):
        self.plik("cp.txt", "Świetlica żółta".encode("cp1250"))
        self.plik("luka.docx", wz.docx(p(r("abc")), {"word/header9.xml": f"<w:hdr {wz.W}>{p(r('niepowiązany'))}</w:hdr>"}))
        w = self.indeks()
        self.assertEqual((w["rozliczenie"]["przeczytano"], w["rozliczenie"]["częściowo"]), (1, 1))
        self.assertIn("Z miejscami niepewnymi (treść jest w indeksie, ale wymaga sprawdzenia): 1 plików, np. cp.txt", self.polecenie("stan", self.f)[1])
        with mock.patch.object(pracownik, "_archiwum", lambda x: None), mock.patch("rdzen.rejestr.odczytaj", lambda x: self._bez_wpisow()):
            self.assertEqual(pracownik.czytaj(self.f / "luka.docx", self.dane / "c")["stan"], "częściowo")

    def _bez_wpisow(self):
        """Wynik z niezgodnym bilansem, w którym zabrakło wpisu o braku."""
        from biuro import silnik
        w = silnik.przetworz(self.f / "luka.docx")
        w.dane.problemy.clear()
        return w

    def test_zablokowany_plik_jest_ponawiany(self):
        self.plik("a.txt", "x")
        z = {"stan": "nieodczytane", "powod": "PermissionError", "sha256": ""}
        prawdziwy = przebieg._zapisz
        with mock.patch.object(przebieg, "_zapisz", lambda b, zad, w: prawdziwy(b, zad, dict(z))):
            self.assertEqual(self.indeks()["rozliczenie"]["nieodczytane"], 1)
        w = self.indeks()
        self.assertEqual((w["przebieg"]["ponowione"], w["rozliczenie"]["przeczytano"]), (1, 1))

    def test_przeniesiony_rysunek_czytany_od_nowa(self):
        a = self.plik("a.dxf", (TU / "wzorce/example_r12.dxf").read_bytes())
        self.indeks()
        (self.f / "pod").mkdir()
        a.rename(self.f / "pod/a.dxf")
        w = self.indeks()
        self.assertEqual((w["przebieg"]["przeniesione"], w["przeczytane_teraz"]), (1, 1))

    def test_nie_zdazono_sprawdzic_folderu(self):
        self.plik("a.txt", "x")
        self.indeks()
        with mock.patch.object(przebieg, "spisz", lambda *a: ({}, [], False)):
            kod, _, opis = self.szukaj("brakujące")
        self.assertEqual((kod, "nie sprawdzono, czy indeks jest aktualny" in opis, "usunięte" in opis), (1, True, False))


class Dokumenty(Baza):
    def test_pptx_i_odt_to_nie_archiwa(self):
        for n, t in (("a.pptx", {"[Content_Types].xml": "<Types/>", "ppt/slides/slide1.xml": "x"}), ("a.odt", {"mimetype": "application/vnd.oasis.opendocument.text", "content.xml": "x"})):
            self.plik(n, wz.spakuj(t))
        w = self.indeks()
        self.assertEqual((w["rozliczenie"]["nieodczytane"], w["rozliczenie"]["pominięte"]), (2, 0))
        self.assertTrue(all("Zapisz go jako" in x[1] for x in w["powody"]))
        self.assertEqual(self.adresy("slide1"), [])

    def test_punkty_w_pliku_tekstowym(self):
        """Plik przejęty przez geo: komentarz i współrzędne nadal da się znaleźć, każdy wiersz raz."""
        self.plik("bez.txt", "# osnowa krzemieniowa\nP1 5801234.56 7501234.12 101.25\nP2 5801244.56 7501244.12 102.25\nP3 5801254.56 7501254.12 103.25\n")
        self.plik("z.csv", "# reper bazaltowy\nnr;n;e;h\nP7;5801234.56;7501234.12;101.25\nP8;5801244.56;7501244.12;102.25\n")
        w = self.indeks()
        self.assertEqual((w["rozliczenie"]["przeczytano"] + w["rozliczenie"]["częściowo"], w["rozliczenie"]["nieodczytane"]), (2, 0))
        self.assertIn("tylko jako zwykły tekst", " ".join(x[1] for x in w["powody"]))
        self.assertEqual((self.adresy("krzemieniowa"), self.adresy("bazaltowy")), ([("bez.txt", "w. 1")], [("z.csv", "w. 1")]))
        self.assertEqual(self.adresy("5801234,56"), [("bez.txt", "w. 2"), ("z.csv", "w. 3")])
        self.assertEqual(self.szukaj("P7", "--modul", "geo")[1][0]["adres"], "w. 3")

    def test_folder_bez_dostepu_to_nie_usuniecie(self):
        self.plik("zakaz/a.txt", "x")
        self.plik("b.txt", "y")
        self.indeks()
        prawdziwy = przebieg.spisz
        with mock.patch.object(przebieg, "spisz", lambda f, *a: ({k: v for k, v in prawdziwy(f)[0].items() if k == "b.txt"}, [("zakaz", "brak praw")], True)):
            w = self.indeks()
        self.assertEqual((w["przebieg"]["usunięte"], w["przebieg"]["w folderze bez dostępu"]), (0, 1))
        with mock.patch.object(przebieg, "spisz", lambda f, *a: ({}, [(".", "brak praw")], True)):
            kod, wy = self.polecenie(self.f)
        self.assertEqual((kod, "indeksu nie zmieniono" in wy, self.adresy("y")), (2, True, [("b.txt", "w. 1")]))


class InneModuly(Baza):
    def test_pola_wlasne_modulow(self):
        """Materiał i kod KNR są w IFC poza właściwościami, a daty zadań w planie harmonogramu."""
        for n in ("wzorce_bim/dom_ifc4.ifc", "wzorce_harmonogram/budowa.xer"):
            shutil.copy(TU / n, self.f)
        self.indeks()
        self.assertIn(("dom_ifc4.ifc", "0WzorzecBIM00000000009"), self.adresy("Beton C25/30"))
        self.assertIn("dom_ifc4.ifc", [x[0] for x in self.adresy("2-02")])
        self.assertIn("budowa.xer", [x[0] for x in self.adresy("14.01.2026")])

    def test_tresc_modulow(self):
        for n in ("wzorce_bim/dom_ifc4.ifc", "wzorce_harmonogram/garaz.xml", "wzorce_kosztorys/przyklad.ath", "wzorce/example_2000.dxf"):
            shutil.copy(TU / n, self.f)
        w = self.indeks()
        self.assertEqual(w["rozliczenie"]["nieodczytane"], 0)
        self.assertIn(("dom_ifc4.ifc", "0WzorzecBIM00000000009"), self.adresy("Ściana S1"))
        self.assertIn("dom_ifc4.ifc", [x[0] for x in self.adresy("Pset_WallCommon.IsExternal")])  # nazwy cech IFC
        self.assertIn("garaz.xml", [x[0] for x in self.adresy("brygada zelbetowa", "--modul", "harmonogram")])
        self.assertIn("przyklad.ath", [x[0] for x in self.adresy("zolwinie")])
        self.assertIn("example_2000.dxf", [x[0] for x in self.adresy("valoro de la teksto")])
        self.assertIn("example_2000.dxf", [x[0] for x in self.adresy("tavolo 3", "--typ", "lista warstwy")])


class Postac(unittest.TestCase):
    def test_daty_i_kwoty_nie_znikaja(self):
        self.assertEqual(list(wpisy._wartosci({"a": datetime.date(2026, 1, 14), "b": [Decimal("30.38")], "c": True}, True)), ["2026-01-14", "30.38"])

    def test_jeden_znak_za_jeden(self):
        for t in ("Żółć ŁÓDŹ ½ ﬁ İ ß m² µ Ø „x” – ×", "".join(map(chr, range(32, 0x3000)))):
            t = wpisy.czysty(t)
            self.assertEqual(len(wpisy.bez_ogonkow(t)), len(t))
            self.assertEqual(len(wpisy.male(t)), len(t))
        self.assertEqual(wpisy.bez_ogonkow("Żółć m² 2×3 „a”"), 'zolc m2 2x3 "a"')


if __name__ == "__main__":
    unittest.main()
