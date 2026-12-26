"""Masy ziemne: wykop i nasyp między terenem a rzędną albo drugą powierzchnią.

Metoda TIN: triangulacja Delaunaya punktów, objętość liczona ściśle na każdym trójkącie (różnica wysokości jest liniowa).
Dwie siatki TIN przecina się ze sobą i całkuje na częściach wspólnych. Metoda pikseli: raster do rzędnej albo dwa rastry na tej samej siatce.
Wykop: teren wyżej niż poziom docelowy; nasyp: teren niżej."""
import contextlib

import numpy as np
import pyproj
import rasterio
import shapely
from scipy.spatial import Delaunay, QhullError

from geo import uklady
from geo.tiff import wazne_piksele
from rdzen.model import NIEODCZYTANY, NIEPEWNY, Obiekt
from rdzen.narzedzia import BladCzytnika

LIMIT_TIN, LIMIT_DWOCH = 2_000_000, 200_000


def graniastoslupy(d, pole):
    """Całki dodatniej i ujemnej części funkcji liniowej na trójkątach. d: n × 3 różnice w wierzchołkach. Zwraca (wykop, nasyp)."""
    a, b, c = np.sort(np.asarray(d, float), axis=1).T
    pole = np.asarray(pole, float)
    calosc = pole * (a + b + c) / 3
    with np.errstate(divide="ignore", invalid="ignore"):
        szczyt = pole * c ** 3 / (3 * (c - a) * (c - b))         # dodatni tylko najwyższy wierzchołek
        dol = pole * (-a) ** 3 / (3 * (b - a) * (c - a))         # ujemny tylko najniższy
    dodatnie = np.where(a >= 0, calosc, np.where(c <= 0, 0.0, np.where(b <= 0, szczyt, calosc + dol)))
    return float(dodatnie.sum()), float((dodatnie - calosc).sum())


def _pola(t):
    """Pola trójkątów n × 3 × 2+."""
    p, q = t[:, 1, :2] - t[:, 0, :2], t[:, 2, :2] - t[:, 0, :2]
    return np.abs(p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]) / 2


def tin(p):
    """Trójkąty n × 3 × 3 z punktów n × 3 (współrzędne już przesunięte blisko zera) i liczba miejsc o sprzecznej wysokości."""
    xy, idx, ile = np.unique(p[:, :2], axis=0, return_inverse=True, return_counts=True)
    idx = idx.reshape(-1)
    h = np.bincount(idx, p[:, 2]) / ile
    lo, hi = np.full(len(xy), np.inf), np.full(len(xy), -np.inf)
    np.minimum.at(lo, idx, p[:, 2])
    np.maximum.at(hi, idx, p[:, 2])
    if len(xy) < 3:
        raise BladCzytnika("powierzchnia ma mniej niż 3 różne punkty")
    try:
        s = Delaunay(xy)
    except QhullError as e:
        raise BladCzytnika("punkty leżą na jednej prostej, nie tworzą powierzchni") from e
    if len(s.coplanar):  # Qhull pomija punkty zbyt bliskie sobie
        raise BladCzytnika(f"triangulacja pominęła {len(s.coplanar)} punktów leżących zbyt blisko siebie")
    return np.column_stack((xy, h))[s.simplices], int((hi > lo).sum())


def do_rzednej(p, rzedna):
    t, sprzeczne = tin(p)
    pole = _pola(t)
    w, n = graniastoslupy(t[:, :, 2] - rzedna, pole)
    return {"wykop": w, "nasyp": n, "pole": float(pole.sum())}, sprzeczne


def _plaszczyzny(t):
    """Współczynniki a, b, c płaszczyzn z = a·x + b·y + c."""
    return np.linalg.solve(np.concatenate((t[:, :, :2], np.ones((len(t), 3, 1))), axis=2), t[:, :, 2:])[:, :, 0]


def miedzy_tin(pa, pb):
    """Objętości między dwiema siatkami na wspólnym obszarze; suma pól części kontroluje kompletność przecięcia."""
    (ta, sa), (tb, sb) = tin(pa), tin(pb)
    ga, gb = ([shapely.multipoints(p[:, :2]).convex_hull for p in (pa, pb)])
    wspolne = shapely.intersection(ga, gb).area
    if not wspolne:
        raise BladCzytnika("powierzchnie nie mają wspólnego obszaru")
    # Trójkąt bez pola nie ma płaszczyzny, a do objętości nic nie wnosi.
    ta, tb = (t[_pola(t) > 1e-12 * max(1.0, _pola(t).max())] for t in (ta, tb))
    wa, wb = shapely.polygons(ta[:, :, :2]), shapely.polygons(tb[:, :, :2])
    i, j = shapely.STRtree(wb).query(wa, predicate="intersects")
    cz = shapely.intersection(wa[i], wb[j])
    m = shapely.get_type_id(cz) == 3
    cz, i, j = cz[m], i[m], j[m]
    xy, ktory = shapely.get_coordinates(cz, return_index=True)
    r = (_plaszczyzny(ta)[i] - _plaszczyzny(tb)[j])[ktory]
    d = r[:, 0] * xy[:, 0] + r[:, 1] * xy[:, 1] + r[:, 2]
    pierwszy = np.searchsorted(ktory, np.arange(len(cz)))[ktory]
    k = np.arange(len(xy) - 1)
    k = k[(ktory[k] == ktory[k + 1]) & (k > pierwszy[k])]        # wachlarz trójkątów wypukłej części
    tr = np.stack((xy[pierwszy[k]], xy[k], xy[k + 1]), axis=1)
    pole = _pola(tr)
    if abs(pole.sum() - wspolne) > 1e-6 * wspolne:
        raise BladCzytnika(f"przecięcie siatek jest niepełne (pole {pole.sum():.3f} zamiast {wspolne:.3f}); wyniku nie podano")
    w, n = graniastoslupy(np.stack((d[pierwszy[k]], d[k], d[k + 1]), axis=1), pole)
    return {"wykop": w, "nasyp": n, "pole": float(pole.sum()), "pole_terenu": ga.area, "pole_drugiej": gb.area}, sa + sb


def _wysokosci(d, okno=None):
    """Pasmo 1 jako liczby rzeczywiste po mnożniku i przesunięciu; brak danych = NaN."""
    s = d.read(1, window=okno)
    a = np.where(wazne_piksele(s, d.nodata), s.astype(float), np.nan)
    return a * d.scales[0] + d.offsets[0]


def piksele(a, b=None, rzedna=None):
    """Raster do rzędnej albo dwa rastry o tej samej siatce: suma różnic × pole piksela."""
    w = n = 0.0
    ile = bez = dziury = 0
    with rasterio.open(a["plik"]) as da, (rasterio.open(b["plik"]) if b else contextlib.nullcontext()) as db:
        for _, okno in da.block_windows(1):
            za = _wysokosci(da, okno)
            zb = _wysokosci(db, okno) if b else np.full_like(za, rzedna)
            r = za - zb
            dziury += int((np.isfinite(zb) & np.isnan(za)).sum())
            ok = np.isfinite(r)
            ile += int(ok.sum())
            bez += int((np.isfinite(za) & ~ok).sum())
            w, n = w + float(r[ok & (r > 0)].sum()), n - float(r[ok & (r < 0)].sum())
    if not ile:
        raise BladCzytnika("raster nie ma ważnych pikseli w obszarze porównania")
    s = abs(a["transform"].determinant)
    return {"wykop": w * s, "nasyp": n * s, "pole": ile * s, "piksele": ile, "piksele_terenu_bez_pary": bez, "dziury": dziury}


def _punkty(t):
    """Punkty powierzchni w kolejności wschód, północ (gdy osie są znane); raster daje środki pikseli."""
    if t.raster:
        r = t.raster
        if r["w"] * r["h"] > LIMIT_TIN:
            raise BladCzytnika("raster jest za duży do triangulacji; użyj dwóch rastrów o tej samej siatce")
        with rasterio.open(r["plik"]) as d:
            h = _wysokosci(d)
        w, k = np.nonzero(np.isfinite(h))
        x, y = r["transform"] @ (k + 0.5, w + 0.5)
        return np.column_stack((x, y, h[w, k]))
    return t.punkty[:, [1, 0, 2]] if t.osie == "NE" else t.punkty


def _zgodne(z, a, b):
    """Sprawdza, czy powierzchnie wolno porównać; wątpliwości zgłasza, sprzeczność to odmowa."""
    for pole, co in (("poziomy", "współrzędnych"), ("pionowy", "wysokości")):
        x, y = getattr(a.uklad, pole), getattr(b.uklad, pole)
        if x is not None and y is not None and not uklady.ten_sam(x, y):
            raise BladCzytnika(f"powierzchnie są w różnych układach {co}: {uklady.nazwa(x)} i {uklady.nazwa(y)}"
                               + ("; różnicy wysokości nie da się usunąć bez siatki" if pole == "pionowy" else ""))
        if x is None or y is None:
            z.zglos("niepewny", f"nie potwierdzono, że obie powierzchnie mają ten sam układ {co}", typ="MASY ZIEMNE")
    if bool(a.osie) != bool(b.osie):
        raise BladCzytnika("kolejność osi jednej z powierzchni jest nieustalona")
    if not a.osie:
        z.zglos("niepewny", "kolejność osi obu powierzchni jest nieustalona; przyjęto, że jest jednakowa", typ="MASY ZIEMNE")


def policz(z, a, b=None, rzedna=None, nazwa_b=""):
    """Dopisuje do zbioru obiekt z wynikiem albo z powodem, dla którego objętości nie policzono."""
    o = Obiekt("masy", "MASY ZIEMNE", "obliczenie", a.uklad.opis, NIEPEWNY, wlasciwosci={
        "teren": a.opis, "do": f"rzędna {rzedna:g}" if b is None else f"{nazwa_b}: {b.opis}"})
    z.obiekty.append(o)
    try:
        _policz(z, o, a, b, rzedna)
    except BladCzytnika as e:
        o.status = NIEODCZYTANY
        z.zglos("nieodczytany", f"nie policzono mas ziemnych: {e}", o)
    return o


def _policz(z, o, a, b, rzedna):
    for t in filter(None, (a, b)):
        if t.brak:
            raise BladCzytnika(t.brak)
        if t.uklad.zla_jednostka:
            raise BladCzytnika(t.uklad.zla_jednostka)
        if t.uklad.poziomy is not None and t.uklad.poziomy.is_geographic:
            raise BladCzytnika("współrzędne są w stopniach; objętość wymaga układu płaskiego")
    if b is not None:
        _zgodne(z, a, b)
    zal = ["wykop: teren wyżej niż poziom docelowy; nasyp: teren niżej", "bez spulchnienia i zagęszczenia gruntu, bez skarp i warstw konstrukcyjnych"]
    if b is None:
        zal.append("rzędna jest w tym samym układzie wysokości co teren")
    elif "podany przez użytkownika" in b.uklad.zapis:
        zal.append("układ drugiej powierzchni podał użytkownik; jej plik go nie zawiera")
    sprzeczne = 0
    if a.raster and (b is None or (b.raster and (a.raster["w"], a.raster["h"]) == (b.raster["w"], b.raster["h"])
                                   and np.allclose(a.raster["transform"], b.raster["transform"], rtol=1e-12, atol=1e-6))):
        w = piksele(a.raster, b and b.raster, rzedna)
        metoda = "piksele: różnica wysokości × pole piksela; piksel ma jedną wysokość na całej powierzchni"
        if w["piksele_terenu_bez_pary"]:
            z.zglos("niepewny", f"piksele terenu bez wysokości w drugiej powierzchni pominięto: {w['piksele_terenu_bez_pary']}", o)
        if w["dziury"]:
            z.zglos("niepewny", f"piksele bez wysokości terenu pominięto: {w['dziury']}; objętości i pole ich nie obejmują", o)
    else:
        pa, pb = _punkty(a), _punkty(b) if b is not None else None
        if len(pa) > LIMIT_TIN or (pb is not None and len(pa) + len(pb) > LIMIT_DWOCH):
            raise BladCzytnika(f"za dużo punktów do triangulacji (limit {LIMIT_TIN if pb is None else LIMIT_DWOCH}); rozrzedź dane")
        if not len(pa) or (pb is not None and not len(pb)):
            raise BladCzytnika("powierzchnia nie ma punktów z wysokością")
        for t, p in ((a, pa), (b, pb)):
            if t is not None and t.raster and (dziury := t.raster["w"] * t.raster["h"] - len(p)):
                z.zglos("niepewny", f"piksele rastra bez wysokości: {dziury}; dziury wypełniono trójkątami z sąsiednich pikseli", o)
        sr = np.array([*pa[:, :2].mean(0), 0.0])
        if pb is None:
            w, sprzeczne = do_rzednej(pa - sr, rzedna)
            metoda = "TIN (Delaunay), całkowanie ścisłe na trójkątach"
        else:
            w, sprzeczne = miedzy_tin(pa - sr, pb - sr)
            metoda = "TIN (Delaunay) obu powierzchni, przecięcie siatek i całkowanie ścisłe na częściach"
            for k, co in (("pole_terenu", "terenu"), ("pole_drugiej", "drugiej powierzchni")):
                if w[k] - w["pole"] > 1e-6 * w[k]:
                    z.zglos("niepewny", f"poza wspólnym obszarem zostało {w[k] - w['pole']:.2f} (jednostki pola) {co}; nie weszło do objętości", o)
        zal += ["punkty połączono triangulacją Delaunaya bez linii nieciągłości (skarp, krawężników)",
                "obszar = otoczka wypukła punktów; wklęsły obrys został wypełniony trójkątami"]
        if a.raster or (b is not None and b.raster):
            zal.append("raster zastąpiono punktami w środkach pikseli, więc skrajne pół piksela odpada")
        if sprzeczne:
            z.zglos("niepewny", f"miejsca z kilkoma różnymi wysokościami: {sprzeczne}; użyto średniej", o)
    jedn = {j for t in (a, b) if t is not None for c in (t.uklad.poziomy, t.uklad.pionowy) for j in ([c.axis_info[0].unit_name] if c is not None else ["?"])}
    if jedn == {"metre"}:
        j = "m"
    else:
        j = "jednostka pliku"
        z.zglos("niepewny", "układ poziomy lub wysokości nie jest podany w metrach albo jest nieznany; objętość jest w jednostkach pliku", o)
    if a.uklad.poziomy is not None:
        r = a.raster
        x, y = r["transform"] @ (r["w"] / 2, r["h"] / 2) if r else _punkty(a)[:, :2].mean(0)
        c = a.uklad.poziomy
        lon, lat = pyproj.Transformer.from_crs(c, c.geodetic_crs, always_xy=True).transform(x, y)
        s = pyproj.Proj(c).get_factors(lon, lat).areal_scale if np.isfinite([lon, lat]).all() else np.nan
        if np.isfinite(s):
            o.wlasciwosci["skala_pola_odwzorowania"] = round(float(s), 7)
            zal.append("pole liczone na płaszczyźnie układu, bez poprawki odwzorowania (skala pola podana obok) i bez redukcji na wysokość terenu")
    o.wlasciwosci.update({"wykop": w["wykop"], "nasyp": w["nasyp"], "wykop_minus_nasyp": w["wykop"] - w["nasyp"], "pole_obszaru": w["pole"],
                          "jednostka_objętości": f"{j}³", "metoda": metoda, "założenia": zal, "piksele": w.get("piksele")})
    z.zglos("niepewny", f"objętości są policzone, a nie odczytane ({metoda}); wynik zależy od założeń zapisanych przy obiekcie", o)
