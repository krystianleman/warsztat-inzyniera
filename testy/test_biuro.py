"""Moduł biuro: DOCX, XLSX, tekst, stare formaty. Oczekiwania z treści wpisanej we wzorce_biuro/wzorce.py i z rachunku ręcznego."""
import datetime
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import docx
import openpyxl

import test_cad_dwg  # noqa: F401 – ustawia ścieżkę do kodu
import indeks  # noqa: F401 – dopisuje moduł do rejestru, gdy go tam jeszcze nie ma
from biuro import silnik, skoroszyt, tekst
from rdzen import rejestr
from rdzen.narzedzia import BladCzytnika, odcisk
from rdzen.policz import policz
from rdzen.pytaj import pytaj
from rdzen.zapis import zapisz

_s = importlib.util.spec_from_file_location("wzorce_biuro", Path(__file__).resolve().parent / "wzorce_biuro" / "wzorce.py")
wz = importlib.util.module_from_spec(_s)
_s.loader.exec_module(wz)
p, r = wz.p, wz.r


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)

    def plik(self, b, nazwa="a.dat"):
        (self.t / nazwa).write_bytes(b)
        return self.t / nazwa

    def czytaj(self, b, nazwa="a.dat"):
        w = silnik.przetworz(self.plik(b, nazwa))
        return w, {o.uchwyt: o for o in w.dane.obiekty}

    def powody(self, w, kat=None):
        return " | ".join(x.powod for x in w.dane.problemy if kat in (None, x.kategoria))


class Docx(Baza):
    def setUp(self):
        super().setUp()
        self.w, self.o = self.czytaj(wz.pelny_docx())

    def test_akapity_i_naglowki(self):
        o = self.o
        self.assertEqual((o["ak. 1"].typ, o["ak. 1"].warstwa, o["ak. 1"].tekst, o["ak. 1"].wlasciwosci["poziom"]), ("Nagłówek", "Rozdział", "Zakres robót", 1))
        self.assertEqual((o["ak. 2"].typ, o["ak. 2"].tekst, o["ak. 2"].wlasciwosci["rozdział"]), ("Akapit", "Beton C25/30\twg[przypis 2]", "Zakres robót"))
        self.assertNotIn("ak. 3", o)  # pusty: policzony, ale niewypisany
        self.assertEqual(o["ak. 10"].wlasciwosci["poziom listy"], 2)
        self.assertIn("numer", self.powody(self.w, "ostrzeżenie"))

    def test_tabela(self):
        o = self.o
        self.assertEqual(o["tab. 1"].geometria, {"wierszy": 3, "kolumn": 3})
        self.assertEqual({k: v.tekst for k, v in o.items() if k.startswith("tab. 1!")},
                         {"tab. 1!A1": "Nagłówek tabeli", "tab. 1!C1": "Ilość", "tab. 1!A2": "Ława", "tab. 1!B2": "oś A\noś B", "tab. 1!C2": "12,5", "tab. 1!C3": "7"})
        self.assertEqual((o["tab. 1!A1"].wlasciwosci["scalenie"], o["tab. 1!A2"].wlasciwosci["scalenie"]), ("A1:B1", "A2:A3"))

    def test_sledzone_zmiany(self):
        o = self.o
        self.assertEqual(o["ak. 4"].tekst, "Termin: 21 dni od odbioru")
        self.assertEqual(o["ak. 4"].tekst_surowy, "Termin: [-14 dni-][+21+][+ dni+] od odbioru")
        self.assertIn("[-", o["ak. 4"].wlasciwosci["NIEZATWIERDZONA ZMIANA"])
        self.assertTrue(any("niezatwierdzone zmiany" in x for x in self.w.wnioski()))
        z = [o["ak. 4/zmiana 1"], o["ak. 4/zmiana 2"]]
        self.assertEqual([(x.typ, x.tekst, x.wlasciwosci["autor"], x.wlasciwosci["data"]) for x in z],
                         [("Usunięto", "14 dni", "Jan Żak", "2026-03-02T10:00:00Z"), ("Wstawiono", "21 dni", "Jan Żak", "2026-03-02T10:00:00Z")])
        self.assertIn("niezatwierdzone zmiany (usunięto: 1, wstawiono: 1)", self.powody(self.w))

    def test_ramka_przypis_komentarz_strona(self):
        o = self.o
        self.assertEqual([k for k, v in o.items() if v.tekst == "Uwaga w ramce"], ["ak. 5/pole tekstowe 1/ak. 1"])  # raz, mimo zapisu zapasowego
        self.assertEqual((o["przypis 2"].typ, o["przypis 2"].tekst), ("Przypis", "PN-EN 206"))
        k = o["komentarz 0"]
        self.assertEqual((k.tekst, k.rodzic, k.wlasciwosci["autor"]), ("Sprawdzić", "ak. 6", "Anna Kos"))
        self.assertEqual((o["header1/ak. 1"].tekst, o["header1/ak. 1"].miejsce), ("Budowa Żółwin", "nagłówek strony (sekcja 1: wszystkie strony)"))
        self.assertEqual((o["footer1/ak. 1"].tekst, o["footer1/ak. 1"].miejsce), ("Strona tytułowa", "stopka strony (sekcja 1: pierwsza strona)"))

    def test_miejsca_niepewne(self):
        o = self.o
        self.assertEqual(o["ak. 6"].wlasciwosci["niewidoczny"], "część tekstu ukryta: tajny")
        self.assertEqual((o["ak. 7/obraz 1"].status, o["ak. 7/obraz 1"].wlasciwosci), ("częściowy", {"plik": "word/media/image1.png", "opis": "Skan protokołu"}))
        self.assertEqual((o["ak. 8"].tekst, o["ak. 8"].status), ("[równanie: a b]", "częściowy"))
        self.assertEqual((o["ak. 9"].tekst, o["ak. 9"].status), ("[symbol Wingdings F0FE] tak", "niepewny"))

    def test_bilans(self):
        b = self.w.dane.bilans
        # Akapity: 10 w treści, 9 w tabeli (2 + 4 + 3), ramka, nagłówek, stopka, 2 przypisy, komentarz
        self.assertEqual(b["akapity"], {"w_źródle": 25, "w_wyniku": 25})
        self.assertEqual(b["znaki"]["w_źródle"], b["znaki"]["w_wyniku"])
        self.assertTrue(b["zgodny"])

    def test_zgubiona_czesc_psuje_bilans(self):
        c = wz.docx(p(r("abc")), {"word/header9.xml": f"<w:hdr {wz.W}>{p(r('niepowiązany'))}</w:hdr>"})
        w, _ = self.czytaj(c)
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertEqual(w.dane.bilans["znaki"], {"w_źródle": 15, "w_wyniku": 3})

    def test_plik_z_python_docx(self):
        d = docx.Document()
        d.add_heading("Protokół", 1)
        d.add_paragraph("Odebrano roboty.")
        t = d.add_table(2, 2)
        t.cell(1, 1).text = "komórka"
        d.save(self.t / "b.docx")
        w = rejestr.odczytaj(self.t / "b.docx")
        o = {x.uchwyt: x for x in w.dane.obiekty}
        for i, a in enumerate(docx.Document(self.t / "b.docx").paragraphs, 1):  # ta sama numeracja co w python-docx
            self.assertEqual(o[f"ak. {i}"].tekst, a.text)
        self.assertEqual((o["ak. 1"].typ, o["tab. 1!B2"].tekst, w.dane.bilans["zgodny"]), ("Nagłówek", "komórka", True))

    def test_formularz(self):
        ff = '<w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:checkBox><w:default w:val="0"/>{}</w:checkBox></w:ffData></w:fldChar></w:r><w:r><w:instrText> FORMCHECKBOX </w:instrText></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
        w, o = self.czytaj(wz.docx(p(ff.format("<w:checked/>") + r(" tak")) + p(ff.format("") + r(" nie"))
                                   + p(f"<w:sdt><w:sdtPr><w:showingPlcHdr/></w:sdtPr><w:sdtContent>{r('Wpisz datę')}</w:sdtContent></w:sdt>")))
        self.assertEqual((o["ak. 1"].tekst, o["ak. 2"].tekst, o["ak. 1"].wlasciwosci["pola"]), ("[x] tak", "[ ] nie", ["FORMCHECKBOX"]))
        self.assertEqual(o["ak. 3"].status, "niepewny")
        self.assertIn("niewypełnione pole", self.powody(w))

    def test_usuniete_we_wstawionym(self):
        a = 'w:author="A"'
        _, o = self.czytaj(wz.docx(p(r("x") + f'<w:ins w:id="1" {a}>{r("nowe")}<w:del w:id="2" {a}><w:r><w:delText>skreślone</w:delText></w:r></w:del></w:ins>')))
        self.assertEqual((o["ak. 1"].tekst, o["ak. 1"].tekst_surowy), ("xnowe", "x[+nowe+][-skreślone-]"))


class DocxUbytki(Baza):
    def test_tekst_w_rysunku_kontrolka_i_dokument_podrzedny(self):
        rys = "<w:r><w:drawing><a:graphic><a:sp><a:txBody><a:p><a:r><a:t>opis </a:t></a:r><a:r><a:t>osi</a:t></a:r></a:p></a:txBody></a:sp></a:graphic></w:drawing></w:r>"
        w, o = self.czytaj(wz.docx(p(rys) + p('<w:r><w:object><w:control w:name="Pole1"/></w:object></w:r>') + p('<w:subDoc r:id="sub"/>'), rel=[("sub", "subDocument", "rozdzial2.docx")]))
        self.assertEqual(o["ak. 1"].tekst, "[tekst rysunku: opis osi]")
        self.assertEqual({(x.typ, x.status) for x in o.values() if x.uchwyt != "ak. 1"}, {("Kontrolka formularza", "częściowy"), ("Dokument podrzędny", "częściowy")})
        self.assertIn("word/rozdzial2.docx", [x.wlasciwosci.get("plik") for x in o.values()])


    def test_przeniesienie_i_zmiany_wygladu(self):
        a = 'w:author="A"'
        w, o = self.czytaj(wz.docx(p(r("x") + f'<w:moveFrom w:id="1" {a}>{r("stąd")}</w:moveFrom><w:moveTo w:id="2" {a}>{r("tutaj")}</w:moveTo>', f'<w:pPrChange w:id="3" {a}><w:pPr/></w:pPrChange>')))
        self.assertEqual((o["ak. 1"].tekst, o["ak. 1"].tekst_surowy), ("xtutaj", "x[-stąd-][+tutaj+]"))
        self.assertEqual([x.ile for x in w.dane.problemy if "samego wyglądu" in x.powod], [1])


class Uszkodzone(Baza):
    def test_formula_poza_arkuszem_nie_zabiera_pliku(self):
        """Wzór w C3 patrzy 2 wiersze wyżej (A1); przesunięty do C2 wskazywałby nieistniejący wiersz 0."""
        w, o = self.czytaj(wz.xlsx({"A": '<sheetData><row r="3"><c r="C3"><f t="shared" ref="C2:C3" si="0">A1+1</f><v>3</v></c></row>'
                                         '<row r="2"><c r="B2"><v>8</v></c><c r="C2"><f t="shared" si="0"/><v>4</v></c></row></sheetData>'}))
        self.assertEqual({k: (v.wlasciwosci["wartość"], v.wlasciwosci.get("formuła"), v.status) for k, v in o.items() if k != "A"},
                         {"A!C3": (3, "=A1+1", "odczytany"), "A!B2": (8, None, "odczytany"), "A!C2": (4, "jak C3", "częściowy")})
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_urwany_i_zepsuty(self):
        b = wz.pelny_docx()
        with self.assertRaisesRegex(BladCzytnika, "uszkodzony lub urwany"):
            rejestr.odczytaj(self.plik(b[:len(b) // 2]))
        with self.assertRaisesRegex(BladCzytnika, "document.xml jest uszkodzona"):
            self.czytaj(wz.docx("<w:p><w:r>"))

    def test_uszkodzona_stopka_nie_ginie(self):
        w, o = self.czytaj(wz.docx(p(r("abc")), {"word/footer1.xml": "<w:ftr"}, [("f", "footer", "footer1.xml")]))
        self.assertEqual(o["ak. 1"].tekst, "abc")
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertIn("footer1.xml jest uszkodzona", self.powody(w, "nieodczytany"))

    def test_arkusz_urwany_w_srodku(self):
        c = wz.xlsx({"A": '<sheetData><row r="1"><c r="A1"><v>1</v></c></row><row r="2"><c r="A2"><v>2</v>'}, surowe=True)
        c["xl/worksheets/sheet1.xml"] = c["xl/worksheets/sheet1.xml"].removesuffix("</worksheet>")
        w, o = self.czytaj(wz.spakuj(c))
        self.assertEqual(o["A!A1"].tekst, "1")
        self.assertFalse(w.dane.bilans["zgodny"])
        self.assertEqual(w.dane.bilans["niepełny_plik"], "uszkodzony arkusz A")

    def test_zla_komorka_nie_zabiera_reszty(self):
        w, o = self.czytaj(wz.xlsx({"A": '<sheetData><row r="1"><c r="A1" t="s"><v>5</v></c><c r="B1" t="s"><v>x</v></c><c r="C1" s="5"><v>46023</v></c><c r="D1"><v>abc</v></c><c r="E1"><v>3</v></c></row></sheetData>'}))
        self.assertEqual([o[f"A!{k}1"].status for k in "ABCDE"], ["częściowy", "częściowy", "niepewny", "niepewny", "odczytany"])  # C: format 55 bywa datą
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_stare_formaty(self):
        for b, co, jak in ((wz.ole("WordDocument"), "DOC", "zapisz jako DOCX"), (wz.ole("Workbook"), "XLS", "zapisz jako XLSX"), (wz.ole("Book"), "XLS", "zapisz jako XLSX"),
                           (wz.ole("EncryptedPackage"), "hasłem", "bez hasła"), (b"{\\rtf1 abc}", "RTF", "zapisz jako DOCX")):
            with self.assertRaisesRegex(BladCzytnika, f"{co}.*{jak}"):
                rejestr.odczytaj(self.plik(b))
        self.assertIsNone(silnik.rozpoznaj(self.plik(wz.ole("Inny"))))


class Xlsx(Baza):
    ARK = ('<cols><col min="4" max="4" hidden="1" width="9"/></cols><sheetData>'
           '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>żółty</t></is></c></row>'
           '<row r="2"><c r="A2" s="2"><v>1234.5</v></c><c r="B2" s="1"><v>46023</v></c><c r="C2" s="2"><f>A2*2</f><v>2469</v></c><c r="D2"><v>7</v></c></row>'
           '<row r="3" hidden="1"><c r="A3" t="b"><v>1</v></c><c r="B3" t="e"><f>1/0</f><v>#DIV/0!</v></c><c r="C3"><f t="shared" ref="C3:C4" si="0">A2+$A$1</f><v>3</v></c></row>'
           '<row r="4"><c r="A4" s="3"><v>1.5</v></c><c r="B4" s="4"><v>0.25</v></c><c r="C4"><f t="shared" si="0"/><v>4</v></c><c r="E4"><f>SUM(A1:A2)</f></c></row>'
           '<row r="6"><c r="A6" t="str"><f>""</f><v></v></c><c r="B6"><v>5</v></c></row></sheetData><mergeCells><mergeCell ref="A6:B6"/></mergeCells>')

    def skoroszyt(self):
        return wz.xlsx({"Dane": self.ARK, "Tajny": '<sheetData><row><c><v>9</v></c><c><v>8</v></c></row></sheetData>'}, ["<r><t>Lp</t></r><r><t>. poz</t></r><rPh><t>X</t></rPh>"], stany=("", "hidden"))

    def test_komorki(self):
        w, o = self.czytaj(self.skoroszyt())
        wart = {k: (v.typ, v.wlasciwosci["wartość"]) for k, v in o.items() if "wartość" in v.wlasciwosci}
        # 46023 = 2026-01-01, bo 45658 = 2025-01-01, a rok 2025 ma 365 dni
        self.assertEqual(wart, {
            "Dane!A1": ("Tekst", "Lp. poz"), "Dane!B1": ("Tekst", "żółty"), "Dane!A2": ("Liczba", 1234.5), "Dane!B2": ("Data", "2026-01-01"), "Dane!C2": ("Liczba", 2469), "Dane!D2": ("Liczba", 7),
            "Dane!A3": ("Logiczna", True), "Dane!B3": ("Błąd", "#DIV/0!"), "Dane!C3": ("Liczba", 3), "Dane!A4": ("Czas trwania", "36:00:00"), "Dane!B4": ("Godzina", "06:00:00"), "Dane!C4": ("Liczba", 4),
            "Dane!E4": ("Formuła bez wartości", None), "Dane!A6": ("Tekst", ""), "Dane!B6": ("Liczba", 5), "Tajny!A1": ("Liczba", 9), "Tajny!B1": ("Liczba", 8)})
        self.assertEqual((o["Dane!C2"].wlasciwosci["formuła"], o["Dane!C4"].wlasciwosci["formuła"], o["Dane!B2"].wlasciwosci["liczba"]), ("=A2*2", "=A3+$A$1", 46023))
        self.assertEqual(o["Dane!A2"].wlasciwosci["format"], '#,##0.00\\ "zł"')
        self.assertEqual(w.dane.bilans["komórki"], {"w_źródle": 17, "w_wyniku": 17})

    def test_braki_i_ukryte(self):
        w, o = self.czytaj(self.skoroszyt())
        self.assertEqual({k: v.wlasciwosci["niewidoczny"] for k, v in o.items() if "niewidoczny" in v.wlasciwosci},
                         {"Dane!D2": "ukryta kolumna", "Dane!A3": "ukryty wiersz", "Dane!B3": "ukryty wiersz", "Dane!C3": "ukryty wiersz",
                          "Tajny": "arkusz ukryty", "Tajny!A1": "ukryty arkusz", "Tajny!B1": "ukryty arkusz"})
        self.assertEqual((o["Dane!E4"].status, o["Dane!B6"].status, o["Dane!A6"].wlasciwosci["scalenie"]), ("częściowy", "niepewny", "A6:B6"))
        t = self.powody(w)
        for x in ("bez zapisanej wartości", "przykryta scaleniem", "Dane!B3 #DIV/0!", "arkusz ukryty", "ukryte wiersze: 3; ukryte kolumny: D"):
            self.assertIn(x, t)

    def test_uklad_wierszami_dla_duzego(self):
        with mock.patch.object(skoroszyt, "LIMIT_KOMOREK", 5):
            w, o = self.czytaj(self.skoroszyt())
        x = o["Dane!2"]
        self.assertEqual((x.typ, x.tekst, x.wlasciwosci["komórki"]), ("Wiersz", "1234.5 | 2026-01-01 | 2469 | 7", {"A": 1234.5, "B": "2026-01-01", "C": 2469, "D": 7}))
        self.assertEqual((x.wlasciwosci["formuły"], x.wlasciwosci["liczby"], o["Dane!4"].wlasciwosci["formuły"]["C"]), ({"C": "=A2*2"}, {"B": 46023}, "jak C3"))
        self.assertEqual(o["Dane"].wlasciwosci["format_kolumny"], {"C": '#,##0.00\\ "zł"'})  # A i B zaczynają się od tekstu
        self.assertEqual(x.wlasciwosci["formaty"], {"A": '#,##0.00\\ "zł"', "B": "yyyy\\-mm\\-dd"})
        self.assertIn("Dane!E4", self.powody(w, "częściowy"))
        self.assertTrue(w.dane.bilans["zgodny"])

    def test_formula_tablicowa_na_wiele_komorek(self):
        w, o = self.czytaj(wz.xlsx({"A": '<sheetData><row r="1"><c r="B1"><f t="array" ref="B1:B2">A1:A2*2</f><v>4</v></c></row><row r="2"><c r="B2"><v>0</v></c><c r="C2"><v>5</v></c></row><row r="3"><c r="B3"><v>6</v></c></row></sheetData>'}, wb='<calcPr fullCalcOnLoad="1"/>'))
        self.assertEqual({k: (v.wlasciwosci.get("formuła"), v.status) for k, v in o.items() if k != "A"},
                         {"A!B1": ("{=A1:A2*2}", "niepewny"), "A!B2": ("jak B1", "niepewny"), "A!C2": (None, "odczytany"), "A!B3": (None, "odczytany")})

    def test_ukryta_kolumna_policzona(self):
        w, _ = self.czytaj(self.skoroszyt())
        self.assertEqual([x.ile for x in w.dane.problemy if x.powod.startswith("komórki z treścią w ukrytych")], [4])  # D2 oraz A3, B3, C3

    def test_watek_pole_tekstowe_wykres_i_inny_plik(self):
        d = 'xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        od = "<xdr:from><xdr:col>2</xdr:col><xdr:row>4</xdr:row></xdr:from>"
        w, o = self.czytaj(wz.xlsx({"A": '<sheetData><row r="1"><c r="A1"><f>[1]X!A1</f><v>1</v></c></row></sheetData><drawing r:id="d"/>'}, rel=[("z", "externalLink", "externalLinks/externalLink1.xml")], inne={
            "xl/worksheets/_rels/sheet1.xml.rels": wz.powiazania([("d", "drawing", "../drawings/drawing1.xml"), ("t", "threadedComment", "../threadedComments/t1.xml")]),
            "xl/drawings/drawing1.xml": f'<xdr:wsDr {d}><xdr:twoCellAnchor>{od}<xdr:sp><xdr:txBody><a:p><a:r><a:t>Legenda</a:t></a:r></a:p></xdr:txBody></xdr:sp></xdr:twoCellAnchor>'
                                        f'<xdr:twoCellAnchor>{od}<c:chart r:id="w"/></xdr:twoCellAnchor></xdr:wsDr>',
            "xl/threadedComments/t1.xml": '<ThreadedComments xmlns="http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"><threadedComment ref="B2" dT="2026-01-02T00:00:00"><text>Czy to aktualne?</text></threadedComment></ThreadedComments>',
            "xl/externalLinks/externalLink1.xml": f"<externalLink {wz.X}/>", "xl/externalLinks/_rels/externalLink1.xml.rels": wz.powiazania([("e", "externalLinkPath", "file://ceny.xlsx")])}))
        self.assertEqual((o["A!C5/pole tekstowe 1"].tekst, o["A!C5/wykres 1"].status, o["A!B2/wątek 1"].tekst), ("Legenda", "częściowy", "Czy to aktualne?"))
        self.assertIn("file://ceny.xlsx", self.powody(w, "ostrzeżenie"))

    def test_arkusz_wykresu(self):
        c = wz.xlsx({"A": '<sheetData><row r="1"><c r="A1"><v>1</v></c></row></sheetData>', "W": ""}, surowe=True)
        c["xl/_rels/workbook.xml.rels"] = c["xl/_rels/workbook.xml.rels"].replace('/worksheet" Target="worksheets/sheet2.xml"', '/chartsheet" Target="worksheets/sheet2.xml"')
        w, o = self.czytaj(wz.spakuj(c))
        self.assertEqual((o["W"].status, o["A"].status), ("częściowy", "odczytany"))
        self.assertIn("z wykresem", self.powody(w, "częściowy"))

    def test_listy_wyboru(self):
        _, o = self.czytaj(wz.xlsx({"A": '<sheetData/><dataValidations count="1"><dataValidation type="list" sqref="B2:B9"><formula1>"porfir,gnejs"</formula1></dataValidation></dataValidations>'}))
        self.assertEqual(o["A"].wlasciwosci["listy wyboru"], {"B2:B9": '"porfir,gnejs"'})

    def test_daty_graniczne(self):
        f = "yyyy-mm-dd"
        self.assertEqual([skoroszyt.data(x, f, False) for x in ("1", "59", "60", "61", "-1", "0")],
                         [("1900-01-01", "Data"), ("1900-02-28", "Data"), None, ("1900-03-01", "Data"), None, None])
        self.assertEqual(skoroszyt.data("0", f, True), ("1904-01-01", "Data"))
        self.assertEqual(skoroszyt.data("46023.75", "yyyy-mm-dd hh:mm", False), ("2026-01-01T18:00:00", "Data"))
        self.assertEqual(skoroszyt.liczba("12345678901234567890.5"), "12345678901234567890.5")  # bez utraty cyfr

    def test_zgodnosc_z_openpyxl(self):
        """Plik zapisany przez inną bibliotekę: formuły bez wartości, daty i liczby."""
        ks = openpyxl.Workbook()
        a = ks.active
        a.title = "Ark"
        a.append(["Opis", 0.1, datetime.date(2026, 5, 4), "=B1*3"])
        ks.save(self.t / "b.xlsx")
        w = rejestr.odczytaj(self.t / "b.xlsx")
        self.assertEqual(w.MODUL, "biuro")
        self.assertEqual([(o.uchwyt, o.wlasciwosci["wartość"]) for o in w.dane.obiekty[1:]], [("Ark!A1", "Opis"), ("Ark!B1", 0.1), ("Ark!C1", "2026-05-04"), ("Ark!D1", None)])
        self.assertIn("bez zapisanej wartości", self.powody(w, "częściowy"))

    def test_kosztorys_idzie_do_kosztorysu(self):
        ks = openpyxl.Workbook()
        for x in (["Przedmiar robót"], ["Lp.", "Podstawa", "Opis robót", "J.m.", "Ilość"], [1, "KNR 2-01", "Wykop", "m3", 5]):
            ks.active.append(x)
        ks.save(self.t / "k.xlsx")
        self.assertEqual(rejestr.odczytaj(self.t / "k.xlsx").MODUL, "kosztorys")

    def test_komentarz_rysunek_przeliczenie(self):
        c = wz.xlsx({"A": '<sheetData><row r="1"><c r="B1"><f>1+1</f><v>0</v></c></row></sheetData>'}, wb='<calcPr fullCalcOnLoad="1"/>', inne={
            "xl/worksheets/_rels/sheet1.xml.rels": wz.powiazania([("k", "comments", "../comments1.xml")]),
            "xl/comments1.xml": f'<comments {wz.X}><authors><author>Ewa</author></authors><commentList><comment ref="C7" authorId="0"><text><r><t>Do ustalenia</t></r></text></comment></commentList></comments>',
            "xl/embeddings/x.docx": b"PK"})
        w, o = self.czytaj(c)
        k = o["A!C7/komentarz 1"]
        self.assertEqual((k.tekst, k.wlasciwosci["autor"], k.miejsce), ("Do ustalenia", "Ewa", "C"))
        self.assertIn("przeliczyć formuły przy otwarciu", self.powody(w, "niepewny"))
        self.assertEqual(o["A!B1"].status, "niepewny")
        self.assertIn("xl/embeddings/x.docx", self.powody(w, "nieodczytany"))

    def test_pytaj_policz_i_zapis(self):
        pl = self.plik(self.skoroszyt(), "z.xlsx")
        przed = odcisk(pl)
        cel = zapisz(silnik.przetworz(pl), pl, self.t / "wy")
        self.assertTrue((cel / "tabele.xlsx").is_file() and (cel / "raport.html").is_file())
        wy = []
        self.assertEqual(pytaj([str(cel), "komorki", "--uchwyt", "Dane!C2"], wy.append), 0)
        self.assertIn('"wartość": 2469', wy[0])
        wy.clear()
        policz([str(cel), "komorki", "--warstwa", "Dane", "--miejsce", "C", "--pole", "wartość"], wy.append)
        self.assertIn('"suma": "2476"', wy[0])  # 2469 + 3 + 4
        self.assertEqual(odcisk(pl), przed)


class Tekst(Baza):
    def test_kodowania(self):
        t = "Świetlica w Żółwinie, ława\r\nąęćżźń ŚŻŹ\r\n"
        for k, pewne in (("utf-8", True), ("utf-8-sig", True), ("utf-16", True), ("cp1250", False), ("iso8859-2", False), ("cp852", False)):
            w = tekst.przetworz(self.plik(t.encode(k), "a.txt"))
            self.assertEqual([(o.uchwyt, o.tekst, o.status) for o in w.dane.obiekty],
                             [(f"w. {i}", x, "odczytany" if pewne else "niepewny") for i, x in enumerate(t.split("\r\n")[:2], 1)], k)
            self.assertEqual((w.dane.metadane["kodowanie_pewne"], w.dane.bilans["zgodny"]), (pewne, True))
            self.assertEqual("przyjęto" in self.powody(w), not pewne)

    def test_duzy_i_binarny(self):
        w = tekst.przetworz(self.plik("\n".join(f"poz {i}" for i in range(1, 20_202)).encode(), "a.txt"))
        self.assertEqual((len(w.dane.obiekty), w.dane.obiekty[1].uchwyt, w.dane.obiekty[1].tekst.split("\n")[0], w.dane.obiekty[-1].uchwyt), (203, "w. 101–200", "poz 101", "w. 20201–20201"))
        with self.assertRaisesRegex(BladCzytnika, "zerowe"):
            tekst.przetworz(self.plik(b"ab\0c", "a.txt"))


if __name__ == "__main__":
    unittest.main()
