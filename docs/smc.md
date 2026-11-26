# Motore Smart Money Concepts (Fase 4A)

Codice puro in `backend/src/davicash/analysis/smc/` (nessun DB/rete), parametri in `smc/params.py` (versione `smc-1`, salvata su ogni evento e zona).
Gli eventi sono **fatti verificabili** (categoria `smc` in `analysis_events`), le zone hanno prezzo preciso, timeframe e stato (`smc_zones`).
Non sono segnali di trading: entry/SL/TP e decisioni arrivano nella fase successiva.

## Garanzie
- Solo candele chiuse; ogni evento ha `timeframe` e `ts` della candela che lo conferma.
- **Nessun lookahead**: gli eventi alla barra *i* dipendono solo da barre ≤ *i* (test su prefissi, 700 barre sintetiche).
- Deterministico, idempotente (chiave `(symbol, timeframe, ts, kind)`; zone in upsert con stato aggiornato e mai regressivo).
- Un solo evento per `(ts, kind)`: eventuali altri finiscono in `details.also`.
- Limiti: gli eventi `choch_confirmed_*` già emessi non vengono ritirati se il BOS che li ha generati risulta poi falso; un OB non viene ritirato se la rottura che lo ha creato fallisce (la formazione resta causale).

## Swing
Fractal con disuguaglianze **strette** su n barre per lato (M1/M5: 3, M15…D1: 2): massimi/minimi uguali ai vicini non sono swing. Noto alla chiusura della barra p+n.

## BOS / CHoCH (macchina a stati)
Livelli = ultimo swing high (`sh`) e ultimo swing low (`sl`); ogni livello si consuma alla prima rottura confermata.
Tentativo: `high > L` (rialzista) / `low < L` (ribassista). **Confermato** se la chiusura è oltre il livello (buffer opzionale).
| Evento | Regola |
|---|---|
| `bos_bull/bear` | rottura confermata nella direzione del trend (o primo break, `initial=true`) |
| `bos_unconfirmed_*` | solo ombra oltre il livello (close no); una volta per livello |
| `choch_bull/bear` | rottura confermata **contro** il trend (ultimo swing low in trend bull, ultimo swing high in bear): prima indicazione di inversione, trend cambia, CHoCH "in attesa" |
| `choch_unconfirmed_*` | come sopra ma solo ombra |
| `choch_confirmed_*` | primo BOS successivo nella direzione del nuovo trend |
| `false_bos_*` / `false_choch_*` | entro 3 barre dalla rottura confermata una chiusura rientra oltre il livello di ≥ 0.10 ATR: trend e livello ripristinati |

## FVG
Bullish alla barra i: `low[i] > high[i-2]` → zona `[high[i-2], low[i]]`; bearish speculare. Ampiezza ≥ 0.10 ATR. Penetrazione cumulata nelle barre successive:
`open` (nessuna) · `partial` (0 < pen < ampiezza, `fill_pct`) · `mitigated` (pen ≥ ampiezza, anche solo con l'ombra). Eventi `fvg_*`, `fvg_partial_*`, `fvg_mitigated_*`.

## Liquidità
Pool = swing high/low non ancora superato.
- **Equal Highs/Lows**: due swing con |Δ| ≤ 0.10 ATR, distanti 3–120 barre, senza che tra i due una barra superi il livello. Cluster con livello = max (EQH) / min (EQL). Se il secondo picco supera il primo (anche di poco) è uno **sweep**, non "uguali".
- **Sweep** (`sweep_high/low`): `high > livello` (liquidità catturata); più pool nella stessa barra = un evento. **Rientro** (`sweep_reclaim_*`): entro 3 barre una chiusura torna al di qua del livello più vicino preso; altrimenti è una rottura vera.

## Order Block
Dopo un BOS/CHoCH confermato in b: origine impulso = minimo più basso in 30 barre; OB = prima candela **ribassista** risalendo da lì (max 3 barre); valido se `close[b] − low(OB) ≥ 1.0 ATR`. Zona = `[low, high]` dell'OB (corpo in `details`). Bearish speculare.
Stati: `active` (mai toccato) → `mitigated` (il prezzo è rientrato nella zona; `retest_count` conta le visite, evento `ob_retest_*`) → `invalidated` (chiusura oltre il lato distale, `ob_invalidated_*`).

## API e grafico
`GET /analysis/smc/chart?timeframe=&limit=` (candele + zone + eventi), `GET /analysis/smc/zones?timeframe=&kind=&state=`, `GET /analysis/events?category=smc`.
Grafico canvas nella dashboard (`web/chart.js`): rettangoli FVG (verde/rosso, parte non riempita evidenziata), OB (blu/arancio; tratteggiato se mitigato, grigio se invalidato), BOS (giallo pieno), CHoCH (viola tratteggiato), non confermati (puntinato), EQH/EQL (rosa/ciano puntinato), sweep (triangolo ciano + livello), rotture false (✗ rosso), con legenda e interruttori per livello. Di default sono nascoste le zone chiuse e i non confermati.

## Test (`tests/test_smc_*.py`)
Scenari costruiti con risultati derivati a mano dalle definizioni e casi al limite (un tick sotto/sopra ogni soglia): swing stretti, BOS/CHoCH confermati/non confermati/falsi e conferma, FVG (open/partial/mitigated, bordo esatto, ampiezza minima), EQH/EQL (tolleranza, distanza minima, livello superato in mezzo), sweep/rientro, OB (prezzi esatti, retest, invalidazione, impulso minimo), assenza di lookahead e determinismo su random walk sintetico, persistenza con avanzamento di stato su Postgres. Tutti i dati dei test sono **sintetici e dichiarati tali**.
