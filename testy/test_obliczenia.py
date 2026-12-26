"""Obliczenia pomocnicze. Wartości oczekiwane: wzory podręcznikowe liczone w teście, tablice wyrobów hutniczych i concreteproperties."""
import copy
import io
import json
import math
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import openpyxl

import test_rdzen  # ustawia ścieżkę do kodu
import main
from obliczenia import silnik, wejscie
from obliczenia.wspolne import DOPISEK
from rdzen import rejestr
from rdzen.narzedzia import BladCzytnika, odcisk
from rdzen.pytaj import pytaj
from rdzen.zapis import zapisz

W = Path(__file__).resolve().parent / "wzorce_obliczenia"
EI = 210e6 * 83560000e-12  # kN·m²


def wzor(nazwa):
    return json.loads((W / nazwa).read_text("utf-8"))


class Baza(test_rdzen.Baza):
    def licz(self, d, **k):
        p = self.t / "o.json"
        p.write_bytes(d if isinstance(d, bytes) else (d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)).encode())
        return silnik.przetworz(p, **k)

    def jedno(self, plik, nr=0, **zmiany):
        d = wzor(plik)
        d["zadania"] = [{**d["zadania"][nr], **zmiany}]
        return d

    def w(self, wynik, typ, element="", komb=None, zad=None):
        t = [x for x in wynik.dane.wyniki if x["typ"] == typ and x["element"] == element and komb in (None, x["kombinacja"]) and zad in (None, x["miejsce"])]
        self.assertEqual(len(t), 1, (typ, element, len(t)))
        return t[0]

    def rowne(self, a, b, wzgl=1e-6):
        self.assertAlmostEqual(a, b, delta=abs(b) * wzgl + 1e-9)

    def odmowa(self, d, *fragmenty):
        """Zadanie wstrzymane: brak liczb, powód w raporcie, bilans nadal domknięty."""
        w = self.licz(d)
        self.assertEqual(w.dane.wyniki, [])
        t = " | ".join(p.powod for p in w.dane.problemy if p.kategoria == "nieodczytany")
        for f in (*fragmenty, "ZADANIA NIE POLICZONO"):
            self.assertIn(f, t)
        self.assertTrue(w.dane.bilans["zgodny"], w.dane.bilans)
        self.assertTrue(w.do_sprawdzenia())
        return w


class Rozpoznanie(Baza):
    def test_wzorce_i_obce(self):
        for p in W.glob("*.json"):
            self.assertEqual(silnik.rozpoznaj(p), "OBLICZENIA", p.name)
        zn = '"format": "warsztat-obliczenia"'
        for t, jest in (("{%s}" % zn, True), ("\ufeff { %s, " % zn, True), ('{"zadania": [], %s}' % zn, True), ('{"zadania": [], %s' % zn, False),
                        ('{"dane": {%s}}' % zn, False), ("[%s]" % zn[10:], False), ('{"format": "OBLICZENIA"}', False), ("", False), ("<IFC/>", False),
                        ("tekst %s" % zn, False), ('{"a": "%s"}' % zn.replace('"', ""), False)):
            with self.subTest(t):
                p = self.t / "x.txt"
                p.write_text(t, "utf-8")
                self.assertEqual(silnik.rozpoznaj(p), "OBLICZENIA" if jest else None)

    def test_wlasny_wynik_to_nie_wejscie(self):
        w = silnik.przetworz(W / "zelbet.json")
        self.assertIsNone(silnik.rozpoznaj(zapisz(w, "a.json", self.t) / "dane.json"))


class Przekroje(Baza):
    @classmethod
    def setUpClass(cls):
        cls.p = silnik.przetworz(W / "przekroje.json")

    def g(self, zad, typ):
        return self.w(self.p, typ, zad=zad)["wartosc"]

    def test_prostokat(self):
        b, h, z = 200, 400, "Prostokąt 200x400"
        seria = sum(math.tanh(n * math.pi * h / 2 / b) / n ** 5 for n in range(1, 40, 2))  # Saint-Venant
        for typ, v in (("A", b * h), ("I_y", b * h ** 3 / 12), ("I_z", h * b ** 3 / 12), ("W_el,y,g", b * h ** 2 / 6), ("W_pl,y", b * h ** 2 / 4),
                       ("W_pl,z", h * b ** 2 / 4), ("i_y", h / 12 ** 0.5), ("z_c", 200), ("y_c", 100), ("I_yz", 0)):
            self.rowne(self.g(z, typ), v)
        self.rowne(self.g(z, "I_t"), h * b ** 3 / 3 * (1 - 192 * b / math.pi ** 5 / h * seria), 1e-3)

    def test_dwuteownik_tablice(self):
        """IPE 300 z tablic wyrobów (EN 10365), wartości zaokrąglone; I_t w tablicach jest ze wzoru przybliżonego."""
        for typ, v, dokl in (("A", 5381, 5e-4), ("I_y", 8356e4, 5e-4), ("I_z", 603.8e4, 5e-4), ("W_el,y,d", 557.1e3, 5e-4), ("W_pl,y", 628.4e3, 5e-4),
                             ("W_pl,z", 125.2e3, 5e-4), ("i_z", 33.5, 1e-3), ("I_t", 20.12e4, 0.03), ("I_w", 125.9e9, 0.02)):
            self.rowne(self.g("IPE 300", typ), v, dokl)

    def test_dwuteownik_bez_wyokraglen(self):
        h, b, tw, tf = 300, 150, 8, 12
        w = self.licz(self.jedno("przekroje.json", ksztalt={"rodzaj": "dwuteownik", "h": h, "b": b, "tw": tw, "tf": tf, "r": 0}))
        s = h - 2 * tf
        for typ, v in (("A", 2 * b * tf + s * tw), ("I_y", (b * h ** 3 - (b - tw) * s ** 3) / 12), ("I_z", (2 * tf * b ** 3 + s * tw ** 3) / 12),
                       ("W_pl,y", b * tf * (h - tf) + tw * s ** 2 / 4)):
            self.rowne(self.w(w, typ)["wartosc"], v)

    def test_rura_katownik_skrzynka(self):
        d, w = 168.3, 152.3
        self.rowne(self.g("Rura 168,3x8", "A"), math.pi / 4 * (d ** 2 - w ** 2), 2e-4)
        self.rowne(self.g("Rura 168,3x8", "I_t"), math.pi / 32 * (d ** 4 - w ** 4), 1e-3)
        self.rowne(self.g("Skrzynka 200x300", "I_y"), (200 * 300 ** 3 - 160 * 260 ** 3) / 12)
        # kątownik jako dwa prostokąty: 60x10 na dole i 10x90 nad nim
        cz = ((60, 10, 30, 5), (10, 90, 5, 55))
        a = sum(b * h for b, h, _, _ in cz)
        yc, zc = (sum(c[0] * c[1] * c[i] for c in cz) / a for i in (2, 3))
        iy = sum(b * h ** 3 / 12 + b * h * (z - zc) ** 2 for b, h, _, z in cz)
        iz = sum(h * b ** 3 / 12 + b * h * (y - yc) ** 2 for b, h, y, _ in cz)
        iyz = sum(b * h * (y - yc) * (z - zc) for b, h, y, z in cz)
        k = "Kątownik 100x60x10"
        for typ, v in (("y_c", yc), ("z_c", zc), ("I_y", iy), ("I_z", iz), ("I_yz", iyz), ("I_1", (iy + iz) / 2 + math.hypot((iy - iz) / 2, iyz))):
            self.rowne(self.g(k, typ), v)

    def test_wskazniki_niesymetryczne(self):
        """Kątownik: W po każdej stronie osobno, W = I / odległość skrajnego włókna."""
        k = "Kątownik 100x60x10"
        yc, zc, iy, iz = (self.g(k, x) for x in ("y_c", "z_c", "I_y", "I_z"))  # sprawdzone rachunkiem w teście wyżej
        for typ, v in (("W_el,y,g", iy / (100 - zc)), ("W_el,y,d", iy / zc), ("W_el,z,p", iz / (60 - yc)), ("W_el,z,l", iz / yc)):
            self.rowne(self.g(k, typ), v)

    def test_slaba_zbieznosc(self):
        from obliczenia import przekroje
        prawdziwa = przekroje._siatka

        def siatka(g, dzielnik):
            s = prawdziwa(g, dzielnik)
            return s if dzielnik > 1000 else mock.Mock(get_j=lambda: s.get_j() * 1.05, get_gamma=lambda: s.get_gamma() * 0.9)
        with mock.patch.object(przekroje, "_siatka", siatka):
            t = [p.powod for p in self.licz(self.jedno("przekroje.json")).dane.problemy if p.kategoria == "niepewny"]
        self.assertEqual([x[:18] for x in t], ["I_t zmienia się o ", "I_w zmienia się o "])
        self.assertIn("4.8%", t[0])  # 1/1,05 − 1
        self.assertIn("10.0%", t[1])

    def test_kat_osi_glownej(self):
        """Prostokąt 20x100 obrócony o 30° przeciwnie do zegara: oś najsztywniejsza też obrócona o +30°."""
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        pkt = [[x * c - y * s, x * s + y * c] for x, y in ((0, 0), (20, 0), (20, 100), (0, 100))]
        w = self.licz(self.jedno("przekroje.json", ksztalt={"rodzaj": "wielokat", "punkty": pkt, "otwory": []}))
        self.rowne(self.w(w, "alfa_1")["wartosc"], 30, 1e-6)
        self.rowne(self.w(w, "I_1")["wartosc"], 20 * 100 ** 3 / 12)
        self.rowne(self.w(w, "I_2")["wartosc"], 100 * 20 ** 3 / 12)

    def test_ceownik_i_jednostki(self):
        d = self.jedno("przekroje.json", ksztalt={"rodzaj": "ceownik", "h": 20, "b": 8, "tw": 1, "tf": 1.2, "r": 0})
        d["jednostki"]["przekroj"] = "cm"
        w = self.licz(d)
        a = 2 * 8 * 1.2 + 17.6
        self.rowne(self.w(w, "A")["wartosc"], a)
        self.rowne(self.w(w, "y_c")["wartosc"], (2 * 8 * 1.2 * 4 + 17.6 * 0.5) / a)
        self.assertEqual(self.w(w, "I_y")["jednostka"], "cm^4")
        self.rowne(self.w(w, "I_y")["wartosc"], (8 * 20 ** 3 - 7 * 17.6 ** 3) / 12)

    def test_zle_ksztalty(self):
        for k, t in (({"rodzaj": "rura", "d": 100, "t": 50}, "sprzeczne"), ({"rodzaj": "dwuteownik", "h": 100, "b": 50, "tw": 5, "tf": 45, "r": 10}, "sprzeczne"),
                     ({"rodzaj": "dwuteownik", "h": 100, "b": 50, "tw": 5, "tf": 8}, "brak pola „r”"), ({"rodzaj": "trapez"}, "„rodzaj”"),
                     ({"rodzaj": "wielokat", "punkty": [[0, 0], [10, 10], [10, 0], [0, 10]], "otwory": []}, "przecina"),
                     ({"rodzaj": "wielokat", "punkty": [[0, 0], [10, 0], [10, 10]], "otwory": [[[0, 0], [1, 0], [1, 1]]]}, "otwór nr 1"),
                     ({"rodzaj": "prostokat", "b": -5, "h": "10"}, "liczba dodatnia, jest -5"), ({"rodzaj": "prostokat", "b": True, "h": 1}, "jest True")):
            with self.subTest(k):
                self.odmowa(self.jedno("przekroje.json", ksztalt=k), t)


class Ramy(Baza):
    @classmethod
    def setUpClass(cls):
        cls.r = silnik.przetworz(W / "belki_i_ramy.json")

    def g(self, zad, typ, el, komb="CHAR"):
        return self.w(self.r, typ, el, komb, zad)

    def test_swobodnie_podparta(self):
        z, l, a, q, p = "Belka swobodnie podparta", 6, 2, 13.5, 18  # SGN: 1,35·10 i 1,5·12
        ra, rb = q * l / 2 + p * (l - a) / l, q * l / 2 + p * a / l
        self.rowne(self.g(z, "R_y", "A", "SGN")["wartosc"], ra)
        self.rowne(self.g(z, "R_y", "B", "SGN")["wartosc"], rb)
        x0 = (ra - p) / q  # siła poprzeczna zeruje się za siłą skupioną
        m = self.g(z, "M_max", "B1", "SGN")
        self.assertGreater(x0, a)
        self.rowne(m["wartosc"], ra * x0 - p * (x0 - a) - q * x0 ** 2 / 2)
        self.assertAlmostEqual(m["x"], x0, delta=1e-3)
        self.rowne(self.g(z, "V_max", "B1", "SGN")["wartosc"], ra)
        self.rowne(self.g(z, "V_min", "B1", "SGN")["wartosc"], -rb)
        self.rowne(self.g(z, "M_min", "B1", "SGN")["wartosc"], 0)

    def test_ugiecie(self):
        d = self.jedno("belki_i_ramy.json")
        d["zadania"][0]["obciazenia"][1]["P"] = 0
        v = self.w(self.licz(d), "v_min", "B1", "CHAR")
        self.rowne(v["wartosc"], -5 * 10 * 6 ** 4 / 384 / EI * 1000)
        self.assertAlmostEqual(v["x"], 3, delta=1e-3)
        self.assertEqual((v["jednostka"], v["zapis"]), ("mm", "-9.617"))  # rachunek ręczny: 9,6167 mm

    def test_zapis(self):
        from obliczenia.wspolne import zapis
        for v, t in ((45, "45.00"), (-0.0096167, "-0.009617"), (83560000, "83560000"), (12345.6, "12346"), (0, "0"), (-1e-15, "0"), (None, None), (999.96, "1000.0")):
            self.assertEqual(zapis(v), t)

    def test_wspornik(self):
        z, p, l = "Wspornik", 20, 3
        for typ, el, v in (("R_m", "A", p * l), ("R_y", "A", p), ("M_min", "B1", -p * l), ("u_y", "B", -p * l ** 3 / 3 / EI * 1000), ("fi", "B", -p * l ** 2 / 2 / EI), ("V_max", "B1", p)):
            self.rowne(self.g(z, typ, el)["wartosc"], v)

    def test_dwuprzeslowa(self):
        z, q, l = "Belka dwuprzęsłowa", 16, 5
        for typ, el, v in (("R_y", "A", 3 / 8 * q * l), ("R_y", "B", 10 / 8 * q * l), ("R_y", "C", 3 / 8 * q * l), ("M_min", "B1", -q * l * l / 8), ("M_max", "B2", 9 / 128 * q * l * l)):
            self.rowne(self.g(z, typ, el)["wartosc"], v)
        self.assertAlmostEqual(self.g(z, "M_max", "B1")["x"], 3 / 8 * l, delta=1e-3)

    def test_rama_dwuprzegubowa(self):
        """Wzór z tablic dla ram: M naroża = −qL²/(4(2k+3)), k = (I rygla/I słupa)·h/L, H = |M|/h."""
        z, q, l, h = "Rama dwuprzegubowa", 15, 8, 4
        m = q * l * l / 4 / (2 * h / l + 3)
        self.rowne(self.g(z, "R_x", "A")["wartosc"], m / h, 1e-5)
        self.rowne(self.g(z, "R_x", "D")["wartosc"], -m / h, 1e-5)
        self.rowne(self.g(z, "M_min", "R")["wartosc"], -m, 1e-5)
        self.rowne(self.g(z, "M_max", "R")["wartosc"], q * l * l / 8 - m, 1e-5)
        self.rowne(self.g(z, "N_min", "R")["wartosc"], -m / h, 1e-5)
        self.rowne(self.g(z, "N_max", "S1")["wartosc"], -q * l / 2)

    def test_rownowaga(self):
        for x in self.r.dane.wyniki:
            if x["typ"][0] == "Σ":
                self.assertAlmostEqual(x["wartosc"], 0, delta=1e-6)
        self.assertEqual(sum(x["typ"] == "ΣM" for x in self.r.dane.wyniki), 5)
        x = next(x for x in self.r.dane.wyniki if x["typ"] == "ΣM")  # 1,35·10·6·3 + 1,5·12·2 względem A
        self.assertIn("reakcje 279, obciążenia -279", x["opis"])

    def test_rownowaga_zgloszona(self):
        from obliczenia import ramy
        with mock.patch.object(ramy, "_obciazenie", return_value=([0, -5.0, 0], [5.0, 5.0])):
            w = self.licz(self.jedno("belki_i_ramy.json"))
        self.assertTrue(any("RÓWNOWAGA NIESPEŁNIONA" in p.powod and p.kategoria == "niepewny" for p in w.dane.problemy))
        self.assertIn("RÓWNOWAGA NIESPEŁNIONA", " ".join(w.wnioski()))

    def test_ukosny_pret_i_trapez(self):
        """Pręt 3-4-5 utwierdzony, trapez 2–6 kN/m pionowo na długości 1–4 m: wypadkowa 12 kN, ramię liczone ręcznie."""
        d = self.jedno("belki_i_ramy.json", 1)
        z = d["zadania"][0]
        z["wezly"][1].update(x=3, y=4)
        z["obciazenia"] = [{"rodzaj": "ciagle", "przypadek": "G", "pret": "B1", "kierunek": "Y", "q1": -2, "q2": -6, "x1": 1, "x2": 4},
                           {"rodzaj": "wezlowe", "przypadek": "G", "wezel": "B", "kierunek": "M", "P": 7}]
        w = self.licz(d)
        s = 1 + 3 * (2 + 2 * 6) / (3 * (2 + 6))  # środek ciężkości trapezu wzdłuż pręta
        m = 12 * s * 3 / 5 - 7
        self.rowne(self.w(w, "R_y", "A")["wartosc"], 12)
        self.rowne(self.w(w, "R_m", "A")["wartosc"], m)
        self.rowne(self.w(w, "N_min", "B1")["wartosc"], -12 * 4 / 5)
        self.rowne(self.w(w, "V_max", "B1")["wartosc"], 12 * 3 / 5)
        self.rowne(self.w(w, "M_min", "B1")["wartosc"], -m)
        self.assertFalse(any("RÓWNOWAGA" in p.powod for p in w.dane.problemy))

    def test_przeguby(self):
        """Belka Gerbera: przęsło 4 m, wspornik 1 m, za przegubem 3 m; q na ostatnim odcinku."""
        d = self.jedno("belki_i_ramy.json", 2)
        z = d["zadania"][0]
        z["wezly"] = [{"nazwa": n, "x": x, "y": 0} for n, x in (("A", 0), ("B", 4), ("G", 5), ("C", 8))]
        z["prety"] = [{**z["prety"][0], "nazwa": n, "od": a, "do": b, "polaczenie_od": po, "polaczenie_do": pd} for n, a, b, po, pd in (
            ("P1", "A", "B", "sztywne", "sztywne"), ("P2", "B", "G", "sztywne", "przegub"), ("P3", "G", "C", "przegub", "sztywne"))]
        z["obciazenia"] = [{**z["obciazenia"][0], "pret": "P3", "q1": -8, "q2": -8, "x2": 3}]
        w = self.licz(d)
        self.rowne(self.w(w, "R_y", "C")["wartosc"], 12)
        self.rowne(self.w(w, "M_min", "P1")["wartosc"], -12)
        self.rowne(self.w(w, "R_y", "A")["wartosc"], -3)
        self.rowne(self.w(w, "R_y", "B")["wartosc"], 15)
        ug = -12 * 1 ** 2 * (4 + 1) / 3 / EI * 1000  # siła 12 kN na końcu wspornika 1 m za przęsłem 4 m
        self.rowne(self.w(w, "u_y", "G")["wartosc"], ug)
        self.rowne(self.w(w, "v_min", "P2")["wartosc"], ug)
        self.assertFalse([x for x in w.dane.wyniki if x["typ"] == "fi" and x["element"] == "G"])
        z["obciazenia"].append({"rodzaj": "wezlowe", "przypadek": "G", "wezel": "G", "kierunek": "M", "P": 1})
        self.odmowa(d, "wszystkie pręty mają przegub")

    def test_kratownica(self):
        """Trójkąt równoramienny 2×(3-4-5), 10 kN w wierzchołku: krzyżulec −10/2·5/4, pas 10/2·3/4."""
        d = self.jedno("belki_i_ramy.json", 0)
        z = d["zadania"][0]
        z["wezly"] = [{"nazwa": n, "x": x, "y": y} for n, x, y in (("A", 0, 0), ("B", 6, 0), ("C", 3, 4))]
        z["prety"] = [{**z["prety"][0], "nazwa": a + b, "od": a, "do": b, "polaczenie_od": "przegub", "polaczenie_do": "przegub"} for a, b in ("AB", "AC", "BC")]
        z["obciazenia"] = [{"rodzaj": "wezlowe", "przypadek": p, "wezel": "C", "kierunek": "Y", "P": v} for p, v in (("G", -10), ("Q", 0))]
        w = self.licz(d)
        self.rowne(self.w(w, "N_max", "AC", "CHAR")["wartosc"], -6.25)
        self.rowne(self.w(w, "N_max", "AB", "CHAR")["wartosc"], 3.75)

    def test_niestateczne(self):
        d = self.jedno("belki_i_ramy.json")
        d["zadania"][0]["podpory"][0]["ux"] = False  # przesuw poziomy, którego pionowe obciążenie nie uruchamia
        w = self.odmowa(d, "UKŁAD NIESTATECZNY", "poziomo")
        self.assertIn("NIESTATECZNY", " ".join(w.wnioski()))
        d = self.jedno("belki_i_ramy.json")
        del d["zadania"][0]["podpory"][1]
        self.odmowa(d, "UKŁAD NIESTATECZNY")
        d = self.jedno("belki_i_ramy.json", 3)  # rama z przegubami w narożach
        for p in d["zadania"][0]["prety"]:
            p["polaczenie_do"] = "przegub"
        d["zadania"][0]["prety"][1]["polaczenie_od"] = "przegub"
        self.odmowa(d, "UKŁAD NIESTATECZNY")

    def test_jednostki(self):
        d = self.jedno("belki_i_ramy.json", 1)
        d["jednostki"] = {"dlugosc": "mm", "przekroj": "cm", "sila": "N", "naprezenie": "GPa"}
        z = d["zadania"][0]
        z["materialy"][0]["E"], z["przekroje"][0] = 210, {"nazwa": "IPE 300", "A": 53.81, "I": 8356}
        z["wezly"][1]["x"] = 3000
        z["obciazenia"][0].update(P=-20000, x=3000)
        w = self.licz(d)
        u, m = self.w(w, "u_y", "B"), self.w(w, "R_m", "A")
        self.rowne(u["wartosc"], -1000 * 20 * 27 / 3 / EI)
        self.rowne(m["wartosc"], 60e6)
        self.assertEqual((u["jednostka"], m["jednostka"]), ("mm", "N·mm"))

    def test_bledny_opis(self):
        def zmien(f):
            d = self.jedno("belki_i_ramy.json")
            f(d["zadania"][0])
            return d
        for f, t in ((lambda z: z.pop("kombinacje"), "brak pola „kombinacje”"), (lambda z: z.pop("podpory"), "brak pola „podpory”"),
                     (lambda z: z["kombinacje"][0]["wspolczynniki"].pop("Q"), "nie podaje współczynnika dla: Q"),
                     (lambda z: z["kombinacje"][0]["wspolczynniki"].update(W=1.5), "„W” nie ma na liście „przypadki”"),
                     (lambda z: z["obciazenia"][0].update(x2=7), "obciążenie sięga 7"), (lambda z: z["obciazenia"][0].update(x1=6), "x1 ma być mniejsze"),
                     (lambda z: z["prety"][0].update(do="Z"), "„Z” nie ma na liście „wezly”"), (lambda z: z["wezly"][1].update(x=0), "zerową długość"),
                     (lambda z: z["wezly"].append({"nazwa": "C", "x": 1, "y": 1}), "nie należy do żadnego pręta"),
                     (lambda z: z["wezly"].append(dict(z["wezly"][0])), "powtarza się"), (lambda z: z["podpory"][0].pop("fi"), "brak pola „fi”"),
                     (lambda z: z["podpory"].append(dict(z["podpory"][0])), "więcej niż jedną podporę"),
                     (lambda z: z.update(obciazenie_wiatrem=[]), "nieznane pole „obciazenie_wiatrem”"), (lambda z: z.update(norma="PN-B-03150"), "dozwolone: PN-EN 1990:2004")):
            with self.subTest(t):
                self.odmowa(zmien(f), t)

    def test_podejrzany_model(self):
        d = self.jedno("belki_i_ramy.json")
        z = d["zadania"][0]
        z["prety"].append({**z["prety"][0], "nazwa": "B2", "od": "B", "do": "A"})
        z["obciazenia"].append({**z["obciazenia"][0], "opis": "kopia"})
        z["kombinacje"].append({"nazwa": "ZERO", "stan": "inna", "wspolczynniki": {"G": 0, "Q": 0}})
        z["materialy"].append({"nazwa": "C30/37", "E": 33000})
        z["przypadki"].append({"nazwa": "S"})
        for k in z["kombinacje"]:
            k["wspolczynniki"]["S"] = 0
        w = self.licz(d)
        t = [p.powod for p in w.dane.problemy]
        for f in ("drugi pręt między tymi samymi węzłami", "takie samo obciążenie jest już", "„ZERO” ma same zera", "„C30/37” nie jest użyty", "przypadek „S” nie ma żadnego"):
            self.assertEqual(sum(f in x for x in t), 1, f)
        self.assertIn("Kombinacja „SGN” (SGN): G × 1.35; Q × 1.5; S × 0.", w.dane.obliczenia[0]["zalozenia"])
        t = [p.powod for p in self.licz(self.jedno("belki_i_ramy.json")).dane.problemy if p.kategoria != "informacja"]
        self.assertEqual([x for x in t if not x.startswith("PN-EN 1990:2004: wycofana")], [])

    def test_wezel_na_precie(self):
        """Biblioteka łączy taki węzeł z prętem albo nie, zależnie od zaokrągleń: zadanie ma być wstrzymane, nie policzone."""
        for x, y, wsp in ((3, 0, "leży na pręcie „B1”"), (6, 0, "leży na pręcie „B1”"), (3, 1e-9, "leży na pręcie „B1”")):
            with self.subTest(x=x, y=y):
                d = self.jedno("belki_i_ramy.json")
                z = d["zadania"][0]
                z["wezly"] += [{"nazwa": "C", "x": x, "y": y}, {"nazwa": "D", "x": x, "y": -2}]
                z["podpory"].append({"wezel": "D", "ux": True, "uy": True, "fi": True})
                z["prety"].append({**z["prety"][0], "nazwa": "B2", "od": "D", "do": "C"})
                self.odmowa(d, "węzeł „C” " + wsp)

    def test_slup_przegubowy_bez_stezenia(self):
        """Jeden pręt przegubowy na obu końcach, góra wolna poziomo: po zwolnieniu przegubów zostawała resztkowa „sztywność”."""
        d = self.jedno("belki_i_ramy.json", 1)
        z = d["zadania"][0]
        z["wezly"] = [{"nazwa": "A", "x": -3, "y": 0}, {"nazwa": "B", "x": -3, "y": 5}]
        z["podpory"] = [{"wezel": "A", "ux": True, "uy": True, "fi": False}, {"wezel": "B", "ux": False, "uy": True, "fi": True}]
        z["prety"][0].update(polaczenie_od="przegub", polaczenie_do="przegub")
        z["obciazenia"] = [{"rodzaj": "wezlowe", "przypadek": "G", "wezel": "B", "kierunek": "Y", "P": -10}]
        self.odmowa(d, "UKŁAD NIESTATECZNY", "poziomo")

    def test_sila_na_koncu_ukosnego_preta(self):
        """Długość sqrt(34) m w cm: zaokrąglenie nie może dać siły w pręcie „za” obciążeniem jego końca."""
        d = self.jedno("belki_i_ramy.json", 1)
        d["jednostki"]["dlugosc"] = "cm"
        z = d["zadania"][0]
        for ax, ay, bx, by in ((0, 0, 500, 300), (0, 0, 300, 500), (-400, 0, 100, 300), (100, 300, -400, 0), (200, 0, -100, 500), (0, 0, -300, 500)):
            z["wezly"] = [{"nazwa": "A", "x": ax, "y": ay}, {"nazwa": "B", "x": bx, "y": by}]
            for x in (583.09518948453, math.hypot(bx - ax, by - ay)):
                with self.subTest(b=(ax, ay, bx, by), x=x):
                    z["obciazenia"] = [{"rodzaj": "skupione", "przypadek": "G", "pret": "B1", "kierunek": "Y", "P": -20, "x": x}]
                    w = self.licz(d)
                    n = -20 * (by - ay) / math.hypot(bx - ax, by - ay)  # stała na całym pręcie
                    for t in ("N_min", "N_max"):
                        self.rowne(self.w(w, t, "B1")["wartosc"], n)

    def test_podejrzane_jednostki(self):
        for lista, zm, t in (("materialy", {"E": 210}, "E = 0.21 GPa"), ("przekroje", {"I": 8356}, "I/A² = 0.000289"), ("wezly", None, "promieni bezwładności")):
            d = self.jedno("belki_i_ramy.json")
            z = d["zadania"][0]
            if zm:
                z[lista][0].update(zm)
            else:  # milimetry wpisane jako metry
                z["wezly"][1]["x"] = z["obciazenia"][0]["x2"] = 6000
            with self.subTest(t):
                w = self.licz(d)
                self.assertTrue(any(t in p.powod and p.kategoria in ("niepewny", "ostrzeżenie") for p in w.dane.problemy))
                self.assertTrue(w.do_sprawdzenia())

    def test_slup_poziomo(self):
        """Wspornik pionowy z siłą poziomą: przemieszczenia i reakcje nie zamieniają się kierunkami; reakcja tylko tam, gdzie jest więź."""
        d = self.jedno("belki_i_ramy.json", 1)
        z = d["zadania"][0]
        z["wezly"][1].update(x=0, y=3)
        z["obciazenia"] = [{"rodzaj": "wezlowe", "przypadek": "G", "wezel": "B", "kierunek": "X", "P": 20}]
        w = self.licz(d)
        for t, el, v in (("u_x", "B", 20 * 27 / 3 / EI * 1000), ("u_y", "B", 0), ("fi", "B", -20 * 9 / 2 / EI), ("R_x", "A", -20), ("R_y", "A", 0), ("R_m", "A", 60)):
            self.rowne(self.w(w, t, el)["wartosc"], v)
        self.assertEqual([x["typ"] for x in self.r.dane.wyniki if x["miejsce"] == "Belka swobodnie podparta" and x["element"] == "B" and x["kombinacja"] == "SGN"],
                         ["R_y", "u_x", "u_y", "fi"])

    def test_granica_zmiennosci(self):
        from obliczenia import ramy
        with mock.patch.object(ramy, "SLABY", 2):
            w = self.licz(self.jedno("belki_i_ramy.json"))
        self.assertTrue(any("na granicy geometrycznej" in p.powod and p.kategoria == "niepewny" for p in w.dane.problemy))

    def test_lewo_i_dol(self):
        """Znaki przy pręcie prowadzonym w lewo i w dół: M rozciąga stronę przeciwną do osi y, V = dM/dx."""
        d = self.jedno("belki_i_ramy.json", 1)
        z = d["zadania"][0]
        z["wezly"] = [{"nazwa": "A", "x": 0, "y": 0}, {"nazwa": "B", "x": -3, "y": 0}]
        w = self.licz(d)  # wspornik w lewo, siła w dół: górne włókna rozciągane, moment utwierdzenia zgodny z zegarem
        for t, el, v in (("M_min", "B1", -60), ("V_max", "B1", 20), ("R_m", "A", -60), ("v_min", "B1", -20 * 27 / 3 / EI * 1000)):
            self.rowne(self.w(w, t, el)["wartosc"], v)
        z["wezly"][1].update(x=0, y=-3)
        z["obciazenia"][0].update(kierunek="X", P=20)  # wspornik w dół, siła w prawo, oś y pręta w prawo
        w = self.licz(d)
        for t, el, v in (("M_max", "B1", 60), ("V_min", "B1", -20), ("R_m", "A", -60), ("v_max", "B1", 20 * 27 / 3 / EI * 1000)):
            self.rowne(self.w(w, t, el)["wartosc"], v)


def nosnosc(b, d, as_, fcd, fyd, lam=0.8, eta=1.0):
    y = as_ * fyd / (eta * fcd * b)
    return y / lam, as_ * fyd * (d - y / 2) / 1e6


class Zelbet(Baza):
    def z(self, **k):
        return self.licz(self.jedno("zelbet.json", **k))

    def test_belka(self):
        w = self.z()
        d, a = 500 - 30 - 8 - 10, 4 * math.pi * 100
        x, m = nosnosc(300, d, a, 30 / 1.4, 500 / 1.15)
        self.assertAlmostEqual(m, 223.74, delta=0.01)  # ręcznie: 1256,6·434,78·(452 − 42,5)
        fctm = 0.3 * 30 ** (2 / 3)
        y = d - math.sqrt(d * d - 2 * 180e6 / (300 * 30 / 1.4))
        for typ, v in (("d", d), ("A_s", a), ("x", x), ("M_Rd", m), ("M_Ed/M_Rd", 180 / m), ("f_ctm", fctm), ("A_s,min", 0.26 * fctm / 500 * 300 * d),
                       ("eps_s", 3.5 * (d - x) / x), ("s", (300 - 76 - 80) / 3), ("A_s,req", 300 * 30 / 1.4 * y / (500 / 1.15))):
            self.rowne(self.w(w, typ)["wartosc"], v)
        self.assertTrue(self.w(w, "M_Rd")["norma"] == "PN-EN 1992-1-1:2008")

    def test_wielkosci_pomocnicze(self):
        w = self.z()
        d, a = 452, 4 * math.pi * 100
        x, m = nosnosc(300, d, a, 30 / 1.4, 500 / 1.15)
        for typ, v in (("f_ck", 30), ("f_cd", 30 / 1.4), ("f_yd", 500 / 1.15), ("sigma_s", 500 / 1.15), ("z", d - 0.4 * x), ("x/d", x / d), ("A_s,max", 0.04 * 300 * 500)):
            self.rowne(self.w(w, typ)["wartosc"], v)
        # przezbrojony: równowaga 0,8·x·b·fcd = As·Es·εcu·(d − x)/x sprawdzana z wyników
        w = self.z(klasa_betonu="C20/25", strzemie=1, otulina=27, prety={"liczba": 4, "srednica": 40})
        x, s = (self.w(w, k)["wartosc"] for k in ("x", "sigma_s"))
        self.assertLess(s, 500 / 1.15)
        self.rowne(s, 200000 * 0.0035 * (452 - x) / x)
        self.rowne(0.8 * x * 300 * 20 / 1.4, 4 * math.pi * 400 * s)

    def test_tablica_betonu(self):
        """f_ctm z tablicy klas betonu (zaokrąglone do 0,1 MPa) i dolna granica zbrojenia 0,0013·b·d przy słabym betonie."""
        for klasa, v in (("C12/15", 1.6), ("C20/25", 2.2), ("C30/37", 2.9), ("C50/60", 4.1), ("C55/67", 4.2), ("C70/85", 4.6), ("C90/105", 5.0)):
            with self.subTest(klasa):
                w = self.z(klasa_betonu=klasa)
                self.assertEqual(round(self.w(w, "f_ctm")["wartosc"], 1), v)
        self.rowne(self.w(self.z(klasa_betonu="C20/25"), "A_s,min")["wartosc"], 0.0013 * 300 * 452)
        self.assertIn("większe od maksymalnego", " ".join(p.powod for p in self.z(b=250, h=300, prety={"liczba": 3, "srednica": 40}).dane.problemy))

    def test_inne_jednostki(self):
        """Ten sam przekrój w cm, MN, mm i kPa daje te same wielkości fizyczne."""
        d = self.jedno("zelbet.json", b=30, h=50, otulina=3, strzemie=0.8, prety={"liczba": 4, "srednica": 2}, fyk=500e3, Es=200e6, M_Ed=180)
        d["jednostki"] = {"dlugosc": "mm", "przekroj": "cm", "sila": "MN", "naprezenie": "kPa"}  # 180 MN·mm = 180 kN·m
        w, w0 = self.licz(d), self.z()
        for typ, mn, jed in (("M_Rd", 1, "MN·mm"), ("M_Ed/M_Rd", 1, "–"), ("d", 0.1, "cm"), ("A_s", 0.01, "cm^2"), ("A_s,req", 0.01, "cm^2"), ("f_cd", 1000, "kPa"), ("z", 0.1, "cm")):
            self.rowne(self.w(w, typ)["wartosc"], self.w(w0, typ)["wartosc"] * mn)
            self.assertEqual(self.w(w, typ)["jednostka"], jed)
        d["jednostki"]["dlugosc"], d["zadania"][0]["M_Ed"] = "m", 0.18
        w = self.licz(d)
        self.rowne(self.w(w, "M_Rd")["wartosc"], self.w(w0, "M_Rd")["wartosc"] / 1000)
        self.rowne(self.w(w, "M_Ed/M_Rd")["wartosc"], self.w(w0, "M_Ed/M_Rd")["wartosc"])

    def cp(self, fck, as_, lam, eta, ecu):
        """Ten sam przekrój w concreteproperties: niezależna całkująca biblioteka."""
        from concreteproperties import Concrete, ConcreteLinear, ConcreteSection, RectangularStressBlock, SteelBar, SteelElasticPlastic
        from concreteproperties.pre import add_bar
        from sectionproperties.pre.library import rectangular_section
        bet = Concrete(name="c", density=0, stress_strain_profile=ConcreteLinear(30000), flexural_tensile_strength=0, colour="gray",
                       ultimate_stress_strain_profile=RectangularStressBlock(fck / 1.4, eta, lam, ecu))
        st = SteelBar("s", 0, SteelElasticPlastic(500 / 1.15, 200000, 0.9), "red")
        g = rectangular_section(d=500, b=300, material=bet)
        for i in range(4):
            g = add_bar(g, as_ / 4, st, 60 + 60 * i, 48)
        return abs(ConcreteSection(g).ultimate_bending_capacity().m_x) / 1e6

    def test_wobec_concreteproperties(self):
        for klasa, fck, fi, lam, eta, ecu in (("C30/37", 30, 20, 0.8, 1, 0.0035), ("C20/25", 20, 40, 0.8, 1, 0.0035), ("C70/85", 70, 20, 0.75, 0.9, 0.0026 + 0.035 * 0.2 ** 4)):
            with self.subTest(klasa=klasa, fi=fi):
                w = self.z(klasa_betonu=klasa, strzemie=8 if fi < 36 else 1, otulina=30 if fi < 36 else 27, prety={"liczba": 4, "srednica": fi})
                self.assertEqual(self.w(w, "d")["wartosc"], 452)
                self.rowne(self.w(w, "M_Rd")["wartosc"], self.cp(fck, math.pi * fi ** 2, lam, eta, ecu), 5e-3)

    def test_ostrzezenia(self):
        t = " | ".join(p.powod for p in self.z(M_Ed=400, klasa_betonu="C20/25", strzemie=1, otulina=27, prety={"liczba": 4, "srednica": 40}).dane.problemy)
        self.assertIn("przezbrojony", t)
        self.assertIn("nie ma ekonomicznego", t)
        w = self.z(M_Ed=300)
        self.assertIn("NOŚNOŚĆ PRZEKROCZONA", " ".join(w.wnioski()))
        self.assertIn("mniejsze od minimalnego", " ".join(p.powod for p in self.z(prety={"liczba": 2, "srednica": 8}).dane.problemy))
        for zm, t in (({"otulina": 5}, "otulina 5 mm"), ({"prety": {"liczba": 4, "srednica": 2}}, "średnica pręta 2 mm"), ({"alfa_cc": 0.1}, "alfa_cc = 0.1"),
                      ({"gamma_C": 14}, "gamma_C = 14"), ({"gamma_S": 115}, "gamma_S = 115"), ({"M_Ed": 0.18}, "mniej niż 0,1% nośności"), ({"M_Ed": 0}, "mniej niż 0,1% nośności")):
            with self.subTest(t):
                self.assertIn(t, " ".join(p.powod for p in self.z(**zm).dane.problemy if p.kategoria in ("niepewny", "ostrzeżenie")))
        self.assertEqual([p.powod for p in self.z().dane.problemy if p.kategoria != "informacja" and p.typ != "NORMY"], [])
        self.assertIn("odstęp prętów", " ".join(p.powod for p in self.z(prety={"liczba": 10, "srednica": 16}).dane.problemy))

    def test_braki(self):
        for pole in ("klasa_betonu", "otulina", "kombinacja", "gamma_C", "alfa_cc", "norma", "M_Ed", "Es"):
            d = self.jedno("zelbet.json")
            del d["zadania"][0][pole]
            with self.subTest(pole):
                self.odmowa(d, f"brak pola „{pole}”")
        for k, t in (({"klasa_betonu": "B30"}, "nieznana klasa betonu „B30”"), ({"norma": "PN-EN 1992-1-1:2024-05"}, "dozwolone: PN-EN 1992-1-1:2008"),
                     ({"Es": 200}, "sprawdź jednostkę"), ({"fyk": 0.5}, "sprawdź jednostkę"), ({"gamma_C": 0.9}, "gamma_C mniejsze"), ({"h": 45}, "nie mieszczą się"),
                     ({"prety": {"liczba": 15, "srednica": 20}}, "15 prętów nie mieści się"), ({"prety": {"liczba": 2.5, "srednica": 20}}, "całkowita"), ({"M_Ed": -5}, "nieujemna")):
            with self.subTest(t):
                self.odmowa(self.jedno("zelbet.json", **k), t)


class Plik(Baza):
    def test_wzorce_domkniete(self):
        for n, ob, pol in (("zelbet.json", 4, 4 + 4 + 16 + 2), ("braki.json", None, None), ("przekroje.json", 12, None)):
            w = silnik.przetworz(W / n)
            self.assertTrue(w.dane.bilans["zgodny"], n)
            if ob:
                self.assertEqual(w.dane.bilans["obiekty_json"]["w_źródle"], ob)
            if pol:
                self.assertEqual(w.dane.bilans["pola_json"]["w_źródle"], pol)

    def test_braki_nie_zabieraja_reszty(self):
        w = silnik.przetworz(W / "braki.json")
        self.assertEqual([o["status"] for o in w.dane.obliczenia], ["nie policzone", "nie policzone", "policzone"])
        self.assertEqual({x["miejsce"] for x in w.dane.wyniki}, {"Prostokąt poprawny"})
        t = " ".join(p.powod for p in w.dane.problemy)
        for pole in ("klasa_betonu", "otulina", "kombinacja", "kombinacje", "podpory"):
            self.assertIn(f"brak pola „{pole}”", t)
        self.assertIn("Zadania policzone: 1 z 3.", w.wnioski())

    def test_urwany(self):
        t = (W / "zelbet.json").read_bytes()
        for n in (60, 200, len(t) // 2, len(t) - 4, t.index("ż".encode()) + 1 if "ż".encode() in t else 150):
            with self.subTest(n):
                w = self.licz(t[:n])
                self.assertEqual(silnik.rozpoznaj(self.t / "o.json"), "OBLICZENIA")
                self.assertEqual((w.dane.bilans["zgodny"], w.dane.wyniki), (False, []))
                self.assertIn("PLIK JEST NIEPEŁNY", " ".join(w.wnioski()))
        w = self.licz('{"format": "warsztat-obliczenia", "a": "ż'.encode()[:-1])  # urwany w środku znaku
        self.assertIn("niepełny_plik", w.dane.bilans)

    def test_uszkodzony(self):
        t = (W / "zelbet.json").read_text("utf-8")
        for zle, kom in ((t.replace('"b": 300,', '"b": 300'), "składni JSON w wierszu"), (t.replace("300", "NaN", 1), "NaN"), (t + "}", "składni JSON"), (t.replace("300", "1" * 5000, 1), "tysiącach cyfr"),
                         (t.encode("utf-16"), "UTF-8"), (t.replace('"wersja_formatu": 1', '"wersja_formatu": 2'), "czyta wersję 1"),
                         (t.replace("warsztat-obliczenia", "x"), "to nie jest plik obliczeń"), ("[" * 100000, "zagnieżdżony")):
            with self.subTest(kom), self.assertRaisesRegex(BladCzytnika, kom):
                self.licz(zle)

    def test_kodowanie(self):
        t = (W / "zelbet.json").read_text("utf-8").replace("Belka 30x50", "Belka żółta").encode("cp1250")
        with self.assertRaisesRegex(BladCzytnika, "kodowaniu UTF-8"):
            self.licz(t)
        self.assertEqual(self.licz(t, kodowanie="cp1250").dane.obliczenia[0]["miejsce"], "Belka żółta")

    def test_powtorzony_klucz(self):
        t = (W / "zelbet.json").read_text("utf-8").replace('"b": 300', '"b": 300, "b": 250')
        self.odmowa(t, "pole „b” podano więcej niż raz")

    def test_powtorzony_obiekt(self):
        """Pierwszy z dwóch obiektów o tym samym kluczu ginie przy odczycie JSON: bilans z surowego tekstu ma to wykazać."""
        t = (W / "zelbet.json").read_text("utf-8").replace('"prety": {', '"prety": {"liczba": 2, "srednica": 12}, "prety": {')
        w = self.licz(t)
        self.assertEqual((w.dane.wyniki, w.dane.bilans["zgodny"]), ([], False))
        self.assertEqual(w.dane.bilans["obiekty_json"], {"w_źródle": 5, "w_wyniku": 4})
        self.assertEqual(w.dane.bilans["pola_json"], {"w_źródle": 29, "w_wyniku": 27})
        self.assertTrue(any("pole „prety” podano więcej niż raz" in p.powod for p in w.dane.problemy))

    def test_nazwa_zadania_i_oryginal(self):
        d = wzor("zelbet.json")
        d["zadania"] *= 2
        w = self.licz(d)
        self.assertTrue(any("powtarza się" in p.powod and p.kategoria == "niepewny" and p.uchwyt == "/zadania/1" for p in w.dane.problemy))
        self.assertTrue(w.oryginal_nietkniety)
        with mock.patch.object(silnik, "odcisk", return_value="inny"):
            self.assertIn("oryginalny plik zmienił się", " ".join(self.licz(d).wnioski()))

    def test_opis_tylko_tekstem(self):
        for o in ({"otulina": 50}, ["x"], 5):
            self.odmowa(self.jedno("zelbet.json", opis=o), "pole „opis” ma być tekstem")
        self.assertTrue(self.licz(self.jedno("zelbet.json", opis="uwaga")).dane.wyniki)

    def test_jednostki(self):
        for zm, t in (({"sila": None}, "brak pola „sila”"), ({"sila": "kG"}, "dozwolone: N, kN, MN"), ({"czas": "s"}, "nieznane pole „czas”")):
            d = wzor("zelbet.json")
            d["jednostki"].update(zm)
            d["jednostki"] = {k: v for k, v in d["jednostki"].items() if v}
            self.odmowa(d, t)
        d = wzor("zelbet.json")
        del d["jednostki"]
        w = self.odmowa(d, "brak pola „jednostki”")
        self.assertIn(("Jednostki", "nie podano"), w.podsumowanie())

    def test_dziwna_budowa(self):
        for zad in ([], [5], {"a": 1}, [None, {"typ": ["x"]}], "tekst"):
            with self.subTest(zad):
                d = wzor("zelbet.json")
                d["zadania"] = zad
                w = self.licz(d)
                self.assertEqual(w.dane.wyniki, [])
                self.assertTrue(w.liczba("nieodczytany"))

    def test_mieszane_edycje(self):
        d = wzor("zelbet.json")
        d["zadania"].append({**wzor("belki_i_ramy.json")["zadania"][1], "norma": "PN-EN 1990:2025-10"})
        self.assertTrue(any("miesza Eurokody" in p.powod for p in self.licz(d).dane.problemy))

    def test_blad_biblioteki(self):
        d = wzor("zelbet.json")
        d["zadania"].append(wzor("przekroje.json")["zadania"][0])
        with mock.patch.dict(silnik.LICZ, przekroj=mock.Mock(side_effect=RuntimeError("bum"))):
            w = self.licz(d)
        self.assertEqual([o["status"] for o in w.dane.obliczenia], ["policzone", "nie policzone"])
        self.assertIn("RuntimeError: bum", " ".join(p.powod for p in w.dane.problemy))


class Calosc(Baza):
    def setUp(self):
        super().setUp()
        l = mock.patch.object(rejestr, "MODULY", ("cad", "obliczenia"))
        l.start()
        self.addCleanup(l.stop)

    def wiersz(self, plik):
        with redirect_stdout(io.StringIO()) as s:
            kod = main.wiersz([str(plik), "--wynik", str(self.t)])
        return kod, s.getvalue(), next(iter(self.t.glob("*_odczyt_*")), None)

    def test_wiersz_zapis_pytaj(self):
        p = W / "belki_i_ramy.json"
        przed = odcisk(p)
        kod, t, f = self.wiersz(p)
        self.assertEqual((kod, odcisk(p)), (0, przed))
        self.assertIn(DOPISEK, t)
        self.assertIn(DOPISEK, (f / "raport.html").read_text("utf-8"))
        x = openpyxl.load_workbook(f / "tabele.xlsx")
        self.assertIn(("ZASTRZEŻENIE", DOPISEK), list(x["Podsumowanie"].values))
        w = list(x["Wyniki"].values)
        self.assertEqual({r[-1] for r in w[1:]}, {DOPISEK})
        self.assertIn(("Wspornik", "A", "CHAR", "R_m"), [r[:4] for r in w])
        self.assertAlmostEqual(next(r[4] for r in w if r[:4] == ("Wspornik", "A", "CHAR", "R_m")), 60, delta=1e-6)
        self.assertTrue(all(r[3] and r[4] and r[5] for r in x["Założenia"].values))
        self.assertIn("PN-EN 1993-1-1:2024-10", [r[0] for r in x["Normy"].values])
        d = json.loads((f / "dane.json").read_text("utf-8"))
        self.assertEqual(d["zastrzeżenie"], DOPISEK)

        def q(*a):
            wy = []
            pytaj([str(f), *a], wy.append)
            return wy
        pod = json.loads(q("podsumowanie")[0])
        self.assertEqual((pod["zastrzeżenie"], len(pod["zadania"]), pod["modul"]), (DOPISEK, 4, "obliczenia"))
        wy = q("wyniki", "--miejsce", "Wspornik", "--typ", "R_m")
        self.assertEqual(len(wy), 2)
        self.assertEqual(json.loads(wy[0])["uchwyt"], "/zadania/1/podpory/0")
        self.assertIn("z 1 trafień", q("obiekty", "--uchwyt", "/zadania/1/podpory/0")[-1])
        self.assertIn("z 4 trafień", q("obliczenia")[-1])

    def test_kody(self):
        z = self.t / "urwany.json"
        z.write_bytes((W / "zelbet.json").read_bytes()[:300])
        self.assertEqual(self.wiersz(z)[0], 1)
        z.write_text('{"format": "warsztat-obliczenia" "x": 1}', "utf-8")
        kod, t, _ = self.wiersz(z)
        self.assertEqual(kod, 2)
        self.assertIn("BŁĄD: błąd składni JSON w wierszu 1", t)
        self.assertEqual(self.wiersz(W / "braki.json")[0], 0)


if __name__ == "__main__":
    unittest.main()
