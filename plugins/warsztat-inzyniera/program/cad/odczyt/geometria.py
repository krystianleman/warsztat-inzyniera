"""Geometria i treść poszczególnych typów obiektów. Współrzędne wynikowe są globalne (WCS)."""
import math

from ezdxf.entities.acad_table import read_acad_table_content
from ezdxf.lldxf.tags import Tags, group_tags
from ezdxf.math import Vec3


def p(v):
    v = Vec3(v)
    return [v.x, v.y, v.z]


def _wcs(e, v):
    return p(e.ocs().to_wcs(Vec3(v)))


def prosta(v):
    """Zamienia wartości ezdxf na typy zwykłe (do JSON)."""
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if hasattr(v, "x") and hasattr(v, "y"):
        return [v.x, v.y, getattr(v, "z", 0.0)]
    if isinstance(v, dict):
        return {str(k): prosta(x) for k, x in v.items()}
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).hex()
    if hasattr(v, "__iter__"):
        return [prosta(x) for x in v]
    if hasattr(v, "item"):
        return v.item()
    return str(v)


def linia(e):
    a, b = Vec3(e.dxf.start), Vec3(e.dxf.end)
    return {"początek": p(a), "koniec": p(b), "długość": (b - a).magnitude}


def okrag(e):
    return {"środek": _wcs(e, e.dxf.center), "promień": e.dxf.radius}


def luk(e):
    return {**okrag(e), "kąt_początkowy": e.dxf.start_angle, "kąt_końcowy": e.dxf.end_angle,
            "początek": p(e.start_point), "koniec": p(e.end_point)}


def elipsa(e):
    return {"środek": p(e.dxf.center), "oś_główna": p(e.dxf.major_axis), "stosunek_osi": e.dxf.ratio,
            "parametr_początkowy": e.dxf.start_param, "parametr_końcowy": e.dxf.end_param}


def lwpolilinia(e):
    pkt = e.get_points("xyseb")
    return {"punkty": [p(v) for v in e.vertices_in_wcs()], "zamknięta": bool(e.closed),
            "wybrzuszenia": [x[4] for x in pkt], "szerokości": [[x[2], x[3]] for x in pkt]}


def polilinia(e):
    tryb = e.get_mode()
    w = {"rodzaj": tryb, "zamknięta": bool(e.is_closed)}
    # Polilinia wygładzona (flaga 4) trzyma obok krzywej punkty ramki sterującej (flaga 16): to nie jest jej kształt.
    wygladzona = e.dxf.get("flags", 0) & 4
    ramka = [bool(wygladzona and v.dxf.get("flags", 0) & 16) for v in e.vertices]
    if tryb == "AcDb2dPolyline":
        pkt = [p(v) for v in e.points_in_wcs()]
        w["punkty"] = [v for v, r in zip(pkt, ramka) if not r]
        w["wybrzuszenia"] = [v.dxf.get("bulge", 0.0) for v, r in zip(e.vertices, ramka) if not r]
        if any(ramka):
            w["punkty_ramki"] = [v for v, r in zip(pkt, ramka) if r]
    else:
        pkt = [(p(v.dxf.location), r) for v, r in zip(e.vertices, ramka) if v.dxf.hasattr("location") and not v.is_face_record]
        w["punkty"] = [v for v, r in pkt if not r]
        if any(ramka):
            w["punkty_ramki"] = [v for v, r in pkt if r]
        w["ściany"] = [[v.dxf.get(f"vtx{i}", 0) for i in range(4)] for v in e.vertices if v.is_face_record]
    return w


def splajn(e):
    return {"stopień": e.dxf.degree, "zamknięta": bool(e.closed), "punkty_kontrolne": prosta(e.control_points),
            "węzły": prosta(e.knots), "wagi": prosta(e.weights), "punkty_dopasowania": prosta(e.fit_points)}


def tekst(e):
    w = {"punkt": _wcs(e, e.dxf.insert), "wysokość": e.dxf.height, "obrót": e.dxf.get("rotation", 0.0),
         "styl": e.dxf.get("style", "Standard")}
    # Punkt wyrównania ma znaczenie tylko przy wyrównaniu innym niż domyślne.
    if e.dxf.hasattr("align_point") and (e.dxf.get("halign", 0) or e.dxf.get("valign", 0)):
        w["punkt_wyrównania"] = _wcs(e, e.dxf.align_point)
        w["wyrównanie"] = [e.dxf.get("halign", 0), e.dxf.get("valign", 0)]
    return w


def mtekst(e):
    return {"punkt": p(e.dxf.insert), "wysokość": e.dxf.char_height, "szerokość_ramki": e.dxf.get("width", 0.0),
            "obrót": e.get_rotation(), "punkt_zaczepienia": e.dxf.get("attachment_point", 1),
            "styl": e.dxf.get("style", "Standard")}


def wstawienie(e):
    w = {"blok": e.dxf.name, "punkt": _wcs(e, e.dxf.insert), "obrót": e.dxf.get("rotation", 0.0),
         "skala": [e.dxf.get("xscale", 1.0), e.dxf.get("yscale", 1.0), e.dxf.get("zscale", 1.0)]}
    if e.mcount > 1:
        w["szyk"] = {"wiersze": e.dxf.row_count, "kolumny": e.dxf.column_count,
                     "odstęp_wierszy": e.dxf.row_spacing, "odstęp_kolumn": e.dxf.column_spacing}
    return w


def _krawedz(k):
    return {"rodzaj": type(k).__name__, **{a: prosta(v) for a, v in vars(k).items() if not a.startswith("_")}}


def kreskowanie(e):
    ocs, z = e.ocs(), Vec3(e.dxf.get("elevation", (0, 0, 0))).z
    granice = []
    for s in e.paths:
        g = {"flagi": s.path_type_flags, "obiekty_źródłowe": list(s.source_boundary_objects)}
        if hasattr(s, "vertices"):
            g.update(rodzaj="polilinia", zamknięta=bool(s.is_closed), wybrzuszenia=[v[2] for v in s.vertices],
                     punkty=[p(ocs.to_wcs(Vec3(v[0], v[1], z))) for v in s.vertices])
        else:
            g.update(rodzaj="krawędzie", krawędzie_w_układzie_obiektu=[_krawedz(k) for k in s.edges])
        granice.append(g)
    w = {"wzór": e.dxf.get("pattern_name", ""), "pełne": bool(e.dxf.get("solid_fill", 0)),
         "skala": e.dxf.get("pattern_scale", 1.0), "kąt": e.dxf.get("pattern_angle", 0.0),
         "zespolone": bool(e.dxf.get("associative", 0)), "granice": granice}
    # Rodzaj 0 = zwykłe wypełnienie z zapisanymi na zapas ustawieniami gradientu.
    if getattr(e, "gradient", None) and e.gradient.kind:
        w["gradient"] = {a: prosta(v) for a, v in vars(e.gradient).items()}
    return w


def _naroza(e, ocs):
    # LibreDWG zapisuje wysokość SOLID/TRACE osobno (kod 38), a narożniki tylko jako X, Y.
    wys = (e.dxf.get("elevation", 0) or 0) if ocs else 0

    def f(v):
        v = Vec3(v)
        return _wcs(e, Vec3(v.x, v.y, v.z or wys)) if ocs else p(v)
    return {"narożniki": [f(e.dxf.get(f"vtx{i}")) for i in range(4) if e.dxf.hasattr(f"vtx{i}")]}


def wymiar(e):
    d = e.dxf
    w = {"rodzaj": {0: "liniowy", 1: "wyrównany", 2: "kątowy", 3: "średnica", 4: "promień", 5: "kątowy 3-punktowy",
                    6: "współrzędna", 8: "długość łuku"}.get(e.dimtype, str(e.dimtype)),
         "styl": d.get("dimstyle", "Standard"), "blok_graficzny": d.get("geometry", "")}
    if e.dxftype() == "ARC_DIMENSION":
        w["rodzaj"] = "długość łuku"  # numer rodzaju bywa tu zapisany jako 5 albo 8
    for n in ("defpoint", "defpoint2", "defpoint3", "defpoint4", "defpoint5"):
        if d.hasattr(n):
            w[n] = p(d.get(n))
    if d.hasattr("text_midpoint"):
        w["środek_tekstu"] = _wcs(e, d.text_midpoint)
    return w


def rzutnia(e):
    d = e.dxf
    h = d.get("view_height", 0) or 0
    return {"środek": p(d.center), "szerokość": d.width, "wysokość": d.height,
            "stan": d.get("status", 0), "środek_widoku": prosta(d.get("view_center_point")), "wysokość_widoku": h,
            "skala": (d.height / h) if h else None, "warstwy_zamrożone_w_rzutni": prosta(e.frozen_layers)}


def odnosnik(e):
    return {"punkty": [p(v) for v in e.vertices], "opis": (e.dxf.get("annotation_handle", "") or "").lstrip("0")}


def multiodnosnik(e):
    c = e.context
    linie = [[p(v) for v in ln.vertices] for ld in c.leaders for ln in ld.lines]
    w = {"linie": linie, "końce": [p(ld.last_leader_point) for ld in c.leaders], "skala": c.scale}
    if c.mtext:
        w["punkt_tekstu"] = p(c.mtext.insert)
    if c.block:
        w["blok"] = c.block.block_record_handle
        w["punkt_bloku"] = p(c.block.insert)
        w["atrybuty_bloku"] = [[a.handle, a.text] for a in e.block_attribs]
    return w


def obraz(e):
    w = {"punkt": p(e.dxf.insert), "u": p(e.dxf.u_pixel), "v": p(e.dxf.v_pixel), "rozmiar_px": prosta(e.dxf.image_size)}
    if e.dxftype() == "IMAGE":
        w["plik"] = e.image_def.dxf.filename if e.image_def else None
    else:
        w["granica"] = [p(v) for v in e.boundary_path_wcs()]
    return w


def podklad(e):
    u = e.get_underlay_def()
    return {"punkt": _wcs(e, e.dxf.insert), "skala": [e.dxf.scale_x, e.dxf.scale_y, e.dxf.scale_z],
            "obrót": e.dxf.get("rotation", 0.0), "plik": u.dxf.filename if u else None,
            "strona": u.dxf.name if u else None,
            "przycięcie": [p(v) for v in e.boundary_path] if e.dxf.get("flags", 0) & 1 else None}


def multilinia(e):
    styl = e.dxf.get("style_name", "")
    if not styl and e.doc is not None:  # LibreDWG podaje sam uchwyt stylu
        s = e.doc.entitydb.get(e.dxf.get("style_handle") or "")
        styl = s.dxf.name if s is not None and s.dxftype() == "MLINESTYLE" else ""
    return {"punkty": [p(v.location) for v in e.vertices], "styl": styl,
            "skala": e.dxf.get("scale_factor", 1.0), "zamknięta": bool(e.is_closed)}


def _komorki(e):
    """ezdxf bierze gotowy napis komórki (302); ODA zostawia go pustym i zapisuje samą wartość (kody 2 i 1)."""
    wiersze = read_acad_table_content(e)
    t = e.xtags.get_subclass("AcDbTable")
    if not t.has_tag(302):
        return wiersze
    wartosci = []
    for g in group_tags(t, splitcode=301):
        g = Tags(g)
        tekstowa = g.get_first_value(90, 0) == 4
        wartosci.append("".join(str(x.value) for x in g if x.code in (1, 2, 3)) if tekstowa else "")
    i, wynik = 0, []
    for w in wiersze:
        wynik.append([k or (wartosci[i + n] if i + n < len(wartosci) else "") for n, k in enumerate(w)])
        i += len(w)
    return wynik


def tabela(e):
    t = e.xtags.get_subclass("AcDbBlockReference")
    pkt = t.get_first_value(10, None)
    return {"punkt": p(pkt) if pkt is not None else None, "blok_graficzny": t.get_first_value(2, ""),
            "komórki": _komorki(e)}


def siatka(e):
    return {"wierzchołki": prosta(e.vertices), "ściany": prosta(e.faces), "poziom": e.dxf.get("levels", 0)}


# ODA zapisuje podkłady pod drugą, równoważną nazwą.
INNE_NAZWY = {"PDFREFERENCE": "PDFUNDERLAY", "DWFREFERENCE": "DWFUNDERLAY", "DGNREFERENCE": "DGNUNDERLAY"}

FUNKCJE = {
    "LINE": linia, "CIRCLE": okrag, "ARC": luk, "ELLIPSE": elipsa, "LWPOLYLINE": lwpolilinia,
    "POLYLINE": polilinia, "SPLINE": splajn, "HELIX": splajn, "TEXT": tekst, "ATTRIB": tekst, "ATTDEF": tekst,
    "MTEXT": mtekst, "INSERT": wstawienie, "HATCH": kreskowanie, "MPOLYGON": kreskowanie, "DIMENSION": wymiar,
    "ARC_DIMENSION": wymiar, "VIEWPORT": rzutnia, "LEADER": odnosnik, "MULTILEADER": multiodnosnik,
    "MLEADER": multiodnosnik, "IMAGE": obraz, "WIPEOUT": obraz, "PDFUNDERLAY": podklad, "DWFUNDERLAY": podklad,
    "DGNUNDERLAY": podklad, "ACAD_TABLE": tabela, "MESH": siatka,
    "POINT": lambda e: {"punkt": p(e.dxf.location)},
    "VERTEX": lambda e: {"punkt": p(e.dxf.get("location", (0, 0, 0))), "wybrzuszenie": e.dxf.get("bulge", 0.0)},
    "SOLID": lambda e: _naroza(e, True), "TRACE": lambda e: _naroza(e, True), "3DFACE": lambda e: _naroza(e, False),
    "RAY": lambda e: {"początek": p(e.dxf.start), "kierunek": p(e.dxf.unit_vector)},
    "XLINE": lambda e: {"punkt": p(e.dxf.start), "kierunek": p(e.dxf.unit_vector)},
    "MLINE": multilinia,
    "TOLERANCE": lambda e: {"punkt": p(e.dxf.insert), "kierunek": p(e.dxf.x_axis_vector)},
    "SHAPE": lambda e: {"punkt": _wcs(e, e.dxf.insert), "kształt": e.dxf.name, "wysokość": e.dxf.size,
                        "obrót": e.dxf.get("rotation", 0.0)},
}

# Bez tych wartości ezdxf po cichu podstawia domyślne (promień 1, koniec 0,0,0).
WYMAGANE = {
    "LINE": ("start", "end"), "CIRCLE": ("center", "radius"), "ARC": ("center", "radius", "start_angle", "end_angle"),
    "ELLIPSE": ("center", "major_axis", "ratio"), "TEXT": ("insert", "height"), "ATTRIB": ("insert", "height", "tag"),
    "ATTDEF": ("insert", "height", "tag"), "MTEXT": ("insert", "char_height"), "INSERT": ("name", "insert"), "POINT": ("location",),
    "SOLID": ("vtx0", "vtx1", "vtx2"), "TRACE": ("vtx0", "vtx1", "vtx2"), "3DFACE": ("vtx0", "vtx1", "vtx2"),
}

CZESCIOWE = {
    **{t: "bryła lub powierzchnia ACIS: rozpoznana, kształt nie jest interpretowany"
       for t in ("3DSOLID", "REGION", "BODY", "SURFACE", "EXTRUDEDSURFACE", "LOFTEDSURFACE", "REVOLVEDSURFACE",
                 "SWEPTSURFACE", "PLANESURFACE", "NURBSURFACE")},
    "ACAD_PROXY_ENTITY": "obiekt innego programu (proxy): zachowane surowe dane, treść nieznana",
    "OLE2FRAME": "osadzony obiekt OLE (np. arkusz): zawartość nie jest odczytywana",
}


def podejrzane_liczby(g):
    """Czy w geometrii jest NaN, nieskończoność albo wartość bez sensu fizycznego."""
    if isinstance(g, bool):
        return False
    if isinstance(g, (int, float)):
        return not math.isfinite(g) or abs(g) > 1e15
    if isinstance(g, dict):
        return any(podejrzane_liczby(v) for v in g.values())
    if isinstance(g, (list, tuple)):
        return any(podejrzane_liczby(v) for v in g)
    return False
