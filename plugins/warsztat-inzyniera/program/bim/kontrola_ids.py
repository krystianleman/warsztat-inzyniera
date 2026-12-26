"""Kontrola wymagań IDS (buildingSMART) przez ifctester, z wynikiem na wymaganie i element.

Ocenę każdego wymagania robi ifctester. Program poprawia lub oznacza miejsca, w których ifctester 0.9.0 odbiega od opisu IDS
(github.com/buildingSMART/IDS, UserManual: attribute-facet, property-facet, units; sprawdzone 2026-12-26):
- atrybut opcjonalny bez wartości ma być dopuszczony, a ifctester go odrzuca,
- masa z IfcQuantityWeight jest porównywana w gramach zamiast w kilogramach, a atrybuty z jednostką bez przeliczenia na SI,
- zakresy, listy i tabele mają inne reguły niż w ifctester,
- jednostki przelicza z własnej tabeli nazw, a nie z definicji w pliku (nieznana nazwa = bez przeliczenia, °C bez przesunięcia do K),
- z kilku grup, materiałów i zestawów o tej samej nazwie sprawdza jeden, a kod i system klasyfikacji ocenia osobno.
W tych przypadkach wynik brzmi „niepewne”, a nie „spełnia” lub „nie spełnia”.
Poprawiane: kilka wzorców w jednym ograniczeniu to „lub” (XML Schema 1.0, 4.3.4), tolerancja równości (ImplementersDocumentation/tolerance.md),
właściwość odziedziczona z typu, gdy element ma zestaw o tej samej nazwie (ifctester pomija wtedy jednostkę i typ danych)."""
import collections
import copy
import math
from pathlib import Path
from xml.etree import ElementTree

import ifcopenshell
import ifctester
import xmlschema
from ifctester import facet as fc
from ifctester import ids
from ifcopenshell.util import classification, element, unit

from bim.jednostki import symbol
from bim.odczyt import miara
from rdzen.model import NIEODCZYTANY
from rdzen.narzedzia import BladCzytnika, odcisk

SPELNIA, NIE, NIE_DOTYCZY, NIEPEWNE = "spełnia", "nie spełnia", "nie dotyczy", "niepewne"
MAX_NIE_DOTYCZY = 100_000
POWODY = {"NOPSET": "brak wymaganego zestawu właściwości", "NOVALUE": "brak wymaganej wartości", "FALSEY": "wartość jest pusta",
          "VALUE": "inna wartość", "DATATYPE": "inny typ danych", "NAME": "inna klasa IFC", "PREDEFINEDTYPE": "inny typ predefiniowany",
          "ENTITY": "inny element nadrzędny", "SYSTEM": "inny system klasyfikacji", "PROHIBITED": "występuje to, czego wymaganie zabrania"}
PUSTE = ("NOPSET", "NOVALUE", "FALSEY")
W_SI = {"m", "m²", "m³", "kg", "s", "rad", "K", "N", "Pa", "J", "W", "A", "V", "Ω", "Hz", "lm", "lx", "cd", "mol", "sr"}


class Watpliwe(Exception):
    """Porównania nie da się rozstrzygnąć; treść trafia do wyniku „niepewne”."""


def rowne(x, v):
    """Równość liczb według IDS, tolerance.md: składnik względny i stały 1e-6."""
    return v - abs(v) * 1e-6 - 1e-6 < x < v + abs(v) * 1e-6 + 1e-6


fc.is_x = rowne   # ifctester ma samą tolerancję względną, więc przy wartościach bliskich zera odrzuca równe


class Ograniczenie(fc.Restriction):
    """Ograniczenie wartości porównywane tak, jak opisuje IDS."""
    def __eq__(self, x):
        liczba = isinstance(x, (int, float)) and not isinstance(x, bool)
        for k, w in self.options.items():
            w = w if isinstance(w, list) else [w]
            if k == "pattern":
                ok = any(fc.Restriction({k: v}, self.base) == x for v in w)
            elif k == "enumeration":
                if isinstance(x, bool):
                    for v in w:
                        _logiczna(v)
                ok = any(rowne(x, float(v)) if liczba and _liczba(v) else fc.Restriction({k: [v]}, self.base) == x for v in w)
            elif k in ("totalDigits", "fractionDigits"):
                raise Watpliwe(f"ograniczenie {k} nie należy do IDS, a ifctester je pomija")
            else:
                if k.startswith(("min", "max")) and "Length" not in k and isinstance(x, float) and x != float(w[0]) and math.isclose(x, float(w[0]), rel_tol=1e-12):
                    raise Watpliwe(f"wartość {x} różni się od granicy {w[0]} tylko zaokrągleniem przy przeliczaniu jednostki")
                ok = fc.Restriction({k: w[0]}, self.base) == x
            if not ok:
                return False
        return True


def _liczba(v):
    try:
        return math.isfinite(float(v))
    except ValueError:
        return False


def _logiczna(v):
    """ifctester każdy inny tekst, także „FALSE”, uznaje za prawdę."""
    if v not in ("true", "false", "1", "0"):
        raise Watpliwe(f"wartość logiczna „{v}” w IDS nie jest zapisana jako true, false, 1 lub 0")


def _schemat():
    """Schemat IDS z ifctester, ale importowane schematy XML z biblioteki xmlschema na dysku: bez tego ifctester pobiera je z w3.org,
    a wskazania w cudzym pliku IDS mogłyby prowadzić w sieć."""
    if ids.schema is None:
        x = Path(xmlschema.__file__).parent / "schemas"
        ids.schema = xmlschema.XMLSchema(str(Path(ids.__file__).parent / "ids.xsd"), allow="local", locations={
            "http://www.w3.org/XML/1998/namespace": (x / "XML" / "xml.xsd").as_uri(), "http://www.w3.org/2001/XMLSchema": (x / "XSD_1.0" / "XMLSchema.xsd").as_uri(),
            "http://www.w3.org/2001/XMLSchema-instance": (x / "XSI" / "XMLSchema-instance.xsd").as_uri()})


def wczytaj(plik):
    plik = Path(plik)
    if not plik.is_file():
        raise BladCzytnika(f"nie ma pliku IDS: {plik}")
    try:
        _schemat()
        w = ids.open(str(plik), validate=True)
    except ElementTree.ParseError as e:
        raise BladCzytnika(f"plik IDS nie jest poprawnym XML: {e}") from e
    except Exception as e:
        x = getattr(e, "xml_error", e)
        raise BladCzytnika(f"plik IDS jest niezgodny ze schematem IDS 1.0: {getattr(x, 'reason', None) or x}"
                           + (f" (element {x.path})" if getattr(x, "path", None) else "")) from e
    for s in w.specifications:
        for f in (*s.applicability, *s.requirements):
            for n, x in vars(f).items():
                if isinstance(x, fc.Restriction):
                    setattr(f, n, Ograniczenie(x.options, x.base))
    return w, odcisk(plik)


def _tekst(v):
    if not isinstance(v, fc.Restriction):
        return f"„{v}”"
    znak = {"enumeration": "jedna z", "pattern": "wzorzec", "minInclusive": "≥", "maxInclusive": "≤", "minExclusive": ">", "maxExclusive": "<"}
    return ", ".join(f"{znak.get(k, k)} {' | '.join(map(str, x)) if isinstance(x, list) else x}" for k, x in v.options.items())


def opis(f):
    """Wymaganie po polsku."""
    rodzaj = type(f).__name__
    if rodzaj == "Entity":
        t = f"klasa {_tekst(f.name)}" + (f", typ predefiniowany {_tekst(f.predefinedType)}" if f.predefinedType else "")
    elif rodzaj == "PartOf":
        t = f"część całości: {_tekst(f.name) if f.name else 'dowolnej'}" + (f", relacja {f.relation}" if f.relation else "")
    else:
        nazwa = {"Attribute": lambda: f"atrybut {_tekst(f.name)}", "Property": lambda: f"właściwość {_tekst(f.baseName)} w zestawie {_tekst(f.propertySet)}",
                 "Classification": lambda: f"klasyfikacja w systemie {_tekst(f.system)}", "Material": lambda: "materiał"}[rodzaj]()
        t = nazwa + (f", wartość: {_tekst(f.value)}" if f.value else "") + (f", typ danych {f.dataType}" if getattr(f, "dataType", None) else "")
    return t + {"optional": " (opcjonalne)", "prohibited": " (zabronione)"}.get(getattr(f, "cardinality", None), "")


def _powod(r):
    p = r.reason or {}
    t = POWODY.get(p.get("type"), str(p.get("type")))
    return t if p.get("actual") is None else f"{t}: {p['actual']}"


def _calosci(e, od, relacja):
    """Wszystko, czego element jest częścią, także pośrednio (IDS, partof-facet.md). Relacja None: wszystkie rodzaje."""
    rodzaje = {"IFCRELAGGREGATES": ("calosc",), "IFCRELNESTS": ("gniazdo",), "IFCRELASSIGNSTOGROUP": ("grupa",), "IFCRELCONTAINEDINSPATIALSTRUCTURE": ("przestrzen",),
               "IFCRELVOIDSELEMENT IFCRELFILLSELEMENT": ("otwor", "przebity")}
    w, kolejka = {}, [e]
    while kolejka:
        x = kolejka.pop()
        for r in rodzaje[relacja] if relacja else sum(rodzaje.values(), ()):
            for y in od.rel[r].get(x.id(), []):
                if y.id() not in w:
                    w[y.id()] = y
                    kolejka.append(y)
    return w.values()


def _powiazania(f, e, od, spelnia):
    """Zastrzeżenie do oceny powiązań: ifctester sprawdza tylko pierwsze z nich. spelnia: ocena ifctester bez uwzględnienia zakazu."""
    if isinstance(f, fc.PartOf):
        for x in () if spelnia else _calosci(e, od, f.relation):
            if x.is_a().upper() == f.name and (not f.predefinedType or element.get_predefined_type(x) == f.predefinedType):
                return f"element jest częścią „{od.etykieta(x)}”, a ifctester sprawdza tylko pierwsze powiązanie"
    elif isinstance(f, fc.Material) and f.value and len(od.rel["material"].get(e.id(), [])) > 1:
        return "element ma kilka przypisań materiału, a ifctester sprawdza tylko jedno"
    elif isinstance(f, fc.Classification) and f.value and spelnia:
        if not any(k == f.value for k in _kody(f, e)):
            return "kod i system klasyfikacji pasują, ale pochodzą z dwóch różnych klasyfikacji elementu"
    return ""


def _kody(f, e):
    """Kody elementu w systemie, którego dotyczy wymaganie."""
    ref = set(classification.get_references(e))
    for r in tuple(ref):
        ref |= set(classification.get_inherited_references(r))
    return [getattr(r, "Identification", getattr(r, "ItemReference", None)) for r in ref if (s := classification.get_classification(r)) and s.Name == f.system]


def _wlasciciel(f, e, od):
    """Typ, gdy sprawdzana właściwość jest tylko w nim, a element ma zestaw o tej samej nazwie."""
    typ = (od.rel["typ"].get(e.id()) or [None])[0] if isinstance(f, fc.Property) else None
    if typ is None:
        return e
    wlasne, z_typu = element.get_psets(e, should_inherit=False), fc.get_psets(typ)
    wspolne = [n for n in z_typu if n == f.propertySet and n in wlasne]
    tylko_typ = [k for n in wspolne for k in z_typu[n] if k == f.baseName and k != "id" and k not in wlasne[n]]
    if tylko_typ and not (isinstance(f.propertySet, str) and isinstance(f.baseName, str)):
        raise Watpliwe("część pasujących właściwości ma element, a część jego typ; ifctester nie sprawdza wtedy jednostek i typów danych")
    return typ if tylko_typ else e


def _przelicznik(u, t, masa_kg):
    """Zastrzeżenie, gdy ifctester przelicza jednostkę na SI inaczej, niż wynika z definicji w pliku."""
    if u.is_a("IfcMonetaryUnit"):
        return ""
    if u.is_a("IfcDerivedUnit"):
        return f"jednostka pochodna „{symbol(u)}” nie jest przeliczana na SI" if any(symbol(x.Unit) not in W_SI for x in u.Elements) else ""
    if u.is_a("IfcContextDependentUnit"):
        return f"plik nie mówi, jak przeliczyć jednostkę „{symbol(u)}” na SI"
    if t == "IfcThermodynamicTemperatureMeasure" and symbol(u) != "K":
        return f"temperatura jest w „{symbol(u)}”, a IDS podaje ją w kelwinach; ifctester jej nie przelicza"
    masa = u.UnitType == "MASSUNIT"
    jest = unit.convert(1.0, getattr(u, "Prefix", None), u.Name, "KILO" if masa and masa_kg else None, unit.si_type_names[u.UnitType])
    ma_byc = unit.get_named_unit_scale(u) / (1000 if masa else 1)
    return "" if math.isclose(jest, ma_byc, rel_tol=1e-7) else f"ifctester przelicza jednostkę „{symbol(u)}” ze współczynnikiem {jest:.6g}, a według pliku jest to {ma_byc:.6g}"


def _zastrzezenie(f, e, j):
    """Powód, dla którego porównaniu wartości nie można ufać; pusty, gdy nie ma takiego."""
    if not getattr(f, "value", None):
        return ""
    if isinstance(f, fc.Attribute):
        for i in range(len(e)):
            if e.attribute_name(i) == f.name and isinstance(e[i], bool) and isinstance(f.value, str):
                _logiczna(f.value)
            if e.attribute_name(i) == f.name and isinstance(e[i], float) and (r := j.rodzaj(miara(e, i))):
                u = j.projektu.get(r)
                if u is None or symbol(u) not in W_SI:
                    return f"atrybut jest w jednostce „{symbol(u) if u else 'nieznanej'}”, a IDS podaje wartości w SI; ifctester ich nie przelicza"
        return ""
    if not isinstance(f, fc.Property):
        return ""
    for d in fc.get_psets(e).items():
        if d[0] != f.propertySet or not isinstance(d[1], dict) or "id" not in d[1]:
            continue
        wl = f.get_properties(e.file.by_id(d[1]["id"])) or ()
        if max(collections.Counter(p.Name for p in wl if p.Name == f.baseName).values(), default=0) > 1:
            return "właściwość jest w zestawie więcej niż raz"
        for p in wl:
            if p.Name != f.baseName or not hasattr(p, "is_a"):
                continue
            if p.is_a("IfcQuantityWeight"):
                return "ifctester porównuje masę z IfcQuantityWeight w gramach, a IDS podaje ją w kilogramach"
            if p.is_a("IfcPropertyBoundedValue") or p.is_a("IfcPropertyTableValue"):
                return "ifctester ocenia wartości zakresowe i tabele inaczej, niż opisuje IDS"
            if p.is_a("IfcPropertySingleValue") and p.NominalValue and isinstance(p.NominalValue.wrappedValue, bool) and isinstance(f.value, str):
                _logiczna(f.value)
            v = p.EnumerationValues if p.is_a("IfcPropertyEnumeratedValue") else p.ListValues if p.is_a("IfcPropertyListValue") else ()
            if len(v or ()) > 1 and isinstance(f.value, fc.Restriction):
                return "właściwość ma kilka wartości, a ifctester sprawdza, czy pasuje choć jedna"
            t = miara(p, 3) if p.is_a("IfcPhysicalSimpleQuantity") else p.NominalValue.is_a() if p.is_a("IfcPropertySingleValue") and p.NominalValue else v[0].is_a() if v else ""
            u = getattr(p, "Unit", None) or (p.EnumerationReference.Unit if p.is_a("IfcPropertyEnumeratedValue") and p.EnumerationReference else None) or j.projektu.get(j.rodzaj(t))
            if j.rodzaj(t) and u is None:
                return "plik nie podaje jednostki tej wartości"
            if u is not None and p.is_a("IfcPropertyEnumeratedValue"):  # tych ifctester nie przelicza
                if symbol(u) not in W_SI:
                    return f"wartość wyliczeniowa jest w jednostce „{symbol(u)}”; ifctester jej nie przelicza na SI"
            elif u is not None and (z := _przelicznik(u, t, p.is_a("IfcPropertySingleValue"))):
                return z
    return ""


def _ocen(f, e, od):
    """(wynik, powód) jednego wymagania dla jednego elementu."""
    j = od.j
    if od.wadliwe and _wadliwa(f, e, od):
        return NIEPEWNE, "czytnik nie odczytał w całości rekordu z tą wartością"
    if isinstance(f, fc.Property) and _kilka_zestawow(f, e, od):
        return NIEPEWNE, "element ma kilka zestawów o tej samej nazwie, a ifctester sprawdza jeden"
    e = _wlasciciel(f, e, od)
    r = f(e)
    if z := _powiazania(f, e, od, bool(r) != (getattr(f, "cardinality", None) == "prohibited")):
        return NIEPEWNE, z
    if isinstance(f, fc.Classification) and f.cardinality == "optional" and not _kody(f, e):
        return NIE_DOTYCZY, "wymaganie opcjonalne, element nie ma klasyfikacji w tym systemie"
    typ = (r.reason or {}).get("type")
    if getattr(f, "cardinality", None) == "optional":
        g = copy.copy(f)
        g.cardinality = "required"
        w = g(e)
        if not w and w.reason["type"] in PUSTE:
            return NIE_DOTYCZY, "wymaganie opcjonalne, element nie ma tej wartości"
    if (r or typ in ("VALUE", "PROHIBITED")) and (z := _zastrzezenie(f, e, j)):
        return NIEPEWNE, z
    return (SPELNIA, "") if r else (NIE, _powod(r))


def _wadliwa(f, e, od):
    if isinstance(f, fc.Attribute):
        return e.id() in od.wadliwe
    if not isinstance(f, fc.Property):
        return False
    zestawy = [d for x in (e, *od.rel["typ"].get(e.id(), [])) for d in (*od.rel["zestawy"].get(x.id(), []), *(getattr(x, "HasPropertySets", None) or ())) if d.Name == f.propertySet]
    return any(d.id() in od.wadliwe or any(p.Name == f.baseName and hasattr(p, "id") and p.id() in od.wadliwe for p in f.get_properties(d) or ()) for d in zestawy)


def _kilka_zestawow(f, e, od):
    n = collections.Counter(d.Name for d in od.rel["zestawy"].get(e.id(), []) if d.Name == f.propertySet)
    return max(n.values(), default=0) > 1


def _zakres(s, od):
    """Elementy, których dotyczy specyfikacja: [(element, zastrzeżenie)]."""
    model = od.m
    f0, *reszta = s.applicability
    for e in {x.id(): x for x in f0.filter(model, None)}.values():
        uwaga, pasuje = "", True
        for f in ([] if isinstance(f0, fc.Entity) else [f0]) + reszta:
            try:
                w, z = _ocen(f, e, od)
            except Watpliwe as x:
                w, z = NIEPEWNE, str(x)
            if w == NIEPEWNE:
                uwaga = uwaga or f"nie wiadomo, czy element należy do zakresu: {z}"
            elif w != SPELNIA:
                pasuje = False
        if pasuje:
            yield e, uwaga


def sprawdz(od, plik, postep=lambda t: None):
    """Dopisuje do zbioru `ids_wymagania` i `ids`; zwraca opis pliku IDS."""
    wym, skrot = wczytaj(plik)
    postep(f"Kontrola IDS: {len(wym.specifications)} specyfikacji…")
    z, model = od.z, od.m
    fc.get_pset.cache_clear()   # pamięć podręczna ifctester może trzymać poprzedni plik
    fc.get_psets.cache_clear()
    elementy = [o for o in z.obiekty if o.status != NIEODCZYTANY and not od.jest(o, "IfcTypeObject")]
    pominiete = 0

    def wiersz(spec, wymaganie, wynik, powod="", o=None):
        z.ids.append({"specyfikacja": spec, "wymaganie": wymaganie, "status": wynik, "powod": powod, "uchwyt": o.uchwyt if o else "",
                      "typ": o.typ if o else "", "tekst": o.tekst if o else None, "miejsce": o.miejsce if o else ""})
    try:
        for nr, s in enumerate(wym.specifications, 1):
            nazwa = f"{nr}. {s.name}"
            wersje = s.ifcVersion.split() if isinstance(s.ifcVersion, str) else s.ifcVersion
            if model.schema_identifier not in wersje:
                powod = f"specyfikacja jest dla {', '.join(wersje)}, a plik ma schemat {model.schema_identifier}"
                wiersz(nazwa, "(cała specyfikacja)", NIE_DOTYCZY, powod)
                z.ids_wymagania.append(_suma(nazwa, "(cała specyfikacja)", NIE_DOTYCZY, collections.Counter(), powod))
                z.zglos("ostrzeżenie", f"IDS, „{nazwa}”: nie sprawdzono, bo {powod}", typ="IDS")
                continue
            try:
                zakres = list(_zakres(s, od))
            except Exception as x:
                powod = f"ifctester nie ustalił zakresu specyfikacji ({type(x).__name__}: {x})"
                wiersz(nazwa, "(cała specyfikacja)", NIEPEWNE, powod)
                z.ids_wymagania.append(_suma(nazwa, "(cała specyfikacja)", NIEPEWNE, collections.Counter(), powod))
                z.zglos("niepewny", f"IDS, „{nazwa}”: {powod}", typ="IDS")
                continue
            pary = [(e, od.po_id.get(e.id()) or _obcy(e), u) for e, u in zakres]
            _liczebnosc(s, nazwa, pary, wiersz, z)
            for f in s.requirements if s.maxOccurs != 0 else ():
                licz = collections.Counter()
                for e, o, uwaga in pary:
                    try:
                        w, powod = (NIEPEWNE, uwaga) if uwaga else _ocen(f, e, od)
                    except Watpliwe as x:
                        w, powod = NIEPEWNE, str(x)
                    except Exception as x:
                        w, powod = NIEPEWNE, f"ifctester nie ocenił tego wymagania ({type(x).__name__}: {x})"
                    if w == NIEPEWNE:
                        z.zglos("niepewny", f"IDS, „{nazwa}”, {opis(f)}: {powod}", o)
                    licz[w] += 1
                    wiersz(nazwa, opis(f), w, powod, o)
                stan = NIE if licz[NIE] else NIEPEWNE if licz[NIEPEWNE] else SPELNIA if licz[SPELNIA] else NIE_DOTYCZY
                z.ids_wymagania.append(_suma(nazwa, opis(f), stan, licz))
            w_zakresie = {o.rekord for _, o, _ in pary}
            for o in elementy:
                if o.rekord not in w_zakresie:
                    if len(z.ids) >= MAX_NIE_DOTYCZY:
                        pominiete += 1
                    else:
                        wiersz(nazwa, "(cała specyfikacja)", NIE_DOTYCZY, "element poza zakresem specyfikacji", o)
    finally:
        fc.get_pset.cache_clear()
        fc.get_psets.cache_clear()
    if n := sum(o.status == NIEODCZYTANY for o in z.obiekty):
        z.zglos("niepewny", f"IDS: kontrola nie obejmuje {n} obiektów, których nie udało się odczytać", typ="IDS")
    if pominiete:
        z.zglos("informacja", f"IDS: {pominiete} wyników „nie dotyczy” (element poza zakresem specyfikacji) nie wypisano, bo lista przekroczyła {MAX_NIE_DOTYCZY} wierszy", typ="IDS")
    for w in z.ids_wymagania:
        if w["status"] == NIE:
            z.zglos("ostrzeżenie", f"IDS, „{w['specyfikacja']}”: nie spełniono: {w['wymaganie']}", typ="IDS", ile=max(1, w[NIE]))
    return {"plik": Path(plik).name, "sha256": skrot, "tytul": wym.info.get("title"), "kontroler": f"ifctester {ifctester.__version__}"}


def _obcy(e):
    """Rekord spoza listy obiektów, np. materiał: IDS może dotyczyć także jego."""
    from bim.model import Element
    return Element(getattr(e, "GlobalId", None) or f"#{e.id()}", e.is_a(), "", "", tekst=getattr(e, "Name", None), rekord=f"#{e.id()}")


def _suma(spec, wymaganie, stan, licz, powod=""):
    return {"specyfikacja": spec, "wymaganie": wymaganie, "status": stan, **{k: licz[k] for k in (SPELNIA, NIE, NIE_DOTYCZY, NIEPEWNE)}, "powod": powod}


def _liczebnosc(s, nazwa, pary, wiersz, z):
    """Czy takie elementy muszą być, mogą być albo są zabronione."""
    pewne, od_, do = sum(not u for _, _, u in pary), int(s.minOccurs), s.maxOccurs
    if do == 0:
        co = "elementy z tego zakresu są zabronione"
        for _, o, u in pary:
            wiersz(nazwa, co, NIEPEWNE if u else NIE, u or "element występuje w modelu", o)
            if u:
                z.zglos("niepewny", f"IDS, „{nazwa}”, {co}: {u}", o)
        stan, licz = NIE if pewne else NIEPEWNE if pary else SPELNIA, collections.Counter({NIE: pewne, NIEPEWNE: len(pary) - pewne})
    elif od_ or do != "unbounded":
        co = f"liczba elementów w zakresie: co najmniej {od_}" + ("" if do == "unbounded" else f", najwyżej {do}")
        za_duzo = do != "unbounded" and pewne > int(do)
        stan = NIE if len(pary) < od_ or za_duzo else SPELNIA if pewne >= od_ and (do == "unbounded" or len(pary) <= int(do)) else NIEPEWNE
        licz = collections.Counter()
        wiersz(nazwa, co, stan, f"w modelu: {pewne}" + (f" i {len(pary) - pewne} niepewnych" if len(pary) > pewne else ""))
        if stan == NIEPEWNE:
            z.zglos("niepewny", f"IDS, „{nazwa}”, {co}: nie wiadomo, ile elementów należy do zakresu", typ="IDS")
    else:
        if not pary:
            wiersz(nazwa, "(cała specyfikacja)", NIE_DOTYCZY, "w modelu nie ma elementów z zakresu specyfikacji")
            if not s.requirements:
                z.ids_wymagania.append(_suma(nazwa, "(cała specyfikacja)", NIE_DOTYCZY, collections.Counter(), "w modelu nie ma elementów z zakresu"))
        return
    z.ids_wymagania.append(_suma(nazwa, co, stan, licz, f"w modelu: {len(pary)}"))
