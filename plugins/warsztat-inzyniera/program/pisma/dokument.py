"""Układ dokumentu DOCX: A4, tabele o stałej szerokości, powtarzane nagłówki, numeracja stron, wyróżnione braki."""
import datetime
import io

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

SZEROKOSC = 17.0  # cm, A4 bez marginesów


def _el(rodzic, nazwa, **atr):
    e = OxmlElement(nazwa)
    for k, v in atr.items():
        e.set(qn("w:" + k), str(v))
    rodzic.append(e)
    return e


def _pole(akapit, kod):
    """Pole Worda (PAGE, NUMPAGES), które liczy sam Word."""
    for typ, tresc in (("begin", None), (None, kod), ("separate", None), ("t", "1"), ("end", None)):
        r = akapit.add_run()
        if typ is None:
            _el(r._r, "w:instrText").text = tresc
        elif typ == "t":
            r.text = tresc
        else:
            _el(r._r, "w:fldChar", fldCharType=typ)


def nowy(tytul, numer):
    d = docx.Document()
    s = d.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(2)
    s.top_margin, s.bottom_margin, s.header_distance, s.footer_distance = Cm(2.2), Cm(2), Cm(1.1), Cm(1)
    n = d.styles["Normal"]
    n.font.name, n.font.size = "Arial", Pt(10)
    n.paragraph_format.space_after, n.paragraph_format.space_before, n.paragraph_format.line_spacing = Pt(4), Pt(0), 1.1
    for nazwa, rozmiar in (("Title", 15), ("Heading 1", 11)):
        st = d.styles[nazwa]
        st.font.name, st.font.size, st.font.bold, st.font.color.rgb = "Arial", Pt(rozmiar), True, RGBColor(0, 0, 0)
        rf = st.element.rPr.rFonts
        for k in list(rf.attrib):
            if "Theme" in k:
                del rf.attrib[k]
        for k in ("ascii", "hAnsi", "cs", "eastAsia"):
            rf.set(qn("w:" + k), "Arial")
    ppr = d.styles["Title"].element.pPr
    for b in ppr.findall(qn("w:pBdr")):
        ppr.remove(b)
    d.styles["Title"].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    d.styles["Title"].paragraph_format.space_after = Pt(12)
    h = d.styles["Heading 1"].paragraph_format
    h.space_before, h.space_after, h.keep_with_next = Pt(12), Pt(4), True
    jezyk = d.styles.element.find(".//" + qn("w:lang"))
    if jezyk is not None:
        jezyk.set(qn("w:val"), "pl-PL")
    w = d.core_properties
    w.author, w.last_modified_by, w.title, w.comments, w.language = "", "", tytul, "", "pl-PL"
    w.created = w.modified = datetime.datetime.now(datetime.UTC).replace(tzinfo=None)
    g = s.header.paragraphs[0]
    g.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    g.add_run(tytul + (", nr " if numer.tekst else ""))
    if numer.tekst:
        wstaw(g, numer)
    p = s.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run("Strona ")
    _pole(p, "PAGE")
    p.add_run(" z ")
    _pole(p, "NUMPAGES")
    for x in (g, p):
        for r in x.runs:
            r.font.size = Pt(8)
    d.add_paragraph(tytul, "Title")
    return d


def wyroznij(run):
    run.font.bold, run.font.highlight_color = True, WD_COLOR_INDEX.YELLOW


def wstaw(akapit, w, gruby=False):
    """Wartość, a po niej wyróżniony napis, gdy jest pusta lub niepewna."""
    if w.tekst:
        akapit.add_run(w.tekst).bold = gruby or None
    if w.brak:
        wyroznij(akapit.add_run((" " if w.tekst else "") + w.brak))


def _komorka(k, w, gruby=False, prawo=False, cien=""):
    p = k.paragraphs[0]
    p.paragraph_format.space_after = p.paragraph_format.space_before = Pt(2)
    if prawo:
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if isinstance(w, str):
        p.add_run(w).bold = gruby or None
    else:
        wstaw(p, w, gruby)
    if cien:
        _el(k._tc.get_or_add_tcPr(), "w:shd", val="clear", color="auto", fill=cien)


def tabela(d, naglowki, szerokosci, wiersze, prawe=(), grube=(), styl="Table Grid"):
    """Wiersze to listy napisów lub Wartosc; `grube` to numery wierszy nagłówkowych pozycji."""
    t = d.add_table(0, len(szerokosci), styl)
    t.autofit, t.alignment = False, WD_TABLE_ALIGNMENT.CENTER
    for g, s in zip(t._tbl.tblGrid.findall(qn("w:gridCol")), szerokosci):
        g.set(qn("w:w"), str(Cm(s).twips))
    tresc = ([naglowki] if naglowki else []) + list(wiersze)
    if not tresc:
        return t
    for i, w in enumerate(tresc):
        tr = t.add_row()
        glowa = bool(naglowki) and i == 0
        wl = tr._tr.get_or_add_trPr()
        _el(wl, "w:cantSplit")
        if glowa:
            _el(wl, "w:tblHeader")
        gruby = glowa or i - bool(naglowki) in grube
        for k, (kom, v) in enumerate(zip(tr.cells, w, strict=True)):
            kom.width = Cm(szerokosci[k])
            _komorka(kom, v, gruby, k in prawe and not glowa, "E7ECF1" if glowa else "F5F7F9" if gruby else "")
            if glowa:  # nagłówek nie zostaje sam na końcu strony
                kom.paragraphs[0].paragraph_format.keep_with_next = True
    odstep = d.add_paragraph().paragraph_format  # bez akapitu Word skleiłby sąsiednie tabele
    odstep.space_after, odstep.line_spacing = Pt(0), Pt(6)
    return t


def pola(d, pary):
    """Tabela etykieta – wartość."""
    t = tabela(d, None, (5, SZEROKOSC - 5), [[e, w] for e, w in pary])
    for r in t.rows:
        r.cells[0].paragraphs[0].runs[0].bold = True
        _el(r.cells[0]._tc.get_or_add_tcPr(), "w:shd", val="clear", color="auto", fill="F5F7F9")


def akapity(d, w):
    p = d.add_paragraph()
    wstaw(p, w)


def podpisy(d, role):
    """Puste miejsca na podpis, nierozdzielane między strony i trzymane z końcem treści, żeby nie zostały same na kartce."""
    kol = 3 if len(role) == 3 else 2
    if d.tables:
        for k in d.tables[-1].rows[-1].cells:
            for p in k.paragraphs:
                p.paragraph_format.keep_with_next = True
    for p in d.paragraphs[-2:]:
        p.paragraph_format.keep_with_next = True
    t = d.add_table(0, kol)
    t.autofit = False
    for i in range(0, len(role), kol):
        tr = t.add_row()
        _el(tr._tr.get_or_add_trPr(), "w:cantSplit")
        for k, w in zip(tr.cells, role[i:i + kol]):
            k.width = Cm(SZEROKOSC / kol)
            p = k.paragraphs[0]
            p.paragraph_format.space_before, p.paragraph_format.keep_with_next = Pt(34), i + kol < len(role)
            p.add_run("." * 40)
            p = k.add_paragraph()
            p.paragraph_format.keep_with_next = i + kol < len(role)
            wstaw(p, w)
            p = k.add_paragraph()
            p.paragraph_format.keep_with_next = i + kol < len(role)
            r = p.add_run("data i podpis")
            r.font.size = Pt(8)
            for x in k.paragraphs:
                x.alignment = WD_ALIGN_PARAGRAPH.CENTER


def bajty(d):
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()
