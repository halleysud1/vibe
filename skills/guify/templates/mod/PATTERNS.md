# Superficie "pannello" (mod di Claude Code)

Un pannello che resta **accanto alla chat** mentre si lavora: stato della
lavorazione, coda delle proposte, contatori, bottoni che rimandano un comando
alla sessione. Non è una pagina da leggere o inviare (quella è un artifact):
è una vista viva della sessione in corso.

**Autorità sull'API:** la skill nativa `plugin-authoring`. Caricala prima di
scrivere una riga: genera i tipi dell'API per la build corrente, ha gli
esempi completi (`pane.tsx`) e spiega dove scrivere la mod e come si attiva.
Qui c'è solo cosa scegliere e quali regole di guify valgono.

## Quando è la superficie giusta

| Serve | Superficie |
|---|---|
| Un pannello effimero dentro un singolo scambio | widget in-chat |
| Una vista **sempre aperta** accanto alla chat, che si aggiorna da sola mentre la sessione lavora | **pannello (mod)** |
| Una pagina da condividere con colleghi che non hanno la sessione aperta | artifact |
| Persone senza Claude Code | app standalone |

Il pannello vive dentro Claude Code (terminale, app desktop, VS Code, mobile):
lo vede chi ha la mod installata, nella propria sessione.

## Come funziona (in breve)

- **Apertura:** `$.ui.open({ id, title })`, disegnato da un hook `ui.render`
  su `{ component: 'Pane', requestId: id }`. Gli elementi si prendono con
  `$.ui.resolve(e)`, perché ogni superficie (terminale, desktop, VS Code,
  mobile) ha i suoi.
- **Aggiornamento:** i valori stanno in `$.state` (sessione) o `$.store` (fra
  sessioni), dichiarati nel contratto `types/index.d.ts`. Un hook sugli eventi
  (`tool.call`, `prompt.submit`, ...) li aggiorna e il pannello si ridisegna.
- **Ritorno alla sessione:** un bottone chiama `$.prompt.submit({ text })`
  (invia come un messaggio) oppure `$.prompt.fill({ text })` (prepara la bozza
  e lascia decidere alla persona). È l'equivalente di `sendPrompt()` del
  widget.
- **Distribuzione:** è un plugin. Per i colleghi: la libreria
  dell'organizzazione su claude.ai, oppure un repository con
  `marketplace.json`.

## Regole di guify che valgono anche qui

- **G1:** un bottone manda un **prompt fisso o compilato da un modulo**, mai
  testo libero preso da una fonte esterna. Il pannello comanda la sessione di
  chi lo usa, con i suoi permessi.
- **G4:** l'approvazione di una proposta mostra il diff reale nel pannello,
  non un titolo. Meglio `$.prompt.fill` di `$.prompt.submit` quando l'azione
  cambia file: la persona vede il comando prima di mandarlo.
- **Una sola fonte di verità (G-A4):** il pannello legge lo stato della
  lavorazione (file ops, `STATE.md`, OUTBOX), non ne tiene una copia propria
  che può divergere.

## Validazione

`claude plugin validate <cartella della mod>` e `claude plugin test` (vedi
`plugin-authoring`), poi una prova vera: la mod caricata, un evento della
sessione che aggiorna il pannello, un bottone che manda il comando giusto.
