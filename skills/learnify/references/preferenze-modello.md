# Le preferenze del docente

Alcune risposte del docente valgono per **tutti** i suoi corsi: come deve
essere la finestra, che cosa non vuole, come si scrive. Stanno in un file
suo, **fuori dalla skill e fuori dai corsi**:

`~/.claude/learnify/preferenze.md`

La skill lo legge prima di fare domande (`SKILL.md`, «Le preferenze del
docente»). Questo documento dice come è fatto il file.

## Che cosa ci va, e che cosa no

- **Ci va** una scelta che il docente farebbe uguale in ogni corso: «i video
  partono da soli», «niente carte da girare», «alla fine voglio uno zip».
- **Non ci va** la materia di un corso: obiettivi, nomi, contenuti, domande.
  Quelli stanno nella cartella del corso.
- **Non ci va** una scelta fatta per un corso solo. Sta nel `DECISIONI.md` di
  quel corso.

## Come si scrive una preferenza

Ogni preferenza è una riga di una tabella, con quattro cose:

| Voce | Che cosa contiene |
|---|---|
| La preferenza | una frase sola, che dice che cosa fare |
| Le parole del docente | la sua frase fra virgolette, se c'è. Se la riga l'ha scritta chi costruisce il corso, c'è scritto «da confermare» |
| Quando | la data in cui il docente l'ha detta |
| Dove si applica | la voce del modello o la fase della skill che cambia |

Se due righe si contraddicono vale la più recente, e la vecchia si toglie:
nel file non restano due righe che dicono cose opposte.

Una preferenza è un **punto di partenza**. Se in un corso non si può
rispettare (per esempio il docente preferisce i video, e la cartella non ne
ha), si dice al docente e decide lui.

## Il file, da copiare

```markdown
# Le mie preferenze per i corsi

Valgono per ogni corso costruito con learnify, finché non le cambio.
Ultimo aggiornamento: <data>.

## Chi segue i miei corsi

| Preferenza | Parole del docente | Quando | Dove si applica |
|---|---|---|---|
| … | «…» | <data> | `destinatari` in `corso.json`; `references/lingua.md` |

## La finestra

| Preferenza | Parole del docente | Quando | Dove si applica |
|---|---|---|---|

## I contenuti

| Preferenza | Parole del docente | Quando | Dove si applica |
|---|---|---|---|

## Gli esercizi

| Preferenza | Parole del docente | Quando | Dove si applica |
|---|---|---|---|

## Il tutor

| Preferenza | Parole del docente | Quando | Dove si applica |
|---|---|---|---|

## La verifica, il test e la consegna

| Preferenza | Parole del docente | Quando | Dove si applica |
|---|---|---|---|

## Come si lavora con me

| Preferenza | Parole del docente | Quando | Dove si applica |
|---|---|---|---|
```

Una sezione senza righe si lascia vuota: vuol dire che su quel punto il
docente non ha ancora una preferenza, e la skill gli fa la domanda.

## Dove si applica: le voci più frequenti

| Se la preferenza riguarda | Cambia |
|---|---|
| la forma dell'unità (un concetto alla volta, oppure tutto e poi gli esercizi) | `forma` in `corso.json` |
| il video o l'audio che parte da solo | `video_parte_da_solo` in `corso.json` |
| il caso prima della spiegazione | `caso_prima` in `corso.json` |
| saltare ciò che si sa già | `sai` nelle unità |
| il test finale, il gradimento, la lode | `test`, `gradimento`, `lode` in `corso.json` |
| quante domande ha una verifica | `verifica.domande` in `corso.json` |
| i nomi dei passi | `testi` in `corso.json` |
| colori, carattere, logo | `aspetto.json` |
| un tipo di esercizio da usare o da evitare | la scelta degli esercizi (Fase 3) |
| la lingua | `destinatari` in `corso.json`; le regole di `references/lingua.md` |
| che cosa si consegna | la Fase 8 (per esempio `--zip`) |
| una cosa che il modello non ha | lo schizzo (Fase 3): è lavoro nuovo, va detto |
