"""Zginanie przekroju żelbetowego według PN-EN 1992-1-1:2008: jawny rachunek z prostokątnym rozkładem naprężeń. Liczone w N i mm."""
import math

from obliczenia.wspolne import BrakDanych, Rezultat

KLASY = {f"C{a}/{b}": a for a, b in ((12, 15), (16, 20), (20, 25), (25, 30), (30, 37), (35, 45), (40, 50), (45, 55), (50, 60),
                                     (55, 67), (60, 75), (70, 85), (80, 95), (90, 105))}  # PN-EN 1992-1-1:2008, tabl. 3.1


def beton(fck):
    """(lambda, eta, eps_cu3, fctm) – wzory z p. 3.1.7 i tabl. 3.1."""
    if fck <= 50:
        return 0.8, 1.0, 0.0035, 0.3 * fck ** (2 / 3)
    return 0.8 - (fck - 50) / 400, 1 - (fck - 50) / 200, (2.6 + 35 * ((90 - fck) / 100) ** 4) / 1000, 2.12 * math.log(1 + (fck + 8) / 10)


def policz(z, j):
    mm, mpa = j.p * 1000, j.n / 1000
    b, h, c, strz, fi = z["b"] * mm, z["h"] * mm, z["otulina"] * mm, z["strzemie"] * mm, z["prety"]["srednica"] * mm
    n, fyk, es = int(z["prety"]["liczba"]), z["fyk"] * mpa, z["Es"] * mpa
    braki = []
    if z["klasa_betonu"] not in KLASY:
        braki.append(("", f"nieznana klasa betonu „{z['klasa_betonu']}”; dozwolone: {', '.join(KLASY)}"))
    if z["alfa_cc"] > 1:
        braki.append(("", "alfa_cc większe od 1"))
    braki += [("", f"{g} mniejsze od 1") for g in ("gamma_C", "gamma_S") if z[g] < 1]
    if not 1e5 <= es <= 3e5:
        braki.append(("", f"Es = {es:.6g} MPa nie pasuje do stali zbrojeniowej: sprawdź jednostkę naprężenia"))
    if not 200 <= fyk <= 1000:
        braki.append(("", f"fyk = {fyk:.6g} MPa nie pasuje do stali zbrojeniowej: sprawdź jednostkę naprężenia"))
    d = h - c - strz - fi / 2
    if d <= 0:
        braki.append(("", "otulina, strzemię i pręt nie mieszczą się w wysokości przekroju"))
    s = (b - 2 * (c + strz) - n * fi) / (n - 1) if n > 1 else b - 2 * (c + strz) - fi
    if s <= 0:
        braki.append(("/prety", f"{n} prętów nie mieści się w jednej warstwie"))
    if braki:
        raise BrakDanych(*braki)
    fck = KLASY[z["klasa_betonu"]]
    lam, eta, ecu, fctm = beton(fck)
    fcd, fyd = z["alfa_cc"] * fck / z["gamma_C"], fyk / z["gamma_S"]
    pas = eta * fcd * b
    pole = n * math.pi * fi ** 2 / 4
    x = pole * fyd / (pas * lam)
    es1 = ecu * (d - x) / x
    plynie = es1 >= fyd / es
    if not plynie:  # stal sprężysta: pas·lam·x² + As·Es·ecu·x − As·Es·ecu·d = 0
        k = pole * es * ecu
        x = (-k + math.sqrt(k * k + 4 * pas * lam * k * d)) / (2 * pas * lam)
        es1 = ecu * (d - x) / x
    sig = min(fyd, es * es1)
    zz = d - lam * x / 2
    mrd = pole * sig * zz
    med = z["M_Ed"] * j.s * j.d * 1e6
    amin, amax = max(0.26 * fctm / fyk, 0.0013) * b * d, 0.04 * b * h
    r = Rezultat("rachunek własny: prostokątny rozkład naprężeń w betonie, stal sprężysto-plastyczna bez wzmocnienia, stan graniczny betonu", z["norma"], [
        "Przekrój prostokątny pojedynczo zbrojony, bez siły podłużnej; płaskie przekroje, beton nie przenosi rozciągania.",
        f"Jedna warstwa prętów: d = h − otulina − strzemię − φ/2. Otulina {z['otulina']:g} {j.j['przekroj']} przyjęta do strzemienia; jej minimum według klasy ekspozycji nie sprawdzono.",
        f"αcc = {z['alfa_cc']:g}, γC = {z['gamma_C']:g}, γS = {z['gamma_S']:g}, Es wzięte z pliku; zgodności z załącznikiem krajowym nie sprawdzono.",
        f"λ = {lam:.4g}, η = {eta:.4g}, εcu3 = {ecu * 1000:.4g}‰ (p. 3.1.7, tabl. 3.1); As,min i As,max według wartości zalecanych w p. 9.2.1.1.",
        f"M_Ed z kombinacji „{z['kombinacja']}” podanej w pliku; bez ścinania, zarysowania, ugięcia, zakotwienia i pożaru."])

    def dodaj(nazwa, v, jed, opis, adres=""):
        r.dodaj(nazwa, v, jed, opis, adres=adres, kombinacja=z["kombinacja"] if nazwa in ("M_Ed/M_Rd", "A_s,req") else "")
    jp, jn = j.j["przekroj"], j.j["naprezenie"]
    dodaj("f_ck", fck / mpa, jn, "wytrzymałość charakterystyczna z klasy betonu")
    dodaj("f_cd", fcd / mpa, jn, "wytrzymałość obliczeniowa betonu")
    dodaj("f_yd", fyd / mpa, jn, "granica plastyczności obliczeniowa")
    dodaj("f_ctm", fctm / mpa, jn, "średnia wytrzymałość betonu na rozciąganie")
    dodaj("d", d / mm, jp, "wysokość użyteczna")
    dodaj("s", s / mm, jp, "odstęp prętów w świetle" if n > 1 else "wolna szerokość przy jednym pręcie", "/prety")
    dodaj("A_s", pole / mm ** 2, j.przekroj(2), "pole zbrojenia rozciąganego", "/prety")
    dodaj("x", x / mm, jp, "wysokość strefy ściskanej")
    dodaj("x/d", x / d, "–", "względna wysokość strefy ściskanej")
    dodaj("eps_s", es1 * 1000, "‰", "odkształcenie stali")
    dodaj("sigma_s", sig / mpa, jn, "naprężenie w stali")
    dodaj("z", zz / mm, jp, "ramię sił wewnętrznych")
    dodaj("M_Rd", mrd / 1e6 / j.s / j.d, j.moment, "nośność na zginanie")
    dodaj("M_Ed/M_Rd", med / mrd, "–", "wykorzystanie nośności")
    dodaj("A_s,min", amin / mm ** 2, j.przekroj(2), "zbrojenie minimalne")
    dodaj("A_s,max", amax / mm ** 2, j.przekroj(2), "zbrojenie maksymalne")
    # potrzebne zbrojenie: med = pas·y·(d − y/2), y = lam·x; ważne tylko, gdy stal płynie
    y = d - math.sqrt(d * d - 2 * med / pas) if 2 * med < pas * d * d else None
    if y is not None and y / lam <= d * ecu / (ecu + fyd / es):
        dodaj("A_s,req", pas * y / fyd / mm ** 2, j.przekroj(2), "zbrojenie potrzebne dla M_Ed (bez warunku minimum)")
    else:
        dodaj("A_s,req", None, j.przekroj(2), "nie istnieje: przy zbrojeniu pojedynczym stal by nie płynęła")
        r.uwagi.append(("ostrzeżenie", "dla M_Ed nie ma ekonomicznego zbrojenia pojedynczego: potrzebny większy przekrój lub zbrojenie ściskane", ""))
    if med > mrd:
        r.uwagi.append(("ostrzeżenie", f"NOŚNOŚĆ PRZEKROCZONA: M_Ed/M_Rd = {med / mrd:.3f}", ""))
    if pole < amin:
        r.uwagi.append(("ostrzeżenie", f"zbrojenie mniejsze od minimalnego: {pole:.0f} < {amin:.0f} mm²", "/prety"))
    if pole > amax:
        r.uwagi.append(("ostrzeżenie", f"zbrojenie większe od maksymalnego: {pole:.0f} > {amax:.0f} mm²", "/prety"))
    if not plynie:
        r.uwagi.append(("ostrzeżenie", "przekrój przezbrojony: stal nie osiąga granicy plastyczności, zniszczenie kruche", "/prety"))
    if not 400 <= fyk <= 600:
        r.uwagi.append(("niepewny", f"fyk = {fyk:g} MPa jest poza zakresem 400–600 MPa z p. 3.2.2", ""))
    if c < 10 or c + strz < fi:
        r.uwagi.append(("ostrzeżenie", f"otulina {c:g} mm (do pręta {c + strz:g} mm) jest mniejsza od najmniejszej możliwej: 10 mm i średnica pręta (p. 4.4.1.2)", ""))
    if not 5 <= fi <= 50:
        r.uwagi.append(("niepewny", f"średnica pręta {fi:g} mm nie pasuje do stali zbrojeniowej: sprawdź jednostkę przekroju", "/prety"))
    for g, od, do in (("alfa_cc", 0.8, 1), ("gamma_C", 1, 2), ("gamma_S", 1, 1.5)):
        if not od <= z[g] <= do:
            r.uwagi.append(("niepewny", f"{g} = {z[g]:g} jest poza zwykłym zakresem {od}–{do}: sprawdź z normą i załącznikiem krajowym", ""))
    if med < 1e-3 * mrd:
        r.uwagi.append(("ostrzeżenie", f"M_Ed = {z['M_Ed']:g} {j.moment} to mniej niż 0,1% nośności: sprawdź wartość i jednostkę", ""))
    if n > 1 and s < max(fi, 20):
        r.uwagi.append(("ostrzeżenie", f"odstęp prętów {s:.1f} mm jest mniejszy niż max(φ, 20 mm) z p. 8.2; uziarnienia kruszywa nie sprawdzono", "/prety"))
    return r
