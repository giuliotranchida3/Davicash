# Motore dei flussi di mercato (Fase 5)

Codice puro in `backend/src/davicash/analysis/flow/`, COT in `backend/src/davicash/data/cot*.py`.
Parametri in `flow/params.py` (versione `flow-1`, salvata su ogni evento). API sotto `/flow/*`, grafico e pannello nella dashboard (`web/chart.js`, `web/flow.js`).

## Cosa si può davvero sapere
DAVICASH riceve **XAU/USD spot/CFD**, non i futures COMEX. Questo limita ciò che è osservabile:

| Indicatore | Stato con i dati attuali | Tipo |
|---|---|---|
| Volume | **Solo se il provider lo fornisce**: OANDA dà volume *tick* (n. di aggiornamenti di prezzo); Twelve Data per l'oro **non** dà volume. Mai confuso col volume COMEX | Osservato |
| Volume Delta / CVD | Solo **stima** (volume × posizione della chiusura nel range) e solo con volume | Stima |
| Open Interest | Solo **settimanale** dal COT (futures COMEX). Nessun OI intraday | Osservato |
| Footprint | **Non disponibile** (servono transazioni con prezzo, quantità, lato) | — |
| Bid/Ask Imbalance | **Non disponibile** (servono book/depth o volume per lato) | — |
| Volume Profile, POC, HVN, LVN | **Stima** (distribuzione uniforme dentro ogni barra); senza volume si usa il *tempo a prezzo* | Stima / Interpretazione |
| Pressione buy/sell, bolle, accumulazione/distribuzione, anomalie | Regole algoritmiche | Interpretazione |
| COT | Dato **reale** CFTC settimanale per categoria (futures COMEX) | Osservato |

La matrice è esposta da `GET /flow/overview` (campo `availability`) e mostrata nel pannello. Ogni evento ha `quality` che dichiara per ogni campo se è osservato, stimato o interpretato.
**DAVICASH non conosce gli ordini di singole banche o fondi**: le categorie COT sono aggregati CFTC e le "pressioni" sono interpretazioni della forma delle candele.

## Regole matematiche
- **CLV** = (2c − h − l)/(h − l) ∈ [−1, 1]; **buy% (stima)** = 100·(c − l)/(h − l); **delta stimato** = volume · CLV; **CVD** = somma cumulata sulla finestra.
- **Anomalia di volume** (`volume_spike`): z robusto = (v − mediana)/(1.4826·MAD) sulle 50 barre *precedenti* ≥ 3. Senza volume non esiste.
- **Espansione di range** (`range_expansion`): range ≥ 2 ATR (osservato, funziona senza volume).
- **Pressione** (`buy_pressure`/`sell_pressure`, le bolle): buy% ≥ 70 (o ≤ 30) **e** attività: volume ≥ 1.5× mediana, oppure — senza volume — range ≥ 1.2 ATR. Dimensione della bolla ∝ √(volume/mediana) o √(range/ATR); la base è dichiarata nel tooltip.
- **Accumulazione/Distribuzione (candidate)**: 20 barre con range ≤ 3 ATR e progresso |Δclose| ≤ 1 ATR (consolidamento) e flusso netto stimato ≥ +15% (≤ −15%). Interpretazione.
- **Volume Profile**: bin uniformi; **POC** = bin massimo (parità: il più basso); **Value Area** 70% per espansione a coppie; **HVN** = massimo locale del profilo smussato ≥ media + 0.5σ; **LVN** = minimo tra due HVN ≤ 0.6× il più basso dei due.
- **COT**: net = long − short per categoria; % OI; variazione settimanale; **percentile a 52 settimane** (interpretazione statistica; ≥ 90 / ≤ 10 = "estremo").

## COT
Fonte gratuita senza chiave: CFTC `publicreporting.cftc.gov`, dataset `72hh-3qpy` (Disaggregated Futures Only), `GOLD - COMMODITY EXCHANGE INC.` (088691). Fotografia di **martedì**, pubblicata il **venerdì**. L'engine controlla ogni 6 ore e scarica solo se manca il report atteso. Tabella `cot_reports` (upsert idempotente).
Verificato su **dati reali** (60 settimane): long+non riportati = OI in tutte le settimane; le variazioni dichiarate coincidono con le differenze tra settimane consecutive; due settimane del novembre 2025 non sono consecutive (dato reale).

## Bolle sul grafico
Verdi = pressione compratrice, rosse = venditrice (stime). Tooltip: timeframe, ora, OHLC (osservato), BUY%/SELL% (stima), volume tick o intensità range/ATR (osservato) con la base dichiarata, delta stimato, nota "non indica ordini di singole banche; volume tick ≠ volume COMEX". Interruttore "Flusso (bolle)" nel grafico.

## Test
`tests/test_flow_engine.py`, `test_cot.py` (fixture **reale** CFTC), `test_flow_service.py`: metriche a mano, soglie al limite, assenza di lookahead e determinismo (con e senza volume), profilo (conservazione del peso, POC/HVN/LVN su profilo bimodale), matrice di disponibilità, provider COT (parametri, errori), calendario di rilascio, upsert su Postgres, API. I dati di mercato dei test sono sintetici e dichiarati tali.
