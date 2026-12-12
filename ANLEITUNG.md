# Dead Coin Pulse (früher Resurrection Tracker) – Anleitung (deutsch)

Erkennt alte Solana-Memecoins, die nach einer Totphase plötzlich wieder gehandelt werden, und erzeugt dazu eine Share-Karte.
Daten: kostenlose GeckoTerminal-API ohne Key (Quellenangabe auf jeder Karte).

## Status

| Status | Bedeutung (Startwerte, in `classify.py` → `Params` änderbar) |
|---|---|
| RESURRECTED | mind. 30 Tage alt, Basis (Median der 14 Tage vor gestern) unter 1.000 $/Tag, jetzt mind. 10.000 $ und mind. 10-fach, Liquidität mind. 5.000 $. Bleibt 7 Tage nach dem Ereignis bestehen. |
| COMEBACK | alt, vorher schwach (unter 10.000 $/Tag), jetzt mind. 50.000 $ und 20-fach |
| TWITCHING | alt, vorher tot, jetzt etwas Handel (ab 1.000 $), aber zu wenig für eine Auferstehung |
| ALIVE | laufender Handel |
| COMA | unter 10.000 $ und unter 10 % des 30-Tage-Hochs |
| BURIED | 24h und Basis unter 1.000 $ |
| NEW | jünger als 30 Tage (Relaunches und Kopien landen hier) |
| UNKNOWN | keine Daten bei GeckoTerminal |

Warnhinweise: Volumen über 30x Liquidität (Wash-Trading möglich), weniger als 50 Käufer bei einem Spike, Spike mit zu wenig Liquidität.

## Automatischer Betrieb (GitHub)

`.github/workflows/scan.yml` läuft alle 3 Stunden (Minute 41 UTC) und lässt sich unter Actions → scan → "Run workflow" auch von Hand starten:

1. Tests laufen.
2. `scan.py trending` holt die Solana-Trending-Pools (24h und 6h, je 3 Seiten). Jeder Coin wird geprüft, auch alte Coins mit neuem Pool. Coins jünger als 30 Tage kosten nur einen Abruf.
3. `update_feed.py` schreibt den Feed fort: Wer im Scan RESURRECTED, COMEBACK oder TWITCHING ist, kommt nach `data/feed/`. Einträge bleiben 14 Tage stehen, jede Erkennung landet in `data/log.jsonl`.
4. `site.py` baut `public/index.html` und je Feed-Coin eine Karte als PNG (`cards/<adresse>.png`).
5. Der Bot committet `data/`, die Seite geht auf GitHub Pages.

Einen Coin aus dem Feed nehmen (z. B. bei Tod, Unglück, Betrug): Adresse mit Grund in `muted.json` eintragen und committen. Der nächste Lauf entfernt ihn.

## Lokal starten (Windows)

Python 3.10 oder neuer, dann in einer Konsole im Ordner:

```
py scan.py check <CONTRACT-ADRESSE>   einen Coin prüfen
py scan.py trending --min-pool-age 0 --skip-young 30   wie der Bot scannen
py scan.py --out fixtures offline      die 20 Testfälle ohne Netz prüfen (Rohdaten in fixtures/raw)
py -m unittest test_classify test_pipeline   Logik-Tests
py site.py vorschau.html out/raw --feed-dir data/feed   Seite lokal bauen
```

## Grenzen

- Die kostenlose API erlaubt in der Praxis nur wenige Abrufe pro Minute. Das Skript wartet 12 s zwischen Abrufen; ein Bot-Lauf dauert 30–50 Minuten.
- Tageskerzen gibt es kostenlos nur für etwa die letzten 6 Monate pro Pool. Tage davor gelten als unbekannt, nicht als tot. Eine Totphase bis zum Beginn der bekannten Historie bekommt ein Plus ("177+ days").
- "Tot" heißt: unter 1.000 $ Volumen am Tag, oder der Median der 7 Tage um den Tag liegt darunter. Einzelne Ausreißer beenden die Totphase also nicht.
- RESURRECTED braucht mindestens 14 tote Tage direkt vor dem Anstieg. Kürzere Pausen landen bei COMEBACK.
- Ein Pool, der jünger als das 6-Monats-Fenster ist (z. B. ein gestern neu eröffneter Pool), verkürzt die bekannte Historie nicht mehr.
- Die Tageshistorie kommt aus maximal 3 Pools pro Coin (meistes Volumen, ältester Pool, meiste Liquidität). Gab es ältere Pools ohne geladene Historie, steht auf der Karte "dead period not fully verified".
- Liquidität ist nur für heute bekannt, historische Auferstehungen werden ohne Liquiditätsprüfung gefunden.
- Ob GeckoTerminal Coins abdeckt, die nie von der pump.fun-Kurve gekommen sind oder auf anderen Launchpads (z. B. Etchy) starten, zeigt erst der Test.
- DexScreener wird bewusst nicht genutzt: dessen API-Bedingungen verbieten konkurrierende Produkte.

## Telegram-Autopost einschalten

Neue Funde (RESURRECTED, COMEBACK) gehen automatisch mit Karte in t.me/deadcoinpulse, sobald der Bot-Token hinterlegt ist:

1. Den Bot (von @BotFather) im Kanal Dead Coin Pulse als Admin hinzufügen, Recht „Nachrichten posten“.
2. Im Repo: Settings → Secrets and variables → Actions → New repository secret, Name `TELEGRAM_BOT_TOKEN`, Wert = Token von BotFather.
3. Fertig. Ab dem nächsten Scan postet der Bot jeden neuen Fund genau einmal (höchstens 3 pro Lauf, nur Funde der letzten 6 Stunden). Welche Coins schon gepostet wurden, steht in `data/announced.json`. Coins in `muted.json` werden nie gepostet.
