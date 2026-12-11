"""Status-Erkennung fuer alte Memecoins: RESURRECTED, COMEBACK, TWITCHING, ALIVE, COMA, BURIED, NEW, UNKNOWN.

Reine Logik ohne Netzwerk. Eingabe ist ein Snapshot (Tagesvolumen + aktuelle Kennzahlen),
Ausgabe ein Result mit Status, Kennzahlen, gefundenen Auferstehungen und Warnhinweisen.
Alle Schwellen stehen in Params und sind Startwerte, keine empirisch optimierten Werte.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date, datetime, timedelta, timezone
from statistics import median


@dataclass(frozen=True)
class Params:
    min_age_days: int = 30              # erst ab diesem Alter kann ein Coin "auferstehen"
    baseline_days: int = 14             # so viele Tage bilden das "normale" Volumen davor
    baseline_gap_days: int = 1          # so viele letzte volle Tage bleiben aus der Basis raus (Anlauf des Spikes)
    min_baseline_days: int = 7          # weniger Tage mit Daten -> keine Basis
    dead_volume_usd: float = 1_000      # unter diesem Tagesvolumen gilt ein Tag als "tot"
    spike_volume_usd: float = 10_000    # Mindestvolumen fuer eine Auferstehung
    spike_multiple: float = 10          # Mindestfaktor gegenueber der Basis
    min_liquidity_usd: float = 5_000    # Mindestliquiditaet fuer eine aktuelle Auferstehung
    comeback_baseline_max_usd: float = 10_000
    comeback_volume_usd: float = 50_000
    comeback_multiple: float = 20
    coma_drop: float = 0.10             # Volumen jetzt < 10 % des 30-Tage-Hochs
    coma_max_volume_usd: float = 10_000
    wash_ratio: float = 30              # Volumen 24h / Liquiditaet ueber diesem Wert -> Warnung
    few_buyers: int = 50                # weniger Kaeufer in 24h bei Spike -> Warnung
    recent_event_days: int = 7          # so lange bleibt ein Coin nach einer Auferstehung "RESURRECTED"
    api_window_days: int = 185          # so weit reichen die kostenlosen Tageskerzen pro Pool hoechstens zurueck
    min_dead_days: int = 14             # so lange muss ein Coin still gewesen sein, um RESURRECTED zu heissen
    event_cooldown_days: int = 14       # nach einem Ereignis erst wieder suchen, wenn eine neue Totphase moeglich ist


@dataclass
class Snapshot:
    mint: str
    symbol: str = ""
    name: str = ""
    created: datetime | None = None             # fruehestes Pool-Erstelldatum (UTC)
    daily: dict[date, float] = field(default_factory=dict)  # volle UTC-Tage -> Volumen in USD
    volume_24h: float | None = None             # rollierendes 24h-Volumen
    liquidity_usd: float | None = None
    buyers_24h: int | None = None
    price_change_24h: float | None = None
    as_of: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    notes: list[str] = field(default_factory=list)
    # Pools mit diesem Token als Basis: {"address", "dex", "created" (ISO), "vol24", "reserve", "loaded"}
    pools: list[dict] = field(default_factory=list)


@dataclass
class Event:
    day: date
    volume_usd: float
    baseline_usd: float
    dead_streak_days: int
    complete_history: bool = True   # False: aeltere Pools ohne geladene Historie -> Totphase unsicher
    streak_capped: bool = False     # True: tot seit Beginn der bekannten Historie


def unloaded_pools_before(s: Snapshot, day: date) -> int:
    """Wie viele Basis-Pools existierten vor `day`, deren Tageshistorie nicht geladen wurde."""
    n = 0
    for p in s.pools:
        if p.get("loaded") or not p.get("created"):
            continue
        if datetime.fromisoformat(p["created"].replace("Z", "+00:00")).date() < day:
            n += 1
    return n


@dataclass
class Result:
    mint: str
    symbol: str
    status: str
    age_days: int | None = None
    baseline_usd: float | None = None
    volume_24h: float | None = None
    multiple: float | None = None
    liquidity_usd: float | None = None
    dead_streak_days: int | None = None
    dead_streak_capped: bool = False   # True: tot seit Beginn der bekannten Historie, echte Dauer evtl. laenger
    history_start: str | None = None
    last_event: Event | None = None
    events: list[Event] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)          # intern, deutsch
    warnings: list[str] = field(default_factory=list)       # fuer die oeffentliche Karte, englisch
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        for ev in d["events"]:
            ev["day"] = ev["day"].isoformat()
        if d["last_event"]:
            d["last_event"]["day"] = d["last_event"]["day"].isoformat()
        return d


def _vol(daily: dict[date, float], day: date) -> float:
    return float(daily.get(day, 0.0) or 0.0)


def _baseline(daily: dict[date, float], last_day: date, n: int, first_day: date | None, min_days: int) -> float | None:
    """Median des Tagesvolumens der n Tage bis einschliesslich last_day. Tage vor dem Start zaehlen nicht."""
    days = [last_day - timedelta(days=i) for i in range(n)]
    if first_day is not None:
        days = [d for d in days if d >= first_day]
    if len(days) < min_days:
        return None
    return float(median(_vol(daily, d) for d in days))


def _quiet(daily: dict[date, float], d: date, threshold: float, start: date | None) -> bool:
    """Ein Tag gilt als still, wenn er selbst unter threshold liegt oder der Median der 7 Tage um ihn herum.

    So beendet ein einzelner Ausreisser (z. B. ein 2.000-$-Tag in einer toten Phase) die Totphase nicht.
    """
    if _vol(daily, d) < threshold:
        return True
    days = [d + timedelta(days=k) for k in range(-3, 4)]
    days = [x for x in days if start is None or x >= start]
    return len(days) >= 4 and median(_vol(daily, x) for x in days) < threshold


def dead_streak(daily: dict[date, float], day: date, threshold: float, start: date | None,
                max_ramp: int = 3) -> tuple[int, bool]:
    """Stille Tage vor `day` (exklusiv). Bis zu max_ramp Anlauftage direkt davor werden uebersprungen.

    Gibt (Anzahl, gekappt) zurueck. gekappt = der Coin war bis zum Beginn der bekannten Historie tot,
    die echte Totphase kann also laenger sein.
    """
    d = day - timedelta(days=1)
    ramp = 0
    while ramp < max_ramp and (start is None or d >= start) and _vol(daily, d) >= threshold:
        d -= timedelta(days=1)
        ramp += 1
    n = 0
    while (start is None or d >= start) and _quiet(daily, d, threshold, start):
        n += 1
        d -= timedelta(days=1)
        if n > 5000:
            break
    capped = start is not None and d < start and n > 0
    return n, capped


def _to_date(iso: str | None) -> date | None:
    if not iso:
        return None
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).date()


def history_start(s: Snapshot, p: Params = Params()) -> date | None:
    """Erster Tag, ab dem eine fehlende Tageskerze sicher "kein Handel" bedeutet.

    Die kostenlose GeckoTerminal-API liefert fuer aeltere Pools nur etwa die letzten 6 Monate
    (beobachtet: erste Kerze 182 Tage zurueck). Regeln pro geladenem Pool:
    - Pool juenger als das Fenster: vollstaendig bekannt.
    - Erste Kerze vor dem Fenster: die API liefert hier mehr, Historie gilt ab Pool-Erstellung als vollstaendig.
    - Sonst ist die Historie erst ab der ersten Kerze bekannt (Schnitt der API), spaetestens ab Fensterbeginn + 7 Tage
      (eine noch spaetere erste Kerze heisst: im Fenster vorher wirklich kein Handel).
    Ohne Pool-Infos (Testdaten) gilt das Erstelldatum.
    """
    if s.created is None:
        return None
    created = s.created.date()
    loaded = [x for x in s.pools if x.get("loaded")]
    if not loaded:
        return created
    window = s.as_of.date() - timedelta(days=p.api_window_days)
    known_from = [created]
    for x in loaded:
        pc = _to_date(x.get("created")) or created
        fc = _to_date(x.get("first_candle"))
        if pc >= window:
            continue
        if fc is not None and fc < window:
            known_from.append(pc)
        else:
            known_from.append(min(fc or window + timedelta(days=7), window + timedelta(days=7)))
    return max(known_from)


def find_events(s: Snapshot, p: Params = Params()) -> list[Event]:
    """Sucht in der Tageshistorie alle Tage, an denen ein toter, alter Coin ploetzlich Volumen bekam."""
    if not s.daily or s.created is None:
        return []
    hs = history_start(s, p)
    last_complete = s.as_of.date() - timedelta(days=1)
    start = max(s.created.date() + timedelta(days=p.min_age_days), hs + timedelta(days=p.min_baseline_days))
    events: list[Event] = []
    d = start
    while d <= last_complete:
        v = _vol(s.daily, d)
        if v >= p.spike_volume_usd:
            base = _baseline(s.daily, d - timedelta(days=1), p.baseline_days, hs, p.min_baseline_days)
            if base is not None and base < p.dead_volume_usd and v >= p.spike_multiple * max(base, 1.0):
                streak, capped = dead_streak(s.daily, d, p.dead_volume_usd, hs)
                if streak >= p.min_dead_days:
                    complete = unloaded_pools_before(s, d) == 0
                    events.append(Event(d, v, base, streak, complete, capped))
                    d += timedelta(days=p.event_cooldown_days)
                    continue
        d += timedelta(days=1)
    return events


def classify(s: Snapshot, p: Params = Params()) -> Result:
    r = Result(mint=s.mint, symbol=s.symbol or s.mint[:6], status="UNKNOWN")
    r.flags.extend(s.notes)
    if s.created is None or s.volume_24h is None:
        r.reasons.append("keine Pool- oder Volumendaten")
        return r

    today = s.as_of.date()
    r.age_days = (today - s.created.date()).days
    first_day = history_start(s, p)
    r.history_start = first_day.isoformat() if first_day else None
    r.volume_24h = s.volume_24h
    r.liquidity_usd = s.liquidity_usd
    last_base_day = today - timedelta(days=1 + p.baseline_gap_days)
    r.baseline_usd = _baseline(s.daily, last_base_day, p.baseline_days, first_day, p.min_baseline_days)
    base_for_ratio = max(r.baseline_usd or 0.0, 1.0)
    r.multiple = round(s.volume_24h / base_for_ratio, 1)
    r.events = find_events(s, p)
    r.last_event = r.events[-1] if r.events else None
    old_enough = r.age_days >= p.min_age_days

    def streak(day: date, ramp: int = 3) -> None:
        r.dead_streak_days, r.dead_streak_capped = dead_streak(s.daily, day, p.dead_volume_usd, first_day, ramp)

    # Warnhinweise (bei neuen Coins auf der Bonding Curve ist hohes Volumen/Liquiditaet normal)
    if old_enough and s.liquidity_usd and s.volume_24h / max(s.liquidity_usd, 1.0) > p.wash_ratio:
        r.flags.append(f"Volumen = {s.volume_24h / s.liquidity_usd:.0f}x Liquiditaet (Wash-Trading moeglich)")
        r.warnings.append(f"volume is {s.volume_24h / s.liquidity_usd:.0f}x liquidity: possible wash trading")
    if s.buyers_24h is not None and s.volume_24h >= p.spike_volume_usd and s.buyers_24h < p.few_buyers:
        r.flags.append(f"nur {s.buyers_24h} Kaeufer in 24h")
        r.warnings.append(f"only {s.buyers_24h} buyers in 24h")
    if not s.daily:
        r.flags.append("keine Tageshistorie")
    liquid = s.liquidity_usd is None or s.liquidity_usd >= p.min_liquidity_usd
    hidden = unloaded_pools_before(s, last_base_day)
    gap_flag = f"{hidden} aeltere Pools ohne Tageshistorie, Totphase nicht sicher" if hidden else ""
    dead_base = r.baseline_usd is not None and r.baseline_usd < p.dead_volume_usd

    # 1) Auferstehung jetzt
    if old_enough and dead_base \
            and s.volume_24h >= p.spike_volume_usd and s.volume_24h >= p.spike_multiple * base_for_ratio:
        if liquid:
            if r.last_event and (today - r.last_event.day).days <= p.recent_event_days:
                ds, cap = r.last_event.dead_streak_days, r.last_event.streak_capped   # Anlauf schon mehrere Tage alt
            else:
                ds, cap = dead_streak(s.daily, today, p.dead_volume_usd, first_day)
            if ds >= p.min_dead_days:
                r.status = "RESURRECTED"
                r.dead_streak_days, r.dead_streak_capped = ds, cap
                r.reasons.append(f"Basis {r.baseline_usd:,.0f} $/Tag, jetzt {s.volume_24h:,.0f} $ ({r.multiple:,.0f}x)")
                if gap_flag:
                    r.flags.append(gap_flag)
                    r.warnings.append("dead period not fully verified")
                return r
            r.flags.append(f"nur {ds} stille Tage, Auferstehung erst ab {p.min_dead_days}")
        else:
            r.flags.append(f"Spike, aber Liquiditaet nur {s.liquidity_usd:,.0f} $")

    # 2) Auferstehung in den letzten Tagen, Coin noch aktiv
    if old_enough and r.last_event and (today - r.last_event.day).days <= p.recent_event_days \
            and s.volume_24h >= p.dead_volume_usd and liquid:
        r.status = "RESURRECTED"
        r.dead_streak_days = r.last_event.dead_streak_days
        r.dead_streak_capped = r.last_event.streak_capped
        r.reasons.append(f"auferstanden am {r.last_event.day.isoformat()} "
                         f"({r.last_event.volume_usd:,.0f} $ nach Basis {r.last_event.baseline_usd:,.0f} $)")
        if not r.last_event.complete_history:
            r.flags.append("aeltere Pools ohne Tageshistorie, Totphase nicht sicher")
            r.warnings.append("dead period not fully verified")
        return r

    # 3) Comeback: alt, vorher schwach (aber nicht tot), jetzt massiver Anstieg
    if old_enough and r.baseline_usd is not None and r.baseline_usd < p.comeback_baseline_max_usd \
            and s.volume_24h >= p.comeback_volume_usd and s.volume_24h >= p.comeback_multiple * base_for_ratio and liquid:
        r.status = "COMEBACK"
        r.reasons.append(f"vorher schwach ({r.baseline_usd:,.0f} $/Tag), jetzt {s.volume_24h:,.0f} $ ({r.multiple:,.0f}x)")
        return r

    # 4) Zuckt: alt, vorher tot, jetzt etwas Handel, aber zu wenig fuer eine Auferstehung
    if old_enough and dead_base and s.volume_24h >= p.dead_volume_usd:
        r.status = "TWITCHING"
        streak(today)
        r.reasons.append(f"vorher tot ({r.baseline_usd:,.0f} $/Tag), jetzt {s.volume_24h:,.0f} $ "
                         f"(Auferstehung erst ab {p.spike_volume_usd:,.0f} $ und {p.min_liquidity_usd:,.0f} $ Liquiditaet)")
        if gap_flag:
            r.flags.append(gap_flag)
            r.warnings.append("dead period not fully verified")
        return r

    # 5) Begraben
    if s.volume_24h < p.dead_volume_usd and (r.baseline_usd is None or r.baseline_usd < p.dead_volume_usd):
        r.status = "BURIED"
        streak(today, ramp=0)
        r.reasons.append(f"24h-Volumen {s.volume_24h:,.0f} $, Basis {(r.baseline_usd or 0):,.0f} $/Tag")
        if gap_flag:
            r.flags.append(gap_flag)
            r.warnings.append("dead period not fully verified")
        return r

    # 6) Zu jung
    if not old_enough:
        r.status = "NEW"
        r.reasons.append(f"erst {r.age_days} Tage alt, Auferstehung erst ab {p.min_age_days} Tagen moeglich")
        return r

    # 7) Koma
    peak30 = max((_vol(s.daily, today - timedelta(days=i)) for i in range(1, 31)), default=0.0)
    if s.volume_24h < p.coma_max_volume_usd and peak30 > 0 and s.volume_24h < p.coma_drop * peak30:
        r.status = "COMA"
        r.reasons.append(f"24h-Volumen {s.volume_24h:,.0f} $ bei 30-Tage-Hoch {peak30:,.0f} $")
        return r

    r.status = "ALIVE"
    r.reasons.append(f"laufender Handel, Basis {(r.baseline_usd or 0):,.0f} $/Tag, jetzt {s.volume_24h:,.0f} $")
    return r
