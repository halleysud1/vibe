# Vibecoding — SDD toolkit per Claude Code

> Versione corrente: **5.7.0** — vedi [CHANGELOG](CHANGELOG.md) e [Releases](https://github.com/halleysud1/vibe/releases).

## A cosa serve

Un modello forte scrive buon codice. Quello che continua a non fare da solo è
**tenere insieme un progetto nel tempo**: chiedere il dominio prima di
costruirci sopra, mettere ogni informazione nella sede dove verrà riletta,
migrare invece di affiancare, e lasciare la documentazione allineata al codice
quando la sessione finisce.

Vibecoding è un plugin di **skill** che codifica quel metodo e lo rende
disponibile in qualunque progetto Claude Code. Non è un sistema multi-agente:
gli agenti sono quelli nativi — qui vivono il metodo, i protocolli e gli
scaffold.

## Perché è utile

| Problema ricorrente | Cosa fa il plugin |
|---|---|
| Si costruisce su assunzioni di dominio mai verificate | `/vibecoding:init` intervista su business e vincoli **prima** di scrivere codice |
| Le regole del progetto finiscono tutte in `CLAUDE.md`, che nessuno rilegge davvero | **Routing 3-vie**: ogni desideratum va in `CLAUDE.md`, `PROJECT_SPEC.md` o in una SKILL che si attiva da sola quando serve |
| Gli esempi dell'utente diventano valori hardcoded | Regola **anti-overfit**: l'esempio diventa un default configurabile, l'intenzione diventa il requisito |
| Si aggiunge la feature nuova e la vecchia resta viva accanto | `change-request`: impact analysis, spec prima del codice, migrazione esplicita, **niente parallel flows** |
| A fine lavoro test verdi e documentazione stale | **Fase 5 — close the loop**: spec, ADR, snapshot e journal aggiornati nella stessa change |
| Serve un agente che giri dove Claude Code non c'è, anche sempre attivo | `agentify`: scaffolda un agente standalone con ruoli multi-modello, tool-guard e autonomy gates; se parla con persone nel tempo, una coda di eventi con un solo worker, promemoria, memoria per utente e approvazioni in chat |
| La lavorazione va consegnata a chi non usa Claude Code | `guify`: la distribuisci come **interfaccia grafica** — console di controllo, dashboard, form, chat — invece che come cartella con le skill |
| Una ricerca va consegnata a un terzo che deve poterla verificare riga per riga | `deep-research`: funnel ricorsivo, ogni claim arbitrato sulla fonte primaria, sinottico auditabile |
| Una spec va consegnata come documento presentabile | `md-to-pdf`: Markdown → PDF impaginato |
| Le sessioni consumano tanta quota e non si sa perché, o non si sa se un agente è ottimizzato | `token-audit`: report su costo, cache e contesto di una sessione o di un agente in un periodo — Claude Code, Agent SDK o un agente agentify — con le correzioni del codice in ordine di risparmio |
| Un docente ha i materiali di un corso e vuole che le persone lo seguano da sole | `learnify`: legge la cartella dei contenuti, propone unità e obiettivi, chiede al docente solo ciò che la cartella non dice e costruisce un **corso con un tutor agente**, una unità provata prima di tutte le altre |

Il criterio che regge tutto: **specifica dove serve, libertà dove giova.**
L'utente è autoritativo sul dominio e sui vincoli; le decisioni tecniche restano
al modello.

---

## Cosa contiene

| Componente | Descrizione |
|---|---|
| **Skill `methodology`** | Filosofia 3 livelli (business / ecosistema / tecnico), regola anti-overfit, gestione del contesto |
| **Skill `skill-bootstrap`** | Intervista di inizio progetto: routing 3-vie delle desiderata in CLAUDE.md / PROJECT_SPEC / SKILL, scaffolding, chiusura |
| **Skill `change-request`** | Protocollo a 5 fasi per change non banali. Anti bias additivo, no parallel flows, propagazione della documentazione |
| **Skill `validation-strategies`** | Checklist di scenari di validazione per tipo di app (web, API, bot, CLI, pipeline, IoT); la meccanica è delegata ai tool nativi (skill `run`, browser integrato, `code-review`) |
| **Skill `agentify`** | Trasforma un progetto Claude Code in agente Agno standalone. Ruoli tool-empowered con harness completo: **coding-agent** (tool edit/shell/LSP derivati da [opencode](https://github.com/anomalyco/opencode) + verify loop sulla definition-of-done, checkpoint/rollback git, **scout** a contesto separato, repo map, eval su golden task), **high-level-ops** (run schedulate) — governati da tool-guard con autonomy gates L0-L5, gate anti-degrado, audit trail e propose-and-confirm sul diff, e con i comandi che non vedono le chiavi API. Per l'agente **sempre attivo**: coda di eventi con un solo worker (niente messaggi persi o doppi, più messaggi di seguito = una risposta), promemoria che l'agente si fissa, memoria per utente a file, approvazioni in chat che riprendono la conversazione |
| **Skill `guify`** | Distribuisce una lavorazione come **GUI collegata alla sessione o all'agente**. Gate multi-superficie: widget in-chat (`sendPrompt`), artifact con capabilities (per colleghi con account Claude), pannello accanto alla chat (mod), app standalone self-hosted — FastAPI sopra **Agent SDK** (con chiave API) o **AgentOS** (agentify) — con RBAC default-deny, form→prompt strutturati per i terzi, approvazioni sul diff reale, audit |
| **Skill `deep-research`** | Cicli di ricerca profonda **ricorsivi** con Google Deep Research come motore, per quando una sintesi singola non basta: inquadramento → chiusura dei dubbi → focalizzazione, controllo delle fonti dopo ogni round, arbitraggio sulla fonte primaria (mai a maggioranza fra LLM), sinottico con traccia della ricorsione. Include blueprint di state machine per il full-auto |
| **Skill `md-to-pdf`** | Impagina in PDF un Markdown che esiste già (Chromium ad alta fedeltà o pure-python), con tema e sintesi AI opzionale; i documenti nuovi da scrivere e condividere restano alle skill native |
| **Skill `token-audit`** | Audit a posteriori di una sessione Claude Code o Agent SDK, di un agente Agno/AgentOS (quelli scaffoldati da agentify, con qualunque modello) o di un'altra sorgente con il suo lettore: un parser deterministico calcola costo, cache hit rate, rotture di cache, contesto, sprechi di tool e sub-agenti; un sub-agente Sonnet conferma o scarta i candidati e scrive il report con le azioni in ordine di risparmio |
| **Skill `learnify`** | Trasforma la cartella di contenuti di un docente (documenti, slide, video, domande) in un **corso agentico**: la pagina mostra i contenuti e risponde subito, gli strumenti scelgono le domande, correggono e tengono il registro, il tutor interviene dove serve giudizio. Inventario della cartella con uno script, proposta di corso, schizzo approvato, una unità provata con il tutor vero, poi le altre. Ogni concetto ha subito 2-4 esercizi con riscontro sull'errore, indizio e soluzione nella pagina, e un ripasso sui concetti sbagliati. Si parte da un **modello** già provato: la pagina del corso senza i contenuti, gli strumenti, le istruzioni del tutor, il banco di prova e il programma che costruisce il pacchetto, così la finestra è la stessa in ogni corso. Le risposte del docente che valgono per tutti i suoi corsi stanno in un file suo, che la skill legge prima di fare domande. Regole L1–L17; riferimenti sul modello, sulla lingua per chi impara, sul banco di prova e sulle preferenze del docente |
| **Comando `/vibecoding:init`** | Entry point per bootstrappare un progetto: richiama `skill-bootstrap` |
| **Templates** | Scaffold pronti per "modulo software" e "cartella di lavorazione Claude" |

---

## Installazione

In `~/.claude/settings.json`:

```json
{
  "extraKnownMarketplaces": {
    "vibecoding-marketplace": {
      "source": { "source": "github", "repo": "halleysud1/vibe" }
    }
  },
  "enabledPlugins": {
    "vibecoding@vibecoding-marketplace": true
  }
}
```

Oppure:

```bash
claude plugin install vibecoding@vibecoding-marketplace
```

---

## Quick start

```
/vibecoding:init
```

Init ti guida attraverso:

1. **Detect** — cosa esiste già nel progetto
2. **Tipo di lavorazione** — modulo software vs cartella di lavorazione Claude
3. **Intervista** — domande di L1 (business) e L2 (vincoli) + regole operative ricorrenti
4. **Routing 3-vie** — classifica le desiderata in CLAUDE.md / PROJECT_SPEC / SKILL, con la tua approvazione
5. **Scaffolding** — scrive gli artefatti popolati e chiude con journal e memory

Output: progetto pronto, con i vincoli globali in CLAUDE.md, visione e requisiti
in PROJECT_SPEC, e skill dedicate per le regole operative ricorrenti.

---

## Il metodo in 1 minuto

### I 3 livelli

| Livello | Cosa è | Sede naturale |
|---|---|---|
| **L1 — Business** | Visione, utenti, requisiti funzionali | `PROJECT_SPEC.md` |
| **L2 — Ecosistema** | Vincoli ambiente, stack imposto, normative | `CLAUDE.md` |
| **L3 — Tecnico** | Framework, architettura, pattern | `docs/ARCHITECTURE.md` + ADR |

L'utente è autoritativo su L1+L2. Claude è autonomo su L3 — e il plugin non
prescrive nessuno stack di default: una tabella di framework scritta una volta
verrebbe applicata a progetti che non la giustificano.

### Anti-overfit

Gli esempi concreti dell'utente diventano **default configurabili**, non valori
hardcoded. Il test: *"se domani volesse cambiare questo valore, dovrebbe
modificare il codice?"* Se sì, stai overfittando.

### Routing 3-vie

Le **regole operative ricorrenti** (es. "ogni elemento core deve avere
un'attività futura") non vanno né in CLAUDE.md né in PROJECT_SPEC: vanno in
**SKILL.md** dedicate, dove Claude le attiva contestualmente via la
`description`. È il progressive disclosure applicato alle regole di progetto.

---

## Struttura del repo

```
vibe/
├── README.md
├── CHANGELOG.md
├── CONTRIBUTING.md
├── LICENSE
├── .claude-plugin/
│   └── plugin.json
├── commands/
│   └── init.md                      # /vibecoding:init (entry point sottile)
├── skills/
│   ├── methodology/SKILL.md
│   ├── skill-bootstrap/SKILL.md
│   ├── change-request/SKILL.md
│   ├── validation-strategies/SKILL.md
│   ├── agentify/
│   │   ├── SKILL.md
│   │   ├── OPENCODE_HARVEST.md      # provenance del tool layer (commit opencode pinnato)
│   │   ├── scripts/                 # discover.py (Fase 0: skill, MCP, OS, path sensibili)
│   │   └── templates/
│   │       ├── agno/                # main, ruoli (coding_agent, scout, high_level_ops),
│   │       │   │                    #   eval_coder + golden_tasks, start/stopagent.bat
│   │       │   ├── runtime/         # coda di eventi, worker unico, timer, approvazioni, memoria per utente
│   │       │   └── tools/           # guard, fs, shell, verify, gitops, repomap, lsp, tasklist, timers
│   │       ├── prompts/             # varianti system prompt del coding-agent
│   │       └── ops/                 # RUNBOOK, TASK_QUEUE, OUTBOX, AUDIT, ops-run.ps1/.sh
│   ├── deep-research/
│   │   ├── SKILL.md                 # protocollo del funnel con gate umani
│   │   ├── scripts/                 # deep_research.py, grounded_research.py, env_loader.py
│   │   ├── prompts/                 # template dei round + audit adversarial
│   │   ├── references/              # Interactions API verificata, calibrazione del funnel
│   │   └── templates/fullauto/      # state machine, tool di chat, WIRING.md
│   ├── guify/
│   │   ├── SKILL.md                 # gate multi-superficie + regole di sicurezza G1-G6
│   │   └── templates/
│   │       ├── gui.yaml.template    # manifesto della GUI
│   │       ├── standalone/          # FastAPI + engine sdk/agentos + RBAC + frontend + test
│   │       ├── artifact/PATTERNS.md # GUI come pagina pubblicata (colleghi con account)
│   │       ├── mod/PATTERNS.md      # pannello accanto alla chat (mod di Claude Code)
│   │       └── widget/PATTERNS.md   # GUI in-chat (sendPrompt)
│   ├── md-to-pdf/
│   │   ├── SKILL.md
│   │   ├── scripts/
│   │   └── styles/
│   ├── learnify/
│   │   ├── SKILL.md                 # dalla cartella del docente al corso: fasi 0-8, regole L1-L15
│   │   ├── scripts/inventario.py    # inventario della cartella (solo libreria standard)
│   │   ├── references/              # modello.md, lingua.md, banco-di-prova.md
│   │   └── modello/                 # il corso già fatto, senza i contenuti
│   │       ├── costruisci.py        # dai contenuti al pacchetto, con i controlli
│   │       ├── pagina/              # la pagina del corso
│   │       ├── pacchetto/           # strumenti, istruzioni del tutor, scheda dell'agente
│   │       ├── banco/               # banco di prova e tutor di prova
│   │       └── esempio/             # un corso inventato di due unità
│   └── token-audit/
│       ├── SKILL.md                 # flusso parser → sub-agente revisore → report
│       ├── scripts/audit_parser.py  # parser deterministico (solo libreria standard)
│       ├── scripts/sorgente_agno.py # lettore delle sessioni di un agente Agno/AgentOS (agentify)
│       ├── scripts/sorgente_rob.py  # lettore del logbook di Rob (modelli non Claude)
│       ├── scripts/controllo_agente.py # controllo di un agente su un periodo, con storico
│       ├── scripts/correzioni.py    # registro delle correzioni approvate e verifica del loro effetto
│       ├── config/soglie.toml       # prezzi e soglie, con natura e fonte di ogni valore
│       ├── prompts/auditor_system.md # system prompt del revisore di una sessione
│       ├── prompts/checkup_system.md # system prompt del revisore di un agente (dati + codice)
│       ├── references/checklist-codice.md # difetti di codice che sprecano token
│       └── references/ricette/      # come correggere i difetti noti
├── templates/
│   ├── modulo/                      # scaffold "modulo software"
│   ├── cartella/                    # scaffold "cartella di lavorazione"
│   └── skill-stub/SKILL.md          # template per le skill scritte dal bootstrap
└── tests/contract/                  # i template contro la versione di Agno fissata (CI)
```

Gli script delle skill si invocano sempre via `${CLAUDE_PLUGIN_ROOT}`: vivono
nella directory del plugin installato, non nel progetto.

---

## Requisiti

- Claude Code CLI o Desktop App (con Skills e Subagents nativi)
- Per `agentify`: Python 3.10+ con `agno`, `pyyaml`, `python-dotenv` se usi il default Agno
- Per `deep-research`: Python 3.10+ con `google-genai>=2.0.0` e `GEMINI_API_KEY` in ambiente o `.env`
- Per `md-to-pdf`: `playwright` + Chromium per l'alta fedeltà, oppure `markdown-pdf` come fallback offline
- Per `guify` (superficie standalone): Python 3.10+ con `fastapi`, `uvicorn`, `pyyaml`; engine sdk: `claude-agent-sdk` (o la CLI `claude`) e `ANTHROPIC_API_KEY` se la GUI la usano altre persone; engine agentos: `httpx`
- Per `token-audit`: Python 3.11+ (solo libreria standard, nessun `pip install`)
- Per `learnify`: Python 3.9+ per l'inventario della cartella e per costruire il pacchetto (solo libreria standard, nessun `pip install`); Node per gli strumenti del corso

---

## Principi

1. **Specifica dove serve, libertà dove giova** — tre livelli, non uno solo
2. **Routing esplicito** — ogni desideratum ha la sua sede corretta
3. **Skill come memoria operativa** — le regole ricorrenti vivono nelle skill, non nei prompt
4. **No parallel flows** — quando si migra, si rimuove il vecchio
5. **Spec wins** — il codice segue la spec, mai il contrario

---

## Licenza

MIT — Gianluigi, Halley Sud SRL
