"""Wypełnianie własnego szablonu DOCX: {{pole}}, {{grupa.pole}}, a w wierszu tabeli {{lista.pole}} powtarza wiersz.
Znacznik może być rozbity na fragmenty formatowania; wartość dostaje format jego pierwszego znaku."""
import copy
import io
import re

import docx
from docx.enum.text import WD_COLOR_INDEX
from docx.opc.constants import CONTENT_TYPE as CT
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.text.run import Run
from lxml import etree

from pisma.rodzaje import RODZAJE
from pisma.wartosci import ZNAK, Wartosc, specjalny

ZNACZNIK = re.compile(r"\{\{([^{}\n\t]*)\}\}")
P, R, T, TR, TBL = (qn("w:" + n) for n in ("p", "r", "t", "tr", "tbl"))
ZNAKI = {T: None, qn("w:tab"): "\t", qn("w:br"): "\n", qn("w:cr"): "\n"}
PRZYPISY = (CT.WML_FOOTNOTES, CT.WML_ENDNOTES)


def _przodek(e, nazwa):
    return next(e.iterancestors(nazwa), None)


def _wezly(p):
    """Fragmenty tekstu akapitu bez akapitów zagnieżdżonych (pola tekstowe są w środku akapitu)."""
    return [n for n in p.iter(*ZNAKI) if n.getparent().tag == R and _przodek(n, P) is p]


def _tekst(n):
    return (n.text or "") if n.tag == T else ZNAKI[n.tag]


def _nazwa(x):
    return " ".join(x.split())


def _ustaw(n, t):
    n.text = t
    n.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _wstaw(p, znalezione, wartosci):
    """Od końca, żeby wcześniejsze położenia w tekście zostały ważne."""
    wezly, poz, gdzie = _wezly(p), 0, []
    for n in wezly:
        gdzie.append((poz, n))
        poz += len(_tekst(n))
    for m, w in reversed(list(zip(znalezione, wartosci, strict=True))):
        zakres = [(o, n) for o, n in gdzie if o < m.end() and o + len(_tekst(n)) > m.start()]
        (o1, a), (o2, b) = zakres[0], zakres[-1]
        reszta = _tekst(b)[m.end() - o2:]
        r = a.getparent()
        _ustaw(a, _tekst(a)[:m.start() - o1])
        for _, n in zakres[1:-1]:
            n.getparent().remove(n)
        rpr, dalej = r.find(qn("w:rPr")), list(a.itersiblings())
        nowe = []

        def fragment(tekst=None):
            x = etree.SubElement(r, R)
            r.remove(x)
            if rpr is not None:
                x.append(copy.deepcopy(rpr))
            if tekst:
                Run(x, None).text = tekst
            nowe.append(x)
            return x
        if w.tekst:
            fragment(w.tekst)
        if w.brak:
            g = Run(fragment((" " if w.tekst else "") + w.brak), None)
            g.font.bold, g.font.highlight_color = True, WD_COLOR_INDEX.YELLOW
        if a is b:
            if reszta or dalej:
                x = fragment()
                if reszta:
                    _ustaw(etree.SubElement(x, T), reszta)
                x.extend(dalej)
        else:
            _ustaw(b, reszta)
            if dalej:
                fragment().extend(dalej)
        for x in reversed(nowe):
            r.addnext(x)


class Wypelnianie:
    def __init__(self, dane, zr):
        self.dane, self.zr = {k: v for k, v in dane.items() if not k.startswith("_")}, zr
        self.uzyte, self.pamiec, self.nieznane, self.uszkodzone, self.ile = set(), {}, {}, [], 0

    def _lista(self, nazwa):
        """Klucz listy powtarzanej dla znacznika „lista.pole” albo None."""
        k, _, reszta = nazwa.partition(".")
        v = self.dane.get(k)
        return k if reszta and nazwa not in self.dane and (isinstance(v, (list, str)) or v is None and k in self.dane) else None

    def wartosc(self, nazwa, wiersz=None):
        """wiersz: (lista, numer od 1, słownik pozycji) dla powtarzanego wiersza tabeli."""
        if wiersz and self._lista(nazwa) == wiersz[0]:
            lista, nr, poz = wiersz
            k = nazwa.partition(".")[2]
            adres = f"{lista}[{nr}].{k}"
            self.uzyte.add(f"{lista}.{k}")
            if k == "lp" and "lp" not in poz:
                return Wartosc(str(nr))
            jest, v = k in poz, poz.get(k)
        else:
            adres, v, jest = nazwa, self.dane, True
            if nazwa in self.dane:
                v = self.dane[nazwa]
            elif self._lista(nazwa):
                self.nieznane.setdefault(nazwa, "pole listy działa tylko w wierszu tabeli z tą listą")
                return Wartosc("", ZNAK)
            else:
                for k in nazwa.split("."):
                    jest = jest and isinstance(v, dict) and not specjalny(v) and k in v
                    v = v[k] if jest else None
            self.uzyte.add(nazwa)
        if not jest:
            self.nieznane.setdefault(nazwa if not wiersz or adres == nazwa else adres, "brak takiego pola w danych")
            return Wartosc("", ZNAK)
        if adres not in self.pamiec:
            self.pamiec[adres] = self.zr.wartosc(v, adres, wymagane=None)
        return self.pamiec[adres]

    def akapit(self, p, wiersz=None, puste=None):
        t = "".join(map(_tekst, _wezly(p)))
        if "{{" not in t and "}}" not in t:
            return
        m = [x for x in ZNACZNIK.finditer(t) if x[1].strip()]
        if re.search(r"\{\{\{|\}\}\}", t) or re.search(r"\{\{|\}\}", re.sub(ZNACZNIK, lambda x: "" if x[1].strip() else x[0], t)):
            self.uszkodzone.append(t.strip()[:100])
        self.ile += len(m)
        for s in p.iterancestors(qn("w:sdt")) if m else ():  # pole powiązane z danymi XML Word przywróciłby do starej treści
            for e in s.findall(f"{qn('w:sdtPr')}/*"):
                if e.tag in (qn("w:dataBinding"), qn("w:showingPlcHdr")):
                    e.getparent().remove(e)
        _wstaw(p, m, [puste(_nazwa(x[1])) if puste else self.wartosc(_nazwa(x[1]), wiersz) for x in m])

    def _listy(self, p):
        """Listy użyte w akapicie."""
        return {k for m in ZNACZNIK.finditer("".join(map(_tekst, _wezly(p)))) if (k := self._lista(_nazwa(m[1])))}

    def _wiersze(self, korzen):
        """Powiela wiersze z listą; zwraca akapity już wypełnione."""
        gotowe, kolejka = set(), list(korzen.iter(TR))
        for tr in kolejka:  # lista rośnie o wiersze tabel zagnieżdżonych w powielonych wierszach
            ak = [p for p in tr.iter(P) if _przodek(p, TR) is tr and p not in gotowe]
            nazwy = [_nazwa(m[1]) for p in ak for m in ZNACZNIK.finditer("".join(map(_tekst, _wezly(p))))]
            listy = list(dict.fromkeys(k for k in map(self._lista, nazwy) if k))
            if not listy:
                continue
            if len(listy) > 1:
                self.uszkodzone.append(f"wiersz tabeli łączy różne listy: {', '.join(listy)}")
                continue
            lista = listy[0]
            v = self.dane[lista]
            if isinstance(v, list) and v:
                wzor = copy.deepcopy(tr)
                for e in list(wzor.iter(qn("w:bookmarkStart"), qn("w:bookmarkEnd"))):
                    e.getparent().remove(e)
                for e in wzor.iter():
                    for a in [a for a in e.attrib if a.endswith(("}paraId", "}textId"))]:
                        del e.attrib[a]
                ostatni = tr
                for i, poz in enumerate(v, 1):
                    if i > 1:
                        cel = copy.deepcopy(wzor)
                        ostatni.addnext(cel)
                        ostatni = cel
                        kolejka += list(cel.iter(TR))[1:]
                    if not isinstance(poz, dict):
                        self.zr.brak(f"{lista}[{i}]", "pozycja listy ma być słownikiem {…}")
                        poz = {}
                    for p in [p for p in ostatni.iter(P) if _przodek(p, TR) is ostatni or self._listy(p) == {lista}]:
                        self.akapit(p, (lista, i, poz))
                        gotowe.add(p)
            else:  # pusta lista albo zdanie zamiast listy: jeden wiersz, treść w pierwszej kolumnie poza lp., w innych kreska
                self.uzyte.add(lista)
                if lista not in self.pamiec:
                    self.pamiec[lista] = self.zr.wartosc(v, lista, wymagane=None)
                w = self.pamiec[lista]
                cel = next((n for n in nazwy if self._lista(n) == lista and not n.endswith(".lp")), next(n for n in nazwy if self._lista(n) == lista))

                def puste(n, w=w, cel=cel, lista=lista):
                    return w if n == cel else Wartosc("–") if self._lista(n) == lista else self.wartosc(n)
                for p in ak:
                    self.akapit(p, puste=puste)
                    gotowe.add(p)
        return gotowe

    def czesc(self, korzen):
        gotowe = self._wiersze(korzen)
        for p in list(korzen.iter(P)):
            if p not in gotowe:
                self.akapit(p)

    def niewykorzystane(self):
        """Pola z danych, których szablon nie pokazał."""
        wynik = []

        def idz(v, nazwa):
            if nazwa in self.uzyte:
                return
            if isinstance(v, dict) and v and not specjalny(v):
                for k, x in v.items():
                    idz(x, f"{nazwa}.{k}")
            elif isinstance(v, list) and v and all(isinstance(x, dict) and not specjalny(x) for x in v):
                wynik.extend(f"{nazwa}.{k}" for k in dict.fromkeys(k for x in v for k in x) if f"{nazwa}.{k}" not in self.uzyte and not k.startswith("_"))
            else:
                wynik.append(nazwa)
        for k, v in self.dane.items():
            if k != "rodzaj" or v not in list(RODZAJE):  # „rodzaj” ze wzoru programu to nie treść
                idz(v, k)
        return wynik


def _pozostale(cz, korzen):
    """Liczba znaczników poza zwykłym tekstem: w kodach pól, równaniach, opisach obrazów i adresach odnośników."""
    teksty = ["".join(e.text or "" for e in p.iter() if isinstance(e.tag, str) and not len(e) and e.tag not in (T, qn("w:delText")) and _przodek(e, P) is p) for p in korzen.iter(P)]
    teksty += [a for e in korzen.iter() if e.getparent() is None or e.getparent().tag != qn("w:sdtPr") for a in e.attrib.values()]
    teksty += [re.sub("%7B", "{", re.sub("%7D", "}", r.target_ref, flags=re.I), flags=re.I) for r in cz.rels.values() if r.is_external]
    return sum(len(ZNACZNIK.findall(t)) for t in teksty)


def wypelnij(surowe, dane, zr):
    """(bajty dokumentu, raport). Szablon jest tylko czytany z pamięci."""
    d = docx.Document(io.BytesIO(surowe))
    w = Wypelnianie(dane, zr)
    poza = []
    for cz in list(d.part.package.iter_parts()):
        if cz.content_type in PRZYPISY:
            korzen = parse_xml(cz.blob)
            zostalo = _pozostale(cz, korzen)
            w.czesc(korzen)
            cz._blob = etree.tostring(korzen, xml_declaration=True, encoding="UTF-8", standalone=True)
        elif cz.content_type in (CT.WML_DOCUMENT_MAIN, CT.WML_HEADER, CT.WML_FOOTER):
            zostalo = _pozostale(cz, cz.element)
            w.czesc(cz.element)
        elif cz.blob.lstrip()[:1] == b"<" and (n := len(re.findall(rb"\{\{[^{}]+\}\}", cz.blob))):
            poza.append(f"{cz.partname}: {n}")
            continue
        else:
            continue
        if zostalo:
            poza.append(f"{cz.partname}, poza zwykłym tekstem (pole, równanie, odnośnik, opis obrazu): {zostalo}")
    b = io.BytesIO()
    d.save(b)
    return b.getvalue(), {"znacznikow": w.ile, "nieznane": w.nieznane, "niewykorzystane": w.niewykorzystane(), "uszkodzone": w.uszkodzone, "poza": poza}
