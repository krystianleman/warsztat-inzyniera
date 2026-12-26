"""Primavera P6 XER: tekst z tabulatorami. ERMHDR = nagłówek, %T tabela, %F pola, %R rekord, %E koniec.

Budowa kalendarza, kody ograniczeń, powiązań i opcji: kod źródłowy MPXJ (org.mpxj.primavera), odczyt 2026-12-26."""
import collections
import datetime as dt
import re

from harmonogram import kalendarz as kl
from harmonogram.model import Czytnik, Harmonogram, Lacze, Pozycja, Projekt, Zadanie, data, godziny, liczba
from rdzen.model import CZESCIOWY, NIEODCZYTANY
from rdzen.narzedzia import BladCzytnika

TYPY = {"PROJECT": ("Projekt", "proj_id"), "CALENDAR": ("Kalendarz", "clndr_id"), "PROJWBS": ("WBS", "wbs_id"),
        "TASK": ("Zadanie", "task_id"), "TASKPRED": ("Powiązanie", "task_pred_id"), "RSRC": ("Zasób", "rsrc_id"),
        "TASKRSRC": ("Przydział", "taskrsrc_id")}
RODZAJE = {"TT_Task": "zadanie", "TT_Rsrc": "zadanie zależne od zasobu", "TT_LOE": "nakład ciągły (LOE)", "TT_Mile": "kamień milowy rozpoczęcia",
           "TT_FinMile": "kamień milowy zakończenia", "TT_WBS": "podsumowanie WBS"}
STANY = {"TK_NotStart": "nierozpoczęte", "TK_Active": "w toku", "TK_Complete": "zakończone"}
OGRANICZENIA = {"CS_MSO": ("start w dniu", ("start_od", "start_do")), "CS_MSOA": ("start nie wcześniej niż", ("start_od",)),
                "CS_MSOB": ("start nie później niż", ("start_do",)), "CS_MEO": ("koniec w dniu", ("koniec_od", "koniec_do")),
                "CS_MEOA": ("koniec nie wcześniej niż", ("koniec_od",)), "CS_MEOB": ("koniec nie później niż", ("koniec_do",)),
                "CS_MANDSTART": ("start obowiązkowy", ("start_sztywny",)), "CS_MANDFIN": ("koniec obowiązkowy", ("koniec_sztywny",)),
                "CS_ALAP": ("jak najpóźniej", None)}
DATY = {"planowany_start": "target_start_date", "planowany_koniec": "target_end_date", "rzeczywisty_start": "act_start_date",
        "rzeczywisty_koniec": "act_end_date", "wczesny_start": "early_start_date", "wczesny_koniec": "early_end_date",
        "pozny_start": "late_start_date", "pozny_koniec": "late_end_date"}
CZASY = {"czas_trwania": "target_drtn_hr_cnt", "pozostalo": "remain_drtn_hr_cnt", "zapas_calkowity": "total_float_hr_cnt", "zapas_swobodny": "free_float_hr_cnt"}
ZAPASY = {"FT_FF": "koniec", "FT_SS": "start", "FT_Min": "mniejszy"}


def to_xer(poczatek):
    return any(poczatek.startswith(b + "ERMHDR\t".encode(k)) for b, k in ((b"", "ascii"), (b"\xef\xbb\xbf", "ascii"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")))


def _tekst(dane, kodowanie):
    """(tekst, nazwa kodowania, uwaga). XER nie zapisuje swojego kodowania."""
    if kodowanie:
        try:
            return dane.decode(kodowanie, "replace").lstrip("\ufeff"), kodowanie, ""
        except LookupError as e:
            raise BladCzytnika(f"nieznane kodowanie: {kodowanie}") from e
    if dane[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return dane.decode("utf-16", "replace"), "utf-16", ""
    try:
        t = dane.decode("utf-8-sig")
        return t, "ascii" if dane.isascii() else "utf-8", ""
    except UnicodeDecodeError:
        # Pojedynczy zły bajt albo litera ucięta na końcu nie zmienia UTF-8 w cp1250.
        t = dane.decode("utf-8-sig", "replace")
        zle = t.count("\ufffd")
        if sum(c > "\x7f" for c in t) > 2 * zle:
            return t, "utf-8", f"plik jest w UTF-8, ale ma błędne bajty ({zle}); zastąpiono je znakiem \ufffd"
        return dane.decode("cp1250", "replace"), "cp1250", ("plik XER nie podaje kodowania; przyjęto cp1250 (polski Windows). "
                                                            "Gdy polskie litery są błędne, podaj --kodowanie")


def spis(dane):
    """Niezależne policzenie rekordów z surowych bajtów: {tabela: ile}."""
    if dane[:2] in (b"\xff\xfe", b"\xfe\xff"):
        dane = dane.decode("utf-16", "replace").encode()
    if b"\n" not in dane:
        dane = dane.replace(b"\r", b"\n")
    n, tabela = collections.Counter(), ""
    for m in re.finditer(rb"^%T\t([^\t\r\n]*)|^%R(?=\t|\r|\n|\Z)", dane, re.M):
        if m[1] is not None:
            tabela = m[1].decode("latin-1").strip().upper()
        else:
            n[tabela] += 1
    return n


class _Czytnik(Czytnik):
    def __init__(self, dane, kodowanie):
        super().__init__(Harmonogram("XER (własny parser)"))
        tekst, self.h.kodowanie, uwaga = _tekst(dane, kodowanie)
        self.h.zglos("niepewny" if uwaga else "informacja", uwaga or f"kodowanie tekstu: {self.h.kodowanie}" + (" (wskazane przez użytkownika)" if kodowanie else " (rozpoznane z treści)"), typ="PLIK")
        self.tab, self.po_id, self.przecinki = collections.defaultdict(list), collections.defaultdict(dict), []
        self.niepelny = self._rekordy(tekst)

    # --- plik -> pozycje ---
    def _rekordy(self, tekst):
        h, tabela, pola, koniec, obce, po_koncu = self.h, "", None, False, [], 0
        wiersze = tekst.split("\n" if "\n" in tekst else "\r")
        ostatni = None
        for nr, w in enumerate(wiersze, 1):
            w = w.rstrip("\r")
            if not w:
                continue
            p = w.split("\t")
            if koniec:
                po_koncu += 1
            elif p[0] == "ERMHDR" and nr == 1:
                h.naglowek = p[1:]
                h.zglos("informacja", f"nagłówek pliku (ERMHDR): {' | '.join(p[1:])}", typ="PLIK")
            elif p[0] == "%T":
                tabela, pola = (p[1] if len(p) > 1 else "").strip().upper(), None
            elif p[0] == "%F":
                pola = [x.strip().lower() for x in p[1:]]
                for x, n in collections.Counter(pola).items():
                    if n > 1:
                        h.zglos("niepewny", f"tabela {tabela}: pole {x} powtórzone {n} razy, odczytano ostatnie", typ="PLIK")
            elif p[0] == "%R":
                ostatni = self._rekord(tabela, pola, p[1:], nr)
            elif p[0] == "%E":
                koniec = True
            else:
                obce.append(nr)
        if obce:
            h.zglos("nieodczytany", f"wiersze bez znacznika %T/%F/%R (np. tekst złamany w środku rekordu): {', '.join(map(str, obce[:10]))}", typ="PLIK", ile=len(obce))
        if po_koncu:
            h.zglos("nieodczytany", "wiersze po znaczniku końca %E", typ="PLIK", ile=po_koncu)
        if koniec:
            return ""
        h.zglos("nieodczytany", "plik jest urwany (brak znacznika końca %E): dalszej części harmonogramu nie ma w pliku", typ="PLIK")
        if ostatni and wiersze[-1]:
            ostatni.status = CZESCIOWY
            h.zglos("częściowy", "ostatni rekord urwanego pliku: ostatnia wartość może być ucięta", ostatni)
        return "urwany, brak znacznika końca %E"

    def _rekord(self, tabela, pola, war, nr):
        typ, klucz = TYPY.get(tabela, (f"Rekord {tabela}", None))
        o = Pozycja(f"{tabela or '?'}:w{nr}", typ, "", "")
        self.h.obiekty.append(o)
        if not pola:
            o.status, o.surowe = NIEODCZYTANY, war
            self.h.zglos("nieodczytany", "rekord bez listy pól (%F) przed nim", o)
            return o
        o.wlasciwosci = dict(zip(pola, war))
        if klucz:
            if o.wlasciwosci.get(klucz):
                o.uchwyt = f"{tabela}:{o.wlasciwosci[klucz]}"
                if self.po_id[tabela].setdefault(o.wlasciwosci[klucz], o) is not o:
                    self.niepewny(o, "powtórzony identyfikator: inne rekordy wskazują pierwszy z nich")
            else:
                self.niepewny(o, f"rekord bez identyfikatora {klucz}; adresem jest numer wiersza")
        if len(war) < len(pola):
            o.status = CZESCIOWY
            self.h.zglos("częściowy", f"rekord ma {len(war)} wartości zamiast {len(pola)}; brakuje: {', '.join(pola[len(war):][:8])}", o)
        elif len(war) > len(pola):
            o.status, o.surowe = CZESCIOWY, war
            self.h.zglos("częściowy", f"rekord ma {len(war)} wartości na {len(pola)} pól; nadmiar zapisano w polu surowe", o)
        if any("\ufffd" in x for x in war):
            self.niepewny(o, f"tekst zawiera bajty spoza kodowania {self.h.kodowanie}")
        self.tab[tabela].append(o)
        return o

    # --- pomocnicze ---
    def data(self, o, pole):
        try:
            return data(o.wlasciwosci.get(pole))
        except ValueError:
            self.niepewny(o, f"nieczytelna data w polu {pole}: {o.wlasciwosci[pole]}")

    def liczba(self, o, pole):
        s = (o.wlasciwosci.get(pole) or "").strip()
        if not s:
            return None
        if re.fullmatch(r"-?\d*,\d+", s):
            self.przecinki.append(o)
            s = s.replace(",", ".")
        try:
            return liczba(s)
        except ValueError:
            self.niepewny(o, f"nieczytelna liczba w polu {pole}: {s[:60]}")

    def sek(self, o, pole):
        v = self.liczba(o, pole)
        return None if v is None else round(v * 3600)

    def wskaz(self, o, tabela, pole, wymagane=True):
        """Obiekt wskazany identyfikatorem; brak w pliku jest zgłaszany."""
        i = o.wlasciwosci.get(pole)
        cel = self.po_id[tabela].get(i) if i else None
        if cel is None and (i or wymagane):
            self.niepewny(o, f"{pole}: {f'wskazuje {tabela}:{i}, którego nie ma w pliku' if i else 'brak wartości'}")
        return cel

    def nazwa(self, o, pole):
        """Cudzysłów w tekście P6 zapisuje podwójnie."""
        s = o.wlasciwosci.get(pole)
        if s is not None and '""' in s:
            o.tekst_surowy, s = s, s.replace('""', '"')
        o.tekst = s
        return s

    # --- pozycje -> plan ---
    def buduj(self):
        self.kal = {i: self._kalendarz(o) for i, o in self.po_id["CALENDAR"].items()}
        for i, o in self.po_id["CALENDAR"].items():  # w P6 dziedziczą się tylko wyjątki, nie godziny tygodnia
            i_baza, byly = o.wlasciwosci.get("base_clndr_id"), {i}
            if i_baza:
                self.wskaz(o, "CALENDAR", "base_clndr_id")
            while i_baza in self.kal and i_baza not in byly:
                byly.add(i_baza)
                self.kal[i].wyjatki = {**self.kal[i_baza].wyjatki, **self.kal[i].wyjatki}
                i_baza = self.po_id["CALENDAR"][i_baza].wlasciwosci.get("base_clndr_id")
            o.plan |= self.kal[i].opis()
        self._projekty()
        for o in self.tab["PROJWBS"]:
            self.nazwa(o, "wbs_name")
            o.warstwa, o.miejsce = self._wbs(o), self._projekt(o)
            r = o.wlasciwosci.get("parent_wbs_id")
            o.rodzic = f"PROJWBS:{r}" if r in self.po_id["PROJWBS"] else ""
            if r and not o.rodzic and o.wlasciwosci.get("proj_node_flag") != "Y":
                self.niepewny(o, f"element nadrzędny PROJWBS:{r} nie istnieje w pliku")
            o.plan = {"kod": o.wlasciwosci.get("wbs_short_name"), "sciezka": o.warstwa}
        self.policzone = []
        for o in self.tab["TASK"]:
            self._zadanie(o)
        self.h.zbiorczo("informacja", "postęp policzony przez program z pól rekordu, bo plik podaje tylko sposób jego liczenia", self.policzone)
        for o in self.tab["RSRC"]:
            self.nazwa(o, "rsrc_name")
            kal = self.wskaz(o, "CALENDAR", "clndr_id", False)
            o.plan = {"kod": o.wlasciwosci.get("rsrc_short_name"), "rodzaj": o.wlasciwosci.get("rsrc_type"), "kalendarz": kal.tekst if kal else None}
        for o in self.tab["TASKRSRC"]:
            self._przydzial(o)
        self.bez_kal_zwloki = []
        for o in self.tab["TASKPRED"]:
            self._powiazanie(o)
        self.h.zbiorczo("niepewny", "plik nie podaje kalendarza zwłok; do kontroli CPM przyjęto kalendarz poprzednika", self.bez_kal_zwloki)
        self.h.zbiorczo("informacja", "liczby z przecinkiem dziesiętnym", list({o.uchwyt: o for o in self.przecinki}.values()))
        for t in self.tab:
            if t not in TYPY and self.tab[t]:
                self.h.zglos("informacja", f"tabela {t}: rekordy zapisane wprost, " + ("użyto tylko opcji potrzebnych do kontroli CPM" if t == "SCHEDOPTIONS" else "bez interpretacji"), typ=f"Rekord {t}", ile=len(self.tab[t]))
        self.h.jednostki = {"nazwa": "czas trwania, zapasy i zwłoki w godzinach pracy (pola *_hr_cnt)", "czas": "h"}
        for o in self.h.obiekty:
            if not o.miejsce:
                o.miejsce = self._projekt(o)
        return self

    def _projekt(self, o):
        p = self.po_id["PROJECT"].get(o.wlasciwosci.get("proj_id"))
        return (p.wlasciwosci.get("proj_short_name") or p.uchwyt) if p else ""

    def _wbs(self, o):
        kody, byly = [], set()
        while o is not None and o.uchwyt not in byly:
            byly.add(o.uchwyt)
            kody.append(o.wlasciwosci.get("wbs_short_name") or "?")
            r = o.wlasciwosci.get("parent_wbs_id")
            if r and f"PROJWBS:{r}" in byly:
                self.niepewny(o, "elementy WBS wskazują na siebie w kółko")
            o = self.po_id["PROJWBS"].get(r)
        return ".".join(reversed(kody))

    def _kalendarz(self, o):
        k = kl.Kalendarz(self.nazwa(o, "clndr_name") or o.uchwyt)
        o.plan["godzin_na_dzien"] = self.liczba(o, "day_hr_cnt")
        try:
            galezie = {n: dz for n, _, dz in _struktura(o.wlasciwosci.get("clndr_data") or "")[2]}
            if "DaysOfWeek" not in galezie:
                raise ValueError("brak godzin pracy (DaysOfWeek)")
            for n, _, dz in galezie["DaysOfWeek"]:
                k.dni[(int(n) + 5) % 7] = _okresy(dz)  # 1 = niedziela
            if len(k.dni) != 7:
                raise ValueError("nie opisano wszystkich dni tygodnia")
            for _, at, dz in galezie.get("Exceptions", []):
                k.wyjatki[dt.date(1899, 12, 30) + dt.timedelta(days=int(at["d"]))] = _okresy(dz)
        except (ValueError, KeyError, IndexError, OverflowError) as e:
            k.blad = f"nieodczytane pole clndr_data ({e})"
            o.status = CZESCIOWY
            self.h.zglos("częściowy", k.blad, o)
        return k

    def _projekty(self):
        opcje = {o.wlasciwosci.get("proj_id"): o for o in self.tab["SCHEDOPTIONS"]}
        self.opcje, self.stany = opcje, {}
        for i, o in self.po_id["PROJECT"].items():
            stan, start, koniec = self.data(o, "last_recalc_date"), self.data(o, "plan_start_date"), self.data(o, "plan_end_date")
            self.stany[i] = stan
            o.tekst = self._projekt(o)
            opc = opcje.get(i)
            rodzaj = o.wlasciwosci.get("critical_path_type")
            prog = self.sek(o, "critical_drtn_hr_cnt")
            zapas = opc.wlasciwosci.get("sched_float_type") if opc else None
            o.plan = {"planowany_start": start, "wymagany_koniec": koniec, "data_stanu": stan, "koniec_z_przeliczenia": self.data(o, "scd_end_date"),
                      "kryterium_krytycznosci": {"CT_TotFloat": "zapas całkowity", "CT_DrivPath": "najdłuższa ścieżka"}.get(rodzaj, rodzaj), "prog_zapasu_h": godziny(prog)}
            if rodzaj not in ("CT_TotFloat", "CT_DrivPath"):
                self.niepewny(o, f"kryterium zadań krytycznych: {rodzaj or 'nie podano'}")
            if opc is None:
                self.h.zglos("informacja", "plik nie podaje opcji przeliczania (SCHEDOPTIONS); do kontroli CPM przyjęto zapas od końca zadania i Retained Logic", o)
            elif zapas not in ZAPASY:
                self.niepewny(o, f"sposób liczenia zapasu (sched_float_type): {zapas or 'nie podano'}; w kontroli CPM przyjęto zapas od końca zadania")
            self.s.projekty[i] = Projekt(stan or start, koniec, True, False, prog if rodzaj == "CT_TotFloat" else None, rodzaj == "CT_DrivPath", ZAPASY.get(zapas, "koniec"))
            if not (stan or start):
                self.s.przeszkoda = f"{o.uchwyt} nie ma daty stanu ani daty rozpoczęcia"
            for pole, zly, opis in (("sched_progress_override", "Y", "tryb Progress Override"), ("sched_retained_logic", "N", "tryb bez Retained Logic"), ("sched_use_expect_end_flag", "Y", "oczekiwane daty końca"),
                                    ("sched_open_critical_flag", "Y", "krytyczność zadań z otwartym końcem")):
                if opc and opc.wlasciwosci.get(pole) == zly:
                    self.pomin(o, opis + f" ({pole})")

    def _zadanie(self, o):
        r = o.wlasciwosci
        self.nazwa(o, "task_name")
        o.miejsce = self._projekt(o)
        wbs = self.wskaz(o, "PROJWBS", "wbs_id")
        if wbs:
            o.rodzic, o.warstwa = wbs.uchwyt, wbs.warstwa
        self.wskaz(o, "PROJECT", "proj_id")
        kal = self.wskaz(o, "CALENDAR", "clndr_id")
        d = {k: self.data(o, p) for k, p in DATY.items()}
        s = {k: self.sek(o, p) for k, p in CZASY.items()}
        rodzaj, stan = r.get("task_type"), r.get("status_code")
        for v, znane, co in ((rodzaj, RODZAJE, "rodzaj zadania"), (stan, STANY, "stan zadania")):
            if v not in znane:
                self.niepewny(o, f"nieznany {co}: {v or 'brak'}")
        proj = self.po_id["PROJECT"].get(r.get("proj_id"))
        kryterium = proj.wlasciwosci.get("critical_path_type") if proj else None
        prog = self.sek(proj, "critical_drtn_hr_cnt") if proj else None
        kryt = None
        if stan == "TK_Complete":
            kryt = False
        elif kryterium == "CT_DrivPath" and r.get("driving_path_flag") in ("Y", "N"):
            kryt = r["driving_path_flag"] == "Y"
        elif kryterium == "CT_TotFloat" and None not in (prog, s["zapas_calkowity"]):
            kryt = s["zapas_calkowity"] <= prog
        ogr, do_cpm = [], []
        for t, p in (("cstr_type", "cstr_date"), ("cstr_type2", "cstr_date2")):
            if not r.get(t):
                continue
            opis, kody = OGRANICZENIA.get(r[t], (r[t], None))
            dd = self.data(o, p)
            ogr.append({"rodzaj": opis, "data": dd})
            if kody and dd:
                do_cpm += [(k, dd) for k in kody]
            else:
                self.pomin(o, f"ograniczenie „{opis}”" + (" bez daty" if kody else ""))
        o.plan = {"numer": r.get("task_code"), "rodzaj": RODZAJE.get(rodzaj, rodzaj), "stan": STANY.get(stan, stan), **d,
                  **{k: None if v is None else {"wartosc": self.liczba(o, CZASY[k]), "jednostka": "h", "godziny": godziny(v)} for k, v in s.items()},
                  "postep_%": self._postep(o), "krytyczne": kryt, "kalendarz": kal.tekst if kal else None, "ograniczenia": ogr}
        self.sprzecznosci(o, stan == "TK_Complete", {"TK_NotStart": False, "TK_Active": True, "TK_Complete": True}.get(stan))
        granica = self.stany.get(r.get("proj_id"))
        for k in ("rzeczywisty_start", "rzeczywisty_koniec"):
            if granica and d[k] and d[k] > granica:
                self.niepewny(o, f"sprzeczne daty: {k} {d[k]} jest po dacie stanu projektu {granica}")
        if rodzaj in ("TT_LOE", "TT_WBS"):
            return  # daty wynikają z innych zadań; w CPM ich nie ma
        if rodzaj == "TT_Rsrc":
            self.pomin(o, "kalendarz zasobu (liczono kalendarzem zadania)")
        if self.po_id["TASK"].get(r.get("task_id")) not in (None, o):
            return self.pomin(o, "zadanie z powtórzonym identyfikatorem")
        for p, opis in (("suspend_date", "wstrzymanie zadania"), ("external_early_start_date", "data z innego projektu"), ("external_late_end_date", "data z innego projektu")):
            if r.get(p):
                self.pomin(o, f"{opis} ({p})")
        czas = s["pozostalo"] if s["pozostalo"] is not None else s["czas_trwania"]
        if not proj or not kal or (czas is None or czas < 0) and not d["rzeczywisty_koniec"]:
            self.pomin(o, "zadanie bez projektu, kalendarza albo poprawnego czasu trwania")
            return
        self.s.zadania[o.uchwyt] = Zadanie(o, czas or 0, self.kal[r["clndr_id"]], r["proj_id"], czas or 0, d["rzeczywisty_start"], d["rzeczywisty_koniec"], do_cpm, rodzaj == "TT_Mile")

    def _postep(self, o):
        rodzaj = o.wlasciwosci.get("complete_pct_type")
        if rodzaj == "CP_Phys":
            return self.liczba(o, "phys_complete_pct")
        if rodzaj == "CP_Drtn":
            c, p = self.sek(o, "target_drtn_hr_cnt"), self.sek(o, "remain_drtn_hr_cnt")
            wyk = None if None in (c, p) else c - p
        elif rodzaj == "CP_Units":
            wyk = sum(self.liczba(o, x) or 0 for x in ("act_work_qty", "act_equip_qty"))
            c = wyk + sum(self.liczba(o, x) or 0 for x in ("remain_work_qty", "remain_equip_qty"))
        else:
            self.niepewny(o, f"nieznany sposób liczenia postępu: {rodzaj or 'brak'}")
            return None
        if o.wlasciwosci.get("status_code") == "TK_Complete":
            return 100.0
        if wyk is None or c <= 0:
            return None
        self.policzone.append(o)
        return round(100 * max(wyk, 0) / c, 2)

    def _przydzial(self, o):
        z, r = self.wskaz(o, "TASK", "task_id"), self.wskaz(o, "RSRC", "rsrc_id", not o.wlasciwosci.get("role_id"))
        if z:
            o.rodzic, o.warstwa = z.uchwyt, z.warstwa
        if r:
            o.tekst = r.tekst
        o.plan = {"zadanie": z.tekst if z else None, "zasob": r.tekst if r else None,
                  **{k: self.liczba(o, p) for k, p in (("ilosc_planowana", "target_qty"), ("ilosc_wykonana", "act_reg_qty"), ("ilosc_pozostala", "remain_qty"))}}

    def _powiazanie(self, o):
        r = o.wlasciwosci
        nast, pop = self.wskaz(o, "TASK", "task_id"), self.wskaz(o, "TASK", "pred_task_id")
        typ, zw = (r.get("pred_type") or "").strip(), self.sek(o, "lag_hr_cnt")
        if typ[:5] not in ("PR_FS", "PR_SS", "PR_FF", "PR_SF"):
            self.niepewny(o, f"nieznany typ powiązania: {typ or 'brak'}")
            t = None
        else:
            t = typ[3:5]
            if len(typ) > 5:
                self.niepewny(o, f"typ powiązania {typ} odczytano jako {t}")
        if zw is None:
            self.niepewny(o, "powiązanie bez zwłoki; w kontroli CPM przyjęto 0")
        o.plan = {"poprzednik": f"TASK:{r.get('pred_task_id')}", "nastepnik": f"TASK:{r.get('task_id')}", "typ": t,
                  "zwloka": None if zw is None else {"wartosc": self.liczba(o, "lag_hr_cnt"), "jednostka": "h", "godziny": godziny(zw)}}
        if not (nast and pop and t):
            self.s.pominiete.append(f"{o.uchwyt}: powiązanie niekompletne")
            return
        a, b = self.s.zadania.get(pop.uchwyt), self.s.zadania.get(nast.uchwyt)
        if not (a and b):
            self.h.zglos("informacja", "powiązanie zadania, którego kontrola CPM nie liczy (LOE, podsumowanie WBS albo niekompletne)", o)
            return
        opc = self.opcje.get(r.get("proj_id"))
        kz = opc.wlasciwosci.get("sched_calendar_on_relationship_lag") if opc else None
        kal = {"rcal_Successor": b.kal, "rcal_24Hour": kl.CALODOBOWY}.get(kz, a.kal)
        if kz == "rcal_ProjDefault":
            kal = self.kal.get(self.po_id["PROJECT"][b.projekt].wlasciwosci.get("clndr_id"))
        if zw and (kal is None or kz not in ("rcal_Predecessor", "rcal_Successor", "rcal_24Hour", "rcal_ProjDefault")):
            kal = a.kal
            if a.kal is not b.kal or kz:
                self.bez_kal_zwloki.append(o)
        self.s.lacza.append(Lacze(o, pop.uchwyt, nast.uchwyt, t, zw or 0, kal or a.kal))


def _struktura(s):
    """Tekst strukturalny P6: (numer||nazwa(pole|wartość|…)(dzieci)) -> (nazwa, pola, dzieci)."""
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", s)
    wzor = re.compile(r"\s*\(\s*\d+\s*\|\|\s*([^()]*?)\s*\(([^()]*)\)\s*\(")

    def rek(i):
        m = wzor.match(s, i)
        if not m:
            raise ValueError(f"nieoczekiwana budowa od znaku {i}")
        cz = m[2].split("|") if m[2].strip() else []
        i, dz = m.end(), []
        while re.compile(r"\s*\(").match(s, i):
            d, i = rek(i)
            dz.append(d)
        k = re.compile(r"\s*\)\s*\)").match(s, i)
        if not k:
            raise ValueError(f"brak zamknięcia od znaku {i}")
        return (m[1], dict(zip(cz[::2], cz[1::2])), dz), k.end()
    w, i = rek(0)
    if s[i:].strip():
        raise ValueError(f"nadmiarowa treść od znaku {i}")
    return w


def _okresy(dzieci):
    return kl.uloz(kl.okres(at["s"], at["f"]) for _, at, _ in dzieci)


def czytaj(dane, kodowanie=None):
    """(Harmonogram, Siec, spis, powód niepełności)."""
    c = _Czytnik(dane, kodowanie).buduj()
    w_wyniku = collections.Counter(o.typ for o in c.h.obiekty)
    surowy = spis(dane)
    pary = {f"rekordy {t or 'bez tabeli'}": (n, w_wyniku[TYPY.get(t, (f"Rekord {t}",))[0]]) for t, n in surowy.items()}
    return c.h, c.s, pary or {"rekordy": 0}, c.niepelny
