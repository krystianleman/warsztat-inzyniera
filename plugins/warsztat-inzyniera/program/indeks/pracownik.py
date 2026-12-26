"""Osobny proces czytający pliki: zadania i odpowiedzi to wiersze JSON na wejściu i wyjściu. Awaria nie dotyka reszty."""
import json
import os
import queue
import sys
import threading
import time
import zipfile
from pathlib import Path

DOKUMENTY = (".pdf", ".docx", ".doc", ".xlsx", ".xls", ".dwg", ".dxf", ".ifc", ".ath", ".xer", ".mpp", ".xml", ".gml", ".txt", ".csv", ".md", ".rtf", ".odt", ".ods", ".zip")
ARCHIWA = {b"Rar!": "RAR", b"7z\xbc\xaf": "7Z", b"\x1f\x8b": "GZIP", b"BZh": "BZIP2", b"\xfd7zXZ": "XZ"}


def _dokument_w_zip(z, nazwy):
    """Dokument zapisany jako ZIP (PPTX, ODT…) to nie archiwum: rozpakowanie nic by nie dało."""
    if "mimetype" in nazwy:
        typ = z.read("mimetype")[:200].decode("ascii", "replace")
        return f"dokument {typ}, którego program nie czyta. Zapisz go jako DOCX, XLSX albo PDF" if "opendocument" in typ else None
    return "pakiet Office (np. PPTX, VSDX), którego program nie czyta. Zapisz go jako DOCX, XLSX albo PDF" if "[Content_Types].xml" in nazwy else None


def _archiwum(plik):
    """(opis, nazwy w środku) albo None."""
    with open(plik, "rb") as f:
        p = f.read(8)
    if p.startswith((b"PK\3\4", b"PK\5\6")):
        try:
            with zipfile.ZipFile(plik) as z:
                n = [i.filename for i in z.infolist() if not i.is_dir()]
                dokument = _dokument_w_zip(z, n)
                if dokument:
                    return dokument, []
        except (zipfile.BadZipFile, OSError) as e:
            return f"archiwum ZIP uszkodzone, nieprzeszukane ({e})", []
        dok = sum(x.lower().endswith(DOKUMENTY) for x in n)
        return f"archiwum ZIP, nieprzeszukane: plików {len(n)}, w tym dokumentów {dok}. Rozpakuj je do folderu, żeby je przeczytać", n
    return next(((f"archiwum {n}, nieprzeszukane. Rozpakuj je do folderu, żeby je przeczytać", []) for m, n in ARCHIWA.items() if p.startswith(m)), None)


def czytaj(plik, cel):
    """Odczyt jednego pliku: zapisuje dane.json i wpisy.jsonl w folderze cel, oddaje opis stanu."""
    from biuro import tekst
    from indeks import wpisy
    from rdzen import rejestr, zapis
    from rdzen.narzedzia import BladCzytnika, odcisk
    plik, cel = Path(plik), Path(cel)
    w = {"stan": "nieodczytane", "powod": "", "modul": "", "format": "", "niepewne": 0, "obiektow": 0, "wpisow": 0, "wynik": 0}
    archiwum, r, jako_tekst = None, None, ""
    try:
        try:
            r = rejestr.odczytaj(plik)
        except BladCzytnika as e:
            s = next((s for _, s in rejestr.silniki() if s.rozpoznaj(plik)), None)
            if s is not None:
                w.update(modul=s.__name__.partition(".")[0], format=s.rozpoznaj(plik))
                if w["modul"] != "geo" or plik.suffix.lower() not in tekst.ROZSZERZENIA:
                    raise
                jako_tekst = str(e)  # punktów nie odczytano, ale treść da się przeszukać
            archiwum = _archiwum(plik) if not jako_tekst else None
            if archiwum:
                w.update(stan="pominięte" if archiwum[0].startswith("archiwum") and "uszkodzone" not in archiwum[0] else "nieodczytane", powod=archiwum[0])
            elif plik.suffix.lower() in tekst.ROZSZERZENIA:
                r = tekst.przetworz(plik)
            else:
                raise BladCzytnika("nieznany format pliku" + rejestr.braki()) from e
    except BladCzytnika as e:
        w["powod"] = str(e)
    except MemoryError:
        w["powod"] = "zabrakło pamięci"
    except Exception as e:
        w["powod"] = f"błąd czytnika: {type(e).__name__}: {e}"
    cel.mkdir(parents=True, exist_ok=True)
    lista = [(f"w archiwum: {n}", None, "nazwa w archiwum", "", "", 0, wpisy.czysty(n)) for n in (archiwum[1] if archiwum else ())]
    if r is None:
        w["sha256"] = odcisk(plik)
        (cel / "dane.json").unlink(missing_ok=True)
    else:
        b = r.dane.bilans
        braki = [p for p in r.dane.problemy if p.kategoria in ("nieodczytany", "częściowy") and not r.poza_wynikiem(p)]
        pelny = b.get("zgodny") and not braki
        powody = ([f"plik niepełny: {b['niepełny_plik']}"] if b.get("niepełny_plik") else []) + list(dict.fromkeys(p.powod for p in braki))
        w.update(stan="przeczytano" if pelny else "częściowo", powod="; ".join(powody[:3]) + (f" (i {len(powody) - 3} innych powodów)" if len(powody) > 3 else "") or ("" if pelny else "bilans się nie zgadza"),
                 modul=r.MODUL, format=r.format, sha256=r.sha256, niepewne=int(r.liczba("niepewny", "różnica")), obiektow=len(r.dane.obiekty), wynik=1)
        # Bez wcięć: json z indent omija szybki koder, a duży wynik czyta i tak skrypt.
        (cel / "dane.tmp").write_text(json.dumps(zapis.do_json(r.slownik()), ensure_ascii=False, allow_nan=False), "utf-8")
        os.replace(cel / "dane.tmp", cel / "dane.json")
        if jako_tekst:
            w.update(stan="częściowo", powod=f"odczytano tylko jako zwykły tekst: {jako_tekst}")
        elif r.MODUL == "geo" and plik.suffix.lower() in tekst.ROZSZERZENIA:
            r = tekst.przetworz(plik)  # wpisy z wierszy pliku: moduł geo nie oddaje komentarzy, a liczby trzyma w geometrii
        lista = wpisy.z_wyniku(r)
    with open(cel / "wpisy.jsonl", "w", encoding="utf-8") as f:
        for x in lista:
            x = [t.encode("utf-8", "replace").decode("utf-8") if isinstance(t, str) else t for t in x]
            f.write(json.dumps([*x, wpisy.bez_ogonkow(x[-1])], ensure_ascii=False) + "\n")
            w["wpisow"] += 1
    return w


def _pamiec():
    """Najwyższe zużycie pamięci tego procesu w bajtach albo 0."""
    if sys.platform != "win32":
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    import ctypes
    from ctypes import wintypes

    class Liczniki(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("bledy", wintypes.DWORD)] + [(f"p{i}", ctypes.c_size_t) for i in range(8)]
    x = Liczniki(cb=ctypes.sizeof(Liczniki))
    k = ctypes.WinDLL("kernel32")
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    return x.p0 if k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(x), x.cb) else 0


def main():
    # Własne kopie obu potoków: wydruki bibliotek nie mogą się mieszać z odpowiedziami, a wejście, na którym czeka
    # wątek, blokowałoby w Windows każdą bibliotekę i program potomny sprawdzający standardowe wejście.
    wejscie, wyjscie = os.fdopen(os.dup(0), encoding="utf-8"), os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
    zadania = queue.Queue()

    def sluchaj():
        for linia in wejscie:
            zadania.put(json.loads(linia))
        if praca.is_set():  # program główny zginął w trakcie odczytu: nie zostawiać sieroty
            os._exit(3)
        zadania.put(None)
    praca = threading.Event()
    threading.Thread(target=sluchaj, daemon=True).start()
    while (z := zadania.get()) is not None:
        praca.set()
        t = time.monotonic()
        try:
            w = czytaj(z["plik"], z["cel"])
        except Exception as e:  # np. plik zniknął albo jest zablokowany przez inny program
            w = {"stan": "nieodczytane", "powod": f"{type(e).__name__}: {e}", "modul": "", "format": "", "niepewne": 0, "obiektow": 0, "wpisow": 0, "wynik": 0, "sha256": ""}
            (Path(z["cel"]) / "dane.json").unlink(missing_ok=True)
        w.update(czas=round(time.monotonic() - t, 3), pamiec=_pamiec())
        praca.clear()
        wyjscie.write(json.dumps(w, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
