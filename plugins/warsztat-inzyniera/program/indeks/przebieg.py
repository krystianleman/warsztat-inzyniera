"""Tworzenie i odświeżanie indeksu: spis folderu, kilka procesów czytających naraz, zapis po każdym pliku."""
import contextlib
import functools
import hashlib
import itertools
import json
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from indeks import baza, wpisy
from rdzen import WERSJA, rejestr
from rdzen.narzedzia import BladCzytnika, katalog_programu, odcisk

LIMIT_S = 600           # na jeden plik
PAMIEC_NA_BAJT = 50     # ostrożnie: tyle pamięci zajmuje odczyt jednego bajtu pliku
PAMIEC_PROCESU = 1 << 30
WYMIANA = 200           # po tylu plikach proces jest wymieniany na świeży
SYSTEMOWE = ("thumbs.db", "desktop.ini", ".ds_store")
WYNIK_WARSZTATU = re.compile(r"_(odczyt|przedmiar|rewizje|zgodnosc)_\d{4}-\d\d-\d\d_\d{6}(_\d+)?(/|$)")
WSPOLNE = ("__init__", "model", "bilans", "wynik", "narzedzia", "rejestr", "zapis")
Z_SASIADAMI = ("cad", "geo")  # ich wynik zależy od plików obok (odnośniki, pliki położenia)


def spisz(folder, limit_s=None):
    """({ścieżka: (rozmiar, czas)}, [(folder lub plik, powód)], czy cały folder). Nie wchodzi w łącza do innych folderów."""
    pliki, bledy, stos, start = {}, [], [Path(folder)], time.monotonic()
    while stos:
        if limit_s is not None and time.monotonic() - start > limit_s:
            return pliki, bledy, False
        f = stos.pop()
        try:
            with os.scandir(f) as wpisy_:
                for w in wpisy_:
                    rel = Path(w.path).relative_to(folder).as_posix()
                    try:
                        rel.encode()
                        if w.is_dir():
                            if w.is_symlink() or w.is_junction():
                                bledy.append((rel, "łącze do innego folderu; nie wchodzę"))
                            else:
                                stos.append(Path(w.path))
                        else:
                            s = os.stat(w.path) if w.is_symlink() else w.stat()
                            pliki[rel] = s.st_size, s.st_mtime_ns
                    except (OSError, UnicodeEncodeError) as e:
                        bledy.append((ascii(rel), f"brak dostępu: {type(e).__name__}"))
        except OSError as e:
            bledy.append((f.relative_to(folder).as_posix(), f"nie da się otworzyć folderu: {e.strerror or e}"))
    return pliki, bledy, True


def _pominiety(rel, rozmiar):
    n = rel.rpartition("/")[2].lower()
    return ("plik blokady Office (dokument jest lub był otwarty)" if n.startswith("~$") else "plik systemowy" if n in SYSTEMOWE
            else "wynik wcześniejszej pracy Warsztatu" if WYNIK_WARSZTATU.search(rel) else "pusty plik (0 bajtów)" if rozmiar == 0 else "")


@functools.cache
def _skrot_kodu(modul):
    h, k = hashlib.sha256(), katalog_programu()
    pliki = [k / "rdzen" / f"{n}.py" for n in WSPOLNE] if modul == "rdzen" else sorted((k / modul).rglob("*.py"))
    if modul == "indeks":
        pliki = [k / "indeks" / f"{n}.py" for n in ("wpisy", "pracownik")]
    for p in pliki:
        h.update(p.read_bytes())
    return h.hexdigest()


@functools.cache
def sygnatura(modul, format):
    """Wersja programu, rdzenia i modułów pytanych o ten plik (aż do tego, który go rozpoznał); nierozpoznany zależy od wszystkich."""
    m = list(rejestr.MODULY)
    if modul in m and format != "TEKST":
        m = m[:m.index(modul) + 1]
    list(rejestr.silniki())
    d = [WERSJA, *rejestr.MODULY, *(f"{x}={_skrot_kodu(x)}" for x in ("rdzen", "indeks", *m)), *(f"brak {x}: {y}" for x, y in rejestr.BRAKI.items() if x in m)]
    return hashlib.sha256("\n".join(d).encode()).hexdigest()[:16]


def wolna_pamiec():
    if sys.platform == "win32":
        import ctypes

        class Stan(ctypes.Structure):
            _fields_ = [("dl", ctypes.c_ulong), ("uzycie", ctypes.c_ulong)] + [(f"p{i}", ctypes.c_ulonglong) for i in range(7)]
        s = Stan(dl=ctypes.sizeof(Stan))
        return s.p1 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else 4 << 30
    try:
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError):
        return 4 << 30


def _zabij(p):
    """Proces razem z programami, które uruchomił (dwgread, Java)."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        with contextlib.suppress(OSError):
            os.killpg(p.pid, 9)
    with contextlib.suppress(OSError):
        p.kill()


class Pula:
    """Wątek na każdy proces czytający. Wyniki trafiają do kolejki, do bazy pisze tylko wątek główny."""

    def __init__(self, zadania, ile, limit_s, tymczasowy):
        self.zadania = sorted(zadania, key=lambda z: -z["rozmiar"])
        self.limit_s, self.tymczasowy = limit_s, tymczasowy
        self.wyniki, self.stop, self.zmiana = queue.Queue(), False, threading.Condition()
        self.budzet, self.w_uzyciu, self.procesy = int(wolna_pamiec() * 0.8), 0, set()
        self.watki = [threading.Thread(target=self._watek, daemon=True) for _ in range(ile)]
        for w in self.watki:
            w.start()

    def _nastepne(self):
        """Największy plik, który mieści się w wolnej pamięci; gdy nic nie jest czytane, bierze największy mimo wszystko."""
        with self.zmiana:
            while self.zadania and not self.stop:
                for i, z in enumerate(self.zadania):
                    waga = z["rozmiar"] * PAMIEC_NA_BAJT
                    if not self.w_uzyciu or self.w_uzyciu + waga <= self.budzet:
                        self.w_uzyciu += waga
                        return self.zadania.pop(i), waga
                self.zmiana.wait(1)
        return None, 0

    def _uruchom(self):
        sr = {**os.environ, "TEMP": str(self.tymczasowy), "TMP": str(self.tymczasowy), "TMPDIR": str(self.tymczasowy), "PYTHONIOENCODING": "utf-8",
              "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        k = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {"start_new_session": True}
        p = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "indeks.pracownik"], cwd=katalog_programu(), env=sr, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, encoding="utf-8", **k)
        with self.zmiana:
            self.procesy.add(p)
        return p

    def _koniec(self, p, sila=False):
        if sila:
            _zabij(p)
        with contextlib.suppress(OSError):
            p.stdin.close()
        try:
            p.wait(30)
        except subprocess.TimeoutExpired:
            _zabij(p)
            p.wait()
        p.stdout.close()
        with self.zmiana:
            self.procesy.discard(p)

    def _watek(self):
        p, n = None, 0
        while True:
            z, waga = self._nastepne()
            if z is None:
                break
            w, po_czasie, start = None, threading.Event(), time.monotonic()
            try:
                p = p or self._uruchom()

                def przerwij(q=p):
                    po_czasie.set()
                    _zabij(q)
                zegar = threading.Timer(self.limit_s, przerwij)
                zegar.start()
                try:
                    p.stdin.write(json.dumps({"plik": z["plik"], "cel": z["cel"]}, ensure_ascii=False) + "\n")
                    p.stdin.flush()
                    linia = p.stdout.readline()
                    w = json.loads(linia) if linia else None
                finally:
                    zegar.cancel()
            except (OSError, ValueError) as e:
                blad = f"proces czytający nie odpowiada ({type(e).__name__}: {e})"
            else:
                blad = "proces czytający nagle się zakończył"
            if w is None:
                if p:
                    self._koniec(p, sila=True)
                    blad += f", kod {p.returncode}"
                p, n = None, 0
                w = {"stan": "nieodczytane", "powod": f"przekroczony limit czasu {self.limit_s} s na plik" if po_czasie.is_set() else blad, "awaria": True}
                w["czas"] = round(time.monotonic() - start, 3)
            else:
                n += 1
                if n >= WYMIANA or w["pamiec"] > PAMIEC_PROCESU:
                    self._koniec(p)
                    p, n = None, 0
            with self.zmiana:
                self.w_uzyciu -= waga
                self.zmiana.notify_all()
            if not self.stop:
                self.wyniki.put((z, w))
        if p:
            self._koniec(p, sila=self.stop)

    def zamknij(self):
        with self.zmiana:
            self.stop = True
            zywe = list(self.procesy)
            self.zmiana.notify_all()
        for p in zywe:
            if p.poll() is None and any(w.is_alive() for w in self.watki):
                _zabij(p)
        for w in self.watki:
            w.join(60)


@contextlib.contextmanager
def blokada(m):
    """Jeden przebieg naraz; blokadę zwalnia system, także po awarii programu."""
    m.mkdir(parents=True, exist_ok=True)
    b = sqlite3.connect(m / "blokada.db", isolation_level=None, timeout=0)
    try:
        try:
            b.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as e:
            raise BladCzytnika("ten folder jest właśnie indeksowany przez inny proces; poczekaj na jego koniec") from e
        yield
    finally:
        b.close()


def _usun(b, m, nr):
    baza.wyczysc(b, nr)
    b.execute("DELETE FROM pliki WHERE id=?", (nr,))
    shutil.rmtree(m / "wyniki" / f"{nr:06}", ignore_errors=True)


def _nazwa(b, nr, rel):
    t = wpisy.czysty(rel)
    baza.dopisz(b, nr, []) if not t else b.execute("INSERT INTO wpisy(plik, adres, typ, miejsce, status, ukryty, tekst, norm) VALUES(?,?,?,?,?,?,?,?)",
                                                   (nr, "nazwa pliku", "nazwa pliku", "", "", 0, t, wpisy.bez_ogonkow(t)))


def _rozlicz_spis(b, m, folder, pliki, bledy, sprawdz_odciski):
    """Porównuje spis z bazą; pliki do odczytu dostają stan „oczekuje”. Zwraca liczniki przebiegu."""
    ile = dict.fromkeys(("nowe", "zmienione", "inna wersja programu", "ponowione", "przeniesione", "usunięte", "w folderze bez dostępu", "bez zmian"), 0)
    znane = {w["sciezka"]: dict(w) for w in b.execute("SELECT * FROM pliki")}
    brak = {k: w for k, w in znane.items() if k not in pliki}
    po_rozmiarze = {}
    for w in brak.values():
        if w["sha256"]:
            po_rozmiarze.setdefault(w["rozmiar"], []).append(w)

    def skrot(rel):
        try:
            return odcisk(folder / rel)
        except OSError:
            return None

    def czeka(nr, rozmiar, mtime):
        b.execute("UPDATE pliki SET stan=?, rozmiar=?, mtime=? WHERE id=?", (baza.CZEKA, rozmiar, mtime, nr))

    def pomin(nr, rel, rozmiar, mtime, powod):
        baza.wyczysc(b, nr)
        shutil.rmtree(m / "wyniki" / f"{nr:06}", ignore_errors=True)
        b.execute("UPDATE pliki SET stan='pominięte', powod=?, brak=0, rozmiar=?, mtime=?, sha256='', modul='', format='', wynik=0, niepewne=0, obiektow=0, wpisow=0, wersja='' WHERE id=?", (powod, rozmiar, mtime, nr))
        _nazwa(b, nr, rel)
        b.execute("INSERT INTO slowa(rowid, norm) SELECT id, norm FROM wpisy WHERE plik=?", (nr,))
    for rel, (rozmiar, mtime) in pliki.items():
        w, powod = znane.get(rel), _pominiety(rel, rozmiar)
        if w is None:
            stary = None
            if rozmiar in po_rozmiarze and not powod:
                s = skrot(rel)
                stary = next((x for x in po_rozmiarze[rozmiar] if x["sha256"] == s and x["sciezka"] in brak), None)
            if stary:
                ile["przeniesione"] += 1
                del brak[stary["sciezka"]]
                nr = stary["id"]
                b.execute("UPDATE pliki SET sciezka=?, mtime=? WHERE id=?", (rel, mtime, nr))
                ta_sama = stary["sciezka"].rpartition("/")[2] == rel.rpartition("/")[2]
                if not ta_sama or stary["modul"] in Z_SASIADAMI or stary["stan"] == baza.CZEKA or stary["wersja"] != sygnatura(stary["modul"], stary["format"]):
                    czeka(nr, rozmiar, mtime)  # nazwa jest w wyniku, a rysunek może zależeć od plików obok
                else:
                    b.execute("INSERT INTO slowa(slowa, rowid, norm) SELECT 'delete', id, norm FROM wpisy WHERE plik=? AND typ='nazwa pliku'", (nr,))
                    b.execute("DELETE FROM wpisy WHERE plik=? AND typ='nazwa pliku'", (nr,))
                    _nazwa(b, nr, rel)
                    b.execute("INSERT INTO slowa(rowid, norm) SELECT id, norm FROM wpisy WHERE plik=? AND typ='nazwa pliku'", (nr,))
                continue
            ile["nowe"] += 1
            nr = b.execute("INSERT INTO pliki(sciezka, rozmiar, mtime, stan) VALUES(?,?,?,?)", (rel, rozmiar, mtime, baza.CZEKA)).lastrowid
            if powod:
                pomin(nr, rel, rozmiar, mtime, powod)
            continue
        inny = (w["rozmiar"], w["mtime"]) != (rozmiar, mtime)
        if powod:
            if inny or w["powod"] != powod or w["stan"] != "pominięte":
                pomin(w["id"], rel, rozmiar, mtime, powod)
                ile["zmienione"] += 1
            else:
                ile["bez zmian"] += 1
        elif w["stan"] == baza.CZEKA or w["wersja"] == "awaria":
            ile["ponowione"] += 1  # przerwany przebieg, limit czasu albo awaria procesu
            czeka(w["id"], rozmiar, mtime)
        elif (inny or sprawdz_odciski) and (w["rozmiar"] != rozmiar or skrot(rel) != w["sha256"]):
            ile["zmienione"] += 1
            czeka(w["id"], rozmiar, mtime)
        elif w["wersja"] != sygnatura(w["modul"], w["format"]):
            ile["inna wersja programu"] += 1
            czeka(w["id"], rozmiar, mtime)
        else:
            ile["bez zmian"] += 1
            if inny:
                b.execute("UPDATE pliki SET mtime=? WHERE id=?", (mtime, w["id"]))
    bez_dostepu = tuple(f"{x}/" for x, _ in bledy)
    for w in brak.values():
        ile["w folderze bez dostępu" if w["sciezka"].startswith(bez_dostepu) else "usunięte"] += 1
        _usun(b, m, w["id"])
    return ile


def _zapisz(b, z, w):
    """Wynik jednego pliku w jednej transakcji z jego wpisami."""
    nr, cel = z["id"], Path(z["cel"])
    baza.wyczysc(b, nr)
    plik, t = cel / "wpisy.jsonl", wpisy.czysty(z["sciezka"])
    nazwa = ("nazwa pliku", None, "nazwa pliku", "", "", 0, t, wpisy.bez_ogonkow(t))
    awaria = w.pop("awaria", False)
    if awaria or not plik.is_file():
        baza.dopisz(b, nr, [nazwa])
    else:
        with open(plik, encoding="utf-8") as f:
            baza.dopisz(b, nr, itertools.chain((json.loads(x) for x in f), [nazwa]))
        plik.unlink()
    if not w.get("wynik"):
        shutil.rmtree(cel, ignore_errors=True)
    w = {"modul": "", "format": "", "niepewne": 0, "obiektow": 0, "wpisow": 0, "wynik": 0, "sha256": "", "pamiec": 0, **w}
    w["brak"] = int(w["stan"] != "przeczytano")
    # Bez odcisku (plik zablokowany) i po awarii następny przebieg próbuje jeszcze raz.
    w["wersja"] = "awaria" if awaria or not w["sha256"] else sygnatura(w["modul"], w["format"])
    b.execute(f"UPDATE pliki SET {', '.join(f'{k}=:{k}' for k in w)} WHERE id=:id", {**w, "id": nr})


def odswiez(folder, gdzie=None, procesy=None, limit_s=LIMIT_S, sprawdz_odciski=False, postep=lambda t: None):
    """Tworzy lub odświeża indeks. Zwraca opis przebiegu."""
    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise BladCzytnika(f"nie ma folderu: {folder}")
    m = baza.miejsce(folder, gdzie)
    if m.is_relative_to(folder):
        raise BladCzytnika(f"baza nie może leżeć w indeksowanym folderze ({m}); wskaż inne miejsce opcją --baza")
    start = time.monotonic()
    with blokada(m):
        b = baza.otworz(m, nowa=True)
        pula, przerwano, tymczasowy = None, False, m / "tmp"
        shutil.rmtree(tymczasowy, ignore_errors=True)  # pozostałość po przerwanym przebiegu
        tymczasowy.mkdir()
        try:
            pliki, bledy, _ = spisz(folder)
            if any(x == "." for x, _ in bledy):  # odłączony dysk albo brak praw: nie wolno uznać plików za usunięte
                raise BladCzytnika(f"nie da się odczytać folderu {folder}: {bledy[0][1]}; indeksu nie zmieniono")
            b.execute("BEGIN")
            baza.meta(b, "folder", str(folder))
            baza.meta(b, "koniec", "nie")
            baza.meta(b, "niedostępne", json.dumps(bledy, ensure_ascii=False))
            ile = _rozlicz_spis(b, m, folder, pliki, bledy, sprawdz_odciski)
            b.execute("COMMIT")
            zadania = [{"id": w["id"], "sciezka": w["sciezka"], "rozmiar": w["rozmiar"], "plik": str(folder / w["sciezka"]), "cel": str(m / "wyniki" / f"{w['id']:06}")}
                       for w in b.execute("SELECT id, sciezka, rozmiar FROM pliki WHERE stan=?", (baza.CZEKA,))]
            n = min(procesy or max(1, min((os.cpu_count() or 2) - 1, wolna_pamiec() // PAMIEC_PROCESU)), len(zadania))
            gotowe, ostatni, w_transakcji = 0, time.monotonic(), 0.0
            if zadania:
                pula = Pula(zadania, n, limit_s, tymczasowy)
            try:
                while gotowe < len(zadania):
                    try:
                        z, w = pula.wyniki.get(timeout=0.5)
                    except queue.Empty:
                        z = None
                        if not any(x.is_alive() for x in pula.watki) and pula.wyniki.empty():
                            raise BladCzytnika("procesy czytające zakończyły się przed końcem pracy; uruchom polecenie ponownie") from None
                    if z:
                        if not b.in_transaction:
                            b.execute("BEGIN")
                            w_transakcji = time.monotonic()
                        b.execute("SAVEPOINT plik")
                        try:
                            _zapisz(b, z, w)
                        except (ValueError, OSError, sqlite3.Error) as e:
                            b.execute("ROLLBACK TO plik")
                            _zapisz(b, z, {"stan": "nieodczytane", "powod": f"nie udało się zapisać wyniku: {type(e).__name__}: {e}", "awaria": True})
                        b.execute("RELEASE plik")
                        gotowe += 1
                    if b.in_transaction and (z is None or time.monotonic() - w_transakcji > 1):
                        b.execute("COMMIT")
                    if time.monotonic() - ostatni > 30:
                        postep(f"  przeczytano {gotowe} z {len(zadania)} plików…")
                        ostatni = time.monotonic()
            except KeyboardInterrupt:
                przerwano = True
            finally:
                if b.in_transaction:
                    b.execute("COMMIT")
            if not przerwano:
                baza.meta(b, "koniec", time.strftime("%Y-%m-%d %H:%M:%S"))
            roz = baza.rozliczenie(b)
            return {"folder": folder, "miejsce": m, "znaleziono": len(pliki), "rozliczenie": roz, "zgodne": sum(roz.values()) == len(pliki) and not (roz[baza.CZEKA] and not przerwano),
                    "przebieg": ile, "przeczytane_teraz": gotowe, "procesy": n, "czas": time.monotonic() - start, "przerwano": przerwano, "niedostepne": bledy,
                    "powody": powody(b)}
        finally:
            if pula:
                pula.zamknij()
            b.close()
            shutil.rmtree(tymczasowy, ignore_errors=True)


def powody(b, warunek="brak=1 OR stan='pominięte'", argi=()):
    """[(stan, pierwszy powód, liczba, przykłady)]: najpierw nieodczytane, potem najliczniejsze."""
    gl = "CASE instr({0}.powod, '; ') WHEN 0 THEN {0}.powod ELSE substr({0}.powod, 1, instr({0}.powod, '; ') - 1) || '; i inne' END"
    p, q = gl.format("p"), gl.format("q")
    return [tuple(w) for w in b.execute(f"""SELECT stan, {p} g, count(*) n, (SELECT group_concat(sciezka, ', ') FROM (SELECT sciezka FROM pliki q WHERE q.stan=p.stan AND {q}={p} ORDER BY sciezka LIMIT 3))
        FROM pliki p WHERE {warunek} GROUP BY stan, g ORDER BY stan='częściowo', stan, n DESC, g""", argi)]
