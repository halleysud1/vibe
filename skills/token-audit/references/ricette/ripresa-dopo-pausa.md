# Ricetta: ripresa dopo una pausa lunga (lista di controllo C2)

**Sintomo nei dati.** AUD-CACHE-04 «riprese dopo pause oltre 1 h»; `contesto.riprese_oltre_1h.costo_usd`
alto. Dopo un'ora la cache è scaduta: riprendere la vecchia conversazione la fa riscrivere tutta a prezzo
pieno, anche se il nuovo messaggio non c'entra con quello di prima.

**Conto di conferma.** Quante riprese oltre 1 ora, con che contesto, e quanto costano (il riepilogo lo dà).
Se il contesto alla ripresa è piccolo (sotto ~60K) il costo è basso e la correzione non serve.

**Dove cercare.** `resume=`, `continue_conversation`, l'archivio che lega una chat alla sessione del motore,
il punto in cui il motore decide se riprendere. Serve sapere quando è arrivata l'ultima richiesta e quanto
era grande il contesto: se l'agente non li salva, vanno aggiunti.

**La modifica.** Alla nuova richiesta, se la pausa supera la durata della cache **e** l'ultimo contesto
supera una soglia: non riprendere. Aprire una conversazione nuova con un passaggio di consegne breve
(ultimi scambi, file di stato, promemoria) e dimenticare l'id della vecchia sessione. Due voci di
configurazione: minuti di pausa e token di contesto. Non farlo mentre ci sono lavori in corso nella vecchia
conversazione.

**Attenzione.** Il passaggio di consegne deve restare piccolo e non contenere dati che l'agente protegge
(conversazioni cifrate, segreti). L'utente va avvisato con una riga, perché la conversazione «dimentica» i
dettagli più vecchi.

**Test da aggiungere.** Pausa breve: riprende. Pausa lunga con contesto piccolo: riprende. Pausa lunga con
contesto grande: sessione nuova con le consegne, id vecchio dimenticato. Lavoro in corso: non riparte.

**Verifica dell'effetto.** Metrica `riprese_oltre_1h_per_prompt_usd`, verso `giu`, atteso vicino a 0.

**Quando non applicarla.** Agenti in cui la continuità della conversazione vale più del costo (un lavoro
lungo ripreso il giorno dopo): lì meglio un comando esplicito per ricominciare, e la scelta è dell'utente.

**Casi reali.** Rob, commit `bf647a3` (23/11/2026): `ripresa_dopo_min: 60`, `ripresa_contesto_max: 60000`.
L'Agente personale generico lo faceva già (`fresh_after_idle_min: 60`): riprese oltre 1 ora a zero.
