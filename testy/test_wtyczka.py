"""Folder wtyczki wg wymagań katalogu Anthropic (bez binariów i pobierania) oraz uruchamiacz i część instalatora, które ją zastępują."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_rdzen  # noqa: F401  (ustawia ścieżkę do kodu)
import warsztat
from rdzen import INSTALATOR, WERSJA

PROJ = Path(__file__).resolve().parent.parent
KOD = Path(warsztat.__file__).resolve().parent
WT = KOD.parent if (KOD.parent / ".claude-plugin").is_dir() else PROJ / "wydanie" / "wtyczka" / "warsztat-inzyniera"
TEKST = {".py", ".md", ".json", ".txt", ".dxf", ".ps1", ""}


class Folder(unittest.TestCase):
    def setUp(self):
        self.pliki = [p for p in WT.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        self.assertGreater(len(self.pliki), 100, "najpierw zloz.py")

    def test_tylko_tekst_i_male_pliki(self):
        self.assertLessEqual(len(self.pliki), 512)
        for p in self.pliki:
            with self.subTest(p.relative_to(WT)):
                b = p.read_bytes()
                self.assertIn(p.suffix.lower(), TEKST)
                self.assertLess(len(b), 256 * 1024)
                self.assertNotIn(b"\0", b)
                b.decode("utf-8")

    def test_niczego_nie_pobiera(self):
        wzor = re.compile(r"urllib\.request|urlopen|import requests|import socket|http\.client|msiexec|Invoke-WebRequest|WebClient|[\"']pip[\"']|pip install|[\"']venv[\"']|\bcurl\b")
        for p in self.pliki:
            if p.suffix in (".py", ".ps1") or p.name == "SKILL.md":
                with self.subTest(p.relative_to(WT)):
                    self.assertIsNone(wzor.search(p.read_text("utf-8")))

    def test_opis_licencja_wersja(self):
        t = re.sub(r"```.*?```", "", (WT / "README.md").read_text("utf-8"), flags=re.S)
        self.assertGreater(len(t.split()), 40)
        self.assertIn(INSTALATOR, t)
        self.assertIn("GNU GENERAL PUBLIC LICENSE", (WT / "LICENSE").read_text("utf-8"))
        d = json.loads((WT / ".claude-plugin" / "plugin.json").read_text("utf-8"))
        self.assertEqual((d["version"], d["license"]), (WERSJA, "GPL-3.0-or-later"))


class Uruchamiacz(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = Path(t.name)

    def wtyczka(self, *a):
        return subprocess.run([sys.executable, "-B", "-X", "utf8", KOD / "warsztat.py", "--dane", self.t / "dane", *a], capture_output=True, text=True, encoding="utf-8")

    def test_brak_srodowiska(self):
        r = self.wtyczka("licz", "2+2")
        self.assertEqual(r.returncode, 1)
        self.assertIn(INSTALATOR, r.stderr)
        d = json.loads(self.wtyczka("stan").stdout)
        self.assertIn("podstawa", d["brakuje"])
        self.assertFalse((self.t / "dane").exists(), "wtyczka nie zakłada folderu ani środowiska")

    def test_brak_oda_nie_blokuje(self):
        (self.t / "a.dwg").write_bytes(b"AC1032")
        with mock.patch.object(warsztat.Srodowisko, "gotowe", return_value={"podstawa", "cad"}), mock.patch.object(warsztat.subprocess, "run") as r:
            r.return_value.returncode = 0
            self.assertEqual(warsztat.main(["--dane", str(self.t), str(self.t / "a.dwg")]), 0)
            (self.t / "a.ifc").write_bytes(b"")
            with self.assertRaisesRegex(SystemExit, "brakuje bibliotek dla: bim"):
                warsztat.main(["--dane", str(self.t), str(self.t / "a.ifc")])

    def test_libredwg_z_folderu_danych(self):
        from cad.czytniki import libredwg
        k = self.t / "libredwg"
        k.mkdir()
        for n in ("dwg2dxf.exe", "dwgread.exe"):
            (k / n).write_bytes(b"x")
        with mock.patch.dict(os.environ, {"WARSZTAT_DANE": str(self.t)}):
            self.assertEqual(libredwg.znajdz(), k)
        self.assertEqual(warsztat.Srodowisko(self.t).libredwg_jest(), k)


class Doinstalowanie(unittest.TestCase):
    def test_kopia_libredwg(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(sys, "argv", ["x", "--program", str(KOD), "--dane", t, "przeglad"]):
            sys.path.insert(0, str(PROJ / "skladanie"))
            try:
                import doinstaluj
            finally:
                sys.path.remove(str(PROJ / "skladanie"))
            paczka, dane = Path(t) / "paczka", Path(t) / "dane"
            (paczka / "libredwg").mkdir(parents=True)
            dane.mkdir()
            for n in ("dwg2dxf.exe", "dwgread.exe"):
                (paczka / "libredwg" / n).write_bytes(b"nowy")
            s = doinstaluj.Instalator(dane)
            with mock.patch.object(doinstaluj, "TU", paczka):
                s.libredwg()
                self.assertEqual(s.libredwg_jest(), dane / "libredwg")
                (dane / "libredwg" / "dwg2dxf.exe").write_bytes(b"stary")
                (dane / "libredwg" / "smiec.dll").write_bytes(b"")
                s.libredwg()
            self.assertEqual((dane / "libredwg" / "dwg2dxf.exe").read_bytes(), b"nowy")
            self.assertFalse((dane / "libredwg" / "smiec.dll").exists())


if __name__ == "__main__":
    unittest.main()
