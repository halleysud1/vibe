// Il ponte del banco: fa la parte della piattaforma. Lega i campi data-lavoro, manda al banco ciò che fa il discente
// e mette nella pagina ciò che il tutor risponde (window.__tutor).
(() => {
  const q = s => document.querySelector(s);
  const el = n => q('[data-lavoro="' + n + '"]');
  const ascolta = [], dati = [];
  let somma = {}, occupato = false, numero = 0, legato = false;
  const emetti = e => ascolta.slice().forEach(f => { try { f(e); } catch (x) { console.error(x); } });
  function campi() {
    document.querySelectorAll('[data-lavoro-campo]').forEach(e => {
      const v = e.dataset.lavoroCampo.split('.').reduce((o, k) => (o && typeof o === 'object' ? o[k] : undefined), somma);
      if (v === undefined) return;
      const t = v === null ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v);
      e.textContent = t; e.dataset.valore = t;
    });
  }
  function archivia() {
    const r = el('risposta'), s = el('storia');
    if (!r || !s || !r.childNodes.length) return;
    const a = document.createElement('div'); a.dataset.lavoroChi = 'agente'; a.append(...r.childNodes); s.append(a);
  }
  function stato(v, testo) {
    occupato = v;
    const st = el('stato'), b = el('invia');
    if (st) { st.textContent = v ? (testo || 'Il tutor sta leggendo…') : ''; if (v) st.dataset.attivo = ''; else delete st.dataset.attivo; }
    if (b) b.disabled = v;
    emetti({ tipo: 'stato', occupato: v });
    if (!v) emetti({ tipo: 'fine' });
  }
  function manda(tipo, corpo) {
    stato(true);
    fetch('/evento', { method: 'POST', body: JSON.stringify({ n: ++numero, tipo, corpo }) }).catch(e => console.error('banco', e));
    return Promise.resolve(true);
  }
  function scrivi(testo) {
    testo = String(testo || '').trim();
    if (occupato || !testo) return Promise.resolve(false);
    archivia();
    const s = el('storia');
    if (s) { const a = document.createElement('div'); a.dataset.lavoroChi = 'persona'; a.textContent = testo; s.append(a); emetti({ tipo: 'storia' }); }
    return manda('messaggio', testo);
  }
  window.lavoro = {
    invia: d => manda('dati', d),
    consegna: d => manda('consegna', d),
    scrivi,
    ascolta(f) { ascolta.push(f); return () => { const i = ascolta.indexOf(f); if (i >= 0) ascolta.splice(i, 1); }; },
    suDati(f) { dati.push(f); if (Object.keys(somma).length) f(somma); return () => {}; },
  };
  function lega() {
    if (legato) return;
    const c = el('domanda'), b = el('invia');
    if (!c || !b) return;
    legato = true;
    const invio = () => { const t = c.value.trim(); if (!t) return; scrivi(t).then(ok => { if (ok) { c.value = ''; c.dispatchEvent(new Event('input')); } }); };
    c.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); invio(); } });
    b.addEventListener('click', invio);
  }
  document.addEventListener('DOMContentLoaded', lega);
  // il testo del tutor: paragrafi separati da una riga vuota, **grassetto**
  function paragrafo(t) {
    const p = document.createElement('p');
    t.split(/(\*\*[^*]+\*\*)/).forEach(z => {
      if (/^\*\*[^*]+\*\*$/.test(z)) { const b = document.createElement('strong'); b.textContent = z.slice(2, -2); p.append(b); }
      else if (z) p.append(document.createTextNode(z));
    });
    return p;
  }
  let coda = Promise.resolve();
  window.__tutor = {
    // passi: elenco di { dati: {...} } (aggiorna_pagina) e { testo: '...' } (messaggio), nell'ordine in cui il tutor li manda
    rispondi(passi) {
      coda = coda.then(async () => {
        lega(); stato(true, 'Il tutor scrive');
        // come in piattaforma, il testo nuovo si aggiunge in coda a «risposta»: l'elemento si svuota solo quando il
        // discente manda un messaggio con lavoro.scrivi. Tocca alla pagina mostrare solo il pezzo nuovo.
        for (const p of passi) {
          if (p.dati) { somma = Object.assign({}, somma, p.dati); campi(); dati.slice().forEach(f => { try { f(p.dati); } catch (x) { console.error('aggiorna_pagina', x); } }); }
          if (p.testo) {
            for (const t of String(p.testo).split(/\n\s*\n/)) {
              const finale = paragrafo(t.trim()), vivo = document.createElement('p');
              el('risposta').append(vivo);
              const parole = t.trim().replace(/\*\*/g, '').split(' ');
              for (let i = 0; i < parole.length; i++) { vivo.textContent += (i ? ' ' : '') + parole[i]; emetti({ tipo: 'testo' }); await new Promise(r => setTimeout(r, 12)); }
              vivo.replaceWith(finale);
            }
          }
          await new Promise(r => setTimeout(r, 120));
        }
        stato(false);
      });
      return 'in coda';
    },
    somma: () => somma,
  };
  // le risposte del tutor arrivano dal banco (rispondi.py le scrive in un file): così arrivano a ogni pagina aperta,
  // in qualunque browser. Le risposte di prima del caricamento non si ripetono.
  let lette = -1;
  async function leggi() {
    try {
      const righe = (await (await fetch('/__risposte', { cache: 'no-store' })).text()).split('\n').filter(Boolean);
      if (lette < 0) lette = righe.length;
      while (lette < righe.length) window.__tutor.rispondi(JSON.parse(righe[lette++]));
    } catch (x) { console.error('banco', x); }
    setTimeout(leggi, 400);
  }
  leggi();
})();
