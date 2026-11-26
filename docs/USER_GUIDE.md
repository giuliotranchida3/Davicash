# DAVICASH – Manuale utente

DAVICASH analizza XAU/USD e propone operazioni **simulate**. Non invia ordini reali e non promette profitti: ogni risultato mostrato va letto come simulazione con ipotesi dichiarate.

## Principi
- **Dati reali o niente**: se il feed è assente, in ritardo o incoerente, DAVICASH lo dice (banner rosso) e **sospende i nuovi segnali**.
- **Decisione deterministica**: il punteggio 0–100 deriva da regole con pesi documentati; stesse condizioni ⇒ stessa decisione. Nessuna decisione è presa da un modello opaco.
- **Osservato / Stima / Interpretazione**: ogni dato di flusso porta l'etichetta. Il volume è *tick* (CFD/spot), mai volume COMEX; non si conoscono gli ordini di singole banche.
- **Non forza operazioni**: spesso la risposta corretta è «NESSUNA OPERAZIONE – CONDIZIONI NON FAVOREVOLI».

## Il punteggio di conferma
Somma di **famiglie** di conferme (ciascuna conta una sola volta; niente doppi conteggi dello stesso evento):
EMA 21 **12** · pattern a candela **10** · struttura (CHoCH/BOS) **15** · FVG **10** · Order Block **5** · sweep di liquidità **12** · volume/pressione **8** · timeframe superiori **16** · spazio verso il primo ostacolo **12** = 100.
Livelli: **0–49** nessuna operazione · **50–69** da monitorare · **70–84** segnale interessante · **85–100** alta convergenza. Soglie e pesi sono modificabili (Impostazioni) e sono punti di partenza **non validati**: verificali con il backtest.
Veto che impediscono il segnale anche con punteggio alto: dati non affidabili o insufficienti (anche sui timeframe superiori), notizie ad alto impatto, timeframe superiori tutti contrari, prezzo già esteso (niente inseguimento), segnali contraddittori, spazio insufficiente, limiti di rischio.

## Rischio (default modificabili)
0,5% di rischio per operazione · 2% di perdita giornaliera massima (poi blocco fino alla nuova sessione) · massimo 3 operazioni contemporanee · rischio aggregato ≤ 2%. Lo stop va oltre il livello di invalidazione (zona/sweep/minimo significativo, oltre i pool di liquidità) con margine ATR+spread+slippage e **non viene mai stretto per migliorare il rapporto R/R**. TP1–TP3 da livelli strutturali (massimi/minimi, EQH/EQL, zone avverse, profilo di volume) con riserva R/R dichiarata. Le dimensioni sono arrotondate **per difetto**; se il lotto minimo del broker supera il rischio, il segnale è scartato. **Lo stop non garantisce la perdita massima** (gap, slippage).

## Le nove pagine
1. **Dashboard** – prezzo, variazione dall'apertura sessione, bid/ask/spread (o «n/d» se il provider non li dà), stato mercato/connessione/dati, direzione generale, punteggio e motivi, segnale attivo.
2. **Live Market** – grafico con candele, EMA 21, FVG, BOS/CHoCH, Order Block, sweep, supporti/resistenze, bolle di pressione (tooltip con dettagli e etichette), livelli di entrata/SL/TP; cambio timeframe e livelli attivabili.
3. **Segnali** – schede con BUY/SELL, entry, SL, TP1–3, punteggio, timeframe, motivazioni, stato, cronologia; pulsante *Annulla* per i segnali in attesa.
4. **Smart Money** – struttura, zone attive ed eventi SMC per timeframe.
5. **Volumi** – matrice di disponibilità dei dati, volume profile (POC, VAH/VAL, HVN/LVN), CVD stimato, COT (futures COMEX, dato settimanale).
6. **News** – prossimi eventi con impatto, orario, precedente/previsto/effettivo (n/d se non fornito), fonte e stato (confermata / indiscrezione); filtro di sospensione; evento manuale.
7. **Journal** – registro automatico di ogni segnale con motivazioni ed esito e riferimento al grafico.
8. **Statistiche** – successo, profit factor, expectancy, drawdown, serie di perdite, risultati per timeframe/direzione/singola conferma; **backtest** (30g/90g/6m/1y/personalizzato) e **apprendimento**.
9. **Impostazioni** – modalità, rischio, strategia, notizie, strumento/broker, costi, notifiche, stato del sistema.

## Modalità
**ANALYSIS** solo analisi (nessun segnale operativo) · **PAPER** segnali e operazioni simulate · **LIVE** non esiste: la dashboard lo mostra disabilitato e l'avvio con `OPERATION_MODE=live` viene rifiutato.

## Notizie
Filtro configurabile: di default sospende i nuovi segnali 15 minuti prima e dopo eventi USD ad alto impatto, con finestre estese per FOMC/Powell (30/60–45), NFP/CPI (30/30), PCE (20/20). Le **indiscrezioni** (eventi manuali non confermati) si mostrano ma **non** sospendono i segnali. Il valore «effettivo» non è fornito dalla fonte.

## Backtest e apprendimento
Il backtest usa solo candele storiche reali già registrate, rifiuta periodi con dati insufficienti, simula spread, commissioni, slippage, swap e usa un'ipotesi prudente (stop prima del target nella stessa candela). L'**apprendimento** propone al massimo piccole variazioni dei pesi (±2 punti) solo con campioni sufficienti; una proposta diventa attiva **solo** dopo: backtest fuori campione → verdetto → tua approvazione esplicita (pulsante *Approva*). Nulla cambia da solo.
