// Corregge le risposte di una verifica formativa, del test finale o del controllo «Lo sai già?» (prova «diagnosi»)
// con la chiave e le soglie del corso.
// Ingresso: {prova: "diagnosi"|"verifica"|"test", risposte: [{domanda, scelte: [id], rilancio?, sicuro?}]}
//   ordina: gli id nell'ordine dato; abbina: coppie "sinistra:destra".
// Uscita: punteggio, percentuale, esito (raggiunto, da approfondire, da rifare; null se interrotta), motivo,
//   esito per obiettivo e, per ogni domanda, se è corretta, la risposta giusta, la spiegazione e la lacuna.
//   Per la diagnosi anche «percorso»: salta (tutte giuste), corto (qualcuna giusta), intero (nessuna giusta).
//   Se l'argomento è diviso in concetti (percorso.json), anche «concetti»: {da_fare, saputi}.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const ingresso = JSON.parse(readFileSync(0, 'utf8'))
const banca = JSON.parse(readFileSync(join(process.env.AGENTE_PACCHETTO, 'risorse', 'domande.json'), 'utf8')).domande
const perId = new Map(banca.map((d) => [d.id, d]))
// le soglie le dice il corso (percorso.json, «soglie»); senza, valgono 75 e 50
const percorso = JSON.parse(readFileSync(join(process.env.AGENTE_PACCHETTO, 'risorse', 'percorso.json'), 'utf8'))
const SOGLIA_RAGGIUNTO = percorso.soglie?.raggiunto ?? 75
const SOGLIA_DA_RIFARE = percorso.soglie?.da_rifare ?? 50
const prova = ingresso.prova
// «Lo sai già?» usa la domanda di diagnosi dell'obiettivo e, finché la banca ne ha una sola, anche domande di verifica
const ammessa = (d) => !!d && (prova === 'diagnosi' ? d.uso === 'diagnosi' || d.uso === 'verifica' : d.uso === prova)

const chiave = (d) => d.tipo === 'ordina' ? d.ordine
  : d.tipo === 'abbina' ? d.coppie.map(([s, x]) => `${s}:${x}`) : d.corrette
function corretta (d, scelte) {
  const giuste = chiave(d)
  if (d.tipo === 'ordina') return scelte.length === giuste.length && scelte.every((x, i) => x === giuste[i])
  const a = [...new Set(scelte)].sort()
  const b = [...giuste].sort()
  return a.length === b.length && a.every((x, i) => x === b[i])
}
const percento = (giuste, totale) => totale ? Math.round((100 * giuste) / totale) : 0
// le soglie si applicano alla percentuale vera, non arrotondata (74,5% non è 75%)
const esitoDa = (giuste, totale) => { const p = totale ? (100 * giuste) / totale : 0; return p >= SOGLIA_RAGGIUNTO ? 'raggiunto' : p >= SOGLIA_DA_RIFARE ? 'da approfondire' : 'da rifare' }

const sconosciute = []
const date = new Map()
for (const r of ingresso.risposte) {
  const d = perId.get(r.domanda)
  if (!ammessa(d)) sconosciute.push(r.domanda)
  else date.set(d.id, r)
}
// il test ha sempre tutte le sue domande; la verifica quelle proposte (se l'agente le dice) più quelle con una risposta
const proposte = (ingresso.proposte ?? []).filter((id) => ammessa(perId.get(id)))
const domande = prova === 'test' ? banca.filter((d) => d.uso === 'test')
  : [...new Set([...proposte, ...date.keys()])].map((id) => perId.get(id))

const righe = domande.map((d) => {
  const r = date.get(d.id)
  const scelte = r?.scelte ?? []
  const ok = scelte.length > 0 && corretta(d, scelte)
  const riga = { domanda: d.id, obiettivo: d.obiettivo, corretta: ok, risposta_data: scelte.length > 0,
    applicazione: !!d.applicazione, rilancio: !!r?.rilancio, risposta_giusta: chiave(d), spiegazione: d.spiegazione }
  if (r && 'sicuro' in r) riga.sicuro = r.sicuro
  if (!ok && scelte.length === 1 && d.errori?.[scelte[0]]) riga.lacuna = d.errori[scelte[0]]
  return riga
})

const giuste = righe.filter((x) => x.corretta).length
const totale = righe.length
const senzaRisposta = righe.filter((x) => !x.risposta_data).length
const interrotta = totale === 0 || senzaRisposta > totale / 2
const percentuale = percento(giuste, totale)
let esito = interrotta ? null : esitoDa(giuste, totale)
let motivo = interrotta ? 'mancano le risposte a più della metà delle domande: nessun esito' : `${percentuale}% di risposte corrette`
if (prova === 'verifica' && esito === 'raggiunto') {
  // verifica-formativa: per «raggiunto» servono anche le domande di applicazione giuste
  // e non più della metà delle risposte giuste ottenute dopo un rilancio
  if (righe.some((x) => x.applicazione && !x.corretta)) {
    esito = 'da approfondire'; motivo += ', ma la domanda di applicazione è errata'
  } else if (righe.filter((x) => x.corretta && x.rilancio).length > giuste / 2) {
    esito = 'da approfondire'; motivo += ', ma più della metà delle risposte giuste è arrivata dopo un rilancio'
  }
}

const perObiettivo = {}
for (const x of righe) {
  const o = (perObiettivo[x.obiettivo] ??= { giuste: 0, totale: 0 })
  o.totale += 1
  if (x.corretta) o.giuste += 1
}
for (const o of Object.values(perObiettivo)) {
  o.percentuale = percento(o.giuste, o.totale)
  o.esito = interrotta ? null : esitoDa(o.giuste, o.totale)
}
if (prova === 'verifica' && Object.keys(perObiettivo).length === 1 && esito) Object.values(perObiettivo)[0].esito = esito

const uscita = { prova, punteggio: `${giuste} su ${totale}`, giuste, totale, percentuale, esito,
  interrotta, motivo, per_obiettivo: perObiettivo, domande: righe, sconosciute }
// il percorso lo decide una regola fissa, uguale per tutti: per saltare servono almeno due domande, tutte giuste
if (prova === 'diagnosi') uscita.percorso = interrotta || giuste === 0 ? 'intero' : giuste === totale && totale >= 2 ? 'salta' : 'corto'
// i concetti da fare: anche questa è una regola fissa. Una risposta sbagliata manda al concetto della domanda, oppure,
// se il corso lo dice, al concetto che l'opzione scelta rivela. Un concetto senza domande resta da fare:
// nessuno ha verificato che il discente lo sappia.
const obiettivo = prova === 'diagnosi' && !interrotta ? percorso.obiettivi.find((o) => o.id === righe[0].obiettivo) : null
if (obiettivo?.concetti?.length) {
  const perDomanda = new Map((obiettivo.sai ?? []).map((s) => [s.domanda, s]))
  const tutti = obiettivo.concetti.map((c) => c.id)
  const coperti = new Set()
  const sbagliati = new Set()
  for (const x of righe) {
    const s = perDomanda.get(x.domanda)
    if (!s) continue
    for (const c of s.concetti ?? []) coperti.add(c)
    if (x.corretta) continue
    const mirati = (date.get(x.domanda)?.scelte ?? []).flatMap((o) => s.per_opzione?.[o] ?? [])
    for (const c of (mirati.length ? mirati : s.concetti ?? [])) sbagliati.add(c)
  }
  const daFare = tutti.filter((c) => sbagliati.has(c) || !coperti.has(c))
  uscita.concetti = { da_fare: daFare, saputi: tutti.filter((c) => !daFare.includes(c)) }
  uscita.percorso = daFare.length === 0 ? 'salta' : daFare.length === tutti.length ? 'intero' : 'corto'
}
process.stdout.write(JSON.stringify(uscita))
