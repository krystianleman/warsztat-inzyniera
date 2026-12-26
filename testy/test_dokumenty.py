"""PDF: oczekiwane wartości to treść i wymiary zadane w wzorce_dokumenty/wzorce_pdf.py albo policzone ręcznie z położeń w punktach."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TU = Path(__file__).resolve().parent
KOD = Path(os.environ.get("RELEASE_FOLDER_WERSJI") or max(TU.parent.glob("Warsztat inżyniera *")))
sys.path[:0] = [str(KOD), str(TU / "wzorce_dokumenty")]

import openpyxl

import wzorce_pdf as g
import main
from dokumenty import ocr, silnik, surowy
from rdzen import rejestr
from rdzen.narzedzia import BladCzytnika, odcisk
from rdzen.pytaj import pytaj
from rdzen.zapis import zapisz

MM = 25.4 / 72


class Baza(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)
        self.p = self.t / "a.pdf"

    def czytaj(self, **k):
        self.w = silnik.przetworz(self.p, **k)
        self.z = self.w.dane
        return self.w

    def zloz(self, *a, **k):
        g.zloz(self.p, g.jedna(*a, **k))
        return self.czytaj()

    def typ(self, *t):
        return [o for o in self.z.obiekty if o.typ in t]

    def teksty(self):
        return [o.tekst for o in self.typ("TEKST")]

    def powody(self, *kat):
        return " | ".join(p.powod for p in self.z.problemy if not kat or p.kategoria in kat)

    def blisko(self, a, b, tol=0.02):
        self.assertEqual(len(a), len(b))
        for x, y in zip(a, b):
            self.assertAlmostEqual(x, y, delta=tol)


class Opis(Baza):
    def setUp(self):
        super().setUp()
        g.opis(self.p)
        self.czytaj()

    def test_strony_i_teksty(self):
        s = self.typ("STRONA")
        self.assertEqual([(o.geometria["rozmiar_mm"], o.wlasciwosci["format"], o.status) for o in s],
                         [([210, 297], "A4 pionowo", "odczytany"), ([420, 297], "A3 poziomo", "odczytany")])
        self.assertEqual(self.teksty()[:3], g.OPIS)
        self.assertEqual([o.geometria["punkt"] for o in self.typ("TEKST")[:3]], [[20, 20], [20, 28], [20, 36]])
        ost = {o.tekst: o for o in self.typ("TEKST") if o.miejsce == "2"}
        self.assertEqual(set(ost), {"5400", "OSOBNY NAPIS", "Oś łącznika"})  # ta sama linia pisma, dwa osobne opisy
        self.assertEqual((ost["Oś łącznika"].geometria["punkt"], ost["Oś łącznika"].geometria["kąt"]), ([48, 217], 90))
        self.assertAlmostEqual(ost["5400"].wlasciwosci["wysokość_mm"], 10 * MM, delta=0.01)
        self.assertTrue(self.z.bilans["zgodny"])
        self.assertNotIn("różny tekst", self.powody())

    def test_tabela(self):
        t, = self.typ("TABELA")
        self.assertEqual((t.wlasciwosci["komórki"], t.status), (g.TABELA, "odczytany"))
        self.blisko(t.geometria["ramka"], [20, 65, 140, 97])
        self.assertIn("PDF nie zapisuje tabel", self.powody("informacja"))

    def test_reszta(self):
        a, = self.typ("ADNOTACJA")
        self.assertEqual(a.tekst, "https://example.com/norma")
        self.blisko(a.geometria["ramka"], [20, 192, 40, 197])
        self.assertEqual(self.z.zakladki, [{"tytuł": "Rozdział żelbet", "poziom": 1, "strona": 1}])
        self.assertEqual(self.z.metadane["Title"], "Opis próbny")
        # siatka 4 × 4: 5 linii pionowych i 5 poziomych; na drugiej stronie 2 kreski
        self.assertEqual([o.geometria["ścieżki"] for o in self.typ("WEKTORY")], [10, 2])
        self.assertIn("nie rozpoznano elementów ani wymiarów", self.powody("częściowy"))
        self.assertEqual(self.z.jednostki["wymiary_rzeczywiste"], "nieznane, nie obliczano")

    def test_zapis_i_pytaj(self):
        przed = odcisk(self.p)
        f = zapisz(self.w, self.p)
        self.assertEqual(odcisk(self.p), przed)
        a = openpyxl.load_workbook(f / "tabele.xlsx")
        w = list(a["Tabele"].iter_rows(values_only=True))
        self.assertEqual([list(x[4:]) for x in w[1:]], g.TABELA)
        self.assertEqual([x[1:3] for x in list(a["Strony"].iter_rows(values_only=True))[1:]], [(210, 297), (420, 297)])
        self.assertIn("zażółć gęślą jaźń", next(a["Teksty"].iter_rows(min_row=2, values_only=True))[2])
        h = (f / "raport.html").read_text("utf-8")
        self.assertIn("nie wymiary obiektu", h)

        def q(*x):
            wy = []
            pytaj([str(f), *x], wy.append)
            return wy
        with mock.patch.object(rejestr, "MODULY", ("dokumenty",)):
            self.assertEqual(json.loads(q("podsumowanie")[0])["stron"], 2)
            self.assertEqual([json.loads(x)["tekst"] for x in q("skale")[:-1]], ["Skala 1:100"])
            self.assertIn("148,3", q("tabele")[0])
            self.assertIn("z 1 trafień", q("teksty", "--szukaj", "łącznik")[-1])
            self.assertIn("z 1 trafień", q("obiekty", "--uchwyt", "s. 2, w. 3")[-1])
            for lista in ("strony", "obrazy", "adnotacje", "zalaczniki", "ocr", "warstwy", "zakladki"):
                q(lista)


class Zabezpieczenia(Baza):
    def test_haslo(self):
        g.opis(self.p, "tajne", "wlasciciel")
        with self.assertRaisesRegex(BladCzytnika, "chroniony hasłem"):
            self.czytaj()
        with self.assertRaisesRegex(BladCzytnika, "nie otwiera pliku"):
            self.czytaj(haslo="inne")
        self.czytaj(haslo="tajne")
        self.assertEqual(self.teksty()[:3], g.OPIS)
        self.assertEqual(self.typ("TABELA")[0].wlasciwosci["komórki"], g.TABELA)
        self.assertNotIn("tajne", json.dumps(self.w.slownik(), ensure_ascii=False))

    def test_ograniczenia(self):
        g.opis(self.p, None, "wlasciciel")  # generator: canPrint=0, canCopy=0
        self.czytaj()
        self.assertIn("autor zabronił: drukowanie, kopiowanie tekstu i grafiki.", self.powody("ostrzeżenie"))

    def test_zbedne_haslo(self):
        g.opis(self.p)
        self.czytaj(haslo="x")
        self.assertIn("nie jest zaszyfrowany", self.powody("informacja"))


class Skan(Baza):
    def test_bez_ocr(self):
        g.skan(self.p)
        self.czytaj()
        s, = self.typ("STRONA")
        self.assertEqual((s.status, self.typ("TEKST", "TEKST_OCR")), ("nieodczytany", []))
        self.assertIn("skan (obrazy zajmują 100% strony); można użyć opcji --ocr", self.powody("nieodczytany"))
        o, = self.typ("OBRAZ")
        self.assertEqual(o.wlasciwosci["piksele"], [1240, 1754])
        self.blisko(o.geometria["ramka"], [0, 0, 210, 297])
        self.assertTrue(self.z.bilans["zgodny"])

    @unittest.skipUnless(os.name == "nt", "OCR Windows")
    def test_ocr(self):
        g.skan(self.p)
        self.czytaj(ocr=True)
        if "nie ma języka" in self.powody():
            self.skipTest("brak języka polskiego w OCR Windows")
        t = self.typ("TEKST_OCR")
        self.assertEqual([o.tekst for o in t], g.SKAN)
        self.assertEqual({o.status for o in t + self.typ("STRONA")}, {"niepewny"})
        self.assertAlmostEqual(t[0].geometria["ramka"][0], 150 / 1240 * 210, delta=1)  # generator: x = 150 px z 1240
        self.assertIn("nie podaje pewności", self.powody("niepewny"))
        self.assertIn("Wierszy z OCR: 3.", " ".join(self.w.wnioski()))

    def test_ocr_duzy_arkusz(self):
        """A0 przy 300 dpi miałby 14 043 px, a OCR Windows przyjmuje najwyżej 10 000."""
        self.zloz("10 10 m 50 50 l S", ramka="0 0 3370.4 2383.9")

        def udaj(f):
            with g.Image.open(f / "strona.png") as o:
                self.assertLessEqual(max(o.size), 10000)
                return [("RZUT", (0, 0, o.width, o.height))], None
        with mock.patch.object(ocr, "czytaj", udaj):
            self.czytaj(ocr=True)
        o, = self.typ("TEKST_OCR")
        self.blisko(o.geometria["ramka"], [0, 0, 1189, 841], 0.3)

    @unittest.skipUnless(os.name == "nt", "OCR Windows")
    def test_ocr_bez_jezyka(self):
        g.skan(self.p)
        with mock.patch.object(ocr, "JEZYK", "zu"):  # zuluski: Windows nie ma dla niego OCR
            self.czytaj(ocr=True)
        self.assertIn("nie ma języka „zu”", self.powody("nieodczytany"))
        self.assertEqual(self.typ("STRONA")[0].status, "nieodczytany")
        self.assertTrue(self.z.bilans["zgodny"])

    def test_skan_z_dopiskiem(self):
        g.skan(self.p, dopisek="Zeskanowano 2026")
        self.czytaj()
        self.assertEqual((self.typ("STRONA")[0].status, self.teksty()), ("częściowy", ["Zeskanowano 2026"]))
        self.assertIn("ich treści nie odczytano", self.powody("częściowy"))

    def test_obca_warstwa_ocr(self):
        g.skan(self.p, warstwa="Beton C3O/37")
        self.czytaj()
        t, = self.typ("TEKST")
        self.assertEqual((t.tekst, t.status, t.ukryty, self.typ("STRONA")[0].status), ("Beton C3O/37", "niepewny", True, "niepewny"))

    def test_napisy_z_kresek(self):
        self.zloz("10 10 m 50 50 l S\n", "/Annots [6 0 R]", dodatkowe={
            6: "<< /Type /Annot /Subtype /Square /Rect [10 10 50 20] /T (AutoCAD SHX Text) /Contents (OS A) >>"})
        self.assertEqual((self.typ("STRONA")[0].status, self.typ("ADNOTACJA")[0].tekst), ("nieodczytany", "OS A"))
        self.assertIn("zamienione na kreski", self.powody("nieodczytany"))
        self.assertIn("SHX", self.powody("informacja"))

    def test_pusta(self):
        self.zloz("q Q")
        self.assertEqual((self.typ("STRONA")[0].status, self.powody("informacja")), ("odczytany", "strona jest pusta"))


class Uklad(Baza):
    def test_obrot_i_przyciecie(self):
        # napis w (105, 125), siatka od (100, 100) do (260, 140); strona 600 × 400 od (20, 30), widoczna od (50, 60) do (500, 380)
        tresc = g.siatka(100, 100, 80, 20, 2, 2) + g.tekst(105, 125, "A") + g.tekst(185, 105, "D")
        oczek = {0: ((55, 255), (50, 240, 210, 280)), 90: ((65, 55), (40, 50, 80, 210)),
                 180: ((395, 65), (240, 40, 400, 80)), 270: ((255, 395), (240, 240, 280, 400))}
        for kat, (punkt, ramka) in oczek.items():
            with self.subTest(kat):
                self.zloz(tresc, f"/Rotate {kat} /CropBox [50 60 500 380]", ramka="20 30 600 400")
                s, = self.typ("STRONA")
                self.assertEqual(s.geometria["rozmiar_pt"], [450, 320] if kat % 180 == 0 else [320, 450])
                a = next(o for o in self.typ("TEKST") if o.tekst == "A")
                self.blisko(a.geometria["punkt"], [x * MM for x in punkt])
                self.assertEqual(a.geometria["kąt"], -kat % 360)
                t, = self.typ("TABELA")
                self.blisko(t.geometria["ramka"], [x * MM for x in ramka])
                self.assertEqual(sorted(x for w in t.wlasciwosci["komórki"] for x in w), ["", "", "A", "D"])

    def test_wielkosc_punktu(self):
        self.zloz(g.tekst(100, 100, "A"), "/UserUnit 2.5")
        s, = self.typ("STRONA")
        self.blisko(s.geometria["rozmiar_mm"], [600 * MM * 2.5, 400 * MM * 2.5], 0.06)
        self.blisko(self.typ("TEKST")[0].geometria["punkt"], [100 * MM * 2.5, 300 * MM * 2.5])

    def test_wysokosc_pisma_z_macierzy(self):
        self.zloz("q 12 0 0 12 100 100 cm BT /F1 1 Tf 0 0 Td (Skala) Tj ET Q")  # tak zapisuje CAD
        self.assertAlmostEqual(self.typ("TEKST")[0].wlasciwosci["wysokość_mm"], 12 * MM, delta=0.01)

    def test_tabela_scalona(self):
        # górny wiersz bez linii środkowej
        tr = "100 100 m 100 140 l S 260 100 m 260 140 l S 180 100 m 180 120 l S 100 100 m 260 100 l S 100 120 m 260 120 l S 100 140 m 260 140 l S\n"
        self.zloz(tr + g.tekst(105, 125, "TYTUL") + g.tekst(105, 105, "C") + g.tekst(185, 105, "D"))
        t, = self.typ("TABELA")
        self.assertEqual((t.wlasciwosci["komórki"], t.status), ([["TYTUL", None], ["C", "D"]], "niepewny"))
        self.assertIn("scalone", self.powody("niepewny"))

    def test_napis_przez_granice(self):
        self.zloz(g.siatka(100, 100, 80, 20, 2, 2) + g.tekst(105, 125, "A") + g.tekst(150, 105, "dostepwylaczny"))
        self.assertEqual(self.typ("TABELA")[0].status, "niepewny")
        self.assertIn("napis przecina linię", self.powody("niepewny"))

    def test_dzielenie_wyrazu_w_komorce(self):
        self.zloz(g.siatka(100, 100, 80, 40, 2, 1) + "BT /F1 10 Tf 12 TL 105 125 Td (zelbe-) Tj T* (towa) Tj ET\n" + g.tekst(185, 125, "B"))
        self.assertEqual(self.typ("TABELA")[0].wlasciwosci["komórki"], [["zelbe-\ntowa", "B"]])

    def test_za_duzo_linii(self):
        with mock.patch("dokumenty.kontrolny.MAX_PRZECIEC", 3):
            self.zloz(g.siatka(100, 100, 80, 20, 2, 2) + g.tekst(105, 105, "C"))
        self.assertIn("za dużo linii", self.powody("częściowy"))

    def test_warstwy(self):
        ocg = "/OCProperties << /OCGs [6 0 R 7 0 R] /D << /OFF [7 0 R] >> >>"
        tresc = "/OC /M1 BDC " + g.tekst(50, 50, "NOSNA") + "EMC /OC /M2 BDC " + g.tekst(50, 90, "UKRYTY") + "10 10 m 20 20 l S EMC " + g.tekst(50, 130, "BEZ")
        self.zloz(tresc, katalog=ocg, zasoby="/Font << /F1 5 0 R >> /Properties << /M1 6 0 R /M2 7 0 R >>", dodatkowe={
            6: "<< /Type /OCG /Name (SCIANY) >>", 7: "<< /Type /OCG /Name (OPISY) >>"})
        self.assertEqual({o.tekst: (o.warstwa, o.ukryty) for o in self.typ("TEKST")}, {"NOSNA": ("SCIANY", False), "UKRYTY": ("OPISY", True), "BEZ": ("", False)})
        self.assertEqual(self.z.warstwy, [{"nazwa": "SCIANY", "widoczna": True}, {"nazwa": "OPISY", "widoczna": False}])
        self.assertEqual(self.typ("WEKTORY")[0].geometria["wg_warstw"], {"OPISY": {"ścieżki": 1, "odcinki": 2}})

    def test_formularz_zagniezdzony(self):
        f = g.strumien(g.tekst(10, 10, "W BLOKU") + "q 100 0 0 50 0 0 cm /I Do Q", "/Type /XObject /Subtype /Form /BBox [0 0 300 300] "
                       "/Matrix [1 0 0 1 5 0] /Resources << /Font << /F1 5 0 R >> /XObject << /I 7 0 R >> >>")
        self.zloz("q 2 0 0 2 100 50 cm /B Do Q " + g.tekst(10, 10, "X"), zasoby="/Font << /F1 5 0 R >> /XObject << /B 6 0 R >>", dodatkowe={
            6: f, 7: g.strumien(b"\0\xff", "/Type /XObject /Subtype /Image /Width 2 /Height 1 /BitsPerComponent 8 /ColorSpace /DeviceGray")})
        t = next(o for o in self.typ("TEKST") if o.tekst == "W BLOKU")
        self.blisko(t.geometria["punkt"], [(100 + 2 * 15) * MM, (400 - 50 - 20) * MM])
        self.assertAlmostEqual(t.wlasciwosci["wysokość_mm"], 20 * MM, delta=0.01)
        # obraz 100 × 50 powiększony 2 razy, od (100 + 2·5, 50)
        self.blisko(self.typ("OBRAZ")[0].geometria["ramka"], [110 * MM, 250 * MM, 310 * MM, 350 * MM])

    def test_skala_tylko_przepisana(self):
        self.zloz(g.tekst(50, 50, "5400"), "/VP [<< /Type /Viewport /BBox [0 0 600 400] /Name (Rzut) /Measure << /Type /Measure /Subtype /RL /R (1:50) "
                  "/X [<< /U (mm) /C 17.6389 >>] >> >>]")
        s, = self.typ("SKALA")
        self.assertEqual((s.tekst, s.wlasciwosci["nazwa"], s.wlasciwosci["jednostka"]), ("1:50", "Rzut", "mm"))
        self.assertIn("ani nie użyto", self.powody("ostrzeżenie"))


class Znaki(Baza):
    def czcionka(self, opis, kody, **dod):
        """Strona z tekstem w czcionce F2 (obiekt 6)."""
        self.zloz(f"BT /F2 12 Tf 50 50 Td {kody} Tj ET\n" + g.tekst(50, 100, "PEWNY"), zasoby="/Font << /F1 5 0 R /F2 6 0 R >>", dodatkowe={6: opis, **dod.get("dod", {})})
        return {o.tekst: o.status for o in self.typ("TEKST")}

    CID = {7: "<< /Type /Font /Subtype /CIDFontType2 /BaseFont /ABCDEF+Rys /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
              "/DW 600 /FontDescriptor 8 0 R >>",
           8: "<< /Type /FontDescriptor /FontName /ABCDEF+Rys /Flags 4 /FontBBox [0 0 1000 1000] /ItalicAngle 0 /Ascent 800 /Descent -200 /CapHeight 700 /StemV 80 >>"}
    T0 = "<< /Type /Font /Subtype /Type0 /BaseFont /ABCDEF+Rys /Encoding /Identity-H /DescendantFonts [7 0 R] %s >>"

    def test_brak_tounicode(self):
        w = self.czcionka(self.T0 % "", "<002400250026>", dod=self.CID)
        self.assertEqual(w.pop("PEWNY"), "odczytany")
        self.assertEqual(list(w.values()), ["niepewny"])
        self.assertRegex(self.powody("niepewny"), "Unicode|ToUnicode")
        self.assertTrue(self.z.bilans["zgodny"])

    def test_znak_zastepczy(self):
        mapa = g.strumien("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange "
                          "3 beginbfchar <0024> <0041> <0025> <FFFD> <0026> <E012> endbfchar endcmap end end")
        w = self.czcionka(self.T0 % "/ToUnicode 9 0 R", "<002400250026>", dod={**self.CID, 9: mapa})
        self.assertEqual(w, {"A\ufffd\ue012": "niepewny", "PEWNY": "odczytany"})
        w = self.czcionka(self.T0 % "/ToUnicode 9 0 R", "<00240024>", dod={**self.CID, 9: mapa})
        self.assertEqual(w, {"AA": "odczytany", "PEWNY": "odczytany"})

    def test_wlasne_nazwy_znakow(self):
        w = self.czcionka("<< /Type /Font /Subtype /Type1 /BaseFont /Rys2 /Encoding << /Type /Encoding /Differences [65 /g1 /g2] >> >>", "(AB)")
        self.assertEqual(w, {"AB": "niepewny", "PEWNY": "odczytany"})
        self.assertRegex(self.powody("niepewny"), "Unicode|ToUnicode")

    def test_dzielenie_wyrazu(self):
        self.zloz("BT /F1 10 Tf 12 TL 50 100 Td (sciana zelbe-) Tj T* (towa 24) Tj ET")
        self.assertEqual(self.teksty(), ["sciana zelbe-", "towa 24"])
        self.assertNotIn("różny tekst", self.powody())

    def test_podwojny_druk(self):
        self.zloz(g.tekst(50, 50, "GRUBY") + g.tekst("50.2", 50, "GRUBY"))
        self.assertEqual(self.teksty(), ["GRUBY"])
        self.assertNotIn("różny tekst", self.powody())

    def test_roznica_czytnikow(self):
        tresc = silnik.kontrolny.Dokument.tresc
        with mock.patch.object(silnik.kontrolny.Dokument, "tresc", lambda s, i, z: tresc(s, i, silnik.kontrolny.znaki("ABC"))):
            self.zloz(g.tekst(50, 50, "ABCD"))
        self.assertIn("znaki tylko w pdfplumber: 1 (D), tylko w PDFium: 0", self.powody("różnica"))


class Dodatki(Baza):
    def test_adnotacje_i_formularz(self):
        self.zloz(g.tekst(50, 50, "A"), "/Annots [6 0 R 7 0 R 8 0 R 9 0 R 99 0 R]", dodatkowe={
            6: b"<< /Type /Annot /Subtype /Text /Rect [10 20 30 40] /T (Jan) /Contents <FEFF015B0063> >>",
            7: "<< /Type /Annot /Subtype /Widget /Rect [10 50 60 60] /Parent 10 0 R /T (nr) >>",
            8: "<< /Type /Annot /Subtype /Stamp /Rect [10 70 60 90] >>", 9: "<< /Type /Annot /Subtype /Popup /Rect [0 0 9 9] /F 2 >>",
            10: "<< /FT /Tx /T (projekt) /V (PB-12) /Kids [7 0 R] >>"})
        a = self.typ("ADNOTACJA")
        self.assertEqual([(o.tekst, o.status) for o in a], [("śc", "odczytany"), ("PB-12", "odczytany"), (None, "częściowy"), (None, "strukturalny"), (None, "nieodczytany")])
        self.assertEqual((a[0].wlasciwosci["autor"], a[1].wlasciwosci["pole"]), ("Jan", "projekt.nr"))
        self.blisko(a[0].geometria["ramka"], [10 * MM, 360 * MM, 30 * MM, 380 * MM])
        self.assertEqual(self.z.bilans["adnotacje"], {"w_źródle": 5, "w_wyniku": 5})
        self.assertTrue(self.z.bilans["zgodny"])

    def test_zalacznik(self):
        self.zloz(g.tekst(50, 50, "A"), katalog="/Names << /EmbeddedFiles << /Names [(k) 6 0 R] >> >>", dodatkowe={
            6: "<< /Type /Filespec /F (przedmiar.xlsx) /UF (przedmiar.xlsx) /EF << /F 7 0 R >> >>", 7: g.strumien("PK", "/Type /EmbeddedFile /Params << /Size 2 >>")})
        o, = self.typ("ZAŁĄCZNIK")
        self.assertEqual((o.tekst, o.status, o.wlasciwosci["bajtów"]), ("przedmiar.xlsx", "nieodczytany", "2"))
        self.assertEqual(self.z.bilans["załączniki"], {"w_źródle": 1, "w_wyniku": 1})
        self.assertIn("treści załącznika nie odczytano", self.powody("nieodczytany"))


class Uszkodzone(Baza):
    def test_rozpoznanie(self):
        for t, jest in ((b"%PDF-1.7\n", True), (b"\xef\xbb\xbf\r\n%PDF-1.4", True), (b"PK\x03\x04a.pdf%PDF-1.4", False), (b"<x>%PDF-1.4</x>", False),
                        (b"%PDF-", False), (b"%FDF-1.2", False), (b"", False), (b"{}", False), (b"opis %PDF-1.4", False)):
            with self.subTest(t):
                self.p.write_bytes(t)
                self.assertEqual(silnik.rozpoznaj(self.p), "PDF" if jest else None)

    def test_urwany(self):
        g.opis(self.p)
        d = self.p.read_bytes()
        self.p.write_bytes(d[:len(d) // 2])
        with self.assertRaisesRegex(BladCzytnika, "urwany"):
            self.czytaj()
        self.p.write_bytes(d[:d.rindex(b"startxref")])  # treść cała, brak zakończenia
        self.czytaj()
        self.assertFalse(self.z.bilans["zgodny"])
        self.assertIn("PLIK JEST NIEPEŁNY (urwany", self.w.wnioski()[0])
        self.assertEqual(self.teksty()[:3], g.OPIS)

    def test_urwany_dopisek(self):
        """Dopisana zmiana (incremental update) urwana w połowie: obie biblioteki czytają po cichu starszą wersję."""
        g.zloz(self.p, g.jedna(g.tekst(50, 50, "STARY")))
        with open(self.p, "ab") as f:
            f.write(b"4 0 obj\n<< /Length 900 >> stream\nBT /F1 10 Tf 50 50 Td (NOWY" + b" " * 3000)
        self.czytaj()
        self.assertFalse(self.z.bilans["zgodny"])

    def test_linearyzacja_za_krotki(self):
        self.assertIn("urwany: ma", surowy.niepelny(b"%PDF-1.7\n1 0 obj << /Linearized 1 /L 99999 /O 3 >> endobj %%EOF"))

    def test_uszkodzony_strumien(self):
        z = g.flate("".join(g.tekst(50, 10 + 7 * i, f"wiersz {i} {i * 7919 % 1000}") for i in range(50)))
        i = z.index(b"stream\n") + 7
        for nazwa, t in (("ucięty", z[:i] + z[i:-10][:len(z) // 2] + z[-10:]), ("przekłamany", z[:i + 60] + b"\xff\x00\xff\x00" * 8 + z[i + 92:])):
            with self.subTest(nazwa):
                self.zloz(t)
                self.assertEqual(self.typ("STRONA")[0].status, "częściowy")
                self.assertIn("strumień treści", self.powody("częściowy"))
        self.zloz(z)
        self.assertEqual((len(self.teksty()), self.typ("STRONA")[0].status), (50, "odczytany"))

    def test_brakujace_obiekty(self):
        ob = g.jedna(g.tekst(50, 50, "A"))
        del ob[4]
        g.zloz(self.p, ob)
        self.czytaj()
        self.assertIn("jest wskazany w pliku, ale go nie ma", self.powody("częściowy"))
        ob = g.jedna(g.tekst(50, 50, "A"))
        ob[2] = "<< /Type /Pages /Kids [3 0 R 9 0 R] /Count 2 >>"
        g.zloz(self.p, ob)
        self.czytaj()
        self.assertRegex(self.powody("niepewny"), "1 wskazań prowadzi do brakujących")
        self.assertNotEqual(self.powody("nieodczytany", "różnica"), "")

    def test_strona_poza_spisem(self):
        self.zloz(g.tekst(50, 50, "A"), dodatkowe={6: "<< /Type /Page /MediaBox [0 0 9 9] >>"})
        self.assertIn("1 stron spoza spisu", self.powody("niepewny"))

    def test_spis_surowy(self):
        s = b"7 0 8 27 << /Type /Page /X 1 >>    << /Type /Pages /Kids [] >>"
        s = s[:9] + b" " + s[9:]
        d = b"%PDF-1.5\n3 0 obj << /Type /Page >> endobj 3 0 obj << /Type /X >> endobj 4 0 obj<</Type/Page/A 1>>endobj\n9 0 obj\n" + \
            g.flate(s, f"/Type /ObjStm /N 2 /First {s.index(b'<<')}") + b"\nendobj"
        self.assertEqual(surowy.strony(d), {4, 7})
        self.assertIsNone(surowy.strony(d + b" trailer << /Encrypt 5 0 R >>"))

    def test_bez_czytnika_kontrolnego(self):
        g.opis(self.p)
        with mock.patch.object(silnik.kontrolny, "Dokument", side_effect=ValueError("x")):
            self.czytaj()
        self.assertEqual(self.teksty()[:3], g.OPIS)
        self.assertIn("czytnik kontrolny nie otworzył pliku", self.powody("nieodczytany"))
        self.assertEqual((self.z.bilans["strony"], self.z.bilans["adnotacje"]), ({"w_źródle": 2, "w_wyniku": 2}, {"w_źródle": 1, "w_wyniku": 0}))
        self.assertFalse(self.z.bilans["zgodny"])


class CicheBledy(Baza):
    """Przypadki, w których dawniej wynik był błędny bez wpisu w raporcie. Wartości z rachunku ręcznego albo z treści testu."""
    OCG = "/OCProperties << /OCGs [6 0 R 7 0 R] /D << /OFF [7 0 R] >> >>"
    WARSTWY = "/Font << /F1 5 0 R >> /Properties << /M1 6 0 R /M2 7 0 R >>"

    def warstwy(self, tresc, a="ON", b="OFF"):
        self.zloz(tresc, katalog=self.OCG, zasoby=self.WARSTWY, dodatkowe={6: f"<< /Type /OCG /Name ({a}) >>", 7: f"<< /Type /OCG /Name ({b}) >>"})

    def test_brak_rozmiaru_strony(self):
        """Obie biblioteki podstawiają wtedy po cichu US Letter."""
        for ramka in ("", "/MediaBox [0 0 0 0]"):
            with self.subTest(ramka):
                ob = g.jedna(g.tekst(50, 50, "A"))
                ob[3] = ob[3].replace("/MediaBox [0 0 600 400]", ramka)
                g.zloz(self.p, ob)
                self.czytaj()
                s, = self.typ("STRONA")
                self.assertEqual((s.status, "rozmiar_mm" in s.geometria, "format" in s.wlasciwosci), ("niepewny", False, False))
                self.assertIn("nie podaje rozmiaru strony", self.powody("niepewny"))
                self.assertIn(("Rozmiary stron w mm", "nieznane"), self.w.podsumowanie())
                self.assertNotIn("czytnik kontrolny nie otworzył", self.powody())
                zapisz(self.w, self.p)
        ob[2] = "<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 720 360] >>"  # rozmiar odziedziczony: 254 × 127 mm
        ob[3] = ob[3].replace("/MediaBox [0 0 0 0]", "")
        g.zloz(self.p, ob)
        self.czytaj()
        self.assertEqual((self.typ("STRONA")[0].geometria["rozmiar_mm"], self.powody()), ([254, 127], ""))

    def test_bledny_obrot(self):
        self.zloz(g.tekst(50, 50, "A"), "/Rotate 45")
        self.assertIn("błędny obrót strony (45°)", self.powody("niepewny"))

    def test_warstwy_o_tej_samej_nazwie(self):
        self.warstwy("/OC /M1 BDC " + g.tekst(50, 50, "A") + "EMC /OC /M2 BDC " + g.tekst(50, 90, "B") + "EMC", "0", "0")
        self.assertEqual({(o.status, o.ukryty) for o in self.typ("TEKST")}, {("niepewny", False)})
        self.assertIn("ma tę samą nazwę", self.powody("niepewny"))

    def test_warstwa_w_wylaczonej(self):
        self.warstwy("/OC /M2 BDC /OC /M1 BDC " + g.tekst(50, 50, "A") + "EMC EMC /OC /M1 BDC /OC /M2 BDC " + g.tekst(50, 90, "B") + "EMC EMC " + g.tekst(50, 130, "C"))
        self.assertEqual({o.tekst: (o.warstwa, o.ukryty) for o in self.typ("TEKST")}, {"A": ("OFF › ON", True), "B": ("ON › OFF", True), "C": ("", False)})

    def test_ukryta_liczba_w_komorce(self):
        siatka = g.siatka(100, 100, 80, 20, 2, 2)
        reszta = g.tekst(105, 125, "100") + g.tekst(185, 125, "B")
        self.warstwy(siatka + reszta + "/OC /M2 BDC " + g.tekst(125, 125, "999") + "EMC")
        t, = self.typ("TABELA")
        self.assertEqual((t.wlasciwosci["komórki"], t.status, t.ukryty), ([["100", "B"], ["", ""]], "niepewny", False))
        self.assertIn("pominięto tekst z warstw wyłączonych", self.powody("niepewny"))
        self.warstwy("/OC /M2 BDC " + siatka + reszta + "EMC")
        t, = self.typ("TABELA")
        self.assertEqual((t.wlasciwosci["komórki"][0], t.ukryty), (["100", "B"], True))

    def test_tekst_tylko_przycinajacy(self):
        self.zloz("BT /F1 10 Tf 7 Tr 50 50 Td (NIE WIDAC) Tj ET")
        o, = self.typ("TEKST")
        self.assertEqual((o.ukryty, o.status, self.typ("STRONA")[0].status), (True, "niepewny", "nieodczytany"))
        self.assertIn("nie widać", self.powody("nieodczytany"))

    def test_tekst_przyciety(self):
        f = g.strumien(g.tekst(5, 5, "WIDAC") + g.tekst(200, 5, "POZA BBOX"), "/Type /XObject /Subtype /Form /BBox [0 0 80 40] /Resources << /Font << /F1 5 0 R >> >>")
        self.zloz("q 2 0 0 2 100 50 cm /B Do Q q 0 0 40 40 re W n " + g.tekst(10, 10, "W") + g.tekst(60, 10, "POZA W") + "Q",
                  zasoby="/Font << /F1 5 0 R >> /XObject << /B 6 0 R >>", dodatkowe={6: f}, ramka="0 0 900 400")
        self.assertEqual({o.tekst: o.wlasciwosci.get("niewidoczny") for o in self.typ("TEKST")},
                         {"WIDAC": None, "POZA BBOX": "poza obszarem przycięcia", "W": None, "POZA W": "poza obszarem przycięcia"})

    def test_napisy_jeden_na_drugim(self):
        """PDFium łączył 2500 i 2600 w „25006”, a 24 i 24 w „2424”."""
        self.zloz(g.tekst(50, 50, "2500") + g.tekst("50.5", "50.3", "2600"))
        self.assertNotIn("25006", self.teksty())
        self.assertEqual({o.status for o in self.typ("TEKST")}, {"niepewny"})
        self.zloz(g.tekst(150, 50, "24") + g.tekst(158, 50, "24"))
        self.assertEqual([(o.tekst, o.status) for o in self.typ("TEKST")], [("24", "niepewny")] * 2)
        self.assertIn("nakłada się", self.powody("niepewny"))
        self.zloz(g.tekst(50, 50, "T") + g.tekst("55.2", 50, "o") + g.tekst("60.7", 50, "n"))  # zwykłe zacieśnienie liter
        self.assertEqual([(o.tekst, o.status) for o in self.typ("TEKST")], [("Ton", "odczytany")])

    def test_adnotacje_bez_tekstu(self):
        self.zloz(g.tekst(50, 50, "A"), "/Annots [6 0 R 7 0 R 8 0 R 9 0 R 10 0 R]", dodatkowe={
            6: "<< /Type /Annot /Subtype /FreeText /Rect [10 10 90 30] >>", 7: "<< /Type /Annot /Subtype /FreeText /Rect [10 10 90 30] /RC (<body><p>otulina <b>35</b></p></body>) >>",
            8: "<< /Type /Annot /Subtype /Link /Rect [10 10 90 30] /A << /S /GoToR /F (rys2.pdf) >> >>", 9: "<< /Type /Annot /Subtype /3D /Rect [10 10 90 30] >>",
            10: "<< /Type /Annot /Subtype /Widget /FT /Btn /T (zgoda) /AS /Tak /Rect [10 10 90 30] >>"})
        a = self.typ("ADNOTACJA")
        self.assertEqual([(o.tekst, o.status) for o in a], [(None, "częściowy"), ("otulina 35", "odczytany"), (None, "odczytany"), (None, "częściowy"), (None, "odczytany")])
        self.assertEqual((a[2].wlasciwosci["działanie"], a[2].wlasciwosci["plik"], a[4].wlasciwosci["stan"]), ("GoToR", "rys2.pdf", "Tak"))
        self.assertIn("adnotacja 3D nie ma zapisanego tekstu", self.powody("częściowy"))

    def test_tekst_w_deseniu(self):
        def d(zas):
            return {6: g.strumien(g.tekst(2, 2, "WZOR"), f"/Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 80 20] /XStep 80 /YStep 20 /Resources << {zas} >>")}
        k = {"zasoby": "/Font << /F1 5 0 R >> /Pattern << /P 6 0 R >>"}
        self.zloz("/Pattern cs /P scn 100 100 200 100 re f " + g.tekst(50, 50, "A"), dodatkowe=d("/Font << /F1 5 0 R >>"), **k)
        self.assertEqual((self.typ("STRONA")[0].status, self.teksty()), ("częściowy", ["A"]))
        self.assertIn("deseń „P” zawiera tekst", self.powody("częściowy"))
        self.zloz("/Pattern cs /P scn 100 100 200 100 re f " + g.tekst(50, 50, "A"), dodatkowe=d(""), **k)  # zwykłe kreskowanie
        self.assertEqual(self.typ("STRONA")[0].status, "odczytany")

    def test_wlasne_metadane(self):
        g.zloz(self.p, g.jedna(g.tekst(50, 50, "A"), dodatkowe={6: "<< /Title (Rzut) /Projektant (J. Nowak) >>"}))
        self.p.write_bytes(self.p.read_bytes().replace(b"/Root 1 0 R", b"/Root 1 0 R /Info 6 0 R"))
        self.czytaj()
        self.assertEqual((self.z.metadane["Title"], self.z.metadane["Projektant"]), ("Rzut", "J. Nowak"))

    def test_uciety_strumien_ascii85(self):
        import base64
        z = g.zlib.compress("".join(g.tekst(50, 10 + 7 * i, f"wiersz {i} {i * 7919 % 1000}") for i in range(50)).encode())
        for ile, status in ((len(z), "odczytany"), (len(z) // 2, "częściowy")):
            self.zloz(g.strumien(base64.a85encode(z[:ile]) + b"~>", "/Filter [/ASCII85Decode /FlateDecode]"))
            self.assertEqual((self.typ("STRONA")[0].status, len(self.teksty()) == 50), (status, status == "odczytany"))

    def test_wspolny_uszkodzony_formularz(self):
        z = g.zlib.compress("".join(g.tekst(50, 10 + 7 * i, f"w {i * 7919 % 1000}") for i in range(50)).encode())
        ob = g.jedna("/X Do", zasoby="/Font << /F1 5 0 R >> /XObject << /X 7 0 R >>", dodatkowe={
            7: g.strumien(z[:len(z) // 2], "/Type /XObject /Subtype /Form /BBox [0 0 600 400] /Filter /FlateDecode /Resources << /Font << /F1 5 0 R >> >>")})
        ob[6], ob[2] = ob[3], "<< /Type /Pages /Kids [3 0 R 6 0 R] /Count 2 >>"
        g.zloz(self.p, ob)
        self.czytaj()
        self.assertEqual([o.status for o in self.typ("STRONA")], ["częściowy"] * 2)

    def test_dziura_w_pliku(self):
        """Brak bajtów w środku: znacznik końca jest, a biblioteki odtwarzają spis obiektów bez słowa."""
        ob = g.jedna(g.tekst(50, 50, "A"), dodatkowe={6: g.strumien("x" * 700)})
        g.zloz(self.p, ob)
        d = self.p.read_bytes()
        i = d.index(b"xxx") + 100
        self.p.write_bytes(d[:i] + d[i + 200:])
        self.czytaj()
        self.assertFalse(self.z.bilans["zgodny"])
        self.assertIn("uszkodzony: spis obiektów", self.z.bilans["niepełny_plik"])
        self.assertEqual(surowy.niepelny(d), "")
        self.assertEqual(surowy.niepelny(b"\r\n" + d), "")  # położenia liczone od %PDF
        x = d.index(b"\nxref") + 1
        self.assertEqual(surowy.niepelny(d[:x] + b"9 0 obj << /Type /XRef >> stream" + d[x + 4:]), "")

    def test_roznica_mimo_znakow_bez_mapy(self):
        C = silnik.collections.Counter
        with mock.patch.object(silnik.kontrolny.Dokument, "tresc", lambda s, i, z: (C("XY"), C(), 1, 0)):
            self.zloz(g.tekst(50, 50, "A"))
        self.assertIn("znaki tylko w pdfplumber: 2 (XY)", self.powody("różnica"))
        with mock.patch.object(silnik.kontrolny.Dokument, "tresc", lambda s, i, z: (C(), C("A"), 1, 0)):
            self.zloz(g.tekst(50, 50, "A"))
        self.assertEqual(self.powody("różnica"), "")

    def ocr(self, linie, kat=None):
        with mock.patch.object(ocr, "czytaj", lambda f: (linie, kat)):
            self.czytaj(ocr=True)
        return self.typ("TEKST_OCR")

    def test_polozenie_ocr_przekrzywionego(self):
        """Strona 600 × 400 pt, 300 dpi: 1 pt = 25/6 px, środek (1250, 833,33). Ramka 24 × 12 pt od środka po obrocie o 90°
        zgodnie z zegarem zajmuje x od -12 do 0 i y od 0 do 24 pt od środka (300, 200)."""
        self.zloz("10 10 m 50 50 l S")
        o, = self.ocr([("A", (1250, 2500 / 3, 1350, 2500 / 3 + 50))], 90)
        self.blisko(o.geometria["ramka"], [x * MM for x in (288, 200, 300, 224)])
        self.blisko(o.geometria["punkt"], [288 * MM, 200 * MM])
        self.assertEqual(o.geometria["kąt"], 270)

    @unittest.skipUnless(os.name == "nt", "OCR Windows")
    def test_ocr_krzywego_skanu(self):
        o = g.Image.new("L", (1240, 1754), 255)
        g.ImageDraw.Draw(o).text((150, 200), "Beton C30/37", 0, g.ImageFont.truetype(g.ARIAL, 40))
        g.ImageDraw.Draw(o).text((700, 1400), "Rzut parteru", 0, g.ImageFont.truetype(g.ARIAL, 40))
        o = o.rotate(8, fillcolor=255)
        c = g._plotno(self.p)
        c.drawImage(g.ImageReader(o), 0, 0, *g.A4)
        c.save()
        self.czytaj(ocr=True)
        if "nie ma języka" in self.powody():
            self.skipTest("brak języka polskiego w OCR Windows")
        w = {t.tekst: t.geometria for t in self.typ("TEKST_OCR")}
        # lewy górny róg napisu po obrocie o 8° wokół (620, 877) px; ramka liter jest nieco mniejsza niż pole napisu
        for t, (x, y) in {"Beton C30/37": (10.2, 46.1), "Rzut parteru": (130.7, 234.1)}.items():
            r = w[t]["ramka"]
            self.assertAlmostEqual(r[0], x, delta=3)
            self.assertTrue(y - 6 < r[1] < y and r[3] > y, r)  # napis wznosi się w prawo o ok. 5 mm
            self.assertAlmostEqual(w[t]["kąt"], 8, delta=1)

    def test_ocr_nie_gubi_wierszy(self):
        """Ukośny znak wodny albo krótki dopisek nie może usunąć wierszy skanu, które leżą w jego ramce."""
        g.skan(self.p, dopisek="Beton C30/37")
        self.czytaj()
        x0, y0, x1, y1 = (v / MM * 300 / 72 for v in self.typ("TEKST")[0].geometria["ramka"])
        linie = [("Beton C3O/37", (x0, y0, x1, y1)), ("Poz. 1 Sciana nosna 24 cm", (x0 - 300, y0, x1 + 300, y1))]
        self.assertEqual([o.tekst for o in self.ocr(linie)], ["Poz. 1 Sciana nosna 24 cm"])
        self.assertIn("pominięto wierszy OCR zgodnych z warstwą tekstową: 1", self.powody("informacja"))

    def test_ocr_mimo_obcej_warstwy(self):
        g.skan(self.p, warstwa="xx")
        self.assertEqual([o.tekst for o in self.ocr([("Beton", (10, 10, 90, 40))])], ["Beton"])
        self.assertEqual(self.typ("STRONA")[0].status, "niepewny")


class Dopelnienie(Baza):
    """Ścieżki, których celowe zepsucie nie było wcześniej wykrywane."""
    OBRAZ = g.strumien(b"\0\xff", "/Type /XObject /Subtype /Image /Width 2 /Height 1 /BitsPerComponent 8 /ColorSpace /DeviceGray")

    def podmien(self, ob, nazwa, f):
        p = mock.patch.object(ob, nazwa, f)
        p.start()
        self.addCleanup(p.stop)

    def test_bilans_obrazow(self):
        k = {"zasoby": "/Font << /F1 5 0 R >> /XObject << /I 6 0 R >>", "dodatkowe": {6: self.OBRAZ}}
        tresc = g.tekst(50, 50, "A") + "q 50 0 0 20 10 10 cm /I Do Q q 50 0 0 20 90 10 cm /I Do Q"
        self.zloz(tresc, **k)
        self.assertEqual(self.z.bilans["obrazy"], {"w_źródle": 2, "w_wyniku": 2})
        czytaj = silnik.glowny.czytaj

        def bez_obrazu(*a):
            s = czytaj(*a)
            s.obrazy.pop()
            return s
        self.podmien(silnik.glowny, "czytaj", bez_obrazu)
        self.czytaj()
        self.assertFalse(self.z.bilans["zgodny"])
        self.podmien(silnik.kontrolny.Dokument, "tresc", mock.Mock(side_effect=TypeError))
        self.czytaj()
        self.assertNotIn("obrazy", self.z.bilans)
        self.assertIn("czytnik kontrolny nie odczytał strony", self.powody("niepewny"))

    def test_bilans_stron_i_zalacznikow(self):
        ob = g.jedna(g.tekst(50, 50, "A"))
        ob[2], ob[6] = "<< /Type /Pages /Kids [3 0 R 6 0 R] /Count 1 >>", ob[3]  # błędna liczba stron w pliku
        g.zloz(self.p, ob)
        self.czytaj()
        self.assertEqual(self.z.bilans["strony"]["w_źródle"], 2)
        self.assertTrue(len(self.typ("STRONA")) == 2 or not self.z.bilans["zgodny"])
        ob[2], ob[6] = "<< /Type /Pages /Kids [3 0 R 2 0 R] /Count 1 >>", "<< >>"  # drzewo zapętlone
        g.zloz(self.p, ob)
        self.czytaj()
        self.assertEqual(self.z.bilans["strony"]["w_źródle"], 1)
        plik = {6: "<< /Kids [7 0 R] >>", 7: "<< /Names [(k) 8 0 R] /Limits [(k) (k)] >>", 8: "<< /Type /Filespec /F (a.xlsx) /EF << /F 9 0 R >> >>", 9: g.strumien("PK")}
        self.zloz(g.tekst(50, 50, "A"), katalog="/Names << /EmbeddedFiles 6 0 R >>", dodatkowe=plik)
        self.assertEqual([o.tekst for o in self.typ("ZAŁĄCZNIK")], ["a.xlsx"])
        self.podmien(silnik.kontrolny.Dokument, "zalaczniki", lambda s: [])
        self.czytaj()
        self.assertFalse(self.z.bilans["zgodny"])

    def test_strona_nieodczytana(self):
        g.opis(self.p)
        czytaj = silnik.glowny.czytaj
        self.podmien(silnik.glowny, "czytaj", lambda pdf, i: czytaj(pdf, i) if i else self.blad())
        self.czytaj()
        self.assertEqual([o.status for o in self.typ("STRONA")], ["nieodczytany", "odczytany"])
        self.assertIn("nie udało się odczytać strony", self.powody("nieodczytany"))
        self.assertFalse(self.z.bilans["zgodny"])  # odnośnik z pierwszej strony przepadł
        zapisz(self.w, self.p)

    def blad(self):
        raise silnik.pdfium.PdfiumError("x")

    def test_dziennik_i_zmiana_oryginalu(self):
        import logging
        self.podmien(silnik.kontrolny.Dokument, "tabele", lambda s, i: logging.getLogger("pdfminer.x").warning("dziwne dane") or [])
        self.podmien(silnik, "odcisk", lambda p: "inny")
        self.zloz(g.tekst(50, 50, "A"))
        self.assertIn("pdfminer: dziwne dane", self.powody("ostrzeżenie"))
        self.assertIn("oryginalny plik zmienił się", " ".join(self.w.wnioski()))

    def test_oznaczenia_strony(self):
        self.zloz(g.tekst(50, 50, "A") + g.tekst(-300, 50, "OBOK"), "/Rotate 90", katalog="/PageLabels << /Nums [0 << /P (K-) /St 7 /S /D >>] >>")
        s, = self.typ("STRONA")
        self.assertEqual((s.geometria["obrót"], s.wlasciwosci["numer_na_stronie"]), (90, "K-7"))
        self.assertEqual({o.tekst: o.wlasciwosci.get("niewidoczny") for o in self.typ("TEKST")}, {"A": None, "OBOK": "poza stroną"})

    def test_formularz_xfa_i_podpis(self):
        self.zloz(g.tekst(50, 50, "A"), "/Annots [6 0 R]", katalog="/AcroForm << /Fields [6 0 R] /XFA 8 0 R >>", dodatkowe={
            6: "<< /Type /Annot /Subtype /Widget /FT /Sig /T (podpis) /V 7 0 R /Rect [10 10 90 30] >>",
            7: "<< /Type /Sig /Filter /Adobe.PPKLite /Contents <00> /ByteRange [0 1 2 3] >>", 8: g.strumien("<xdp/>")})
        self.assertIn("formularz XFA", self.powody("nieodczytany"))
        self.assertIn("podpisów cyfrowych: 1", self.powody("informacja"))
        self.assertEqual(self.typ("ADNOTACJA")[0].status, "częściowy")

    def test_adnotacja_z_plikiem_i_ukryta(self):
        self.zloz(g.tekst(50, 50, "A"), "/Annots [6 0 R 8 0 R]", dodatkowe={
            6: "<< /Type /Annot /Subtype /FileAttachment /Rect [1 1 9 9] /FS << /F (kosztorys.xls) /EF << /F 7 0 R >> >> >>", 7: g.strumien("zz"),
            8: b"<< /Type /Annot /Subtype /Text /Rect [1 1 9 9] /F 2 /Contents (\xef\xbb\xbf\xc5\x9bciana) >>"})
        self.assertEqual([(o.tekst, o.status) for o in self.typ("ZAŁĄCZNIK")], [("kosztorys.xls", "nieodczytany")])
        self.assertEqual([(o.tekst, o.ukryty) for o in self.typ("ADNOTACJA")], [(None, False), ("ściana", True)])

    def test_ocr_zatrzymany_raz(self):
        g.opis(self.p)
        ob = g.jedna("0 0 m 9 9 l S")
        ob[2], ob[6] = "<< /Type /Pages /Kids [3 0 R 6 0 R] /Count 2 >>", ob[3]
        g.zloz(self.p, ob)
        f = mock.Mock(return_value=(1, "awaria OCR"))
        self.podmien(ocr, "uruchom", f)
        self.czytaj(ocr=True)
        self.assertEqual((f.call_count, [o.status for o in self.typ("STRONA")]), (1, ["nieodczytany"] * 2))
        self.assertIn("awaria OCR. Skanów od tej strony nie czytano", self.powody("nieodczytany"))

    def test_bez_zadnego_spisu_stron(self):
        g.opis(self.p, None, "wlasciciel")  # zaszyfrowany: surowe bajty nie dają spisu
        self.podmien(silnik.kontrolny, "Dokument", mock.Mock(side_effect=ValueError))
        self.czytaj()
        self.assertIn("liczby stron nie sprawdzono", self.powody("niepewny"))

    def test_znak_spoza_bmp(self):
        mapa = g.strumien("begincmap 1 begincodespacerange <0000> <FFFF> endcodespacerange 1 beginbfchar <0024> <D835DC34> endbfchar endcmap")
        self.zloz("BT /F2 12 Tf 50 50 Td <00240024> Tj ET", zasoby="/Font << /F2 6 0 R >>",
                  dodatkowe={6: Znaki.T0 % "/ToUnicode 9 0 R", **Znaki.CID, 9: mapa})
        self.assertEqual([(o.tekst, o.status) for o in self.typ("TEKST")], [("\U0001d434" * 2, "odczytany")])

    def test_cieniowanie(self):
        self.zloz(g.tekst(50, 50, "A") + "/S sh", zasoby="/Font << /F1 5 0 R >> /Shading << /S << /ShadingType 2 /ColorSpace /DeviceGray /Coords [0 0 9 9] "
                  "/Function << /FunctionType 2 /Domain [0 1] /C0 [0] /C1 [1] /N 1 >> >> >>")
        self.assertEqual([o.geometria["cieniowania"] for o in self.typ("WEKTORY")], [1])

    def test_obraz_w_obroconym_formularzu(self):
        # kwadrat 100 × 100 obrócony o 45° wokół (300, 200): przekątna 141,42, więc x od 229,29 do 370,71 i y od 200 do 341,42
        f = g.strumien("q 100 0 0 100 0 0 cm /I Do Q", "/Type /XObject /Subtype /Form /BBox [0 0 100 100] /Resources << /XObject << /I 7 0 R >> >>")
        self.zloz(g.tekst(5, 5, "A") + "q .7071068 .7071068 -.7071068 .7071068 300 200 cm /B Do Q", zasoby="/Font << /F1 5 0 R >> /XObject << /B 6 0 R >>",
                  dodatkowe={6: f, 7: self.OBRAZ})
        self.blisko(self.typ("OBRAZ")[0].geometria["ramka"], [x * MM for x in (229.29, 58.58, 370.71, 200)])

    def test_warstwy_domyslnie_wylaczone(self):
        self.zloz("/OC /M1 BDC " + g.tekst(50, 50, "A") + "EMC /OC /M2 BDC " + g.tekst(50, 90, "B") + "EMC", zasoby=CicheBledy.WARSTWY,
                  katalog="/OCProperties << /OCGs [6 0 R 7 0 R] /D << /BaseState /OFF /ON [7 0 R] >> >>",
                  dodatkowe={6: "<< /Type /OCG /Name (a) >>", 7: "<< /Type /OCG /Name (b) >>"})
        self.assertEqual({o.tekst: o.ukryty for o in self.typ("TEKST")}, {"A": True, "B": False})

    def test_brak_obiektu_i_warstwa_formularza(self):
        f = g.strumien("0 0 m 9 9 l S", "/Type /XObject /Subtype /Form /BBox [0 0 9 9] /OC 7 0 R")
        self.zloz(g.tekst(50, 50, "A") + "/B Do /Z Do", zasoby="/Font << /F1 5 0 R >> /XObject << /B 6 0 R /Z 99 0 R >>",
                  dodatkowe={6: f, 7: "<< /Type /OCG /Name (a) >>"})
        self.assertIn("obiekt „Z” jest wskazany w pliku, ale go nie ma", self.powody("częściowy"))
        self.assertIn("formularz „B” ma własną warstwę", self.powody("częściowy"))

    def test_tabela_z_brakujaca_komorka(self):
        # siatka 2 × 2 bez prawej i dolnej krawędzi pola D
        t = "100 100 m 100 140 l S 180 100 m 180 140 l S 260 120 m 260 140 l S 100 140 m 260 140 l S 100 120 m 260 120 l S 100 100 m 180 100 l S\n"
        for n, (x, y) in {"A": (105, 125), "B": (185, 125), "C": (105, 105), "D": (185, 105)}.items():
            t += g.tekst(x, y, n)
        self.zloz(t)
        self.assertEqual(self.typ("TABELA")[0].wlasciwosci["komórki"][1][0], "C")
        self.assertIn("w obrysie tabeli, ale poza komórkami", self.powody("niepewny"))

    def test_niepewny_tekst_w_tabeli(self):
        self.zloz(g.siatka(100, 100, 80, 20, 2, 2) + g.tekst(105, 125, "A") + "BT /F2 10 Tf 185 125 Td (AB) Tj ET", zasoby="/Font << /F1 5 0 R /F2 6 0 R >>",
                  dodatkowe={6: "<< /Type /Font /Subtype /Type1 /BaseFont /Rys2 /Encoding << /Type /Encoding /Differences [65 /g1 /g2] >> >>"})
        self.assertEqual(self.typ("TABELA")[0].status, "niepewny")
        self.assertIn("tabela zawiera tekst niepewny", self.powody("niepewny"))

    def test_bledna_skladnia_obiektu(self):
        """Jeden zepsuty obiekt nie może przerwać odczytu całego pliku ani zniknąć bez wpisu."""
        self.zloz(g.tekst(50, 50, "A"), "/Annots [6 0 R] /VP 7 0 R", zasoby="/Font << /F1 5 0 R >> /XObject << /X 8 0 R >>", dodatkowe={
            6: "<< /Type /Annot /Subtype /Text /Contents >>", 7: "[ << /BBox ] >>", 8: "<< /Type /XObject /Subtype >>"})
        self.assertEqual(self.teksty(), ["A"])
        self.assertRegex(self.powody("niepewny"), "obiekt [678] ma błędną składnię")

    def test_spis_surowy_niemozliwy(self):
        d = b"%PDF-1.5\n4 0 obj<</Type/Page>>endobj 9 0 obj << /Type /ObjStm /N 1 /First 4 /Filter /FlateDecode >> stream\nzepsute\nendstream endobj"
        self.assertIsNone(surowy.strony(d))


class WierszPolecen(Baza):
    def w_(self, *a):
        with mock.patch("builtins.print") as d, mock.patch.object(rejestr, "MODULY", ("cad", "dokumenty")):
            kod = main.wiersz([*map(str, a), "--wynik", str(self.t / "wy")])
        return kod, " ".join(str(c.args[0]) for c in d.call_args_list)

    def test_kody(self):
        g.opis(self.p, "tajne", "w")
        self.assertEqual(self.w_(self.p)[0], 2)
        kod, t = self.w_(self.p, "--haslo", "tajne")
        self.assertEqual(kod, 0)
        self.assertIn("Stron: 2.", t)
        d = json.loads(next((self.t / "wy").glob("*/dane.json")).read_text("utf-8"))
        self.assertEqual((d["modul"], d["format"], d["oryginał_nietknięty"]), ("dokumenty", "PDF", True))
        self.assertEqual(self.w_(self.p, "--kodowanie", "cp1250")[0], 2)
        g.opis(self.p)
        self.p.write_bytes(self.p.read_bytes()[:-8])
        self.assertEqual(self.w_(self.p)[0], 1)


if __name__ == "__main__":
    unittest.main()
