# Time-Decay dei segnali in attesa

Codice: `backend/src/davicash/trading/paper.py` (`simulate`), parametri `trading/params.py` (`StrategyParams.validity_bars`, `DecayParams`), livello di liquidità `trading/risk.py` (`TradePlan.liquidity_ref`), ciclo di vita live `trading/service.py`. **È nel motore decisionale**: backtest e live usano la stessa funzione `simulate()` (test live == backtest).

## Ambito
Solo i segnali **non ancora eseguiti** (stato IN ATTESA, ordine limite). Un'operazione già aperta non viene mai scaduta né annullata dal Time-Decay. Il TP1 di un'operazione eseguita è un normale TP1, mai confuso con il caso «TP1 prima dell'ingresso».

## Regole
1. **Scadenza a candele.** Il numero di candele è `validity_bars` (impostazioni → «Time-Decay», 1-200, predefinito 8) e si conta in candele **complete del timeframe del segnale** (es. M15), dalla chiusura della barra che ha generato il segnale. Un limite di N candele significa: l'ordine può eseguirsi durante le prime N candele; se alla chiusura della N-esima non è eseguito → **SCADUTO**. Esempio con N=4: candela 1 in attesa, 2 e 3 ancora valide, alla chiusura della 4 scade.
   - Il mercato chiuso non produce candele: un segnale del venerdì sera non scade nel weekend.
   - Il conteggio è **ricalcolato ogni volta dalle candele salvate** (nessuno stato in memoria): un aggiornamento della pagina o un riavvio non lo azzerano (testato).
2. **TP1 prima dell'ingresso.** Se il prezzo raggiunge TP1 senza aver mai eseguito l'ingresso → **INVALIDATO** («TP1 … raggiunto senza ingresso»). Nessun ingresso tardivo. Interruttore `tp1_before_entry`.
3. **Liquidità consumata.** Il segnale salva `liquidity_ref`: il primo massimo/minimo precedente o Equal Highs/Lows nella direzione del trade, come livello **grezzo** (senza il margine di sicurezza). Se il prezzo lo raggiunge o supera prima dell'ingresso → **LIQUIDITÀ CONSUMATA**. La rivalutazione è immediata e deterministica: la premessa (la liquidità è stata presa) è soddisfatta, quindi l'opportunità è consumata. Interruttore `liquidity_check`. Se un segnale non ha una liquidità-obiettivo, la regola non si applica.
4. **Precedenza nella stessa barra.** Se nella stessa barra il prezzo tocca l'ingresso **e** un livello di annullamento, l'ordine è **eseguito** (ipotesi prudente). Se tocca sia liquidità sia TP1 senza ingresso, vale LIQUIDITÀ CONSUMATA (motivo più specifico). La scadenza è valutata prima di tutto.

> I casi 2 e 3 si sovrappongono per costruzione: TP1 è posto un margine *prima* del livello di liquidità, quindi di norma TP1 scatta per primo. Il caso 3 interviene quando il livello è raggiunto nella stessa barra di TP1 o quando TP1 è disattivato.

## Stati e storico
IN ATTESA (`pending`) → ENTRY RAGGIUNTA (evento `entry`) → IN ESECUZIONE (`open`) → TP1 RAGGIUNTO (`tp1`) …; senza ingresso: SCADUTO (`expired`), INVALIDATO (`invalidated`), LIQUIDITÀ CONSUMATA (`liquidity_consumed`); ANNULLATO (`cancelled`) resta per l'annullamento manuale. Ogni variazione è registrata in `signal_events` (con motivo), nelle notifiche Telegram e in `signals.result.decay` (`reason_code`, `reason`). La pagina LIVE mostra, per ogni segnale in attesa: orario di generazione, prezzo di ingresso, candele trascorse/rimanenti, tempo residuo (se il mercato resta aperto) e, per quelli chiusi senza ingresso, il motivo.

## Correzione al simulatore (preesistente)
Prima, se il prezzo attraversava l'ingresso e chiudeva oltre lo stop **nella stessa barra**, l'ordine limite veniva «annullato» e la perdita spariva dalle statistiche (ottimismo nei backtest). Ora l'ordine si esegue e viene fermato (perdita registrata). Per questo `STRATEGY_VERSION` è passata a `strategy-2`: i risultati dei backtest precedenti non sono confrontabili.

## Migrazione
`0008_time_decay`: colonne `signals.status` (20) e `signal_events.type` (24) allargate per i nuovi stati. I segnali già salvati mantengono i loro parametri (snapshot) e usano i valori predefiniti del Time-Decay.
