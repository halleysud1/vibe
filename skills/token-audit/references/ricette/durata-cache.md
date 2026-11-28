# Ricetta: durata della cache (lista di controllo A5)

**Sintomo nei dati.** AUD-CACHE-04 «TTL 1h non necessario» su molte sessioni; `metriche.quota_cache_1h`
vicina a 1. Le scritture in cache a 1 ora costano 2 volte l'ingresso, quelle a 5 minuti 1,25.

**Conto di conferma, prima di toccare il codice.** Sulle trascrizioni del periodo: quante sessioni hanno una
pausa tra due richieste oltre 5 minuti, e di che tipo sono (chat con una persona, lavori programmati,
sessioni di servizio di un solo giro). L'ora serve solo a una conversazione che aspetta un messaggio tra 5 e
60 minuti. Se quasi tutte le sessioni hanno pause in quella fascia, la correzione non si fa.

**Dove cercare.** `CLAUDE_CODE_PROMPT_CACHE_TTL`, `promptCacheTtl`, `ENABLE_PROMPT_CACHING_1H`,
`prompt_cache_ttl`, `"ttl": "1h"`; e tutti i punti dove l'agente apre una sessione (`ClaudeAgentOptions`,
`query(`, `ClaudeSDKClient(`): anche quelli che non impostano niente.

**La trappola.** Senza la variabile il CLI con un abbonamento sceglie da sé 1 ora (5 minuti con chiave API,
Bedrock, Vertex, Foundry). Togliere l'impostazione non cambia niente: il valore breve va passato in modo
esplicito. I valori ammessi sono solo `5m` e `1h`.

**La modifica.**
- *Agent SDK*: passare `CLAUDE_CODE_PROMPT_CACHE_TTL=5m` in `env` alle sessioni che girano di fila (lavori
  programmati, triage, riassunti, modelli piccoli, sotto-agenti lanciati come sessioni); lasciare `1h` alle
  chat. Meglio una voce di configurazione separata per i due casi.
- *Cartella di Claude Code*: `promptCacheTtl` in `.claude/settings.json` del progetto, o la variabile nel
  blocco `env`. Per sotto-agenti e richieste di servizio la chiave è `subagentPromptCacheTtl` (già 5 minuti
  se non impostata).
- *Ciclo proprio sull'API Anthropic*: il `ttl` dei blocchi `cache_control`.

**Test da aggiungere.** Una sessione di lavoro programmato riceve `5m`, una chat riceve `1h`, il valore si
cambia da configurazione. Attenzione ai test vecchi che confrontano l'ambiente della sessione con un valore
esatto: vanno aggiornati.

**Verifica dell'effetto.** Metrica `quota_cache_1h`, verso `giu`. Valore atteso: la quota dei token scritti
dalle sole chat sul totale (se non si sa, 0.3).

**Quando non applicarla.** Conversazioni con pause frequenti tra 5 e 60 minuti; agenti a consumo con chiave
API, dove 5 minuti è già il valore predefinito.

**Caso reale.** Agente personale generico, commit `cbb79a3` (24/11/2026): 125 sessioni su 129 senza pause
oltre 5 minuti, tutte a 1 ora; quattro sessioni di servizio avevano lo stesso difetto e il report non le
citava.
