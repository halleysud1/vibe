# Il banco di prova

Serve a provare il corso con un tutor vero **prima** di installarlo sulla
piattaforma. Il banco fa la parte della piattaforma: sta fra la pagina e il
tutor. Claude fa il tutor, il docente fa il discente.

Il banco serve quando c'è una piattaforma e non la si ha sottomano. Se non
c'è nessuna piattaforma, il banco non serve: si prova la superficie vera.

Il **modello** ha un banco già pronto, in
`${CLAUDE_PLUGIN_ROOT}/skills/learnify/modello/banco/`: fa la parte della
piattaforma del corso d'origine. Se il contratto della piattaforma è un altro,
il banco si riscrive sul caso concreto: qui sotto c'è che cosa deve fare.

## Il banco del modello

Si lancia da una cartella di prova vuota, fuori dal pacchetto. `<banco>` è la
cartella del banco nel modello.

| Comando | Che cosa fa |
|---|---|
| `python <banco>/banco_server.py <pacchetto> <porta> eventi.jsonl` | serve il pacchetto; la pagina del corso con il ponte dentro è a `http://localhost:<porta>/banco.html` |
| `python <banco>/aspetta.py eventi.jsonl <quanti già letti>` | aspetta la prossima azione del discente e la stampa |
| `python <banco>/rispondi.py eventi.jsonl <file json o ->` | manda la risposta del tutor: un elenco di passi, per esempio `[{"dati": {...}}, {"testo": "..."}]` |
| `python <banco>/strumento.py <pacchetto> <nome> <file json o ->` | chiama uno strumento vero del pacchetto |
| `python <banco>/tutor_di_prova.py <pacchetto> eventi.jsonl` | il tutor di prova: fa la parte meccanica del tutor (più sotto) |
| aprire `http://localhost:<porta>/banco.html?giro` | il giro automatico (più sotto) |

La cartella di sessione è `banco-lavoro`, dentro la cartella da cui si
lancia: va svuotata prima di ogni prova. Il server si avvia come ogni altro
server di sviluppo della sessione, non in primo piano nel terminale. Il
server sa dare anche un pezzo di file quando il browser lo chiede: serve per
saltare a un punto di un video o di un audio pesante.

## Le parti

| Parte | Che cosa fa |
|---|---|
| Un server locale | Serve i file del pacchetto così come sono, e una copia della pagina del corso con dentro il ponte |
| Il ponte (uno script nella pagina) | Dà alla pagina le stesse funzioni che le darebbe la piattaforma. Ogni azione del discente finisce in un file degli eventi. Ciò che il tutor manda compare nella pagina come comparirebbe in piattaforma |
| Un comando «aspetta» | Resta in attesa della prossima azione del discente e la restituisce |
| Un comando «rispondi» | Manda la risposta del tutor (dati e testo) attraverso il server |
| Un comando «strumento» | Chiama uno strumento **vero** del pacchetto, con le stesse variabili d'ambiente e lo stesso formato d'ingresso della piattaforma |

## Regole

- **Gli strumenti sono quelli veri**, non copie. Un banco con strumenti finti
  prova solo la pagina.
- **La risposta passa dal server**, non da uno script iniettato in una scheda
  sola. Così arriva a ogni pagina aperta, in qualunque browser, anche a quella
  che il docente ha davanti.
- **Il ponte si comporta come la piattaforma, anche dove la piattaforma è
  scomoda.** Nel corso d'origine la piattaforma non svuotava il riquadro con
  il testo del tutor fra una richiesta e l'altra: il testo nuovo si
  aggiungeva in coda. Il ponte lo svuotava, e il difetto si è visto solo in
  piattaforma: a ogni «Non mi è chiaro» il discente rileggeva tutte le
  risposte di prima. Il ponte del modello ora accumula, come la piattaforma.
- **Chi fa il tutor segue le istruzioni del pacchetto**, non ciò che ricorda
  della costruzione. Alla prima prova le istruzioni sono una bozza di poche
  righe; dopo la prova si riscrivono. Se una cosa funziona solo perché chi fa
  il tutor sa come è fatta la pagina, nelle istruzioni manca una riga.
- **Una cartella di sessione nuova per ogni prova**: il registro di una prova
  non deve sporcare quella dopo.
- **Il banco non entra nel pacchetto.** Sta in una cartella a parte.

## I limiti, da dire al docente

- **È più lento della piattaforma.** Ogni azione del discente deve svegliare
  Claude. È un motivo in più per far rispondere subito la pagina a tutto ciò
  che è prevedibile.
- **Non prova ciò che fa solo la piattaforma**: il controllo del pacchetto, i
  pannelli e i connettori suoi, i limiti di tempo e di token, il peso massimo
  del pacchetto. Tutto questo va nell'elenco del «non provato».
- **Chi ha costruito la pagina sa già che cosa la pagina si aspetta.** La
  prova con il docente nella parte del discente vale più di cento giri fatti da
  soli.

## Il giro automatico e il controllo dei dati

Il banco prova il dialogo con il tutor. Per i contenuti servono altre due
prove, che non hanno bisogno del tutor vero:

- **il tutor di prova** (`tutor_di_prova.py`, nel banco del modello): fa la
  parte meccanica del tutor. Per ogni azione del discente chiama gli strumenti
  veri e manda alla pagina ciò che le istruzioni di serie prevedono: le
  domande della verifica, gli esiti, il test, il registro. Dove il tutor vero
  scrive un commento, scrive una riga che comincia con «[tutor di prova]».
  Serve ad arrivare in fondo a un'unità e al test senza svegliare Claude a
  ogni clic. Quando la pagina si ricarica e un'unità ricomincia, ricomincia
  anche lui a scegliere fra tutte le domande. **Non prova il tutor**: quella
  prova resta da
  fare, con Claude che segue le istruzioni e il docente che fa il discente.
  Con la variabile `GIUDIZIO=<file>` le due prove si fanno insieme: il tutor
  di prova fa subito la parte meccanica, e ciò che chiede giudizio («Non mi
  è chiaro», una domanda scritta, la risposta al caso aperto) finisce in
  quel file. Claude lo aspetta con `aspetta.py <file> <quanti già letti>` e
  risponde con `rispondi.py`. Così il docente aspetta Claude solo dove nel
  corso vero aspetterebbe il tutor;
- **il giro automatico**: uno script nel browser apre ogni unità e fa ogni
  cosa che la pagina sa fare da sola: ogni esercizio fino al messaggio
  finale, ogni risposta sbagliata almeno una volta (deve comparire il suo
  riscontro), l'indizio e la soluzione. Se un esercizio è una storia a bivi, in cui ogni scelta
  porta a un seguito diverso, lo script la percorre su almeno due strade. Alla
  fine conta ciò che ha fatto e legge la console: nessun errore. Nel banco
  del modello il giro è pronto (`giro.js`): si apre
  `http://localhost:<porta>/banco.html?giro` e si aspetta il riquadro con il
  risultato. Lo stesso risultato è in `window.__giro`: `testo` è il
  riassunto, `mancano` elenca ciò che non ha risposto come doveva, `errori`
  ciò che è finito nella console. Il giro si ferma dove serve il tutor (il
  caso aperto, la verifica, il test). Non prova i video e gli audio, né il
  trascinamento con il mouse: quelli si provano a mano;
- **il controllo dei dati**: un programma legge i contenuti e verifica la loro
  forma:
  - ogni strada di una storia a bivi arriva a una fine;
  - nessun elemento è irraggiungibile, nessun rimando va verso qualcosa che
    non esiste;
  - ogni domanda citata è nella banca;
  - ogni risposta sbagliata ha il suo riscontro;
  - ogni esercizio ha indizio e soluzione, e rispetta i suoi limiti.

Il giro automatico trova i difetti che dipendono dal singolo contenuto. A
occhio si guarda un caso solo, e i difetti degli altri restano da scoprire.
