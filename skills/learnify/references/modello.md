# Il modello del corso

Il modello è un corso già fatto, senza i contenuti. Sta in
`${CLAUDE_PLUGIN_ROOT}/skills/learnify/modello/`. Si usa quando il corso gira
su una piattaforma che ospita l'agente e la sua pagina (la prima strada di
«Dove gira» in `SKILL.md`).

Serve a una cosa: **ogni corso costruito con la skill ha la stessa finestra e
lo stesso modo di interagire**, senza riscriverli ogni volta. Le regole della
Fase 3 dicono come deve essere la finestra; il modello è la finestra già
fatta e provata.

## Che cosa c'è dentro

| Dove | Che cosa è |
|---|---|
| `pagina/aula-modello.html` | la pagina del corso, senza i contenuti. Non si modifica per un corso solo |
| `costruisci.py` | il programma che legge i contenuti, li controlla e scrive il pacchetto |
| `pacchetto/strumenti/` | i quattro strumenti: scelta delle domande, correzione, scrittura e lettura del registro |
| `pacchetto/ISTRUZIONI.modello.md` | le istruzioni del tutor, con i segnaposto che il programma riempie |
| `pacchetto/agente.modello.json` | la scheda dell'agente nel formato della piattaforma |
| `banco/` | il banco di prova già pronto (vedi `banco-di-prova.md`) |
| `esempio/` | un corso inventato di due unità, completo: è l'esempio da cui copiare la forma dei file |

## Che cosa fa la pagina del modello

È la forma **provata** nel corso d'origine:

- una schermata d'ingresso: il titolo, la presentazione, quanto dura il
  corso e come funziona;
- «Il tuo percorso»: l'indice con lo stato di ogni unità, e i moduli se il
  corso li ha;
- per ogni unità, i passi in quest'ordine: video, spiegazione, «Prova tu»,
  caso aperto, verifica. Spiegazione e verifica ci sono sempre. Gli altri
  passi compaiono solo se l'unità ha quel contenuto;
- prima dell'unità, se il corso lo prevede, «Lo sai già?»: chi risponde bene
  a tutte le domande salta l'unità, chi ne sbaglia una parte fa un percorso
  più corto;
- se l'unità è divisa in **concetti**, il percorso più corto è su misura: il
  discente vede solo le parti della spiegazione, il video, gli esercizi e il
  caso aperto che servono ai concetti che non sa. Un pulsante «Mostra anche
  le parti che sai già» fa vedere il resto;
- nella spiegazione: testo a blocchi, ognuno con il suo «Non mi è chiaro»,
  domande subito ed esempi svolti in mezzo al testo;
- sotto la spiegazione che il tutor dà dopo «Non mi è chiaro», la domanda
  «Adesso questo punto ti è chiaro?» con tre pulsanti: «Ora mi è chiaro»
  (risponde la pagina, senza chiamare il tutor), «Ancora non mi è chiaro»
  (il tutor cambia strada), «Semplifica ancora il concetto» (il tutor scende
  di un livello). Con la verifica la pagina manda al tutor l'elenco dei
  punti su cui il discente ha chiesto aiuto, e il tutor lo scrive nel
  registro;
- se il corso lo chiede (`caso_prima`), **il caso per primo**: l'unità si
  apre con il caso aperto, prima del video e della spiegazione. Il discente
  scrive che cosa ne pensa, oppure preme «Non lo so ancora»; la pagina non
  chiama il tutor. Alla fine ritrova la sua prima risposta, risponde di
  nuovo, e il tutor commenta il cambiamento;
- in «Prova tu», quattro tipi di esercizio: giusto o no (`note`), domande
  subito anche del tipo abbina e metti in ordine (`quiz`), storia a bivi
  (`scenario`), schema da completare (`mappa`);
- il tutor che risponde dentro il contenuto, nel punto da cui è partita la
  richiesta, e un campo in basso per scrivergli;
- la verifica con al più due giri, la schermata di pausa fra le unità, il
  test finale e la chiusura con il gradimento (test e gradimento si possono
  togliere).

## Che cosa il modello non ha

Va detto al docente prima dello schizzo.

- **Le novità prese da DataCamp** (Fase 3): il riscontro diverso per ogni
  risposta sbagliata, i pulsanti «Un indizio» e «Mostra la soluzione», gli
  esercizi «Classifica», «Completa il modello» ed «Esplora», il ripasso. Nel
  modello una risposta sbagliata mostra la spiegazione della domanda, uguale
  per ogni opzione. Chi vuole queste cose le aggiunge alla pagina: è lavoro
  nuovo, da provare.
- **L'audio, e i brani di un file lungo.** Il modello mostra un video per
  unità, per intero. Non ha un lettore per l'audio e non sa suonare un brano
  «da qui a qui» di un file lungo, né riprendere lo stesso file in più
  punti. Un file audio messo al posto del video viene accettato, con un
  avviso: finisce per intero nel riquadro del video.
- **Le tabelle nella spiegazione.** La spiegazione ha paragrafi, elenchi e
  grassetto. Una tabella dei materiali del docente va riscritta come elenco,
  oppure aggiunta alla pagina.
- **La verifica per concetti.** La verifica resta su tutta l'unità: non
  sceglie le domande a partire dai concetti che il discente ha visto. Chi
  ha visto un concetto solo può ricevere domande sugli altri.
- **I richiami a distanza di giorni** e l'attestazione: non ci sono.
- **Uno schema che si legge bene.** Nella prova del corso d'origine il
  docente ha trovato poco chiaro lo schema da completare (`mappa`): le frasi
  delle frecce stanno dentro i riquadri, le scritte sono piccole, non si
  capisce da dove cominciare. Va ridisegnato; fino ad allora si usa per
  schemi piccoli, e si prova con il docente.
- **Il riepilogo finale non mostra le segnalazioni** del discente: stanno
  nel registro.
- **Il riepilogo finale non mostra gli aiuti chiesti**: stanno solo nel
  registro.
- **Altre piattaforme.** La pagina parla con la piattaforma attraverso
  `window.lavoro` e gli strumenti sono script Node. Con un altro contratto la
  pagina e gli strumenti vanno adattati.
- **La consegna dei risultati fuori dal corso** (per esempio un sondaggio o
  un gestionale). Il modello registra e consegna il riepilogo; il resto si
  aggiunge nella scheda dell'agente e nelle istruzioni.
- **La resa sul telefono.** La pagina è pensata per il computer.

## Come si usa

1. Si scrivono i contenuti in una cartella del corso, per esempio
   `lavorazione/corso/`, con i file descritti sotto. La cartella `esempio/`
   mostra la forma di ogni file.
2. Si costruisce il pacchetto:

   ```bash
   python "${CLAUDE_PLUGIN_ROOT}/skills/learnify/modello/costruisci.py" "<cartella del corso>" "<cartella del pacchetto>"
   ```

   Il programma controlla i contenuti. Se trova un errore lo dice e non
   scrive niente. Gli avvisi non lo fermano, ma vanno letti. Con `--zip`
   scrive anche lo zip da installare.
3. Si prova con il banco (vedi `banco-di-prova.md`).

Per vedere il modello prima di scrivere una riga, si costruisce l'esempio:

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/learnify/modello/costruisci.py" "${CLAUDE_PLUGIN_ROOT}/skills/learnify/modello/esempio" "<una cartella di prova>"
```

Servono Python 3.9 o successivo e, per gli strumenti, Node.

## I file della cartella del corso

| File | Serve | Che cosa contiene |
|---|---|---|
| `corso.json` | sempre | titolo, unità, scelte del corso |
| `domande.json` | sempre | la banca delle domande |
| `unita/<id>.json` | sempre, uno per unità | i contenuti dell'unità |
| `unita/<nome>.md` | se si vuole | la spiegazione dell'unità scritta come testo |
| `scheda.md` | per il tutor | la scheda del corso (Fase 2): diventa `skill/corso/SKILL.md` |
| `aspetto.json` | se si vuole | colori, carattere, logo |
| `video/` | se ci sono video | i file dei video |
| `risorse/` | se si vuole | altri file da mettere nel pacchetto così come sono (per esempio le fonti) |
| `ritocchi.json` | dopo la rilettura | le sostituzioni approvate: `[{"da", "a", "perche"}]` |
| `ISTRUZIONI.md` | dopo la Fase 5 | le istruzioni del tutor riscritte: sostituiscono quelle generate |
| `agente.json` | se serve | la scheda dell'agente, se quella generata non basta |

### corso.json

```json
{
  "id": "sale-riunioni",
  "versione": "0.1.0",
  "titolo": "Prenotare le sale riunioni",
  "descrizione": "Una frase per chi installa il corso.",
  "destinatari": "Chi segue il corso lavora in ufficio ed è appena arrivato in azienda.",
  "presentazione": ["Un paragrafo che il discente legge all'ingresso.", "Un altro paragrafo."],
  "durata": "da 5 a 15 minuti",
  "moduli": [{ "id": "m1", "nome": "Le basi" }],
  "unita": [
    { "id": "u1", "nome": "Prenotare una sala", "obiettivo": "Prenotare la sala giusta…", "modulo": "m1" }
  ],
  "verifica": { "domande": 3 },
  "test": true,
  "gradimento": true,
  "lode": false,
  "video_parte_da_solo": false,
  "caso_prima": true,
  "soglie": { "raggiunto": 75, "da_rifare": 50 },
  "testi": { "prova": "Esercizi" }
}
```

- `id`: lettere minuscole, cifre e trattini. `unita`: nell'ordine del corso.
- `destinatari` entra nelle istruzioni del tutor: dice a chi scrive.
- `durata`: quanto dura il corso, a parole. Compare nella schermata
  d'ingresso. Se non c'è, la riga non compare. Va misurata, non stimata.
- `moduli` e `modulo` si mettono solo se le unità sono tante.
- `verifica.domande`: quante domande ha un giro di verifica (di serie 3).
- `test`: `false` toglie il test finale. `gradimento`: `false` toglie il
  giudizio sul corso. `lode`: `true` fa dare la lode al test.
- `video_parte_da_solo`: lo decide il docente, secondo il luogo in cui si
  segue il corso.
- `caso_prima`: `true` apre ogni unità con il suo caso aperto, prima del
  video e della spiegazione, e lo ripropone alla fine. Vale per le unità
  che hanno `aperta`. Il primo passo si chiama «Che cosa ne pensi», l'ultimo
  «Che cosa ne pensi adesso». Di serie è `false`.
- `soglie`: le percentuali della correzione. Da `raggiunto` in su l'esito è
  «raggiunto»; sotto `da_rifare` è «da rifare»; in mezzo è «da approfondire».
- `testi`: cambia i nomi dei passi (`problema`, `video`, `spiegazione`,
  `prova`, `aperta`, `verifica`) e le righe di guida (`guidaProblema`,
  `guidaVideo`, `guidaSpiegazione`, `guidaProva`, `guidaAperta`,
  `guidaVerifica`). `problema` è il passo del caso per primo.

### domande.json

`{"domande": [...]}`. Ogni domanda:

```json
{
  "id": "ver-u1-1", "obiettivo": "u1", "uso": "verifica", "tipo": "singola", "applicazione": true,
  "testo": "Devi fare una riunione con 9 colleghi: in tutto siete in 10. Quale sala prenoti?",
  "opzioni": [{ "id": "a", "testo": "La Sala Verde" }, { "id": "b", "testo": "La Sala Blu" }, { "id": "c", "testo": "La Sala Grande" }],
  "corrette": ["c"],
  "spiegazione": "La Sala Blu ha 8 posti e non basta per 10 persone.",
  "errori": { "a": "non conta le persone prima di scegliere la sala" },
  "copre": [{ "punto": "Le tre sale", "parole": ["Sala Blu ha 8 posti", "Sala Grande ha 20 posti"] },
            { "punto": "Quale sala scegliere", "parole": ["più piccola che basta"] }]
}
```

- `uso`: `diagnosi` (per «Lo sai già?»), `verifica`, `test`.
- `tipo`: `singola`, `multipla` (con `corrette`), `abbina` (con `coppie`:
  elenchi `[sinistra, destra]` di id di opzioni), `ordina` (con `ordine`:
  gli id nell'ordine giusto).
- `applicazione: true` segna una domanda che fa applicare la regola a un
  caso. Se ogni unità ne ha almeno una, ogni verifica ne propone una.
- `errori`: per ogni opzione sbagliata, la lacuna che rivela. Lo legge il
  tutor quando commenta, non il discente.
- Ogni unità vuole domande di verifica: almeno il doppio di
  `verifica.domande`, se no il secondo giro non ha domande nuove.
- `copre` (serve nelle domande di verifica e del test): i punti della
  spiegazione che reggono la domanda. Un punto è il titolo di un blocco
  `## Titolo` dell'unità della domanda; `parole` sono le parole che quel
  punto deve contenere perché il discente possa rispondere (senza grassetti,
  senza badare a maiuscole e minuscole). Il programma si ferma se il punto
  non c'è, se non contiene le parole, o se nessun esercizio lo fa usare
  (regola L17 della skill). Alla fine stampa la tabella della copertura:
  per ogni punto, le domande che regge e gli esercizi che lo fanno usare.

### I file delle unità: `unita/<id>.json`

Tutte le voci sono facoltative, tranne `spiegazione`.

```json
{
  "sai": ["diag-u2-1", "diag-u2-2"],
  "video": { "file": "video/sale.mp4", "titolo": "Le tre sale", "trascrizione": "…", "domande": [] },
  "spiegazione": { "titolo": "Come si prenota una sala", "file": "u1.md" },
  "inserti": { "sala-per-sei": { "id": "sala-per-sei", "tipo": "singola", "testo": "…", "opzioni": [], "corrette": ["b"], "spiegazione": "…" } },
  "prova": [],
  "aperta": { "caso": "…", "domanda": "…", "criteri": ["…", "…"] }
}
```

- `sai`: gli id delle domande di «Lo sai già?», prese dalla banca (uso
  `diagnosi` o `verifica`, tipo `singola` o `multipla`). Ne servono almeno
  due.
- `concetti`: se si vuole il percorso su misura. Vedi sotto, «L'unità
  divisa in concetti».
- `video`: la `trascrizione` serve sempre. `domande` sono le domande subito
  dopo il video, con la risposta giusta dentro.
- `spiegazione`: o `file` (un testo `.md` nella stessa cartella) o `blocchi`
  (l'elenco scritto nel JSON). Nel file `.md`:
  - `## Titolo` apre un blocco, che avrà il suo «Non mi è chiaro»;
  - `[domanda <id>]` mette in quel punto una domanda subito;
  - `[esempio <id>]` mette in quel punto un esempio svolto;
  - domande ed esempi stanno in `inserti`. Un esempio ha `problema` e
    `passi`.
- `aperta`: il caso aperto. I `criteri` dicono che cosa contiene una buona
  risposta: la pagina li manda al tutor, il discente non li vede.
- `prova`: gli esercizi, nell'ordine. Ognuno ha `tipo`, `id`, `titolo`.
  `copre` (facoltativo) è l'elenco dei titoli dei punti che l'esercizio fa
  usare. Un esercizio usa anche, senza dirlo, i punti dei suoi `concetti`; una
  domanda dentro la spiegazione usa il punto sotto cui sta.

| Tipo | Voci |
|---|---|
| `note` | `contesto`, `consegna`, `etichette` (le due scelte, per esempio «Va bene» e «Non va bene»), `righe`: ognuna con `id`, `testo`, `errore` (true o false), `spiegazione` |
| `quiz` | `domande`: come quelle della banca, con la risposta giusta e la `spiegazione` |
| `scenario` | `inizio` (l'id del primo nodo), `nodi`: per ogni id un `testo` e le `scelte`; ogni scelta ha `testo`, `esito` (`ottimo`, `accettabile`, `errato`), `commento`, `va_a`. Un nodo senza scelte è una fine |
| `mappa` | `nodi` (ognuno con `id`, `etichetta`, `definizione`), `archi` (ognuno con `da`, `a`, `etichetta`), `completa` (gli id dei riquadri da completare, al più 4). Un riquadro da completare può avere le sue `scelte`; se no le sceglie il programma fra le altre etichette |

### L'unità divisa in concetti

Un concetto è una cosa sola da sapere, con un nome che il discente capisce.
Un'unità ne ha di solito da due a quattro. L'unità `u2` dell'esempio è
divisa in concetti.

```json
{
  "concetti": [
    { "id": "salta", "nome": "Che cosa fare se la riunione salta" },
    { "id": "cambia", "nome": "Che cosa fare se la riunione cambia orario" }
  ],
  "sai": [
    { "domanda": "diag-u2-1", "concetti": ["salta"] },
    { "domanda": "diag-u2-3", "concetti": ["cambia"], "per_opzione": { "b": ["salta"] } }
  ],
  "video": { "file": "video/sale.mp4", "concetti": ["salta", "cambia"] },
  "spiegazione": { "blocchi": [{ "tipo": "testo", "concetto": "salta", "titolo": "…", "testo": "…" }] },
  "prova": [{ "tipo": "scenario", "id": "…", "concetti": ["cambia"] }],
  "aperta": { "caso": "…", "concetti": ["salta"] }
}
```

- `concetti`: ogni concetto ha un `id` e un `nome`. Il nome compare al
  discente dopo «Lo sai già?»: «Ti resta da vedere: «…»».
- Ogni blocco della spiegazione dice il suo `concetto`. In un file `.md` la
  riga `[concetto <id>]` vale per tutti i blocchi che seguono, fino alla
  prossima riga uguale.
- Video, esercizi e caso aperto dicono a quali `concetti` servono. Senza
  questa voce si vedono sempre.
- In `sai` ogni voce dice quale concetto verifica la `domanda`. Con
  `per_opzione` una risposta sbagliata può mandare a un altro concetto:
  quello che l'opzione scelta rivela.

Le regole le applica lo strumento che corregge, non il tutor:

- una risposta sbagliata manda al concetto della domanda, oppure a quello
  che `per_opzione` indica per l'opzione scelta;
- un concetto senza domanda in «Lo sai già?» si fa sempre (il programma
  avvisa);
- tutte giuste: l'unità è fatta. Tutti i concetti da fare: percorso intero.

Il programma si ferma se un blocco non dice il suo concetto, se un concetto
non ha nessun testo, o se una voce cita un concetto che non c'è.

### aspetto.json

```json
{
  "colori": { "accento": "#1F7A4D", "tutor": "#8A4B08" },
  "carattere": { "nome": "Lexend", "google": "Lexend:wght@400;700" },
  "logo": "logo.svg"
}
```

- Bastano due colori: `accento` (pulsanti, indice) e `tutor` (i riquadri del
  tutor). Le tinte chiare e scure le ricava il programma. Se un colore ha
  poco contrasto con il bianco, il programma avvisa.
- Ogni altro colore della pagina si può dare per nome, senza i due trattini:
  per esempio `"sfondo": "#10202A"`. I nomi sono in testa alla pagina, in
  `:root`.
- `carattere.google` è la parte dopo `family=` dell'indirizzo di Google
  Fonts. Senza `aspetto.json` il carattere è Atkinson Hyperlegible.
- `logo`: un file nella cartella del corso, al più 200 KB. Entra nella
  pagina e compare in alto a sinistra.

L'aspetto cambia colori, carattere e logo. **Non cambia la disposizione
della finestra**: quella è del modello.

## Quando il docente vuole una cosa diversa

- **Cambia un nome o un colore** → `corso.json` (`testi`) o `aspetto.json`.
- **Vuole togliere un passo** → basta non mettere quel contenuto nell'unità
  (per esempio nessun `video`). Ma tutte le unità hanno la stessa forma.
- **Vuole un esercizio o un comportamento che il modello non ha** → si copia
  la cartella `modello/` dentro `lavorazione/` e si cambia la copia. Ogni
  cambiamento va scritto in `DECISIONI.md` con il motivo, e va provato nel
  browser: il resto della pagina è provato, il pezzo nuovo no.

Il modello dentro il plugin non si modifica per un corso solo.

## Che cosa è stato provato del modello

- Il corso d'esempio, per intero, nel browser con il banco e il tutor di
  prova: le due unità, «Lo sai già?» (salta, percorso intero, «Non lo so»),
  i quattro tipi di esercizio, il caso aperto, due giri di verifica, il test,
  la chiusura, il registro.
- Il corso d'origine (dodici unità, quattro moduli, dodici video) ricostruito
  con il modello: i contenuti nella pagina sono uguali a quelli del corso
  consegnato.
- Una variante senza test e senza gradimento, con logo e un altro carattere.
- L'unità divisa in concetti: una unità del corso d'origine (quattro
  concetti) e l'unità `u2` dell'esempio, nel browser con il tutor di prova.
  Provati: un concetto solo da fare, due percorsi diversi, tutto saputo,
  «Non lo so», «Mostra anche le parti che sai già».
- Il caso per primo, nel browser con il tutor di prova: sull'esempio e su
  una unità del corso d'origine. Percorso intero, «Non lo so ancora», il
  percorso su misura con il caso e senza. Non provato: il commento di un
  tutor vero alle due risposte.
- I tre pulsanti dopo «Non mi è chiaro», fino al registro. Sulla prima unità
  del corso d'origine il docente li ha provati con Claude nella parte del
  tutor.

Non provato: una piattaforma vera; un tutor vero che segue le istruzioni
generate dal modello per un corso intero (nelle prove del modello il tutor
era quello di prova, oppure Claude per le sole spiegazioni); un discente
vero che salta una parte e poi fa la verifica.
