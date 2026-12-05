// Il giro automatico: fa da solo tutto ciò che la pagina sa fare senza il tutor, in ogni argomento.
// Si lancia aprendo /banco.html?giro. Per ogni esercizio: ogni risposta sbagliata almeno una volta (deve comparire il
// suo riscontro), l'indizio, e la fine, una volta con la risposta giusta e una volta con «Mostra la soluzione».
// Si ferma dove serve il tutor (caso aperto, verifica). Il risultato è in window.__giro e in un riquadro in alto.
// Non prova il tutor, né i video e gli audio: quelli si provano a mano.
(() => {
  const R = { finito: false, argomenti: 0, passi: 0, esercizi: {}, sbagli: 0, riscontri: 0, indizi: 0, soluzioni: 0, mancano: [], errori: [] };
  window.__giro = R;
  window.addEventListener('error', (e) => R.errori.push(String(e.message)));
  const stampa = console.error;
  console.error = (...a) => { R.errori.push(a.map(String).join(' ')); stampa(...a); };
  const pausa = (ms = 25) => new Promise((r) => setTimeout(r, ms));
  const tutti = (s, r = document) => [...r.querySelectorAll(s)];
  const vista = () => document.querySelector('.vista.visibile');
  const conta = (tipo) => { R.esercizi[tipo] = (R.esercizi[tipo] || 0) + 1; };
  const manca = (dove, che) => R.mancano.push(dove + ': ' + che);
  let alterna = 0;   // una volta si finisce con la risposta giusta, una volta con la soluzione

  // i contenuti della pagina: le domande e gli esercizi, per id
  const D = {}, E = {};
  function leggi () {
    for (const a of JSON.parse(document.getElementById('contenuti').textContent).argomenti) {
      for (const d of (a.video || {}).domande || []) D[d.id] = d;
      for (const b of a.spiegazione.blocchi) if (b.tipo === 'domanda') D[b.domanda.id] = b.domanda;
      for (const e of a.prova || []) { E[e.id] = e; for (const d of e.domande || []) D[d.id] = d; }
    }
  }
  const premi = async (b) => { if (b && !b.disabled) { b.click(); await pausa(); return true; } return false; };
  async function indizio (box, dove, atteso) {
    const b = box.querySelector(':scope > .aiuti [data-aiuto="indizio"]');
    if (!b) return manca(dove, 'non ha il pulsante «Un indizio»');
    await premi(b); R.indizi++;
    if (!box.textContent.includes(atteso)) manca(dove, 'l\'indizio non compare');
  }
  async function soluzione (box, dove) {
    const b = box.querySelector(':scope > .aiuti [data-aiuto="soluzione"]');
    if (!b) return manca(dove, 'non ha il pulsante «Mostra la soluzione»');
    await premi(b); R.soluzioni++;
  }
  const sbagliato = (dove, contenitore, atteso) => {
    R.sbagli++;
    if (atteso && contenitore.textContent.includes(atteso)) R.riscontri++;
    else manca(dove, 'dopo una risposta sbagliata non compare il suo riscontro');
  };

  async function domanda (box) {
    const d = D[box.dataset.id], dove = 'domanda ' + box.dataset.id;
    if (!d) return manca(dove, 'non è fra i contenuti');
    conta(d.tipo);
    const ris = d.riscontri || {}, esito = box.querySelector(':scope > [data-esito]');
    const conSoluzione = alterna++ % 2 === 1;
    const controlla = () => premi(box.querySelector('[data-controlla]'));
    if (d.tipo === 'singola') {
      for (const o of d.opzioni) if (!d.corrette.includes(o.id)) { await premi(box.querySelector('[data-opzione="' + o.id + '"]')); sbagliato(dove + ', opzione ' + o.id, esito, ris[o.id]); }
      await indizio(box, dove, d.indizio);
      if (conSoluzione) await soluzione(box, dove); else await premi(box.querySelector('[data-opzione="' + d.corrette[0] + '"]'));
    } else if (d.tipo === 'multipla') {
      for (const o of d.opzioni) if (!d.corrette.includes(o.id)) { await premi(box.querySelector('[data-opzione="' + o.id + '"]')); await controlla(); sbagliato(dove + ', opzione ' + o.id, esito, ris[o.id]); }
      await indizio(box, dove, d.indizio);
      if (conSoluzione) await soluzione(box, dove);
      else { for (const id of d.corrette) await premi(box.querySelector('[data-opzione="' + id + '"]')); await controlla(); }
    } else if (d.tipo === 'abbina') {
      const coppie = new Map(d.coppie);
      for (const riga of tutti('.coppia', box)) await premi(tutti('button', riga).find((b) => b.dataset.opzione !== coppie.get(riga.dataset.voce)));
      await controlla();
      for (const riga of tutti('.coppia', box)) sbagliato(dove + ', voce ' + riga.dataset.voce, riga, ris[riga.dataset.voce]);
      await indizio(box, dove, d.indizio);
      if (conSoluzione) await soluzione(box, dove);
      else { for (const riga of tutti('.coppia', box)) await premi(riga.querySelector('[data-opzione="' + coppie.get(riga.dataset.voce) + '"]')); await controlla(); }
    } else if (d.tipo === 'ordina') {
      const ora = () => tutti('.ordina-voce', box).map((v) => v.dataset.voce);
      await controlla();
      const k = ora().findIndex((id, i) => id !== d.ordine[i]);
      sbagliato(dove + ', voce ' + ora()[k], esito, ris[ora()[k]]);
      await indizio(box, dove, d.indizio);
      if (conSoluzione) await soluzione(box, dove);
      else {
        for (let p = 0; p < d.ordine.length; p++) for (let i = ora().indexOf(d.ordine[p]); i > p; i--) await premi(tutti('.ordina-voce', box)[i].querySelector('[data-sposta="su"]'));
        await controlla();
      }
    }
    if (!esito.classList.contains(conSoluzione ? 'medio' : 'ok')) manca(dove, 'non si chiude ' + (conSoluzione ? 'con la soluzione' : 'con la risposta giusta'));
  }

  async function note (box) {
    const e = E[box.dataset.id], dove = 'esercizio ' + box.dataset.id;
    conta('note');
    const righe = tutti('[data-riga]', box);
    await indizio(box, dove, e.indizio);
    for (const [i, nodo] of righe.entries()) {
      if (i === 0 && righe.length > 1) continue;   // la prima riga resta per «Mostra la soluzione»
      const r = e.righe.find((y) => y.id === nodo.dataset.riga);
      await premi(nodo.querySelector('[data-scelta="' + (r.errore ? 'bene' : 'male') + '"]'));
      if (nodo.classList.contains('no')) sbagliato(dove + ', riga ' + r.id, nodo, r.spiegazione); else manca(dove + ', riga ' + r.id, 'la scelta sbagliata non è segnata');
      await premi(nodo.querySelector('[data-scelta="' + (r.errore ? 'male' : 'bene') + '"]'));
      if (!nodo.classList.contains('ok')) manca(dove + ', riga ' + r.id, 'la scelta giusta non è segnata');
    }
    if (righe.length > 1) { await soluzione(box, dove); if (!righe[0].classList.contains('sol')) manca(dove, 'la soluzione non compare'); }
  }

  async function classifica (box) {
    const e = E[box.dataset.id], dove = 'esercizio ' + box.dataset.id;
    conta('classifica');
    const info = box.querySelector(':scope > [data-esito]'), gruppo = (id) => box.querySelector('[data-gruppo="' + id + '"]');
    await indizio(box, dove, e.indizio);
    for (const [i, v] of e.voci.entries()) {
      const voce = box.querySelector('[data-voce="' + v.id + '"]');
      if (i === e.voci.length - 1 && e.voci.length > 1) break;   // l'ultima voce resta per «Mostra la soluzione»
      for (const g of e.gruppi) if (g.id !== v.gruppo) { await premi(voce); await premi(gruppo(g.id)); sbagliato(dove + ', voce ' + v.id + ' in ' + g.id, info, v.riscontro); }
      await premi(voce); await premi(gruppo(v.gruppo));
      if (!voce.classList.contains('a-posto')) manca(dove + ', voce ' + v.id, 'messa nel gruppo giusto non resta a posto');
    }
    if (e.voci.length > 1) await soluzione(box, dove);
    if (tutti('.voce.a-posto', box).length !== e.voci.length) manca(dove, 'alla fine non tutte le voci sono a posto');
  }

  async function mappa (box) {
    const e = E[box.dataset.id], dove = 'esercizio ' + box.dataset.id;
    conta('mappa');
    const info = box.querySelector('.info-mappa');
    await indizio(box, dove, e.indizio);
    const daFare = e.nodi.filter((n) => n.scelte);
    for (const [i, n] of daFare.entries()) {
      if (i === daFare.length - 1 && daFare.length > 1) break;   // l'ultimo riquadro resta per «Mostra la soluzione»
      const sbagliata = () => tutti('[data-nodo="' + n.id + '"] button', box).find((b) => !b.disabled && b.textContent !== n.etichetta);
      for (let b = sbagliata(); b; b = sbagliata()) { await premi(b); R.sbagli++; if (info.textContent.startsWith('Non è')) R.riscontri++; else manca(dove + ', riquadro ' + n.id, 'dopo una scelta sbagliata non compare il riscontro'); }
      await premi(tutti('[data-nodo="' + n.id + '"] button', box).find((b) => b.textContent === n.etichetta));
    }
    if (daFare.length > 1) await soluzione(box, dove);
    if (box.querySelector('.nodo.da-trovare')) manca(dove, 'alla fine resta un riquadro da completare');
  }

  async function scenario (box) {
    const dove = 'esercizio ' + box.dataset.id;
    conta('scenario');
    for (const quale of ['prima', 'ultima']) {
      for (let k = 0; k < 30; k++) {
        const scelte = tutti('.scena-nodo:last-child .opzione', box).filter((b) => !b.disabled);
        if (!scelte.length) break;
        await premi(quale === 'prima' ? scelte[0] : scelte[scelte.length - 1]);
        if (!tutti('.scena-nodo .esito', box).length) manca(dove, 'dopo una scelta non compare il commento');
      }
      const rifai = box.querySelector('[data-rifai]');
      if (!rifai) { manca(dove, 'la strada «' + quale + ' scelta» non arriva a una fine'); break; }
      if (quale === 'prima') await premi(rifai);
    }
  }

  async function esempio (box) {
    conta('esempio');
    for (let k = 0; k < 30 && await premi(box.querySelector('button.tenue')); k++);
  }

  const FA = { domanda, note, classifica, mappa, scenario, esempio };
  async function passo () {
    for (const box of tutti('[data-prova]', vista())) {
      if (box.closest('.fuori') || !FA[box.dataset.prova]) continue;
      try { await FA[box.dataset.prova](box); } catch (x) { R.errori.push(box.dataset.prova + ' ' + (box.dataset.id || '') + ': ' + x.message); }
    }
    R.passi++;
  }

  async function giro () {
    leggi();
    await pausa(400);
    const quanti = JSON.parse(document.getElementById('contenuti').textContent).argomenti.length;
    for (let i = 0; i < quanti; i++) {
      await premi(document.getElementById('vai-indice'));
      await premi(tutti('.voce-indice')[i]);
      R.argomenti++;
      for (let k = 0; k < 60; k++) {
        const v = vista(), id = v.dataset.passo;
        const nonSo = tutti('button.tenue', v).find((b) => /^Non lo so/.test(b.textContent) && !b.classList.contains('nascosto'));
        if ((id === 'sai' || id === 'problema') && nonSo) { await premi(nonSo); continue; }
        if (id === 'aperta' || id === 'verifica') break;   // da qui serve il tutor
        await passo();
        const avanti = document.getElementById('avanti');
        if (!/^Avanti/.test(avanti.textContent) || !(await premi(avanti))) break;
      }
    }
    R.finito = true;
    const righe = ['Giro automatico: ' + R.argomenti + ' argomenti, ' + R.passi + ' passi.',
      'Esercizi: ' + (Object.entries(R.esercizi).map(([t, n]) => n + ' ' + t).join(', ') || 'nessuno') + '.',
      'Risposte sbagliate provate: ' + R.sbagli + ', con il loro riscontro: ' + R.riscontri + '. Indizi: ' + R.indizi + '. Soluzioni: ' + R.soluzioni + '.',
      R.mancano.length ? 'MANCA: ' + R.mancano.join(' | ') : 'Non manca niente.',
      R.errori.length ? 'ERRORI: ' + R.errori.join(' | ') : 'Nessun errore nella console.'];
    R.testo = righe.join('\n');
    const esito = document.createElement('pre');
    esito.id = 'giro-esito';
    esito.style.cssText = 'position:fixed;left:8px;top:8px;right:8px;z-index:99;margin:0;padding:10px 14px;background:#fff;border:2px solid #333;border-radius:8px;font:13px/1.4 monospace;white-space:pre-wrap;max-height:40%;overflow:auto';
    esito.textContent = R.testo;
    document.body.append(esito);
    console.log(R.testo);
  }
  window.addEventListener('load', () => giro().catch((x) => { R.errori.push('il giro si è fermato: ' + x.message); R.finito = true; }));
})();
