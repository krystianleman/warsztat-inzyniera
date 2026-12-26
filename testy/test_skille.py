"""Źródła skilli: zasady wspólne, istniejące polecenia, listy i opcje. Tekst, który odsyła do czegoś, czego program nie ma, to błąd."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

import test_rdzen  # noqa: F401  (ustawia ścieżkę do kodu)
from rdzen import rejestr

SKL = Path(__file__).resolve().parent.parent / "skladanie"
KOD = Path(rejestr.__file__).resolve().parent.parent


class Skille(unittest.TestCase):
    def setUp(self):
        self.zasady = (SKL / "zasady.md").read_text("utf-8")
        self.skille = {p.stem: p.read_text("utf-8") for p in (SKL / "skille").glob("*.md")}

    def test_naglowki_i_zasady(self):
        self.assertEqual(len(self.skille), 10)
        for n, t in self.skille.items():
            with self.subTest(n):
                self.assertRegex(t, rf"^---\nname: {n}\ndescription: .+\n---\n")
                self.assertEqual(t.count("{{ZASADY}}"), 1)

    def test_folder_szukany_tylko_u_siebie(self):
        """Próba na agencie 2026-12-26: folder o tej samej nazwie na innym dysku został wzięty za właściwy."""
        for t in ("jest w bieżącym katalogu", "Nie przeszukuj dysków", "zapytaj o ścieżkę"):
            self.assertIn(t, self.zasady)

    def test_opcje_istnieja(self):
        kod = "\n".join(p.read_text("utf-8") for p in KOD.rglob("*.py"))
        for n, t in {**self.skille, "zasady": self.zasady}.items():
            for o in sorted(set(re.findall(r"(?<![\w-])--[a-z][a-z-]+", t))):
                with self.subTest(n, opcja=o):
                    self.assertTrue(f'"{o}"' in kod or o[2:] in ("typ", "warstwa", "miejsce", "status", "nazwa", "kategoria"), o)

    def test_polecenia_istnieja(self):
        pomoc = subprocess.run([sys.executable, "-X", "utf8", KOD / "main.py"], capture_output=True, text=True, encoding="utf-8").stdout
        pomoc += (KOD / "warsztat.py").read_text("utf-8")
        for n, t in {**self.skille, "zasady": self.zasady}.items():
            for c in sorted(set(re.findall(r"`warsztat ([a-z]+)", t))):
                with self.subTest(n, polecenie=c):
                    self.assertRegex(pomoc, rf"\b{c}\b")


if __name__ == "__main__":
    unittest.main()
