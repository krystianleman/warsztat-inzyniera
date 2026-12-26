"""DXF -> wspólny model. Idzie po surowym spisie rekordów, więc nic nie ginie po cichu."""
import collections
import logging
import math
import os
import re
from pathlib import Path, PureWindowsPath

import ezdxf
from ezdxf import dynblkhelper, recover
from ezdxf.entities import acis
from ezdxf.lldxf import encoding as dxfenc
from ezdxf.math import Matrix44, Vec3

from cad.model import CZESCIOWY, NIEODCZYTANY, STRUKTURA, Obiekt, Rysunek
from . import geometria as geo
from .surowy import SurowyDXF, norm

LIMIT_ZAGNIEZDZEN = 200_000
TOL = 1e-6
ZNACZNIKI = {"BLOCK", "ENDBLK", "SEQEND"}


class _Dziennik(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.wpisy = collections.Counter()

    def emit(self, r):
        self.wpisy[(r.levelno, r.getMessage())] += 1


def _wczytaj(dxf, rys, kodowanie=None):
    """Zwykły odczyt; tryb naprawczy tylko awaryjnie i zawsze z wpisem do raportu."""
    log = logging.getLogger("ezdxf")
    dz = _Dziennik()
    poziom, prop = log.level, log.propagate
    log.addHandler(dz)
    log.setLevel(logging.INFO)
    log.propagate = False
    zle_bryly = []
    czytaj_sat = acis.Body.load_sat_data

    def ostroznie(bryla, znaczniki):
        # Uszkodzony zapis jednej bryły nie może zatrzymać odczytu całego rysunku.
        try:
            czytaj_sat(bryla, znaczniki)
        except (ValueError, IndexError, TypeError) as e:
            zle_bryly.append((bryla, type(e).__name__))
    acis.Body.load_sat_data = ostroznie
    try:
        try:
            doc = ezdxf.readfile(dxf, encoding=kodowanie)
        except (ezdxf.DXFError, UnicodeError, ValueError) as e:
            rys.zglos("ostrzeżenie", f"DXF ma błędy ({e}); użyto trybu naprawczego, wynik jest niepewny")
            doc, aud = recover.readfile(dxf)
            for b in list(aud.errors) + list(aud.fixes):
                rys.zglos("niepewny", f"naprawa DXF: {b.message}", uchwyt=str(getattr(b.entity, "dxf", None) and b.entity.dxf.handle or ""))
    finally:
        acis.Body.load_sat_data = czytaj_sat
        log.removeHandler(dz)
        log.setLevel(poziom)
        log.propagate = prop
    for bryla, blad in {id(b[0]): b for b in zle_bryly}.values():
        rys.zglos("niepewny", f"zapis kształtu bryły jest uszkodzony ({blad}); plik może mieć więcej uszkodzeń",
                  typ=bryla.dxftype(), uchwyt=norm(bryla.dxf.handle or ""))
    for (lvl, m), n in dz.wpisy.items():
        if m.startswith("creating ACAD_") or m.startswith("Unexpected DXF entity"):
            continue  # słowniki dodawane w pamięci; obiekty „unexpected” i tak czytamy ze spisu surowego
        rys.zglos("ostrzeżenie" if lvl >= logging.WARNING else "informacja", f"ezdxf: {m}", ile=n)
    return doc


def czysty(s):
    """Rozwija zapisy \\U+XXXX i \\M+nXXXX na zwykłe znaki."""
    if not s:
        return s
    if dxfenc.has_dxf_unicode(s):
        s = dxfenc.decode_dxf_unicode(s)
    if dxfenc.has_mif_encoding(s):
        s = dxfenc.decode_mif_to_unicode(s)
    return s


def _tekst(e, ob, rys):
    t = ob.typ
    if t == "TEXT":
        ob.tekst_surowy, ob.tekst = e.dxf.text, _znaki(czysty(e.plain_text()), e, ob, rys)
    elif t in ("ATTRIB", "ATTDEF"):
        ob.tekst_surowy = e.dxf.text
        ob.tekst = czysty(e.plain_mtext() if e.has_embedded_mtext_entity else e.plain_text())
        ob.wlasciwosci["etykieta"] = e.dxf.tag
    elif t == "MTEXT":
        ob.tekst_surowy = e.text
        ob.tekst = czysty(e.all_columns_plain_text() if e.has_columns else e.plain_text())
    elif t in ("MULTILEADER", "MLEADER"):
        if e.context.mtext:
            ob.tekst_surowy = e.context.mtext.default_content
            ob.tekst = czysty(e.get_mtext_content() if not ob.tekst_surowy else _mtext(ob.tekst_surowy))
    elif t == "TOLERANCE":
        ob.tekst = ob.tekst_surowy = e.dxf.get("content", "")
    elif t == "ACAD_TABLE":
        _tabela_z_bloku(e.doc, ob, rys)
        kom = ob.geometria.get("komórki") or []
        ob.tekst_surowy = "\n".join("\t".join(w) for w in kom)
        ob.geometria["komórki"] = [[czysty(_mtext(k)) for k in w] for w in kom]
        ob.tekst = "\n".join(" | ".join(w) for w in ob.geometria["komórki"])
    if ob.tekst and "\ufffd" in ob.tekst:
        rys.zglos("niepewny", "tekst zawiera znak, którego nie dało się odczytać", ob)


def _znaki(t, e, ob, rys):
    """%%nnn = znak o numerze nnn w stronie kodowej rysunku; ezdxf rozwija tylko %%c, %%d i %%p."""
    def zamien(m):
        try:
            return bytes([int(m[1])]).decode(e.doc.encoding)
        except ValueError:  # numer ponad 255 albo bajt spoza strony kodowej
            rys.zglos("niepewny", f"nieznany kod znaku {m[0]} w tekście", ob)
            return m[0]
    return re.sub(r"%%(\d{3})", zamien, t)


def _tabela_z_bloku(doc, ob, rys):
    """Komórki porównujemy z tekstami widocznymi na rysunku (blok graficzny tabeli)."""
    def n(s):
        return re.sub(r"\s+", " ", czysty(s) or "").strip()
    kom = " ".join(n(_mtext(k)) for w in ob.geometria.get("komórki") or [] for k in w)
    blok = doc.blocks.get(ob.geometria.get("blok_graficzny") or "")
    if blok is None:
        if not kom.strip():
            ob.status = CZESCIOWY
            rys.zglos("częściowy", "tabela bez odczytanych komórek i bez obrazu na rysunku", ob)
        return
    widac = [n(x.plain_text()) for x in blok if x.dxftype() in ("TEXT", "MTEXT")]
    brak = [t for t in widac if t and t not in kom]
    ob.geometria["teksty_widoczne"] = widac
    if brak:
        ob.status = CZESCIOWY
        rys.zglos("częściowy", f"w komórkach tabeli brakuje {len(brak)} tekstów widocznych na rysunku: "
                  + "; ".join(brak)[:400], ob)


def _mtext(s):
    from ezdxf.tools.text import plain_mtext
    return plain_mtext(s)


def _wymiar(e, ob, doc, rys):
    d, g = e.dxf, ob.geometria
    # Wymiar łuku miewa numer rodzaju 5 (jak kątowy), ale jego wartość to długość, nie kąt.
    katowy = ob.typ == "DIMENSION" and e.dimtype in (2, 5)
    zapisany = d.get("actual_measurement")
    if zapisany is not None and katowy:
        zapisany = math.degrees(zapisany)
    try:
        # Kątów nie liczymy: z samych punktów nie wynika, który z możliwych kątów zwymiarowano.
        policzony = e.get_measurement() if ob.typ == "DIMENSION" and not katowy else None
    except Exception:
        policzony = None
    if policzony is not None and not isinstance(policzony, (int, float)):
        # Współrzędna (ordinate): ezdxf zwraca punkt, bit 64 wskazuje oś X.
        v = Vec3(policzony)
        policzony = v.x if d.dimtype & 64 else v.y
    g["zmierzono_z_pliku"], g["zmierzono_z_geometrii"] = zapisany, policzony
    ob.tekst_surowy = d.get("text", "")
    wzor = ob.tekst_surowy
    nadpisany = bool(wzor) and "<>" not in wzor
    g["tekst_nadpisany"] = nadpisany
    blok = doc.blocks.get(d.get("geometry", "")) if d.hasattr("geometry") else None
    widoczne = []
    if blok is not None:
        for x in blok:
            if x.dxftype() in ("TEXT", "MTEXT"):
                widoczne.append(czysty(x.plain_text()))
    ob.tekst = " ".join(widoczne) if widoczne else None
    st = doc.dimstyles.get(g["styl"]) if doc.dimstyles.has_entry(g["styl"]) else None
    wsp = e.override().get("dimlfac", 1.0) if st is not None else None
    g["mnożnik_wymiaru"] = wsp
    rozne = None not in (zapisany, policzony) and abs(abs(zapisany) - abs(policzony)) > max(TOL, abs(zapisany) * TOL)
    if nadpisany:
        rys.zglos("ostrzeżenie", f"tekst wymiaru wpisany ręcznie: „{czysty(_mtext(wzor))}”, "
                  + (f"a wartości są sprzeczne: zapisana w pliku {zapisany:.6f}, policzona z punktów {policzony:.6f}" if rozne
                     else f"a zmierzona wartość to {zapisany if zapisany is not None else policzony}"), ob)
    if wsp not in (None, 1.0):
        rys.zglos("ostrzeżenie", f"styl wymiaru mnoży wartość przez {wsp}; na rysunku widać inną liczbę niż zmierzona", ob)
    if zapisany is None:
        rys.zglos("niepewny", "w pliku brak zapisanej wartości wymiaru; podano tylko policzoną z geometrii", ob)
    elif rozne:
        rys.zglos("niepewny", f"wartość zapisana w pliku ({zapisany:.6f}) różni się od policzonej z punktów ({policzony:.6f})", ob)


def _atr(e, nazwa, domyslnie):
    try:
        return e.dxf.get(nazwa, domyslnie)
    except ezdxf.DXFError:
        return domyslnie


def _wlasciwosci(e):
    return {k: geo.prosta(v) for k, v in e.dxfattribs().items() if k not in ("handle", "owner", "layer", "text")}


def _miejsca(doc):
    """Uchwyt rekordu bloku / nazwa bloku -> nazwa układu."""
    po_uchwycie, po_nazwie = {}, {}
    for u in doc.layouts:
        po_uchwycie[norm(u.layout_key)] = u.name
        po_nazwie[u.block_record_name.lower()] = u.name
    return po_uchwycie, po_nazwie


def _brakuje(e, typ):
    return [a for a in geo.WYMAGANE.get(typ, ()) if not e.dxf.hasattr(a)]


def _obiekty(doc, sur, rys, wprost):
    ukl_h, ukl_n = _miejsca(doc)
    aktywny_papier = ukl_n.get("*paper_space", "Papier")
    baza = {norm(h): e for h, e in doc.entitydb.items()}
    glowny = None
    nieznane, znane = set(), {czysty(w.dxf.name).lower() for w in doc.layers}
    for r in sur.rekordy:
        if r.sekcja not in ("ENTITIES", "BLOCKS"):
            continue
        if r.sekcja == "BLOCKS":
            m = ukl_n.get(r.miejsce.lower()) or f"blok: {czysty(r.miejsce)}"
        else:
            m = ukl_h.get(r.wlasciciel) or (aktywny_papier if r.papier else "Model")
        ob = Obiekt(r.uchwyt, geo.INNE_NAZWY.get(r.typ, r.typ), r.warstwa, m)
        pod = r.typ in ("ATTRIB", "VERTEX", "SEQEND")
        if pod and glowny is not None:
            ob.rodzic, ob.miejsce = glowny.uchwyt, glowny.miejsce
        elif not pod:
            glowny = ob
        rys.obiekty.append(ob)
        e = baza.get(r.uchwyt)
        if e is not None and e.dxftype() != r.typ:
            rys.zglos("niepewny", f"ten sam uchwyt ma w bazie inny typ: {e.dxftype()}", ob)
            e = None
        if e is None:
            if r.typ in ZNACZNIKI:
                ob.status = STRUKTURA
                continue
            ob.status, ob.surowe = NIEODCZYTANY, sur.znaczniki(r)
            rys.zglos("nieodczytany", "obiekt jest w pliku, ale biblioteka ezdxf go nie wczytała", ob)
            continue
        # Typy bez obsługi w ezdxf nie znają atrybutu warstwy: wtedy bierzemy ją z surowego DXF.
        ob.warstwa = czysty(_atr(e, "layer", r.warstwa or "0"))
        if ob.warstwa.lower() not in nieznane | znane:
            nieznane.add(ob.warstwa.lower())
            rys.zglos("ostrzeżenie", f"warstwa „{ob.warstwa}” jest używana, ale nie ma jej na liście warstw", ob)
        if r.typ in ZNACZNIKI:
            ob.status = STRUKTURA
            continue
        ob.ukryty = bool(_atr(e, "invisible", 0))
        try:
            ob.wlasciwosci = _wlasciwosci(e)
            f = geo.FUNKCJE.get(ob.typ)
            if f is None:
                ob.status, ob.surowe = CZESCIOWY, sur.znaczniki(r)
                rys.zglos("częściowy", geo.CZESCIOWE.get(r.typ, "typ bez interpretacji w tej wersji: zachowane surowe dane"), ob)
                continue
            brak = _brakuje(e, ob.typ) if wprost else []
            if brak:  # geometrii nie podajemy, bo zawierałaby wartości zmyślone przez bibliotekę
                ob.status, ob.surowe = CZESCIOWY, sur.znaczniki(r)
                rys.zglos("częściowy", f"w pliku brakuje obowiązkowych danych obiektu ({', '.join(brak)}); zachowane surowe dane", ob)
            else:
                ob.geometria = f(e)
            _tekst(e, ob, rys)
            if r.typ in ("DIMENSION", "ARC_DIMENSION"):
                _wymiar(e, ob, doc, rys)
        except Exception as x:  # błąd jednego obiektu nie może zatrzymać reszty
            ob.status, ob.surowe = NIEODCZYTANY, sur.znaczniki(r)
            rys.zglos("nieodczytany", f"błąd odczytu: {type(x).__name__}: {x}", ob)
            continue
        for k in ("blok", "blok_graficzny"):
            if ob.geometria.get(k):
                ob.geometria[k] = czysty(ob.geometria[k])
        if geo.podejrzane_liczby(ob.geometria):
            rys.zglos("niepewny", "współrzędne lub wymiary mają wartość niemożliwą (nieskończoność, brak liczby albo ponad 10^15)", ob)


def _warstwy(doc, rys):
    ile = collections.Counter(o.warstwa.lower() for o in rys.obiekty if o.status != STRUKTURA)
    for w in doc.layers:
        n = czysty(w.dxf.name)
        rys.warstwy.append({
            "nazwa": n, "uchwyt": w.dxf.handle, "wyłączona": w.is_off(), "zamrożona": w.is_frozen(),
            "zablokowana": w.is_locked(), "drukowana": bool(w.dxf.get("plot", 1)), "kolor": abs(w.dxf.get("color", 7)),
            "kolor_rgb": list(w.rgb) if w.rgb else None, "rodzaj_linii": w.dxf.get("linetype", ""),
            "grubość_linii": w.dxf.get("lineweight", -3), "z_xref": "|" in n, "liczba_obiektów": ile.get(n.lower(), 0)})


def _style(doc, rys):
    def tab(t):
        return [{"nazwa": x.dxf.name, **_wlasciwosci(x)} for x in t]
    rys.style = {"teksty": tab(doc.styles), "wymiary": tab(doc.dimstyles), "linie": tab(doc.linetypes),
                 "multilinie": [{"nazwa": n, **_wlasciwosci(x)} for n, x in doc.mline_styles],
                 "multiodnośniki": [{"nazwa": n, **_wlasciwosci(x)} for n, x in doc.mleader_styles]}


def _uklady(doc, rys):
    ile = collections.Counter(o.miejsce for o in rys.obiekty if o.status != STRUKTURA)
    jedn = {0: "cale", 1: "milimetry", 2: "piksele"}
    for u in doc.layouts:
        d = u.dxf
        rys.uklady.append({
            "nazwa": u.name, "model": u.is_modelspace, "liczba_obiektów": ile.get(u.name, 0),
            "arkusz": d.get("paper_size", ""), "szerokość_mm": d.get("paper_width"), "wysokość_mm": d.get("paper_height"),
            "jednostki_wydruku": jedn.get(d.get("plot_paper_units"), "?"), "drukarka": d.get("plot_configuration_file", ""),
            "styl_wydruku": d.get("current_style_sheet", ""), "obrót_wydruku": d.get("plot_rotation", 0) * 90,
            "skala_wydruku": [d.get("scale_numerator"), d.get("scale_denominator")]})


def _nazwa_dyn(doc, ins, cache):
    n = ins.dxf.name
    if n not in cache:
        b = dynblkhelper.get_dynamic_block_definition(ins, doc)
        cache[n] = b.name if b is not None else None
    return cache[n]


def _bloki(doc, rys):
    po_h = {o.uchwyt: o for o in rys.obiekty}
    baza = {norm(h): e for h, e in doc.entitydb.items()}
    atr = collections.defaultdict(dict)
    for o in rys.obiekty:
        if o.typ == "ATTRIB" and o.status != NIEODCZYTANY:
            etyk, a = o.wlasciwosci.get("etykieta", ""), atr[o.rodzic]
            if etyk in a:
                rys.zglos("ostrzeżenie", f"wstawienie bloku ma kilka atrybutów o etykiecie „{etyk}”; kolejne mają w wyniku dopisany numer", o)
                n = 2
                while f"{etyk} ({n})" in a:
                    n += 1
                etyk = f"{etyk} ({n})"
            a[etyk] = o.tekst
    cache = {}
    wprost, w_glab = collections.Counter(), collections.Counter()
    dyn_wpis = set()

    def w_bloku(b):
        return [x for x in b if x.dxftype() == "INSERT" and x.dxf.hasattr("name")]

    for h, o in po_h.items():
        if o.typ != "INSERT" or o.status == NIEODCZYTANY:
            continue
        ins = baza.get(h)
        if ins is None or not ins.dxf.hasattr("name"):
            rys.zglos("niepewny", "nie udało się powiązać wstawienia z definicją bloku", o)
            continue
        o.geometria["atrybuty"] = atr.get(h, {})
        if doc.blocks.get(ins.dxf.name) is None:
            rys.zglos("nieodczytany", f"wstawiono blok „{ins.dxf.name}”, którego definicji nie ma w pliku", o)
            continue
        dyn = _nazwa_dyn(doc, ins, cache)
        o.geometria["blok_dynamiczny"] = czysty(dyn)
        if dyn and dyn not in dyn_wpis:
            dyn_wpis.add(dyn)
            rys.zglos("częściowy", f"blok dynamiczny „{dyn}”: odczytano nazwę źródłową, atrybuty i aktualny kształt; "
                      "nazwy i wartości jego parametrów nie są odczytywane", o)

    limit = [LIMIT_ZAGNIEZDZEN]

    def zejdz(ins, m, sciezka, uklad, poziom):
        b = doc.blocks.get(ins.dxf.name)
        if b is None:
            return
        dzieci = w_bloku(b)
        if not dzieci:
            return
        for kopia in (ins.multi_insert() if ins.mcount > 1 else (ins,)):
            m2 = kopia.matrix44() @ m
            for d in dzieci:
                if d.dxf.name in sciezka:
                    rys.zglos("ostrzeżenie", f"blok zawiera sam siebie: {' > '.join(sciezka + (d.dxf.name,))}", po_h.get(norm(d.dxf.handle)))
                    continue
                if limit[0] <= 0:
                    return
                for dk in (d.multi_insert() if d.mcount > 1 else (d,)):
                    limit[0] -= 1
                    w_glab[d.dxf.name.lower()] += 1
                    pkt = m2.transform(dk.ocs().to_wcs(Vec3(dk.dxf.insert)))
                    rys.wstawienia_zagniezdzone.append({
                        "układ": uklad, "ścieżka": czysty(" > ".join(sciezka)), "blok": czysty(d.dxf.name),
                        "blok_dynamiczny": czysty(_nazwa_dyn(doc, d, cache)), "poziom": poziom, "uchwyt": d.dxf.handle,
                        "punkt": geo.p(pkt), "atrybuty": atr.get(norm(d.dxf.handle), {})})
                zejdz(d, m2, sciezka + (d.dxf.name,), uklad, poziom + 1)

    for u in doc.layouts:
        for ins in w_bloku(u):
            wprost[ins.dxf.name.lower()] += ins.mcount
            zejdz(ins, Matrix44(), (ins.dxf.name,), u.name, 1)
    if limit[0] <= 0:
        rys.zglos("ostrzeżenie", f"lista bloków zagnieżdżonych przerwana po {LIMIT_ZAGNIEZDZEN} pozycjach; liczby wystąpień są zaniżone")

    ukl = {u.block_record_name.lower() for u in doc.layouts}
    for b in doc.blocks:
        n = b.name.lower()
        if n in ukl:
            continue
        rec = b.block_record
        rys.bloki.append({
            "nazwa": czysty(b.name), "uchwyt": rec.dxf.handle, "liczba_obiektów": len(b),
            "wstawień_wprost": wprost[n], "wstawień_w_innych_blokach": w_glab[n],
            "dynamiczny": dynblkhelper.is_dynamic_block_definition(rec), "anonimowy": b.name.startswith("*"),
            "xref": b.block.is_xref or b.block.is_xref_overlay, "punkt_bazowy": geo.p(b.block.dxf.base_point),
            "jednostki": rec.dxf.get("units", 0), "opis": b.block.dxf.get("description", ""),
            "atrybuty": [a.dxf.tag for a in b.query("ATTDEF")]})


def szukaj_pliku(sciezka, folder):
    """Szuka pliku zewnętrznego tylko w jawnych miejscach; zwraca ścieżkę albo None."""
    if not sciezka:
        return None
    pw = PureWindowsPath(sciezka)
    # Ścieżek sieciowych i adresów nie otwieramy: plik z zewnątrz nie może wymusić połączenia.
    if sciezka.startswith(("\\\\", "//")) or "://" in sciezka:
        kand = [Path(folder) / pw.name]
    elif pw.is_absolute():
        kand = [Path(sciezka), Path(folder) / pw.name]
    else:
        kand = [Path(folder) / Path(*pw.parts), Path(folder) / pw.name] if pw.parts else []
    for k in kand:
        try:
            if k.is_file():
                return str(Path(os.path.normpath(k)))
        except OSError:
            pass
    return None


def _xref(doc, rys, folder):
    poz = []
    for b in doc.blocks:
        bl = b.block
        if bl.is_xref or bl.is_xref_overlay:
            poz.append(("DWG (nakładka)" if bl.is_xref_overlay else "DWG", b.name, bl.dxf.get("xref_path", ""), b.block_record.dxf.handle))
    for o in doc.objects:
        t = o.dxftype()
        if t == "IMAGEDEF":
            poz.append(("obraz", "", o.dxf.get("filename", ""), o.dxf.handle))
        elif t in ("PDFDEFINITION", "DWFDEFINITION", "DGNDEFINITION"):
            poz.append((t[:3], o.dxf.get("name", ""), o.dxf.get("filename", ""), o.dxf.handle))
    for rodzaj, nazwa, sc, h in poz:
        sc = czysty(sc)
        znal = szukaj_pliku(sc, folder)
        siec = sc.startswith(("\\\\", "//")) or "://" in sc
        stan = "znaleziony" if znal else ("ścieżka sieciowa – niesprawdzona" if siec else "BRAK")
        rys.xref.append({"rodzaj": rodzaj, "nazwa": czysty(nazwa), "ścieżka": sc, "stan": stan, "znaleziono": znal or "", "uchwyt": h})
        if not znal:
            rys.zglos("ostrzeżenie", f"plik zewnętrzny ({rodzaj}): {stan}: {sc or '(pusta ścieżka)'}", typ="XREF", uchwyt=h)
        else:
            rys.zglos("informacja", f"plik zewnętrzny ({rodzaj}) istnieje, ale jego zawartość nie jest odczytywana: {sc}", typ="XREF", uchwyt=h)


def _powtorzone_bloki(sur, rys):
    ile = collections.Counter(r.miejsce.lower() for r in sur.rekordy if r.sekcja == "BLOCKS" and r.typ == "BLOCK")
    for n, k in ile.items():
        if k > 1:
            rys.zglos("niepewny", f"blok „{czysty(n)}” jest zdefiniowany {k} razy; obiekty wszystkich definicji połączono, "
                      "a nie wiadomo, która obowiązuje", typ="BLOCK")


def odczytaj(dxf, czytnik, folder_oryginalu, wersja_dwg="", wprost=False):
    """wprost: DXF jest plikiem użytkownika, a nie wynikiem konwersji; wtedy dodatkowo pilnujemy, by nie podać
    wartości domyślnych ezdxf jako treści pliku."""
    rys = Rysunek(czytnik, wersja_dwg=wersja_dwg)
    sur = SurowyDXF(Path(dxf))
    for u in sur.uwagi:
        rys.zglos("nieodczytany", u)
    # ezdxf szuka strony kodowej tylko w pierwszej sekcji pliku; spis surowy zna ją zawsze.
    doc = _wczytaj(dxf, rys, sur.kodowanie if wprost else None)
    rys.naglowek = {k: geo.prosta(doc.header.get(k)) for k in doc.header.varnames()}
    for k in ("$TDCREATE", "$TDUCREATE", "$TDUPDATE", "$TDUUPDATE", "$FINGERPRINTGUID", "$VERSIONGUID"):
        rys.naglowek.pop(k, None)  # ezdxf wpisuje tu chwilę odczytu i własne identyfikatory zamiast danych z pliku
        if sur.zmienne.get(k):
            v = sur.zmienne[k]
            try:
                rys.naglowek[k] = v if k.endswith("GUID") else float(v)
            except ValueError:
                rys.zglos("niepewny", f"nieczytelna data w nagłówku: {k} = {v}")
    if wprost:
        rys.naglowek = {k: v for k, v in rys.naglowek.items() if k in sur.zmienne}
        _powtorzone_bloki(sur, rys)
    _obiekty(doc, sur, rys, wprost)
    # Każdy etap osobno: awaria jednego nie kasuje reszty, ale trafia do raportu.
    for nazwa, f in (("warstwy", lambda: _warstwy(doc, rys)), ("style", lambda: _style(doc, rys)),
                     ("układy", lambda: _uklady(doc, rys)), ("bloki", lambda: _bloki(doc, rys)),
                     ("pliki zewnętrzne", lambda: _xref(doc, rys, folder_oryginalu))):
        try:
            f()
        except Exception as x:
            rys.zglos("nieodczytany", f"nie udało się odczytać działu „{nazwa}”: {type(x).__name__}: {x}")
    # Kontrola poprawności na końcu, bo audit zmienia dokument w pamięci.
    try:
        aud = doc.audit()
        grupy = collections.defaultdict(list)
        for b in list(aud.errors) + list(aud.fixes):
            grupy[getattr(b.code, "name", str(b.code))].append(b.message)
        for k, m in grupy.items():
            rys.zglos("informacja", f"kontrola poprawności DXF ({k}), naprawa tylko w pamięci, bez wpływu na wynik; "
                      f"przykład: {m[0]}", ile=len(m))
    except Exception as x:
        rys.zglos("informacja", f"kontrola poprawności przerwana: {type(x).__name__}: {x}")
    return rys, sur
