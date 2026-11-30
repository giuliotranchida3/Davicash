# Fibonacci Retracement interattivo

Codice: matematica e validazione in `web/fib.js` (puro, testabile in Node), disegno e interazione in `web/chart.js` (sezione «FIBONACCI RETRACEMENT»), pulsante e barra in `web/pages1.js` (pagina LIVE). **Solo frontend**: nessuna API, nessun dato del motore. È **indipendente dagli indicatori automatici** di DAVICASH: non li legge, non li modifica e non influenza i segnali.

## Uso
1. Premi **Fib**: modalità disegno («Fib: 1° punto»).
2. Tocca/clicca il **primo punto** sul grafico, poi il **secondo**. In alternativa **trascina** da un punto all'altro. Durante la scelta del secondo punto c'è un'anteprima.
3. Il Fibonacci è disegnato e **selezionato**: cerchi agli ancoraggi (1 = primo punto, 0 = secondo).

**Livelli:** 0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618. Ognuno ha linea orizzontale, percentuale, prezzo e un colore (0 e 1 pieni, gli altri tratteggiati). Convenzione dei grafici professionali: **0 = secondo punto, 1 = primo punto**, `prezzo = P2 − (P2 − P1) × r`; 1.272 e 1.618 sono estensioni oltre il primo punto. Valgono sia per movimenti rialzisti sia ribassisti.

## Interazione
| Azione | Come |
|---|---|
| Selezionare | tocco/click sullo strumento |
| **Spostare** | trascina il corpo (la forma resta identica) |
| **Modificare un punto** (allunga/restringe, in tempo e in prezzo) | trascina il cerchio 1 o 0 |
| Più strumenti | senza selezione «Fib» ne avvia un altro (massimo 20) |
| Deselezionare / disattivare | «Fib» con uno strumento selezionato, «Deseleziona», o tocco fuori; **Esc** |
| **Eliminare** | «Elimina» (selezionato), «Elimina tutti», tasto **Canc**; **Esc** annulla un disegno in corso |

Quando uno strumento è selezionato o si sta disegnando, il grafico non scorre sotto il dito (`touch-action: none`); altrimenti la pagina scorre normalmente.

## Persistenza e limiti
- Gli strumenti sono salvati nel **browser** (`localStorage`, chiave `dc_fibs`) come punti (tempo, prezzo): restano al ricaricamento, al cambio di timeframe e con i nuovi dati. Non si sincronizzano fra dispositivi. Dati corrotti o manomessi sono scartati (`sanitize`); senza storage disponibile lo strumento funziona per la visita.
- I punti sono vincolati alla **finestra visibile** (150 candele). Se i dati nuovi spingono un punto fuori a sinistra, il cerchio diventa vuoto ma lo strumento resta e si può riportare dentro.
- La scala del grafico include i **due ancoraggi** (restano sempre visibili); i livelli di estensione fuori scala sono tagliati. Durante il disegno/trascinamento la scala è bloccata per non muoversi sotto il dito.

## Test
`web/test/fib.test.js` (7, `cd web && node --test`): livelli, formula rialzista/ribassista, percentuali, validazione dati. `e2e/fib.e2e.js` (34 controlli su telefono, mouse e tocco): disegno a due punti, anteprima, 9 livelli con **colore verificato sui pixel del canvas**, prezzi con formula indipendente, spostamento, modifica di ciascun ancoraggio, persistenza, più strumenti, eliminazione (pulsanti, Canc, Esc), indipendenza da indicatori/sessioni, grafico identico dopo l'eliminazione, dati salvati corrotti.
