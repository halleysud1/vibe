# Ricetta: compattazione del contesto (lista di controllo C1)

**Sintomo nei dati.** AUD-CTX-02 con molte richieste oltre soglia; `contesto.compattazioni` = 0 o poche;
`metriche.picco_mediano` sopra 100K. Su modelli con finestra da 1M la compattazione automatica parte troppo
tardi: ogni richiesta rilegge centinaia di migliaia di token.

**Conto di conferma.** Quante sessioni superano 150K e per quante richieste ci restano. Se l'agente ruota
da sé la conversazione (riassunto e sessione nuova), il parser non la conta tra le compattazioni: cercarla
nel codice prima di concludere che manca, e guardare quando viene rimandata (turni lunghi, lavori in
sottofondo).

**Dove cercare.** `CLAUDE_CODE_AUTO_COMPACT_WINDOW`, `autoCompactWindow`, `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`,
soglie di riassunto o di rotazione nel codice dell'agente, e l'`env` passato alle sessioni.

**La modifica.**
- *Agent SDK*: `CLAUDE_CODE_AUTO_COMPACT_WINDOW=200k` in `env`. Il valore minimo è 100000; il suffisso `k`
  vale dalle versioni recenti del CLI, altrimenti il numero intero. Renderlo una voce di configurazione,
  con un controllo del formato.
- *Cartella di Claude Code*: `autoCompactWindow` in `.claude/settings.json` (anche per modello, dentro
  `modelSettings`).
- *Ciclo proprio*: soglia in token, non solo in percentuale della finestra; quando si supera, scendere ben
  sotto in una volta sola, per non riscrivere la cache a ogni richiesta.

**Controllo della manopola.** Verificare sulla versione del CLI che l'agente usa davvero (l'Agent SDK può
averne una sua) che la variabile esista e quali valori accetta.

**Test da aggiungere.** Il valore arriva nell'ambiente della sessione; un valore non valido in
configurazione torna a quello predefinito.

**Verifica dell'effetto.** Metrica `picco_mediano`, verso `giu`, atteso sotto la soglia scelta. In più
`spreco_per_prompt_usd:AUD-CTX-02`. Dopo la correzione le compattazioni devono comparire nel riepilogo.

**Quando non applicarla.** Sessioni corte che non arrivano mai alla soglia; compiti che hanno davvero
bisogno di tutto il contesto insieme (analisi di un documento intero): lì una compattazione fa perdere
qualità, e la decisione è dell'utente.

**Caso reale.** Rob, commit `bf647a3` (23/11/2026): `finestra_compattazione: 200k` nel motore Claude.
