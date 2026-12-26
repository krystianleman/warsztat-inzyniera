"""Składa wtyczkę i instalator w jednym pliku:  .venv/Scripts/python.exe skladanie/zloz.py
Wynik: wydanie/wtyczka (katalog wtyczek Claude) i wydanie/Zainstaluj Warsztat inżyniera.cmd. Niczego nie wysyła."""
import base64
import hashlib
import importlib.metadata as im
import io
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

TU = Path(__file__).resolve().parent
KOD = Path(os.environ.get("RELEASE_FOLDER_WERSJI") or max(TU.parent.glob("Warsztat inżyniera *")))
CEL = TU.parent / "wydanie"
sys.path.insert(0, str(KOD))
sys.dont_write_bytecode = True
from rdzen import WERSJA  # noqa: E402

OPIS = ("Dokładny odczyt i kontrola plików budowlanych (DWG, DXF, IFC, PDF, kosztorysy, geodezja, harmonogramy, Word, Excel), "
        "przedmiary, porównania rewizji, obliczenia pomocnicze i dokumenty budowy. Liczby tworzy skrypt, nie model.")
POMIJANE = {"__pycache__", ".pytest_cache", "LICENCJE.txt", "probka.dxf", "przyklady", "narzedzia"}  # próbka i przykłady powstają niżej, narzędzia niesie sam instalator
LIBREDWG = Path(os.environ.get("WARSZTAT_LIBREDWG") or KOD / "narzedzia" / "libredwg")
ADRES = "https://github.com/krystianleman/warsztat-inzyniera"
LOGI = ("build_log_", "pelny_test_", "testy_powiazane_", "wgranie_")  # zapisuje je tam release.py


def licencje():
    """Biblioteki pobierane przy instalacji: wersja i licencja z metadanych pakietu, bez ręcznego przepisywania."""
    w = ["| Biblioteka | Wersja | Licencja |", "|---|---|---|"]
    for wiersz in (KOD / "wersje.txt").read_text("utf-8").split():
        n, v = wiersz.split("==")
        m = im.metadata(n)
        assert m["Version"] == v, f"{n}: środowisko ma {m['Version']}, wersje.txt {v}"
        lic = m.get("License-Expression") or next((c.split(" :: ")[-1] for c in m.get_all("Classifier", []) if c.startswith("License :: ") and c.count("::") > 1), None)
        lic = lic or (m.get("License") or "").strip().split("\n")[0][:60] or "patrz strona pakietu"
        w.append(f"| {n} | {v} | {lic} |")
    return "\n".join(w)


def main():
    if CEL.exists():
        shutil.rmtree(CEL)
    if not (LIBREDWG / "dwg2dxf.exe").is_file():
        raise SystemExit("BŁĄD: brak LibreDWG; podaj folder z dwg2dxf.exe i dwgread.exe w zmiennej WARSZTAT_LIBREDWG")
    rynek = CEL / "wtyczka"
    wt = rynek / "warsztat-inzyniera"
    shutil.copytree(KOD, wt / "program", ignore=lambda d, n: [x for x in n if x in POMIJANE or x.startswith(LOGI)])
    import ezdxf
    d = ezdxf.new("R2010", setup=True, units=4)
    d.modelspace().add_line((0, 0), (1000, 0))
    d.modelspace().add_text("Próba Warsztatu: żółć", height=50)
    d.saveas(wt / "program" / "probka.dxf")
    (wt / "program" / "przyklady").mkdir()
    for n in ("przekroje.json", "belki_i_ramy.json", "zelbet.json"):
        shutil.copyfile(TU.parent / "testy" / "wzorce_obliczenia" / n, wt / "program" / "przyklady" / n)
    zasady = (TU / "zasady.md").read_text("utf-8").strip()
    for s in sorted((TU / "skille").glob("*.md")):
        t = s.read_text("utf-8")
        assert re.match(r"---\nname: [a-z-]+\ndescription: .+\n---\n", t), s.name
        assert t.count("{{ZASADY}}") == 1, f"{s.name}: brak miejsca na zasady"
        (wt / "skills" / s.stem).mkdir(parents=True)
        (wt / "skills" / s.stem / "SKILL.md").write_text(t.replace("{{ZASADY}}", zasady), "utf-8", newline="\n")
    (wt / ".claude-plugin").mkdir()
    (wt / ".claude-plugin" / "plugin.json").write_text(json.dumps(
        {"name": "warsztat-inzyniera", "displayName": "Warsztat inżyniera", "version": WERSJA if WERSJA.count(".") == 2 else WERSJA + ".0", "description": OPIS,
         "author": {"name": "Warsztat inżyniera"}, "homepage": ADRES, "repository": ADRES, "license": "GPL-3.0-or-later",
         "keywords": ["budownictwo", "dwg", "ifc", "przedmiar", "kosztorys"]}, ensure_ascii=False, indent=2), "utf-8")
    (rynek / ".claude-plugin").mkdir()
    (rynek / ".claude-plugin" / "marketplace.json").write_text(json.dumps(
        {"name": "warsztat-lokalny", "owner": {"name": "Warsztat inżyniera"}, "description": "Warsztat inżyniera zainstalowany na tym komputerze",
         "plugins": [{"name": "warsztat-inzyniera", "source": "./warsztat-inzyniera", "description": OPIS}]}, ensure_ascii=False, indent=2), "utf-8")
    (wt / "LICENCJE.md").write_text((TU / "licencje_wstep.md").read_text("utf-8").strip() + "\n\n" + licencje() + "\n", "utf-8")

    shutil.copyfile(TU / "README_wtyczki.md", wt / "README.md")
    shutil.copyfile(LIBREDWG / "COPYING.txt", wt / "LICENSE")
    # Poza folderem wtyczki: pobieranie bibliotek i programy binarne należą tylko do instalatora.
    (rynek / "instalator").mkdir()
    shutil.copyfile(TU / "doinstaluj.py", rynek / "instalator" / "doinstaluj.py")
    shutil.copytree(LIBREDWG, rynek / "instalator" / "libredwg")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in sorted(rynek.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(rynek).as_posix())
    b = buf.getvalue()
    t = (TU / "instalator.cmd").read_text("utf-8").replace("@WERSJA@", WERSJA).replace("@SUMA@", hashlib.sha256(b).hexdigest().upper())
    e = base64.b64encode(b).decode()
    t += "\n".join(e[i:i + 120] for i in range(0, len(e), 120)) + "\n"
    # cmd.exe wymaga CRLF; UTF-8 bez BOM, bo BOM psuje pierwszy wiersz
    (CEL / "Zainstaluj Warsztat inżyniera.cmd").write_bytes(t.replace("\n", "\r\n").encode("utf-8"))
    print(f"wtyczka {len(b) / 1e6:.1f} MB, instalator {(CEL / 'Zainstaluj Warsztat inżyniera.cmd').stat().st_size / 1e6:.1f} MB, skilli {len(list((wt / 'skills').iterdir()))}")


if __name__ == "__main__":
    main()
