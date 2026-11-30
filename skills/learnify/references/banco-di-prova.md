# Il banco di prova

Serve a provare il corso con un tutor vero **prima** di installarlo sulla
piattaforma. Il banco fa la parte della piattaforma: sta fra la pagina e il
tutor. Claude fa il tutor, il docente fa il discente.

Il banco serve quando c'è una piattaforma e non la si ha sottomano. Se non
c'è nessuna piattaforma, il banco non serve: si prova la superficie vera.

Qui non ci sono script già pronti: il banco dipende dal contratto della
piattaforma, e la sessione lo scrive sul caso concreto. Qui c'è che cosa deve
fare.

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
prove, che non hanno bisogno del tutor:

- **il giro automatico**: uno script nel browser apre ogni unità e fa ogni
  cosa che la pagina sa fare da sola: ogni esercizio fino al messaggio
  finale, ogni risposta sbagliata almeno una volta (deve comparire il suo
  riscontro), l'indizio e la soluzione. Se un esercizio è una storia a bivi, in cui ogni scelta
  porta a un seguito diverso, lo script la percorre su almeno due strade. Alla
  fine conta ciò che ha fatto e legge la console: nessun errore;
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
