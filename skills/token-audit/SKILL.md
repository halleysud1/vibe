---
name: token-audit
description: "Audit approfondito dei token di un agente: una sessione di Claude Code o dell'Agent SDK, un agente Agno (agentify), o il controllo periodico di un agente. Costo, cache, contesto, tool che sprecano e correzioni in ordine di risparmio fino al file e alla riga. Per un riepilogo veloce della sessione in corso basta la skill nativa explain-usage."
---

# /token-audit — audit dei token di una sessione o di un agente

Due passi, sempre in quest'ordine:

1. **Parser** (`scripts/audit_parser.py`, solo libreria standard, Python ≥ 3.11): legge la trascrizione
   JSONL di Claude Code (o una sorgente esterna: vedi «Sorgenti esterne») in streaming, deduplica le richieste API, calcola token e costi con i listini di
   `config/soglie.toml`, trova le anomalie candidate e scrive un `metrics.json` compatto (≤ ~10K token
   anche per sessioni da centinaia di MB).
2. **Revisore** (sub-agente con `prompts/auditor_system.md`): conferma o scarta le anomalie, assegna la
   severita', ordina le azioni per risparmio e compila il report.

**Non leggere mai la trascrizione grezza nel contesto principale**: puo' pesare centinaia di MB. Tutto
quello che serve sta in `metrics.json`. E non ricalcolare i numeri del parser.

## Quando usarla

- "Quanto e' costata questa/l'ultima sessione?", "perche' consumo cosi' tanta quota?"
- "Dove spreco token?", "fammi un audit della sessione X", "la cache funziona?"
- Prima di ottimizzare CLAUDE.md, MCP o abitudini di lavoro, per avere numeri invece di impressioni

## Quando non usarla

- "Quanto ho consumato finora in questa sessione?", un grafico veloce dei consumi → skill nativa
  `explain-usage`: costa meno e non serve un parser
- Costi di un'applicazione propria sull'API Anthropic che non salva le sessioni in un formato letto qui: fuori ambito per ora.
  Un'app sull'Agent SDK invece scrive le stesse trascrizioni di Claude Code e si analizza come una sessione normale
- Sessioni Cursor o LangGraph: non supportate
- Domande sul consumo dell'intero account: la skill analizza una sessione, o un agente dell'elenco

## Procedura

Comando base (su Windows `python` puo' chiamarsi `py`):

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/token-audit/scripts/audit_parser.py" <opzioni>
```

### 1. Scegli la sessione

- L'utente indica un id o un percorso `.jsonl` → `--session <id-o-percorso>`.
- Altrimenti elenca le sessioni del progetto corrente e proponi l'ultima conclusa:

  ```bash
  python ".../audit_parser.py" --list --project "<cartella del progetto>" --limit 8
  ```

  Il progetto include le cartelle di worktree e le sottocartelle (`<progetto>-workspace`, ...), che
  Claude Code salva separatamente. La sessione marcata `[in corso?]` e' probabilmente questa: non
  analizzarla, e' incompleta. Con `--latest` il parser la salta da solo.

#### Sorgenti esterne (agenti che non scrivono trascrizioni di Claude Code)

Ogni sorgente ha un lettore in `scripts/sorgente_<nome>.py` che porta i suoi dati nella stessa forma del
`metrics.json`: il revisore legge sempre lo stesso file. Valgono le regole su cache e contesto; per tool e
sub-agenti contano i campi che il lettore riesce a ricavare. Per una sorgente nuova si scrive un lettore
nuovo sul modello di questi due.

**Agente Agno / AgentOS** (per esempio un agente scaffoldato con `agentify`): la sorgente e' il database
SQLite delle sessioni, di default `data/agent_memory.db` nella cartella dell'agente. Aggiungi
`--agno "<database>"` a tutti i comandi.

```bash
python ".../audit_parser.py" --agno "<cartella dell'agente>/data/agent_memory.db" --list --limit 8
python ".../audit_parser.py" --agno "<database>" --session <session_id> --out "<...>.json"
```

- Ogni membro del team e' un thread `membro:<agente>`; la storia rimandata al modello (`from_history`)
  non conta come chiamata nuova.
- I modelli non Claude (DeepSeek, GPT, Gemini, GLM, ...) hanno cache automatica; il costo si calcola solo
  per i modelli che hanno un listino in `config/soglie.toml`: gli altri sono elencati nelle limitazioni.
- Solo SQLite. Per un agente su Postgres serve una copia della tabella `agno_sessions` in SQLite.

**Rob** (robotic operated browser, con modelli non Claude): la sorgente e' il logbook di Rob.
Aggiungi `--rob "<cartella di Rob>"` a tutti i comandi.

```bash
python ".../audit_parser.py" --rob "<cartella di Rob>" --list --limit 8
python ".../audit_parser.py" --rob "<cartella di Rob>" --session <giorno/nome del logbook> --out "<...>.json"
```

- Un logbook e' un'esecuzione di Rob; l'elenco dice per ciascuno quante chiamate dettagliate e quante
  richieste a modelli non Claude e Claude contiene. Con `--latest` il parser salta quello di un Rob aperto.
- Servono le righe `chiamata_modello`, che Rob scrive dal 23/11/2026. Nei logbook precedenti ci sono solo i
  totali per richiesta: il report li mostra senza anomalie.
- Le chat di Rob sul motore Claude hanno la trascrizione in `~/.claude/projects` (l'Agent SDK scrive lo
  stesso formato di Claude Code): il metrics.json le elenca in `sessioni_claude` e si analizzano senza
  `--rob`, con `--session <sessione_cc>`.
- Le conversazioni di Rob sono cifrate e il parser non le legge: valgono solo le regole su cache e
  contesto, e i prezzi sono quelli del listino di Rob.

### 2. Lancia il parser

```bash
python ".../audit_parser.py" --session <id> --out "<cartella temporanea>/token-audit-<id8>.json"
```

Usa la cartella scratchpad della sessione se esiste, altrimenti la cartella temporanea di sistema.
Aggiungi `--no-extracts` se l'utente lavora su materiale riservato o lo chiede: il revisore non ricevera'
alcun frammento di testo della sessione (solo numeri), e il giudizio su AUD-SUB-02 e sui task misti
sara' piu' povero.

Il parser stampa su stderr dimensione e tempo. Se esce con errore, riporta il messaggio all'utente e fermati.

### 3. Fai scrivere il report al revisore

Lancia un sub-agente (`general-purpose`, modello `sonnet`) con un prompt come questo, sostituendo i percorsi:

> Leggi per intero `${CLAUDE_PLUGIN_ROOT}/skills/token-audit/prompts/auditor_system.md` e seguilo come
> tuo system prompt. L'input e' `<percorso metrics.json>`. Leggi solo questi due file: non aprire
> trascrizioni ne' altri file citati nel JSON. Restituisci come risposta il report completo, in
> markdown, nel formato del template, senza testo prima o dopo.

Il sub-agente restituisce il report come testo (in molti ambienti i sub-agenti non possono scrivere
file). Salvalo tu in `~/.claude/token-audit/reports/<AAAA-MM-GG>-<id8>.md` (crea la cartella se
manca): tenerli li' permette in futuro di confrontare le sessioni nel tempo.

### 4. Consegna

Leggi il report e rispondi all'utente con:
- costo (o consumo equivalente) e verdetto;
- le prime 3 azioni consigliate, con il risparmio stimato;
- il link al report completo.

Se il report contiene un numero che non compare in `metrics.json`, segnalalo invece di correggerlo a mano.

## Controllo di un agente

Quando l'utente chiede se un agente è ottimizzato, un controllo di un agente o dei suoi agenti, o quando lo
lancia l'attività settimanale. Unisce tutte le sessioni di un periodo, il codice dell'agente e il confronto
col controllo precedente.

**Elenco degli agenti**: `~/.claude/token-audit/agenti.toml`. Se manca o l'agente non c'è, chiedi
all'utente cartella dell'agente, cartelle delle sessioni dell'agente *al lavoro* (non quelle in cui lo si
sviluppa) e file del motore, poi aggiungilo:

```toml
[impostazioni]
cartella_report = "<cartella dei report>"   # default ~/.claude/token-audit/reports
giorni = 7

[agenti.<Nome>]
cartella = "<cartella dell'agente>"
sessioni = ["<cartella in ~/.claude/projects, anche con *>"]
agno = ""                        # database delle sessioni di un agente Agno (relativo alla cartella), es. "data/agent_memory.db"
rob = false                      # true: anche il logbook di Rob (modelli non Claude)
codice = ["<file del motore>", "..."]
note = "<cosa sapere per leggere i dati>"
```

### 1. Riepilogo del periodo

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/token-audit/scripts/controllo_agente.py" --elenco
python "${CLAUDE_PLUGIN_ROOT}/skills/token-audit/scripts/controllo_agente.py" --agente "<Nome>" --out "<scratchpad>/riepilogo-<Nome>.json"
python "${CLAUDE_PLUGIN_ROOT}/skills/token-audit/scripts/controllo_agente.py" --tutti --out-dir "<scratchpad>"
```

Lo script stampa una riga per agente (costo, costo per prompt, hit rate, spreco stimato, avviso) e salva lo
storico in `~/.claude/token-audit/storico/<agente>/`. `--giorni N` cambia il periodo.

### 2. Revisione dei dati e del codice

Per ogni agente da rivedere lancia un sub-agente (`general-purpose`, modello `sonnet`), in parallelo:

> Leggi per intero `${CLAUDE_PLUGIN_ROOT}/skills/token-audit/prompts/checkup_system.md` e seguilo come tuo
> system prompt; leggi anche `${CLAUDE_PLUGIN_ROOT}/skills/token-audit/references/checklist-codice.md`.
> L'input è `<riepilogo.json>`; la cartella dell'agente è `<cartella>`: leggi e cerca solo lì dentro.
> Non modificare file. Restituisci il report completo in markdown, nel formato del template, senza testo
> prima o dopo.

Salva ogni report in `<cartella_report>/<AAAA-MM-GG>-<Nome>.md`.

### 3. Consegna

Per ogni agente: verdetto, variazione rispetto al controllo precedente e le prime 3 correzioni con
risparmio e certezza, più il link al report. **Le correzioni non si applicano da sole**: si fanno solo
dopo il sì dell'utente, come una modifica normale al codice dell'agente (con test).

### Controllo settimanale

Un'attività pianificata dell'app Claude, in locale (i dati stanno sul PC), lancia `--tutti` e rivede solo
gli agenti con `avviso: si`. Per crearla: `create_scheduled_task` con un prompt autosufficiente che dica i
percorsi degli script e del prompt, la cartella dei report e di non applicare correzioni.

## Correzione di un agente

Quando l'utente approva una correzione di un report («applica la correzione 1 del report di Rob»), la
rifiuta, dice di aver riavviato un agente o chiede com'è andata una correzione. Specifica: §13.

**Regole fisse**
- Serve il sì dell'utente per ogni correzione. Il controllo settimanale non corregge mai.
- **Mai nella cartella viva dell'agente**: si lavora in un worktree su un ramo dedicato. Nella cartella viva
  sono ammessi solo comandi git di lettura (`status`, `log`, `diff`, `show`) e `git worktree add`.
  Vietati lì: `stash`, `checkout`, `switch`, `reset`, `restore`, `clean`.
- Non riavviare l'agente, non fare push, non fondere nel ramo vivo senza una richiesta esplicita. Non
  leggere né toccare segreti.
- Una correzione, un commit, con il suo test. Niente modifiche di passaggio.

**Registro**: `~/.claude/token-audit/correzioni/<agente>.json`, scritto solo con lo script:

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/token-audit/scripts/correzioni.py" elenco [--agente "<Nome>"]
python "${CLAUDE_PLUGIN_ROOT}/skills/token-audit/scripts/correzioni.py" aggiungi --agente "<Nome>" --titolo "<cosa>" \
    --origine "<report, riga>" --regole "AUD-..." --ricetta "<nome>" --metrica "<metrica>" --prima <v> --atteso <v> \
    --risparmio-usd <dal report> --costo-per-prompt-prima <v>
python "${CLAUDE_PLUGIN_ROOT}/skills/token-audit/scripts/correzioni.py" stato --agente "<Nome>" --id <id> --stato applicata --commit <sha> --ramo <ramo> --file "a.py,b.py"
python "${CLAUDE_PLUGIN_ROOT}/skills/token-audit/scripts/correzioni.py" stato --agente "<Nome>" --id <id> --stato attiva [--attiva-dal <ISO>]
```

Le metriche e i loro valori di adesso stanno nel campo `metriche` del riepilogo (`controllo_agente.py`):
`quota_cache_1h`, `picco_mediano`, `riprese_oltre_1h_per_prompt_usd`, `cache_hit_rate` (l'unica che migliora
salendo: `--verso su`), `costo_per_prompt_usd`, `spreco_per_prompt_usd:<regola>`,
`token_risultati_per_chiamata:<strumento>`.

### Procedura

1. **Conferma la causa sui dati**: quante sessioni hanno il sintomo, di che tipo, quanto vale. Un conto,
   non una lettura del report. Se i dati non lo confermano, fermati e dillo.
2. **Leggi la ricetta** in `references/ricette/` se c'è (`durata-cache`, `compattazione`,
   `ripresa-dopo-pausa`), e **controlla la manopola** sulla versione del programma che l'agente usa: valori
   ammessi e valore predefinito.
3. **Leggi le regole del progetto dell'agente** (`CLAUDE.md`, protocolli di modifica, documenti da aggiornare).
4. **Cerca gli altri punti** del codice con lo stesso difetto.
5. **Registra** la correzione (`aggiungi`, stato `approvata`) con metrica, valore di prima e valore atteso.
6. **Copia di lavoro**: dalla cartella dell'agente `git worktree add "<fuori dalla cartella>" -b token-audit/<id>`.
   Lancia lì i test, con l'ambiente Python dell'agente. Se non è un repo git: copia di sicurezza dei file.
7. **Modifica minima e test nuovo.** Un test vecchio che confrontava il valore di prima si aggiorna e si
   dichiara. Un difetto di lint già presente non si tocca.
8. **Tutti i test dell'agente.** Senza test verdi niente commit. Se l'agente non ha test, consegna il diff
   come proposta.
9. **Commit sul ramo**, con i documenti che le regole dell'agente chiedono. Poi `stato applicata`.
10. **Consegna**: diff, esito dei test, e cosa resta all'utente: fondere il ramo nel ramo vivo e riavviare.
    Se il ramo vivo ha modifiche non committate negli stessi file, dillo e non tentare la fusione.

Quando l'utente dice di aver riavviato l'agente: `stato attiva`. Da lì ogni controllo misura la metrica
sulle sole sessioni cominciate dopo, e scrive l'esito: `confermata`, `parziale`, `inefficace`, `peggiorata`
(o «dati insufficienti»: riprova al controllo dopo). Con `inefficace` o `peggiorata` proponi di tornare
indietro (`git revert` del commit), sempre su approvazione. Per misurare a mano:

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/token-audit/scripts/controllo_agente.py" --agente "<Nome>" --dal <AAAA-MM-GG>
```

Una proposta che l'utente non vuole (una scelta sua, come il modello) si registra con `aggiungi --stato
rifiutata --motivo "..."`: il revisore non la ripropone.

## Note

- **Costi.** Con abbonamento i dollari indicano quota consumata, non spesa. Il parser confronta il suo
  calcolo con quello registrato da Claude Code (`controllo_costo`); il confronto non vale quando l'app
  desktop ha servito piu' sessioni nello stesso processo, e il parser lo dichiara.
- **Listini e soglie** stanno solo in `config/soglie.toml`, ognuno con natura (`ufficiale`,
  `community`, `da_verificare`) e fonte. Per aggiornare un prezzo si modifica quel file, non il codice.
- **Versioni di Claude Code.** Le versioni recenti registrano piu' dettagli (forma del prefisso, TTL
  richiesto): con quelle vecchie alcune cause restano "sconosciute" e il parser lo scrive in `limitazioni`.
