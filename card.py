"""Share-Karte als SVG (1200x675, passt fuer X). Ohne Zusatzpakete; im Browser oder per Konverter zu PNG."""
from __future__ import annotations

from datetime import datetime, timezone
from html import escape

from classify import Result

COLORS = {
    "RESURRECTED": "#39ff88", "COMEBACK": "#ffd23f", "TWITCHING": "#c6ff4d", "ALIVE": "#4fc3f7",
    "COMA": "#ff8a3d", "BURIED": "#8a8f98", "NEW": "#b388ff", "UNKNOWN": "#8a8f98",
}
HEADLINE = {
    "RESURRECTED": "RESURRECTED", "COMEBACK": "COMEBACK", "TWITCHING": "IT'S TWITCHING", "ALIVE": "STILL ALIVE",
    "COMA": "IN A COMA", "BURIED": "BURIED", "NEW": "TOO YOUNG TO DIE", "UNKNOWN": "NO PULSE DATA",
}


def usd(x: float | None) -> str:
    if x is None:
        return "n/a"
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(x) >= div:
            return f"${x / div:.1f}{suf}"
    return f"${x:,.0f}"


def lines_for(r: Result) -> list[str]:
    out: list[str] = []
    plus = "+" if r.dead_streak_capped else ""
    if r.status in ("RESURRECTED", "TWITCHING") and r.dead_streak_days:
        out.append(f"dead for {r.dead_streak_days}{plus} days")
    elif r.status == "BURIED" and r.dead_streak_days:
        out.append(f"no pulse for {r.dead_streak_days}{plus} days")
    if r.volume_24h is not None:
        line = f"24h volume {usd(r.volume_24h)}"
        if r.status in ("RESURRECTED", "COMEBACK"):
            if r.baseline_usd is not None and r.baseline_usd < 100:
                line += "  ·  from near zero"
            elif r.multiple:
                line += f"  ·  {int(r.multiple + 0.5):,}x its old normal"
        out.append(line)
    if r.liquidity_usd is not None:
        out.append(f"liquidity {usd(r.liquidity_usd)}")
    if r.age_days is not None:
        out.append(f"age {r.age_days} days")
    return out[:3]


def render_card(r: Result, brand: str = "RESURRECTION TRACKER", when_dt: datetime | None = None) -> str:
    c = COLORS.get(r.status, "#8a8f98")
    when = (when_dt or datetime.now(timezone.utc)).strftime("%d %b %Y")
    ticker = "$" + (r.symbol or "?").upper()[:14]
    rows = "".join(
        f'<text x="80" y="{430 + i * 58}" font-size="40" fill="#d7dde3">{escape(t)}</text>'
        for i, t in enumerate(lines_for(r)))
    warn = ""
    if r.warnings:
        warn = f'<text x="80" y="600" font-size="22" fill="#ff8a3d">⚠ {escape(r.warnings[0][:80])}</text>'
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675"
 font-family="Inter, Helvetica, Arial, sans-serif">
  <rect width="1200" height="675" fill="#0b0f0c"/>
  <rect x="0" y="0" width="14" height="675" fill="{c}"/>
  <text x="80" y="90" font-size="26" letter-spacing="4" fill="#8a8f98">{escape(brand)}</text>
  <text x="1120" y="90" font-size="26" fill="#8a8f98" text-anchor="end">{escape(when)}</text>
  <text x="80" y="200" font-size="64" font-weight="800" letter-spacing="6" fill="{c}">{escape(HEADLINE.get(r.status, r.status))}</text>
  <text x="80" y="330" font-size="120" font-weight="800" fill="#ffffff">{escape(ticker)}</text>
  {rows}
  {warn}
  <text x="80" y="650" font-size="20" fill="#5c636b">dead = under $1K volume a day (7-day median)</text>
  <text x="1120" y="650" font-size="20" fill="#5c636b" text-anchor="end">Data: GeckoTerminal · not financial advice</text>
</svg>"""
