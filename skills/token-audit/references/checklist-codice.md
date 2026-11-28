# Lista di controllo: il codice di un agente che spreca token

Per ogni voce: il **sintomo nei dati** (regola o campo del riepilogo), **dove guardare** nel codice e
**la correzione**. Le voci vengono da difetti trovati davvero (revisione di Rob, 23/11/2026). Un agente
può essere: un'app sull'Agent SDK (opzioni passate al CLI), un ciclo proprio sulle API (OpenAI, DeepSeek,
Anthropic, Agno e simili), oppure una cartella di lavoro di Claude Code (il "codice" sono CLAUDE.md,
skill, `.claude/settings*.json`, hook, `.mcp.json`).

## A. Prefisso della cache (istruzioni e strumenti)

**A1. Contenuto che cambia nelle istruzioni.** Sintomo: AUD-CACHE-02 con causa «prefisso» o
sconosciuta, a distanza ravvicinata; con la cache automatica, crolli della lettura in cache senza pausa.
Cercare: `datetime`, `now(`, `strftime`, `today`, uuid, contatori, stato git, elenchi ricalcolati (skill,
file, chat aperte) dentro la costruzione del system prompt (`system_prompt`, `instructions`,
`append_system_prompt`, `prompt_sistema`). Correzione: istruzioni fisse per tutta la conversazione; il
variabile va in coda al messaggio dell'utente (una «riga di contesto»); gli elenchi che crescono si
fissano all'inizio della conversazione e le novità si comunicano nei messaggi.

**A2. Strumenti che cambiano a metà.** Sintomo: AUD-CACHE-02 con causa `shapeHash`/tool, o
AUD-CTX-04. Cercare: elenco degli strumenti costruito a ogni richiesta, ordine non stabile (set, dict da
fonti diverse), server MCP aggiunti dopo l'avvio, `allowed_tools` che cambia. Correzione: elenco e ordine
fissi per tutta la conversazione; ordinare per nome.

**A3. Troppi strumenti caricati all'avvio.** Sintomo: AUD-CTX-04, prefisso grande anche nella prima
richiesta. Cercare: `ENABLE_TOOL_SEARCH=false`, server MCP non usati in `mcp_servers`/`.mcp.json`,
strumenti nativi tutti attivi quando servono pochi. Correzione: caricamento differito (ToolSearch,
`defer_loading`) per gli strumenti rari; togliere i server non usati. È un compromesso: senza ricerca
degli strumenti non si paga il giro di ricerca, ma si paga il prefisso a ogni avvio e ripresa.

**A5. TTL della cache forzato a 1 ora.** Sintomo: AUD-CACHE-04 «TTL 1h non necessario» su molte
sessioni senza pause oltre 5 minuti. Cercare: `CLAUDE_CODE_PROMPT_CACHE_TTL`, `ENABLE_PROMPT_CACHING_1H`,
`"ttl": "1h"`, `prompt_cache_ttl`. Correzione: 1 ora solo per le conversazioni con pause tra 5 e 60
minuti (chat interattive); 5 minuti per lavori programmati e sessioni usa-e-getta. Un agente può lanciare
le sessioni di un altro (es. un bot che apre sessioni in un'altra cartella): la causa può stare lì.

**A4. Istruzioni estranee caricate.** Sintomo: AUD-CTX-01, prefisso grande. Cercare: nell'Agent SDK
`setting_sources` (se include `project`/`user` carica i CLAUDE.md e le impostazioni del PC);
`strict_mcp_config`. Nota: il parser elenca i CLAUDE.md trovati sul disco risalendo dalla cartella di
lavoro; se l'agente usa `setting_sources=[]` o passa `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` nell'ambiente non
li carica, e AUD-CTX-01 è un falso positivo.

## B. Storia della conversazione

**B1. Modifiche ai messaggi vecchi.** Sintomo (cache automatica): rotture «prefisso cambiato» ripetute
nelle richieste lunghe, dopo un accorciamento. Cercare: funzioni che accorciano, tolgono immagini o
sostituiscono risultati dei tool nei messaggi già inviati (`truncate`, `accorcia`, `messages[i] =`,
rimozione di immagini dai messaggi precedenti). Correzione: modificare la storia raramente e in blocchi
grandi, con isteresi (quando si passa il tetto, scendere ben sotto in una volta sola); non toccare mai i
messaggi recenti uno per uno.

**B2. Storia ricaricata in forma diversa.** Sintomo: prima chiamata di ogni richiesta senza cache, in
agenti che ricreano l'agente a ogni richiesta. Cercare: storia salvata senza immagini o con campi diversi
da quelli inviati (`store_media=False`, serializzazione che cambia il testo). Correzione: ricaricare la
storia identica a come è stata inviata, oppure togliere gli stessi elementi già prima.

## C. Dimensione della conversazione

**C1. Nessuna compattazione, o troppo tardi.** Sintomo: AUD-CTX-02, `contesto.compattazioni` = 0,
picco mediano sopra 100K. Cercare: soglia di compattazione (in percentuale della finestra: su finestre da
1M è troppo tardi), `CLAUDE_CODE_AUTO_COMPACT_WINDOW` nell'ambiente dell'Agent SDK, `autoCompactWindow`
nelle impostazioni. Correzione: compattare intorno a 150-200K token (Agent SDK:
`CLAUDE_CODE_AUTO_COMPACT_WINDOW=200k`); nei cicli propri, soglia in token e non solo in percentuale. Nota: se l'agente ruota da sé la conversazione (riassunto e
sessione nuova, «rollover») il parser non la conta tra le compattazioni: cercarla nel codice prima di
concludere che manca, e controllare quando può essere rimandata (turni lunghi, lavori in sottofondo).

**C2. Riprese dopo pause lunghe con contesto grande.** Sintomo: AUD-CACHE-04 (riprese oltre 1 h),
`contesto.riprese_oltre_1h.costo_usd`. Cercare: `resume=` / `continue_conversation` sempre attivo,
sessioni riprese per id senza guardare da quanto tempo. Correzione: dopo una pausa oltre la durata della
cache e con contesto grande, aprire una conversazione nuova con un passaggio di consegne (ultime richieste
e risposte, file di stato) invece di riprendere.

**C3. Una conversazione per troppi compiti.** Sintomo: AUD-CTX-02 con task misti, sessioni lunghissime.
Cercare: una sola sessione per utente o canale che non si chiude mai. Correzione: sessione nuova per
compito o per giorno, con lo stato importante salvato fuori dalla conversazione.

## D. Modello e ragionamento

**D1. Cambi di modello o effort dentro una conversazione.** Sintomo: AUD-CACHE-03. Cercare: modello
scelto a ogni richiesta sulla stessa conversazione, `set_model`, effort variabile. Correzione: modello ed
effort fissi per conversazione; per un lavoro diverso, una conversazione o un sotto-agente a parte.

**D2. Sempre il modello più caro.** Sintomo: `modelli` quasi tutto sul modello frontier, anche per
richieste brevi. Non è uno spreco di cache e il parser non lo misura: segnalarlo come osservazione, con
le regole di scelta che si leggono nel codice (router, livelli, effort predefinito).

## E. Strumenti e sotto-agenti

**E1. Risultati degli strumenti senza tetto.** Sintomo: AUD-TOOL-03, `tool` con molti token di
risultati. Cercare: strumenti che restituiscono pagine, file o output di comandi interi. Correzione: tetto
in caratteri, riassunto o paginazione nello strumento; prima il testo, poi le immagini.

**E2. Letture cieche.** Sintomo: AUD-TOOL-02. Cercare: istruzioni dell'agente che dicono di leggere
file interi; strumenti di lettura senza offset/limit. Correzione: cercare prima, leggere a pezzi.

**E3. Sotto-agenti fuori pareggio.** Sintomo: AUD-SUB-01. Cercare: sotto-agenti lanciati per compiti
piccoli, o con tutto il contesto passato. Correzione: sotto-agenti solo per esplorazioni grandi, con un
modello economico e il solo contesto necessario.

## F. Cartella di lavoro di Claude Code (es. Zefiro)

Cercare: CLAUDE.md lungo o con procedure che starebbero meglio in una skill (AUD-CTX-01); descrizioni
delle skill lunghe (stanno sempre nel contesto); server MCP abilitati e non usati (AUD-CTX-04); hook che
stampano molto output; istruzioni che chiedono di rileggere file interi a ogni sessione.
