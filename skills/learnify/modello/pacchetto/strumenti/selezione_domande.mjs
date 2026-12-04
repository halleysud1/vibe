// Sceglie domande dalla banca del corso (risorse/domande.json) per un uso e per degli obiettivi.
// Ingresso: {uso: "diagnosi"|"verifica"|"test", obiettivi: [id], numero?, applicazione?, gia_usate?: [id]}
// Uscita: {domande: [{id, obiettivo, tipo, testo, opzioni, applicazione}], mancano: [{obiettivo, chieste, trovate}]}
// Non restituisce mai la chiave di correzione né la spiegazione.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const ingresso = JSON.parse(readFileSync(0, 'utf8'))
const banca = JSON.parse(readFileSync(join(process.env.AGENTE_PACCHETTO, 'risorse', 'domande.json'), 'utf8')).domande
// Le domande senza chiave. Per «ordina» le opzioni partono in un ordine scelto dal seme della domanda: con tre voci o
// più mai quello giusto, con due a caso (altrimenti «scambiale» sarebbe sempre la risposta). Per «abbina» si dice quali
// opzioni stanno a sinistra, e la colonna di destra arriva mescolata, mai nell'ordine delle coppie.
function semeDi (id) { return [...id].reduce((h, c) => Math.imul(h ^ c.charCodeAt(0), 16777619) >>> 0, 2166136261) }
function mescola (elenco, seme) {
  const copia = [...elenco]
  for (let i = copia.length - 1; i > 0; i--) {
    seme = (Math.imul(seme, 1103515245) + 12345) >>> 0
    const j = seme % (i + 1);
    [copia[i], copia[j]] = [copia[j], copia[i]]
  }
  return [copia, seme]
}
function senzaOrdine (elenco, giusto, seme) {
  // un ordine diverso da quello giusto; con due voci il seme decide se scambiarle
  if (elenco.length === 2) return (seme >>> 3) % 2 ? [elenco[1], elenco[0]] : [...elenco]
  for (let t = 0; t < 20; t++) {
    let copia; [copia, seme] = mescola(elenco, seme)
    if (copia.map((o) => o.id).join('|') !== giusto.join('|')) return copia
  }
  return [...elenco.slice(1), elenco[0]]
}
function senzaChiave (d) {
  const fuori = { id: d.id, obiettivo: d.obiettivo, tipo: d.tipo, testo: d.testo, opzioni: d.opzioni, applicazione: !!d.applicazione }
  const seme = semeDi(d.id)
  if (d.tipo === 'ordina' && d.opzioni.length > 1) {
    const perId = new Map(d.opzioni.map((o) => [o.id, o]))
    fuori.opzioni = senzaOrdine(d.ordine.map((id) => perId.get(id)), d.ordine, seme)
  }
  if (d.tipo === 'abbina') {
    fuori.sinistra = d.coppie.map(([s]) => s)
    const sinistre = d.opzioni.filter((o) => fuori.sinistra.includes(o.id))
    const destreGiuste = d.coppie.map(([, x]) => x)
    const destre = d.opzioni.filter((o) => !fuori.sinistra.includes(o.id))
    const ordinate = [...destreGiuste.map((id) => destre.find((o) => o.id === id)), ...destre.filter((o) => !destreGiuste.includes(o.id))]
    fuori.opzioni = [...sinistre, ...senzaOrdine(ordinate, ordinate.map((o) => o.id), seme)]
  }
  return fuori
}
// «<» come \u003c: l'uscita finisce dentro uno <script> della pagina, e un «</script>» nel testo la romperebbe
const scrivi = (x) => process.stdout.write(JSON.stringify(x).replace(/</g, '\\u003c'))

const { uso } = ingresso
if (uso === 'test') {
  // il test finale è uguale per tutti: tutte le sue domande, nell'ordine della banca
  scrivi({ domande: banca.filter((d) => d.uso === 'test').map(senzaChiave), mancano: [] })
  process.exit(0)
}

const usate = new Set(ingresso.gia_usate ?? [])
const numero = ingresso.numero ?? (uso === 'verifica' ? 4 : 1)
const minimoApplicazione = Math.min(ingresso.applicazione ?? (uso === 'verifica' ? 1 : 0), numero)
const domande = []
const mancano = []
if (!Array.isArray(ingresso.obiettivi) || !ingresso.obiettivi.length) {
  scrivi({ domande: [], mancano: [], avviso: 'per la diagnosi e la verifica servono gli obiettivi' })
  process.exit(0)
}
for (const obiettivo of ingresso.obiettivi) {
  const libere = banca.filter((d) => d.uso === uso && d.obiettivo === obiettivo && !usate.has(d.id))
  // prima le domande di applicazione che servono, poi le altre, sempre nell'ordine della banca
  const diApplicazione = libere.filter((d) => d.applicazione).slice(0, minimoApplicazione)
  const altre = libere.filter((d) => !diApplicazione.includes(d))
  const scelte = new Set([...diApplicazione, ...altre.slice(0, numero - diApplicazione.length)])
  const ordinate = libere.filter((d) => scelte.has(d))
  if (ordinate.length < numero) mancano.push({ obiettivo, chieste: numero, trovate: ordinate.length })
  if (diApplicazione.length < minimoApplicazione) mancano.push({ obiettivo, applicazione: minimoApplicazione, trovate: diApplicazione.length })
  domande.push(...ordinate.map(senzaChiave))
}
scrivi({ domande, mancano })
