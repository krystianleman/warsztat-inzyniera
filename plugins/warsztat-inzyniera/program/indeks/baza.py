"""Miejsce danych i baza SQLite z wyszukiwaniem FTS5 (trigramy: znajduje fragmenty słów i numery typu „K-12/3”)."""
import hashlib
import os
import re
import sqlite3
import sys
from pathlib import Path

from rdzen.narzedzia import BladCzytnika

SCHEMAT = 1
STANY = ("przeczytano", "częściowo", "nieodczytane", "pominięte")
CZEKA = "oczekuje"
TABELE = """
CREATE TABLE meta(klucz TEXT PRIMARY KEY, wartosc TEXT);
CREATE TABLE pliki(id INTEGER PRIMARY KEY, sciezka TEXT UNIQUE, rozmiar INTEGER, mtime INTEGER, sha256 TEXT DEFAULT '', stan TEXT, powod TEXT DEFAULT '',
  brak INTEGER DEFAULT 0, modul TEXT DEFAULT '', format TEXT DEFAULT '', wersja TEXT DEFAULT '', wynik INTEGER DEFAULT 0, niepewne INTEGER DEFAULT 0,
  obiektow INTEGER DEFAULT 0, wpisow INTEGER DEFAULT 0, czas REAL DEFAULT 0, pamiec INTEGER DEFAULT 0);
CREATE TABLE wpisy(id INTEGER PRIMARY KEY, plik INTEGER, adres TEXT, adresy TEXT, typ TEXT, miejsce TEXT, status TEXT, ukryty INTEGER, tekst TEXT, norm TEXT);
CREATE INDEX wpisy_plik ON wpisy(plik);
CREATE VIRTUAL TABLE slowa USING fts5(norm, content='wpisy', content_rowid='id', tokenize='trigram case_sensitive 1');
"""  # brak=1: pliku nie przeszukano wcale albo w całości


def folder_danych():
    if os.environ.get("WARSZTAT_DANE"):
        return Path(os.environ["WARSZTAT_DANE"]).resolve()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "warsztat-inzyniera"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "warsztat-inzyniera"


def korzen(baza=None):
    return (Path(baza).resolve() if baza else folder_danych()) / "indeksy"


def miejsce(folder, baza=None):
    """Folder indeksu: czytelna nazwa i skrót pełnej ścieżki."""
    folder = Path(folder).resolve()
    skrot = hashlib.sha256(os.path.normcase(folder).encode("utf-8", "surrogatepass")).hexdigest()[:12]
    return korzen(baza) / f"{re.sub(r'[^\w-]+', '_', folder.name)[:40] or 'dysk'}_{skrot}"


def znajdz(folder, baza=None):
    """(folder indeksu, podfolder do zawężenia): indeks tego folderu albo folderu nadrzędnego."""
    folder = Path(folder).resolve()
    for f in (folder, *folder.parents):
        m = miejsce(f, baza)
        if (m / "indeks.db").is_file():
            return m, "" if f == folder else folder.relative_to(f).as_posix() + "/"
    raise BladCzytnika(f"nie ma indeksu folderu {folder} w {korzen(baza)}. Utwórz go: indeks \"{folder}\"")


def otworz(m, nowa=False):
    plik = m / "indeks.db"
    if not nowa and not plik.is_file():
        raise BladCzytnika(f"nie ma indeksu: {plik}")
    m.mkdir(parents=True, exist_ok=True)
    b = sqlite3.connect(plik, isolation_level=None, timeout=30)
    b.row_factory = sqlite3.Row
    try:
        wersja = b.execute("PRAGMA user_version").fetchone()[0]
        if wersja == 0 and nowa and not b.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
            b.execute("PRAGMA journal_mode=WAL")
            b.executescript(f"BEGIN;{TABELE}PRAGMA user_version={SCHEMAT};COMMIT;")
        elif wersja != SCHEMAT:
            raise BladCzytnika(f"indeks {m} ma inną budowę (wersja {wersja}, potrzebna {SCHEMAT}); usuń ten folder i utwórz indeks od nowa")
        b.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.DatabaseError as e:
        b.close()
        raise BladCzytnika(f"baza indeksu jest uszkodzona: {plik} ({e}); usuń folder {m} i utwórz indeks od nowa") from e
    except BaseException:
        b.close()
        raise
    return b


def meta(b, klucz, wartosc=None):
    if wartosc is None:
        w = b.execute("SELECT wartosc FROM meta WHERE klucz=?", (klucz,)).fetchone()
        return w[0] if w else ""
    b.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (klucz, wartosc))


def wyczysc(b, nr):
    """Usuwa wpisy pliku. FTS z zewnętrzną treścią potrzebuje starej wartości, więc idzie pierwszy."""
    b.execute("INSERT INTO slowa(slowa, rowid, norm) SELECT 'delete', id, norm FROM wpisy WHERE plik=?", (nr,))
    b.execute("DELETE FROM wpisy WHERE plik=?", (nr,))


def dopisz(b, nr, wiersze):
    b.executemany("INSERT INTO wpisy(plik, adres, adresy, typ, miejsce, status, ukryty, tekst, norm) VALUES(?,?,?,?,?,?,?,?,?)", ((nr, *w) for w in wiersze))
    b.execute("INSERT INTO slowa(rowid, norm) SELECT id, norm FROM wpisy WHERE plik=?", (nr,))


def rozliczenie(b):
    d = dict(b.execute("SELECT stan, count(*) FROM pliki GROUP BY stan"))
    return {s: d.get(s, 0) for s in (*STANY, CZEKA)}
