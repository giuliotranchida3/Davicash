# Configurazione dei provider

DAVICASH usa un'interfaccia unica (`DATA_PROVIDER`): cambiare fornitore = cambiare una variabile.

| | Twelve Data (`twelvedata`) | OANDA practice (`oanda`) |
|---|---|---|
| Bid/Ask | **No** (solo OHLC; il prezzo è la chiusura dell'ultima M1) | **Sì** |
| Volume | **Nessuno** per XAU/USD → bolle da range/ATR, profilo da tempo-a-prezzo | Volume **tick** (n. aggiornamenti di prezzo) |
| Frequenza | polling candele ogni ≥120 s (limite gratuito ~800 richieste/giorno) | polling quote ogni 2 s |
| Chiave | `TWELVEDATA_API_KEY` (twelvedata.com, piano gratuito) | `OANDA_API_TOKEN`, `OANDA_ACCOUNT_ID` (conto **practice**, «Gestisci accesso API») |

**OANDA:** disponibilità e token dipendono dal tuo paese/entità OANDA. Il token practice funziona solo su `api-fxpractice.oanda.com` (l'host live non è configurabile). Con OANDA imposta `FRESH_MAX_AGE_S=30`.

**Verifica prima di avviare:** `docker compose run --rm engine python -m davicash.data.check` stampa provenienza, ultime candele M1 e (OANDA) bid/ask.
**Storico:** `docker compose run --rm engine python -m davicash.data.backfill --days 365` (i backtest lunghi richiedono dati M1 reali per il periodo: con il piano gratuito servono molte richieste, ~1 ogni 3,5 giorni di storico M1).

**Importante:** XAU/USD spot è OTC; il feed del provider può differire di pochi centesimi dal tuo broker. Il volume è *tick*, **non** il volume COMEX. Il COT (CFTC) riguarda i futures COMEX e arriva con ritardo.

Altri dati esterni: COT = CFTC (`publicreporting.cftc.gov`, gratuito, senza chiave); calendario = feed ForexFactory (`nfs.faireconomy.media`, gratuito, non ufficiale: orari/previsto/precedente dalla fonte, **valore effettivo non fornito**).
