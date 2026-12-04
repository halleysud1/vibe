// Aggiunge un aggiornamento al registro della sessione (registro.json nella cartella di lavoro).
// Unione: «obiettivi» per obiettivo, le liste in coda senza doppioni, gli oggetti campo per campo, il resto sostituito.
// Ingresso: {aggiornamento: {...}}. Uscita: {sintesi}.
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const file = join(process.env.AGENTE_LAVORO ?? '.', 'registro.json')
const percorso = JSON.parse(readFileSync(join(process.env.AGENTE_PACCHETTO, 'risorse', 'percorso.json'), 'utf8'))
const registro = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : {}
const { aggiornamento } = JSON.parse(readFileSync(0, 'utf8'))

const oggetto = (x) => x !== null && typeof x === 'object' && !Array.isArray(x)
for (const [k, v] of Object.entries(aggiornamento)) {
  if (k === 'obiettivi' && oggetto(v)) {
    registro.obiettivi ??= {}
    for (const [ob, campi] of Object.entries(v)) registro.obiettivi[ob] = { ...registro.obiettivi[ob], ...campi }
  } else if (Array.isArray(v) && Array.isArray(registro[k])) {
    for (const x of v) if (!registro[k].some((y) => JSON.stringify(y) === JSON.stringify(x))) registro[k].push(x)
  } else if (oggetto(v) && oggetto(registro[k])) {
    registro[k] = { ...registro[k], ...v }
  } else {
    registro[k] = v
  }
}
writeFileSync(file, JSON.stringify(registro, null, 1))

// la sintesi è la stessa di leggi_registro (gli script non si importano a vicenda: un file ciascuno)
function sintesi (r) {
  const ob = percorso.obiettivi.map((o) => {
    const x = r.obiettivi?.[o.id] ?? {}
    return `${o.id} ${x.esito ?? (x.livello_iniziale ? `da fare (livello ${x.livello ?? x.livello_iniziale})` : 'da fare')}`
  })
  const parti = [`Stato: ${r.stato ?? 'avvio'}${r.obiettivo ? ` su ${r.obiettivo}` : ''}${r.skill ? ` (${r.skill})` : ''}.`,
    `Obiettivi: ${ob.join(', ')}.`]
  if (typeof r.inizio === 'number' && r.inizio > 0) {
    parti.push(`Tempo trascorso: ${Math.floor((Date.now() - r.inizio) / 60000)} minuti (senza limite rigido).`)
  }
  if (r.preferenza_formato) parti.push(`Formato preferito: ${r.preferenza_formato}.`)
  if (r.test?.esito) parti.push(`Test finale: ${r.test.esito}.`)
  return parti.join(' ')
}
process.stdout.write(JSON.stringify({ sintesi: sintesi(registro) }))
