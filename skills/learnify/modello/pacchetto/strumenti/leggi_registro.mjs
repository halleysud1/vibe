// Rilegge il registro della sessione (registro.json nella cartella di lavoro).
// Ingresso: {formato?: "sintesi"|"completo"|"riepilogo"}. Uscita: {sintesi} | {registro} | {riepilogo}.
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

const file = join(process.env.AGENTE_LAVORO ?? '.', 'registro.json')
const percorso = JSON.parse(readFileSync(join(process.env.AGENTE_PACCHETTO, 'risorse', 'percorso.json'), 'utf8'))
const { formato = 'sintesi' } = JSON.parse(readFileSync(0, 'utf8'))
const vuoto = !existsSync(file)
const r = vuoto ? {} : JSON.parse(readFileSync(file, 'utf8'))

function sintesi () {
  if (vuoto) return 'Il registro è vuoto: niente è stato registrato in questo lancio.'
  const ob = percorso.obiettivi.map((o) => {
    const x = r.obiettivi?.[o.id] ?? {}
    return `${o.id} ${x.esito ?? (x.livello_iniziale ? `da fare (livello ${x.livello ?? x.livello_iniziale})` : 'da fare')}`
  })
  const parti = [`Stato: ${r.stato ?? 'avvio'}${r.obiettivo ? ` su ${r.obiettivo}` : ''}${r.skill ? ` (${r.skill})` : ''}.`,
    `Obiettivi: ${ob.join(', ')}.`]
  if (typeof r.inizio === 'number' && r.inizio > 0) {
    parti.push(`Tempo trascorso: ${Math.floor((Date.now() - r.inizio) / 60000)} minuti (senza limite rigido).`)
  }
  if (r.binario) parti.push(`Binario: ${r.binario}.`)
  if (r.preferenza_formato) parti.push(`Formato preferito: ${r.preferenza_formato}.`)
  if (r.test?.esito) parti.push(`Test finale: ${r.test.esito}.`)
  return parti.join(' ')
}

function riepilogo () {
  const ns = 'non svolto'
  const elenco = (x) => (Array.isArray(x) && x.length ? x.join('; ') : 'nessuno')
  const righe = [
    'RIEPILOGO-FORMAZIONE',
    `corso: ${percorso.corso} | versione: ${percorso.versione} | modalità: agente`,
    `percorso: ${r.test?.esito ? 'completato' : 'parziale'}`,
    'obiettivo | livello iniziale | esito | affidabilità | tentativi',
    ...percorso.obiettivi.map((o) => {
      const x = r.obiettivi?.[o.id] ?? {}
      return `${o.id} | ${x.livello_iniziale ?? ns} | ${x.esito ?? ns} | ${x.affidabilita ?? ns} | ${x.tentativi ?? 0}`
    }),
    `binario: ${r.binario ?? 'standard'}`,
    r.test?.esito ? `test finale: ${r.test.esito}${r.test.lode ? ' con lode' : ''} | verificato | ${r.test.punteggio ?? ''}`.trim() : `test finale: ${ns}`,
    `da riprendere: ${elenco(r.da_riprendere)}`,
    `argomenti non coperti: ${elenco(r.argomenti_non_coperti)}`,
    `gradimento: ${r.gradimento?.voto ?? 'non dato'} | ${r.gradimento?.commento ?? '—'}`
  ]
  return righe.join('\n')
}

const uscita = formato === 'completo' ? { registro: r } : formato === 'riepilogo' ? { riepilogo: riepilogo() } : { sintesi: sintesi() }
process.stdout.write(JSON.stringify(uscita))
