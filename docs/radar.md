# RADAR – centro di monitoraggio e filtri del motore decisionale

Backend: `backend/src/davicash/radar/` (moduli puri) + `api/radar.py`. L'interfaccia (pagina RADAR) arriva con la Fase 6. **Il Radar non è una vista: ogni lettura entra nella decisione**, spiegata e registrata.

## Come entra nel motore (`trading/signals.py → decide()`)
Dopo aver scelto la direzione e calcolato il punteggio, `radar_adjust()` esegue sei controlli. Ogni controllo ha esito `ok | penalty | block | info | n/d` e un motivo; le penalità (punti sottratti, tetto -30) e i blocchi sono nella decisione (`decision.radar`), nelle «motivazioni» del segnale e in uno **snapshot deterministico**. Regola d'oro: **nessun bonus** per informazioni già contate dal punteggio (il contesto HTF è già una famiglia di conferme): il Radar può solo penalizzare o bloccare.

| Controllo | Fonte | Effetto predefinito |
|---|---|---|
| Sessione / Killzone | `analysis/sessions.py` | filtro opzionale (blocca fuori dalle sessioni abilitate); «dopo una Killzone» −5 punti |
| Volatilità | ATR(14) M15, percentile su 1000 barre | bassa (<20°) −5; estrema (≥95°) −10 (o blocco se abilitato) |
| Bias MTF | M15/H1/H4 | −8 se meno del 34% dei TF con dati concorda con il segnale |
| Liquidità HTF | PDH/PDL/PWH/PWL | −6 se non resta nessun livello intatto dal lato del target |
| DXY / US10Y | correlazione sui rendimenti | −5 per ogni strumento in divergenza contraria al trade |
| Slippage | operazioni PAPER | solo avviso se il medio supera il 15% dell'ATR |

Restano nel motore, già esistenti: **spread** (blocco se anomalo, ora con mediana reale), **notizie** (blackout 15'/15'), **limite giornaliero / circuit breaker**, **Time-Decay**. Tutti i valori sono **punti di partenza NON validati** (impostazioni → `radar`): vanno verificati con il backtest.

**Live == backtest:** `build_view()` è la stessa funzione; nel backtest DXY/US10Y e lo slippage non esistono (nessuno storico) e sono «n/d» senza effetto. Il test `test_live_signal_matches_backtest…` lo verifica con il Radar attivo.

## Moduli
- **A – Sessioni & Killzone:** sessioni abilitabili singolarmente, sessione/Killzone attiva, finestra «dopo Killzone», Time-Decay attivo (candele di validità e interruttori).
- **B – Blackout notizie:** eventi ad alto impatto (nome, valuta, orario, impatto, minuti mancanti, stato blackout) e finestra modificabile (`news.before_min/after_min`). **Se la fonte non risponde lo dichiara** («FONTE NOTIZIE NON AGGIORNATA»; stato dal ciclo `news_loop`). Le indiscrezioni si mostrano ma non sospendono mai.
- **C – Liquidità HTF e bias MTF:** PDH/PDL (giorno di trading precedente), PWH/PWL (settimana precedente), Midnight Open: prezzo, distanza (USD e ATR), lato, **consumato** (superato nel periodo corrente, con orario). Bias per TF = trend SMC **e** lato rispetto all'EMA21; allineamento = TF nella direzione dominante / TF con dati (M15 e H1 rialzisti, H4 neutro → 66%; parità → 0%).
- **D – Volatilità:** ATR, percentile (rango medio: una serie piatta dà 50), classe (bassa/normale/alta/estrema), regime di mercato (rapporto di efficienza di Kaufman: interpretazione), comportamento per sessione (range medio, spostamento netto, giorni su/giù sulle ultime 10 sessioni: descrittivo, con `n`).
- **E – DXY / US10Y / Slippage / Log:** correlazione di Pearson **sui rendimenti** su 16/96/480 barre M15; relazione abituale = segno della finestra lunga; **divergenza** se la correlazione a 96 barre ha segno opposto o se gli ultimi movimenti vanno contro la relazione. Slippage = richiesto − eseguito (ingresso e stop), medio/massimo/per sessione, **etichettato SIMULATO**. Log: ogni decisione operativa (o bloccata dal Radar) salva uno **snapshot** con id = sha1 del contenuto canonico (stessi input → stesso id; contenuto alterato → «ALTERATO»); `GET /radar/snapshots`, `/radar/snapshots/{id}`.
- **F – Trade, costi e rischio:** split lotti **40/40/20** (modificabile in `risk.tp_split`, somma 1), break-even a TP1 (**netto**: copre le commissioni dei lotti rimasti), commissioni e spread per 1 lotto con la **fonte** di ogni voce (commissione = impostata dall'utente, mai spacciata per reale; altri costi del broker «n/d»), **circuit breaker** (limite, perdita realizzata, % usata, stato; al raggiungimento: evento registrato una volta al giorno, notifica Telegram, nuovi segnali bloccati, **ordini non ancora eseguiti annullati**; le posizioni già aperte non vengono chiuse).
- **G – Statistiche e Walk-Forward Gate:** numeri, win rate, PF, expectancy, drawdown, equity (da `/stats`); **gate** con 7 criteri calcolati sui dati (finestre ≥3, operazioni OOS ≥30, PF OOS ≥1,2, expectancy OOS >0, drawdown OOS ≤10%, finestre OOS in utile ≥60%, PF OOS/IS ≥0,5). Progresso = criteri soddisfatti / 7. **«VALIDATA» solo se tutti soddisfatti**; mai eseguito = «NON validata». `POST /radar/walkforward`, `GET /radar/walkforward`.
- **H – MAE/MFE:** escursione massima sfavorevole/favorevole mentre l'operazione era aperta, in multipli del rischio iniziale (R), media, massimo, distribuzione (istogramma) e **filtri** per sessione, giorno, strategia, direzione, timeframe (`GET /radar/excursions`). Dalle operazioni PAPER salvate; i segnali precedenti all'aggiornamento (senza dati) sono esclusi, mai stimati.

## Limiti e punti NON verificati
- **DXY/US10Y:** il provider (Twelve Data, `MACRO_PROVIDER=twelvedata`, simboli `MACRO_DXY_SYMBOL`/`MACRO_US10Y_SYMBOL`) è implementato e testato con risposte simulate, ma **non è stato provato con dati reali** (chiave non funzionante in questo ambiente; la disponibilità di DXY/US10Y dipende dal piano). Senza dati il Radar mostra «in attesa di collegamento» e **non ha alcun effetto**.
- **Slippage reale:** esiste solo dopo il collegamento del broker; ora è un modello PAPER dichiarato come tale.
- **Walk-Forward a parametri fissi:** misura la stabilità fuori campione, non ottimizza; se i parametri sono stati scelti guardando gli stessi dati il risultato è ottimistico (il gate non può saperlo). Mai eseguito su storico reale.
- **MAE/MFE:** ordine intrabar ignoto → ipotesi prudente (nella barra dell'ingresso il favorevole conta solo fino alla chiusura; in una barra con lo stop il favorevole non conta).
- **Break-even netto:** swap esclusi; commissioni = valore impostato.
- Soglie e penalità: **punti di partenza non validati**.

## Modifiche al simulatore in questa fase
Divisione lotti predefinita **40/30/30 → 40/40/20** (come richiesto: era 40/30/30, non 40/40/20); break-even netto; MAE/MFE. `STRATEGY_VERSION = strategy-2` (già incrementata dalla Fase 2): i risultati dei backtest precedenti non sono confrontabili.

## Migrazione e configurazione
`0009_radar`: `radar_snapshots`, `macro_bars`, `system_events`. Nuove variabili: `MACRO_PROVIDER`, `MACRO_DXY_SYMBOL`, `MACRO_US10Y_SYMBOL`, `MACRO_POLL_INTERVAL_S` (`.env.example`). Nuova categoria Telegram `circuit_breaker`.
