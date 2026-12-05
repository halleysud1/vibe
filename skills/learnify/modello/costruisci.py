#!/usr/bin/env python3
"""Costruisce il pacchetto di un corso a partire dal modello di learnify.

Uso:  python costruisci.py <cartella del corso> [<cartella del pacchetto>] [--zip]

La cartella del corso contiene i contenuti scritti per il corso (vedi references/modello.md):
  corso.json       titolo, presentazione, moduli, unità, scelte del corso            (serve)
  domande.json     la banca delle domande di diagnosi, verifica e test               (serve)
  unita/<id>.json  i contenuti di ogni unità                                         (serve)
  aspetto.json     colori, carattere, logo                                           (facoltativo)
  scheda.md        che cosa si insegna: diventa la skill «corso» del tutor           (serve al tutor)
  ISTRUZIONI.md    la regia del tutor, se quella generata dal modello è stata riscritta
  agente.json      la scheda dell'agente, se quella generata non basta
  ritocchi.json    le sostituzioni approvate nella rilettura: [{"da", "a", "perche"}]
  video/           i video e gli audio delle unità
  risorse/         altri file da mettere nel pacchetto così come sono

Senza la cartella del pacchetto, il pacchetto va in «pacchetto» accanto alla cartella del corso.
Il programma si ferma al primo giro di controlli se trova errori; gli avvisi non lo fermano.
Solo libreria standard, Python 3.9 o successivo.
"""
import base64, hashlib, html, json, mimetypes, re, shutil, sys, zipfile
from pathlib import Path

MODELLO = Path(__file__).resolve().parent
errori, avvisi = [], []
CORSO_DIR = None        # la cartella del corso
DA_COPIARE = []         # i video e gli audio da mettere nel pacchetto
AUDIO = (".m4a", ".mp3", ".wav", ".ogg", ".oga", ".aac", ".flac", ".wma")
INTERO_FINO_A = 60_000_000   # un file a brani più leggero di così la pagina lo scarica per intero, una volta sola
BRANO_LUNGO = 180            # secondi: oltre, il programma avvisa


def leggi_json(p):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errori.append(f"manca il file {p.name}")
    except json.JSONDecodeError as e:
        errori.append(f"{p.name}: JSON non valido ({e})")
    return None


# ---------- le domande ----------
TIPI = ("singola", "multipla", "abbina", "ordina")


def controlla_domanda(q, dove, con_spiegazione=True):
    """Una domanda, della banca o del contenuto: la forma e la chiave."""
    i = q.get("id", "?")
    if q.get("tipo") not in TIPI:
        errori.append(f"{dove}: la domanda {i} ha il tipo «{q.get('tipo')}»; i tipi sono {', '.join(TIPI)}"); return False
    if not q.get("testo") or not q.get("opzioni"):
        errori.append(f"{dove}: alla domanda {i} manca il testo o mancano le opzioni"); return False
    ids = [o.get("id") for o in q["opzioni"]]
    if len(set(ids)) != len(ids):
        errori.append(f"{dove}: la domanda {i} ha due opzioni con lo stesso id")
    if q["tipo"] in ("singola", "multipla"):
        giuste = q.get("corrette") or []
        if not giuste or set(giuste) - set(ids):
            errori.append(f"{dove}: la domanda {i} non ha «corrette», o cita un'opzione che non c'è")
        if q["tipo"] == "singola" and len(giuste) > 1:
            errori.append(f"{dove}: la domanda {i} è «singola» ma ha più risposte giuste")
        if not 2 <= len(ids) <= 5:
            avvisi.append(f"{dove}: la domanda {i} ha {len(ids)} opzioni (di solito 3 o 4)")
        lunghe = sorted(q["opzioni"], key=lambda o: len(o.get("testo", "")))
        if q["tipo"] == "singola" and len(lunghe) > 2 and lunghe[-1]["id"] in giuste and len(lunghe[-1]["testo"]) > 2 * len(lunghe[-2]["testo"]):
            avvisi.append(f"{dove}: nella domanda {i} l'opzione giusta è lunga più del doppio delle altre: chi non sa la risposta la indovina")
    elif q["tipo"] == "abbina":
        coppie = q.get("coppie") or []
        if not coppie or any(len(c) != 2 or set(c) - set(ids) for c in coppie):
            errori.append(f"{dove}: la domanda {i} non ha «coppie» valide (elenchi [sinistra, destra] di id di opzioni)")
        if len(coppie) > 6:
            avvisi.append(f"{dove}: la domanda {i} ha {len(coppie)} coppie (al più 6)")
    elif q["tipo"] == "ordina":
        ordine = q.get("ordine") or []
        if sorted(ordine) != sorted(ids):
            errori.append(f"{dove}: nella domanda {i} «ordine» deve contenere tutte le opzioni, una volta sola")
        if len(ordine) > 6:
            avvisi.append(f"{dove}: la domanda {i} ha {len(ordine)} voci da ordinare (al più 6)")
    if con_spiegazione and not q.get("spiegazione"):
        errori.append(f"{dove}: la domanda {i} non ha la spiegazione")
    return True


def domanda_per_imparare(q, dove):
    """Nella pagina con la chiave: è una domanda per imparare, la corregge la pagina."""
    if not controlla_domanda(q, dove):
        return None
    d = {k: q[k] for k in ("id", "tipo", "testo", "opzioni", "spiegazione", "giusta", "indizio", "riscontri") if k in q}
    for k in ("corrette", "coppie", "ordine"):
        if k in q:
            d[k] = q[k]
    # regole L12 e L13 della skill: ogni errore ha il suo riscontro, e nessun esercizio blocca
    i = q.get("id", "?")
    if not q.get("indizio"):
        errori.append(f"{dove}: la domanda {i} non ha «indizio» (porta a metà strada, senza dare la risposta)")
    ids = [o.get("id") for o in q["opzioni"]]
    if q["tipo"] in ("singola", "multipla"):
        servono, che = [x for x in ids if x not in (q.get("corrette") or [])], "ogni opzione sbagliata"
    elif q["tipo"] == "abbina":
        servono, che = [c[0] for c in q.get("coppie") or [] if len(c) == 2], "ogni voce da abbinare"
    else:
        servono, che = (q.get("ordine") or [])[1:], "ogni voce tranne la prima dell'ordine giusto (per chi la mette troppo presto)"
    ris = q.get("riscontri") or {}
    mancano = [x for x in servono if not ris.get(x)]
    if mancano:
        errori.append(f"{dove}: la domanda {i} non ha il riscontro per {', '.join(map(str, mancano))}: «riscontri» vuole un testo per {che}")
    for x in sorted(set(ris) - set(servono)):
        avvisi.append(f"{dove}: nella domanda {i} il riscontro «{x}» non serve: «riscontri» vuole un testo per {che}")
    return d


# ---------- gli esercizi ----------
def seme(s):
    return int(hashlib.md5(s.encode()).hexdigest()[:8], 16)


def esercizio(e, dove):
    """I controlli di un esercizio; poi le due righe che ogni esercizio ha: perché serve e che cosa fare."""
    t, i = e.get("tipo"), e.get("id")
    fuori = _esercizio(e, dove)
    if fuori:
        for k in ("perche", "consegna"):
            if e.get(k):
                fuori[k] = e[k]
        if not e.get("perche"):
            avvisi.append(f"{dove}, esercizio {i}: non ha «perche» (una frase: a che cosa serve questo esercizio)")
        if t in ("note", "mappa", "classifica"):
            if e.get("indizio"):
                fuori["indizio"] = e["indizio"]
            else:
                errori.append(f"{dove}, esercizio {i}: non ha «indizio» (porta a metà strada, senza dare la risposta)")
    return fuori


def _esercizio(e, dove):
    t, i = e.get("tipo"), e.get("id")
    if not i or not e.get("titolo"):
        errori.append(f"{dove}: un esercizio non ha «id» o «titolo»"); return None
    dove = f"{dove}, esercizio {i}"
    if t == "classifica":
        gruppi, voci = e.get("gruppi") or [], e.get("voci") or []
        gid = [g.get("id") for g in gruppi]
        if len(gruppi) < 2 or None in gid or len(set(gid)) != len(gid) or any(not g.get("nome") for g in gruppi):
            errori.append(f"{dove}: servono almeno due gruppi, ognuno con «id» (diverso dagli altri) e «nome»"); return None
        vid = [v.get("id") for v in voci]
        if not voci or None in vid or len(set(vid)) != len(vid):
            errori.append(f"{dove}: ogni voce vuole un «id», diverso dagli altri"); return None
        for v in voci:
            if not v.get("testo") or v.get("gruppo") not in gid:
                errori.append(f"{dove}: la voce {v['id']} vuole «testo» e «gruppo» (l'id di uno dei gruppi)")
            if not v.get("riscontro"):
                errori.append(f"{dove}: la voce {v['id']} non ha «riscontro»: che cosa dire a chi la mette nel gruppo sbagliato, senza dare la soluzione")
            if len(v.get("testo", "")) > 150:
                avvisi.append(f"{dove}: la voce {v['id']} ha {len(v['testo'])} caratteri (al più 150)")
        for g in gid:
            if not any(v.get("gruppo") == g for v in voci):
                avvisi.append(f"{dove}: nessuna voce va nel gruppo {g}")
        if len(gruppi) > 3:
            avvisi.append(f"{dove}: ha {len(gruppi)} gruppi (di solito 2 o 3)")
        if len(voci) > 6:
            avvisi.append(f"{dove}: ha {len(voci)} voci (al più 6)")
        if not e.get("spiegazione"):
            errori.append(f"{dove}: non ha «spiegazione» (la soluzione spiegata: perché ogni voce sta nel suo gruppo)")
        return {"tipo": "classifica", "id": i, "titolo": e["titolo"], "gruppi": [{"id": g["id"], "nome": g["nome"]} for g in gruppi],
                "voci": [{k: v.get(k, "") for k in ("id", "testo", "gruppo", "riscontro")} for v in voci],
                "spiegazione": e.get("spiegazione", ""), **({"giusta": e["giusta"]} if e.get("giusta") else {})}
    if t == "note":
        righe = e.get("righe") or []
        if not righe:
            errori.append(f"{dove}: non ha righe")
        for r in righe:
            if not r.get("id") or not r.get("testo") or not isinstance(r.get("errore"), bool) or not r.get("spiegazione"):
                errori.append(f"{dove}: ogni riga vuole «id», «testo», «errore» (true o false) e «spiegazione»"); break
        if len(righe) > 6:
            avvisi.append(f"{dove}: ha {len(righe)} righe (al più 6)")
        return {k: e[k] for k in ("tipo", "id", "titolo", "contesto", "etichette", "righe") if k in e}
    if t == "quiz":
        domande = [domanda_per_imparare(q, dove) for q in e.get("domande") or []]
        if not domande:
            errori.append(f"{dove}: non ha domande")
        return {"tipo": "quiz", "id": i, "titolo": e["titolo"], "domande": [d for d in domande if d]}
    if t == "scenario":
        nodi, inizio = e.get("nodi") or {}, e.get("inizio")
        if inizio not in nodi:
            errori.append(f"{dove}: «inizio» non è uno dei nodi"); return None
        for nid, n in nodi.items():
            if not n.get("testo"):
                errori.append(f"{dove}: il nodo {nid} non ha testo")
            for s in n.get("scelte") or []:
                if s.get("esito") not in ("ottimo", "accettabile", "errato"):
                    errori.append(f"{dove}: nel nodo {nid} una scelta ha l'esito «{s.get('esito')}» (ottimo, accettabile, errato)")
                if s.get("va_a") not in nodi:
                    errori.append(f"{dove}: nel nodo {nid} una scelta porta a «{s.get('va_a')}», che non esiste")
                if not s.get("commento"):
                    errori.append(f"{dove}: nel nodo {nid} una scelta non ha il commento, cioè il riscontro per chi la sceglie")
        # ogni nodo si raggiunge dall'inizio, e da ogni nodo si arriva a una fine
        visti, fila = {inizio}, [inizio]
        while fila:
            for s in nodi[fila.pop()].get("scelte") or []:
                if s.get("va_a") in nodi and s["va_a"] not in visti:
                    visti.add(s["va_a"]); fila.append(s["va_a"])
        for nid in set(nodi) - visti:
            errori.append(f"{dove}: il nodo {nid} non si raggiunge mai")
        arriva = {nid for nid, n in nodi.items() if not n.get("scelte")}
        if not arriva:
            errori.append(f"{dove}: nessun nodo è una fine (un nodo senza scelte)")
        cambiato = True
        while cambiato:
            cambiato = False
            for nid, n in nodi.items():
                if nid not in arriva and any(s.get("va_a") in arriva for s in n.get("scelte") or []):
                    arriva.add(nid); cambiato = True
        for nid in visti - arriva:
            errori.append(f"{dove}: dal nodo {nid} non si arriva a nessuna fine")
        return {"tipo": "scenario", "id": i, "titolo": e["titolo"], "inizio": inizio, "nodi": nodi}
    if t == "mappa":
        nodi, archi = e.get("nodi") or [], e.get("archi") or []
        ids = [n.get("id") for n in nodi]
        if len(nodi) < 3 or len(set(ids)) != len(ids):
            errori.append(f"{dove}: servono almeno tre riquadri, con id diversi"); return None
        for a in archi:
            if a.get("da") not in ids or a.get("a") not in ids or not a.get("etichetta"):
                errori.append(f"{dove}: ogni freccia vuole «da» e «a» fra i riquadri, e una «etichetta»"); break
        etichette = [n.get("etichetta") for n in nodi]
        if None in etichette or len(set(etichette)) != len(etichette):
            errori.append(f"{dove}: ogni riquadro vuole una «etichetta», diversa dalle altre"); return None
        # i riquadri da completare: quelli che il corso indica («completa»); se no, uno sì e uno no fra quelli a cui
        # arriva una freccia (così hanno un indizio), al più quattro
        da_completare = e.get("completa")
        if da_completare is None:
            con_arrivo = [n["id"] for n in nodi if any(a.get("a") == n["id"] for a in archi)]
            da_completare = con_arrivo[::2][:min(4, len(nodi) // 2)]
        if set(da_completare) - set(ids):
            errori.append(f"{dove}: «completa» cita un riquadro che non c'è")
        if len(da_completare) > 4:
            avvisi.append(f"{dove}: i riquadri da completare sono {len(da_completare)} (al più 4)")
        fuori = []
        for n in nodi:
            x = {"id": n["id"], "etichetta": n["etichetta"], "definizione": n.get("definizione", "")}
            if n["id"] in da_completare:
                if n.get("scelte"):
                    if n["etichetta"] not in n["scelte"]:
                        errori.append(f"{dove}: le scelte del riquadro {n['id']} non contengono la sua etichetta")
                    x["scelte"] = n["scelte"]
                else:
                    altri = [t for t in etichette if t != n["etichetta"]]
                    s = seme(i + n["id"])
                    scelte = [n["etichetta"], altri[s % len(altri)], altri[(s // 7 + 1) % len(altri)]]
                    if scelte[1] == scelte[2]:
                        scelte[2] = altri[(s % len(altri) + 1) % len(altri)]
                    k = s % 3
                    x["scelte"] = scelte[k:] + scelte[:k]
            fuori.append(x)
        return {"tipo": "mappa", "id": i, "titolo": e["titolo"], "nodi": fuori, "archi": archi}
    errori.append(f"{dove}: tipo di esercizio «{t}» non previsto dal modello (note, quiz, classifica, scenario, mappa)")
    return None


# ---------- i video e gli audio, interi o a brani ----------
def secondi(v, dove, che):
    """Un tempo scritto come 95, 95.5, "1:35" oppure "1:02:03"."""
    if v is None or v == "":
        return None
    try:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
        parti = [float(x.replace(",", ".")) for x in str(v).strip().split(":")]
        if not 1 <= len(parti) <= 3 or any(x < 0 for x in parti):
            raise ValueError
        return sum(x * 60 ** k for k, x in enumerate(reversed(parti)))
    except ValueError:
        errori.append(f"{dove}: «{che}» non è un tempo: si scrive in secondi (95) oppure in minuti e secondi (\"1:35\")")
        return None


def media(v, dove, titolo=""):
    """Un video o un audio, intero oppure un brano («da», «a») di un file anche lungo."""
    f = CORSO_DIR / (v.get("file") or "")
    if not v.get("file") or not f.is_file():
        errori.append(f"{dove}: il file {v.get('file')} non c'è"); return None
    if f not in DA_COPIARE:
        DA_COPIARE.append(f)
    if not v.get("trascrizione"):
        errori.append(f"{dove}: «{f.name}» non ha la trascrizione (serve a chi non può sentire l'audio, e al tutor)")
    m = {"titolo": v.get("titolo") or titolo, "src": ["video/" + f.name, "risorse/video/" + f.name], "trascrizione": v.get("trascrizione", "")}
    if f.suffix.lower() in AUDIO:
        m["audio"] = True
    da, a = secondi(v.get("da"), dove, "da"), secondi(v.get("a"), dove, "a")
    if da is not None or a is not None:
        m["da"] = da or 0
        if a is not None:
            m["a"] = a
            if a <= m["da"]:
                errori.append(f"{dove}: il brano finisce («a») prima di cominciare («da»)")
            elif a - m["da"] > BRANO_LUNGO:
                avvisi.append(f"{dove}: il brano dura {round(a - m['da'])} secondi: un brano breve si segue meglio (di solito meno di {BRANO_LUNGO // 60} minuti)")
        # per saltare al minuto giusto con qualunque server la pagina scarica il file per intero, una volta sola
        if f.stat().st_size <= INTERO_FINO_A:
            m["scarica"] = True
        else:
            avvisi.append(f"{dove}: «{f.name}» pesa {f.stat().st_size // 1_000_000} MB: la pagina non lo scarica per intero, e il brano "
                          f"parte dal punto giusto solo se il server sa servire un pezzo di file. Meglio tagliare il file")
    return m


# ---------- la spiegazione ----------
def con_concetto(fuori, b):
    """Il concetto a cui serve un blocco: la pagina lo usa per mostrare solo ciò che resta da fare."""
    if b.get("concetto"):
        fuori["concetto"] = b["concetto"]
    return fuori


def blocco(b, inserti, dove):
    t = b.get("tipo")
    if t == "testo":
        if not b.get("testo", "").strip():
            errori.append(f"{dove}: un blocco di testo è vuoto"); return None
        return con_concetto({"tipo": "testo", "titolo": b.get("titolo", ""), "testo": b["testo"].strip()}, b)
    if t == "titolo":
        return con_concetto({"tipo": "titolo", "titolo": b.get("titolo", "")}, b)
    if t == "domanda":
        q = b.get("domanda") or inserti.get(b.get("id"))
        if not q:
            errori.append(f"{dove}: la domanda «{b.get('id')}» non è fra gli inserti"); return None
        if not q.get("id") and b.get("id"):
            q = {**q, "id": b["id"]}   # il nome dell'inserto fa da id: serve al registro e al giro automatico
        d = domanda_per_imparare(q, dove)
        return con_concetto({"tipo": "domanda", "domanda": d}, b) if d else None
    if t == "esempio":
        e = b if b.get("passi") else inserti.get(b.get("id")) or {}
        if not e.get("problema") or not e.get("passi"):
            errori.append(f"{dove}: un esempio svolto vuole «problema» e «passi»"); return None
        return con_concetto({"tipo": "esempio", "problema": e["problema"], "passi": e["passi"]}, b)
    if t == "brano":
        v = b if b.get("file") else inserti.get(b.get("id")) or {}
        m = media(v, f"{dove}, brano «{b.get('id') or v.get('file')}»")
        return con_concetto({"tipo": "brano", **m}, b) if m else None
    errori.append(f"{dove}: blocco di tipo «{t}» non previsto (testo, titolo, domanda, esempio, brano)")
    return None


def blocchi_da_markdown(testo, dove):
    """«## Titolo» apre un blocco di testo; [domanda id], [esempio id] e [brano id] mettono lì un inserto dell'unità."""
    testo = re.sub(r"<!--.*?-->", "", testo, flags=re.S)
    fuori, corrente, concetto = [], None, None

    def chiudi():
        nonlocal corrente
        if corrente and corrente["testo"].strip():
            fuori.append(corrente)
        elif corrente and corrente["titolo"]:
            fuori.append({"tipo": "titolo", "titolo": corrente["titolo"], "concetto": corrente.get("concetto")})
        corrente = None
    for riga in testo.splitlines():
        if m := re.match(r"^\[concetto (\S+)\]\s*$", riga):
            chiudi(); concetto = m.group(1)
        elif m := re.match(r"^## (.+)$", riga):
            chiudi(); corrente = {"tipo": "testo", "titolo": m.group(1).strip(), "testo": "", "concetto": concetto}
        elif m := re.match(r"^\[(domanda|esempio|brano) (\S+)\]\s*$", riga):
            chiudi(); fuori.append({"tipo": m.group(1), "id": m.group(2), "concetto": concetto})
        elif riga.startswith("# "):
            continue   # il titolo del file non entra nella pagina: il titolo della spiegazione sta nel JSON
        elif re.match(r"^\[[a-zà-ù]+ ", riga):
            errori.append(f"{dove}: riga non capita: {riga}")
        else:
            if corrente is None:
                corrente = {"tipo": "testo", "titolo": "", "testo": "", "concetto": concetto}
            corrente["testo"] += "\n" + riga
    chiudi()
    return fuori


# ---------- la copertura ----------
def pulito(s):
    """Il testo come si legge: senza grassetti né corsivi, apostrofi diritti, spazi semplici, minuscolo."""
    s = re.sub(r"[*_`]", "", s or "").replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", s).strip().lower()


def punti_usati(argomento, esercizi_grezzi):
    """Per ogni punto della spiegazione (un blocco «## Titolo»), gli esercizi che lo fanno usare. Un esercizio usa
    un punto se lo nomina in «copre», oppure se serve al concetto di quel punto; una domanda dentro la spiegazione
    usa il punto sotto cui sta."""
    blocchi = argomento["spiegazione"]["blocchi"]
    usati = {}
    titolo = None
    for b in blocchi:
        if b["tipo"] == "testo" and b.get("titolo"):
            titolo = b["titolo"]
        elif b["tipo"] == "domanda" and titolo:
            usati.setdefault(titolo, []).append(b["domanda"].get("id") or "domanda nella spiegazione")
    for e in esercizi_grezzi:
        suoi = set(e.get("copre") or [])
        suoi |= {b["titolo"] for b in blocchi if b["tipo"] == "testo" and b.get("titolo") and b.get("concetto") in (e.get("concetti") or [])}
        for t in suoi:
            usati.setdefault(t, []).append(e.get("id"))
    return usati


def copertura(argomenti, esercizi_per_unita, domande):
    """L17 della skill: ciò che si verifica si è prima spiegato e usato. Ogni domanda di verifica e del test dice in
    «copre» quale punto della spiegazione la regge e quali parole quel punto contiene. Il programma si ferma se il
    punto non c'è, se non contiene le parole, o se nessun esercizio lo fa usare."""
    per_unita = {a["id"]: a for a in argomenti}
    tabella = {}
    for uid, a in per_unita.items():
        titoli = [b["titolo"] for b in a["spiegazione"]["blocchi"] if b["tipo"] == "testo" and b.get("titolo")]
        usati = punti_usati(a, esercizi_per_unita.get(uid, []))
        for t in set(usati) - set(titoli):
            errori.append(f"unità {uid}: un esercizio dice in «copre» il punto «{t}», che non è un titolo della spiegazione")
    for q in domande:
        if q.get("uso") not in ("verifica", "test"):
            continue
        i, uid = q.get("id"), q.get("obiettivo")
        a = per_unita.get(uid)
        if not a:
            continue
        copre = q.get("copre")
        if not copre:
            errori.append(f"domande.json: la domanda {i} non dice in «copre» quale punto della spiegazione la regge "
                          f"([{{\"punto\": \"<titolo>\", \"parole\": [...]}}])")
            continue
        testi = {}
        for b in a["spiegazione"]["blocchi"]:
            if b["tipo"] == "testo" and b.get("titolo"):
                testi.setdefault(b["titolo"], []).append(pulito(b["titolo"] + " " + b["testo"]))
        usati = punti_usati(a, esercizi_per_unita.get(uid, []))
        for c in copre:
            p = c.get("punto") if isinstance(c, dict) else None
            if not p:
                errori.append(f"domande.json: nella domanda {i} ogni voce di «copre» vuole «punto» e «parole»"); continue
            if p not in testi:
                errori.append(f"domande.json: la domanda {i} si regge sul punto «{p}», che non è un titolo della spiegazione dell'unità {uid}"); continue
            if len(testi[p]) > 1:
                errori.append(f"unità {uid}: due punti della spiegazione hanno il titolo «{p}»: la domanda {i} non sa quale dei due la regge"); continue
            mancano = [w for w in c.get("parole") or [] if pulito(w) not in testi[p][0]]
            if mancano:
                errori.append(f"domande.json: la domanda {i} chiede {', '.join('«' + w + '»' for w in mancano)}, che il punto «{p}» dell'unità {uid} non dice")
            if not c.get("parole"):
                avvisi.append(f"domande.json: nella domanda {i} il punto «{p}» non ha «parole»: il programma non può controllare che il punto dica ciò che la domanda chiede")
            if not usati.get(p):
                errori.append(f"unità {uid}: il punto «{p}» regge la domanda {i}, ma nessun esercizio lo fa usare (aggiungi il punto al «copre» di un esercizio, o un esercizio sul suo concetto)")
            riga = tabella.setdefault((uid, p), [[], sorted(set(usati.get(p, [])))])
            riga[0].append(i)
    return tabella


# ---------- ciò che il docente deve ancora confermare ----------
def cerca_da_confermare(x, nome, fuori):
    """Ogni oggetto con la voce «da_confermare»: si dice con il suo «id», o con il nome della voce che lo contiene."""
    if isinstance(x, dict):
        nome = str(x.get("id") or nome)
        if x.get("da_confermare"):
            fuori.append(nome)
        for k, v in x.items():
            cerca_da_confermare(v, k, fuori)
    elif isinstance(x, list):
        for v in x:
            cerca_da_confermare(v, nome, fuori)


def righe_da_confermare(f):
    """In un file di testo: le righe che dicono «da confermare» (anche dentro un commento)."""
    return sum(1 for r in f.read_text(encoding="utf-8").splitlines() if "da confermare" in r.lower()) if f.is_file() else 0


# ---------- l'aspetto ----------
def rgb(esa):
    esa = esa.strip().lstrip("#")
    if len(esa) == 3:
        esa = "".join(c * 2 for c in esa)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", esa):
        raise ValueError(esa)
    return tuple(int(esa[i:i + 2], 16) for i in (0, 2, 4))


def mescola(colore, con, quanto):
    return "#" + "".join(f"{round(c + (k - c) * quanto):02X}" for c, k in zip(rgb(colore), con))


def contrasto(a, b):
    def luce(c):
        v = [x / 255 for x in rgb(c)]
        v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    alto, basso = sorted((luce(a), luce(b)), reverse=True)
    return (alto + 0.05) / (basso + 0.05)


def aspetto(corso_dir):
    """Da aspetto.json alle righe che cambiano l'aspetto della pagina. Basta dare «accento» e «tutor»:
    le tinte chiare e scure si ricavano da lì. Ogni variabile della pagina si può anche dare per nome."""
    p = corso_dir / "aspetto.json"
    a = (leggi_json(p) or {}) if p.exists() else {}
    BIANCO, NERO = (255, 255, 255), (0, 0, 0)
    var = {}
    try:
        col = a.get("colori", {})
        if "accento" in col:
            c = col["accento"]
            var.update({"accento": c, "accento-scuro": mescola(c, NERO, .3), "accento-chiaro": mescola(c, BIANCO, .9), "accento-bordo": mescola(c, BIANCO, .72)})
            if contrasto(c, "#FFFFFF") < 4.5:
                avvisi.append(f"aspetto: il colore d'accento {c} ha poco contrasto con il bianco ({contrasto(c, '#FFFFFF'):.1f}; serve almeno 4,5): il testo del pulsante principale si legge male")
        if "tutor" in col:
            c = col["tutor"]
            var.update({"tutor-testa": c, "tutor": mescola(c, NERO, .45), "tutor-chiaro": mescola(c, BIANCO, .91), "tutor-bordo": mescola(c, BIANCO, .7)})
            if contrasto(c, "#FFFFFF") < 4.5:
                avvisi.append(f"aspetto: il colore del tutor {c} ha poco contrasto con il bianco ({contrasto(c, '#FFFFFF'):.1f}; serve almeno 4,5)")
        for k, v in col.items():
            if k not in ("accento", "tutor"):
                rgb(v); var[k] = v   # una variabile della pagina data per nome vince su quella ricavata
    except ValueError as e:
        errori.append(f"aspetto.json: «{e}» non è un colore (serve la forma #RRGGBB)")
    link = '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Atkinson+Hyperlegible:ital,wght@0,400;0,700;1,400&display=swap">'
    car = a.get("carattere")
    if car:
        nome = car.get("nome", "")
        if not re.fullmatch(r"[\w .-]+", nome):
            errori.append("aspetto.json: «carattere.nome» può avere solo lettere, cifre, spazi, punti e trattini")
        var["carattere"] = f"'{nome}'"
        google = car.get("google")
        if google and not re.fullmatch(r"[\w+:;,@.-]+", google):
            errori.append("aspetto.json: «carattere.google» è la parte dopo «family=» dell'indirizzo di Google Fonts")
        link = f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family={google}&display=swap">' if google else ""
    css = ":root { " + " ".join(f"--{k}: {v};" for k, v in var.items()) + " }" if var else ""
    logo = ""
    if a.get("logo"):
        f = corso_dir / a["logo"]
        if not f.is_file():
            errori.append(f"aspetto.json: il logo {a['logo']} non c'è")
        elif f.stat().st_size > 200_000:
            errori.append(f"aspetto.json: il logo pesa {f.stat().st_size // 1000} KB (al più 200): va dentro la pagina")
        else:
            tipo = mimetypes.guess_type(f.name)[0] or "image/png"
            logo = f'<img class="logo" alt="" src="data:{tipo};base64,{base64.b64encode(f.read_bytes()).decode()}">'
    return css, link, logo


# ---------- la regia e la scheda dell'agente ----------
def regia(corso, bandiere, valori):
    t = (MODELLO / "pacchetto/ISTRUZIONI.modello.md").read_text(encoding="utf-8")
    t = re.sub(r"^\[\[se (\w+)\]\]\n(.*?)^\[\[fine \1\]\]\n", lambda m: m.group(2) if bandiere[m.group(1)] else "", t, flags=re.S | re.M)
    t = re.sub(r"\[\[se (\w+)\]\](.*?)\[\[fine \1\]\]", lambda m: m.group(2) if bandiere[m.group(1)] else "", t, flags=re.S)
    for k, v in valori.items():
        t = t.replace("{{" + k + "}}", str(v))
    if "{{" in t or "[[" in t:
        errori.append("ISTRUZIONI.modello.md: è rimasto un segnaposto non riempito")
    return re.sub(r"\n{3,}", "\n\n", t)


# i nomi dei passi di serie: gli stessi che ha la pagina (aula-modello.html, TESTI)
NOMI = {"problema": "Che cosa ne pensi", "video": "Video", "spiegazione": "Spiegazione", "prova": "Prova tu", "aperta": "Che cosa ne pensi", "verifica": "Verifica"}


def percorso_a_parole(corso, forma, argomenti):
    """La riga delle istruzioni del tutor che dice i passi di un argomento, con i nomi che il discente vede."""
    testi = corso.get("testi") or {}
    nomi = dict(NOMI, **{k: v for k, v in testi.items() if k in NOMI})
    con_audio = [bool(a.get("video", {}).get("audio")) for a in argomenti if a.get("video")]
    if "video" not in testi and con_audio and all(con_audio):
        nomi["video"] = "Ascolto"
    elif "video" not in testi and any(con_audio):
        nomi["video"] = "Video (oppure «Ascolto», se l'argomento si apre con un audio)"
    if corso.get("caso_prima") and "aperta" not in testi:
        nomi["aperta"] = "Che cosa ne pensi adesso"
    if forma == "concetti" and "prova" not in testi:
        nomi["prova"] = "Metti insieme"
    passi = ([nomi["problema"]] if corso.get("caso_prima") else []) + [nomi["video"]]
    if forma == "concetti":
        passi += ["un passo per ogni concetto, con il nome del concetto (la spiegazione e subito i suoi esercizi)", nomi["prova"]]
    else:
        passi += [nomi["spiegazione"], nomi["prova"]]
    return " → ".join(passi + [nomi["aperta"], nomi["verifica"]])


def scheda_agente(corso):
    a = json.loads((MODELLO / "pacchetto/agente.modello.json").read_text(encoding="utf-8"))
    extra = corso.get("agente", {})
    a["id"] = extra.get("id", corso["id"])
    a["versione"] = corso["versione"]
    a["nome"] = extra.get("nome", corso["titolo"])
    a["descrizione"] = corso.get("descrizione") or f"Il corso «{corso['titolo']}»: il contenuto in una finestra, il tutor dentro il contenuto."
    a["quando"] = extra.get("quando", f"Quando il discente vuole seguire il corso «{corso['titolo']}».")
    if "limiti" in corso:
        a["limiti"] = corso["limiti"]
    return a


# ---------- il programma ----------
def main():
    global CORSO_DIR
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")   # gli accenti dei messaggi, anche quando l'uscita è letta da un altro programma
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    if not args:
        sys.exit(__doc__)
    corso_dir = CORSO_DIR = Path(args[0]).resolve()
    pacchetto = Path(args[1]).resolve() if len(args) > 1 else corso_dir.parent / "pacchetto"
    corso = leggi_json(corso_dir / "corso.json")
    banca = leggi_json(corso_dir / "domande.json")
    if errori:
        fine()
    for k in ("id", "versione", "titolo", "unita"):
        if not corso.get(k):
            errori.append(f"corso.json: manca «{k}»")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", corso.get("id", "")):
        errori.append("corso.json: «id» è fatto di lettere minuscole, cifre e trattini")
    if errori:
        fine()

    TESTI = ("problema", "video", "spiegazione", "prova", "aperta", "verifica", "guidaProblema", "guidaVideo", "guidaSpiegazione", "guidaProva", "guidaAperta", "guidaVerifica", "guidaConcetto")
    for k in corso.get("testi") or {}:
        if k not in TESTI:
            errori.append(f"corso.json: in «testi» la voce «{k}» non è prevista; si possono cambiare: {', '.join(TESTI)}")

    forma = corso.get("forma")
    if forma not in ("passi", "concetti"):
        errori.append("corso.json: «forma» dice come è fatta ogni unità: «concetti» (un concetto alla volta, con subito i suoi esercizi: "
                      "è la forma da cui partire) oppure «passi» (tutta la spiegazione, poi tutti gli esercizi)")

    unita = corso["unita"]
    ids = [u.get("id") for u in unita]
    if None in ids or len(set(ids)) != len(ids):
        errori.append("corso.json: ogni unità vuole un «id», diverso dagli altri"); fine()
    moduli = corso.get("moduli") or []
    nome_modulo = {m["id"]: (k + 1, m["nome"]) for k, m in enumerate(moduli)}

    # la banca delle domande
    domande = (banca or {}).get("domande") or []
    per_id = {}
    for q in domande:
        if q.get("id") in per_id:
            errori.append(f"domande.json: due domande hanno l'id {q.get('id')}")
        per_id[q.get("id")] = q
        if q.get("uso") not in ("diagnosi", "verifica", "test"):
            errori.append(f"domande.json: la domanda {q.get('id')} ha l'uso «{q.get('uso')}» (diagnosi, verifica, test)")
        if q.get("obiettivo") not in ids:
            errori.append(f"domande.json: la domanda {q.get('id')} è dell'obiettivo «{q.get('obiettivo')}», che non è un'unità")
        controlla_domanda(q, "domande.json")
    n_ver = int((corso.get("verifica") or {}).get("domande", 3))
    con_test = bool(corso.get("test", True))
    da_confermare = {}   # per file: che cosa il docente deve ancora confermare
    cerca_da_confermare(domande, "domande", da_confermare.setdefault("domande.json", []))
    n_test = sum(1 for q in domande if q.get("uso") == "test")
    if con_test and not n_test:
        errori.append("domande.json: il corso ha il test finale ma la banca non ha domande con «uso»: «test». Aggiungile, oppure metti «test»: false in corso.json")
    applicazione = 1
    for u in ids:
        ver = [q for q in domande if q.get("uso") == "verifica" and q.get("obiettivo") == u]
        if not ver:
            errori.append(f"domande.json: l'unità {u} non ha domande di verifica: senza, l'unità non si può chiudere")
        elif len(ver) < n_ver:
            avvisi.append(f"domande.json: l'unità {u} ha {len(ver)} domande di verifica, il corso ne chiede {n_ver} per giro")
        elif len(ver) < 2 * n_ver:
            avvisi.append(f"domande.json: l'unità {u} ha {len(ver)} domande di verifica: il secondo giro non ne avrà {n_ver} nuove")
        if not any(q.get("applicazione") for q in ver):
            applicazione = 0
    if not applicazione:
        avvisi.append("domande.json: non tutte le unità hanno una domanda di verifica con «applicazione»: true; la verifica non ne chiederà")

    # le unità
    argomenti, ha_sai, percorso_concetti, esercizi_per_unita = [], False, {}, {}
    for u in unita:
        uid = u["id"]
        dove = f"unità {uid}"
        if not u.get("nome"):
            errori.append(f"corso.json: l'unità {uid} non ha «nome»")
        if not u.get("obiettivo"):
            errori.append(f"corso.json: l'unità {uid} non ha «obiettivo» (che cosa sa fare il discente alla fine)")
        if u.get("modulo") and u["modulo"] not in nome_modulo:
            errori.append(f"corso.json: l'unità {uid} è nel modulo «{u['modulo']}», che non è fra i moduli")
        if not u.get("fonti"):
            avvisi.append(f"corso.json: l'unità {uid} non dice in «fonti» da quali file del docente viene")
        c = leggi_json(corso_dir / "unita" / f"{uid}.json")
        if c is None:
            continue
        cerca_da_confermare(c, "tutta l'unità", da_confermare.setdefault(f"unità {uid}", []))
        inserti = c.get("inserti") or {}
        a = {"id": uid, "nome": u.get("nome", uid)}
        concetti = c.get("concetti") or []
        cid = [k.get("id") for k in concetti]
        if concetti:
            if None in cid or len(set(cid)) != len(cid) or any(not k.get("nome") for k in concetti):
                errori.append(f"{dove}: ogni concetto vuole un «id», diverso dagli altri, e un «nome»")
            a["concetti"] = [{"id": k.get("id"), "nome": k.get("nome", "")} for k in concetti]

        def dei_concetti(voce, che_cosa):
            """I concetti a cui serve un pezzo (video, esercizio, caso aperto): devono esistere."""
            suoi = voce.get("concetti") or []
            for k in suoi:
                if k not in cid:
                    errori.append(f"{dove}: {che_cosa} cita il concetto «{k}», che non è fra i concetti dell'unità")
            return suoi
        if u.get("modulo") in nome_modulo:
            a["modulo"] = u["modulo"]; a["moduloNumero"], a["moduloNome"] = nome_modulo[u["modulo"]]
        if (v := c.get("video")) and (m := media(v, f"{dove}, video", u.get("nome", uid))):
            m["domande"] = [d for d in (domanda_per_imparare(q, dove + ", dopo il video") for q in v.get("domande") or []) if d]
            if dei_concetti(v, "il video"):
                m["concetti"] = v["concetti"]
            a["video"] = m
        sp = c.get("spiegazione") or {}
        if sp.get("file"):
            f = corso_dir / "unita" / sp["file"]
            grezzi = blocchi_da_markdown(f.read_text(encoding="utf-8"), f"{dove}, {sp['file']}") if f.is_file() else []
            if not f.is_file():
                errori.append(f"{dove}: il file della spiegazione {sp['file']} non c'è")
            elif n := righe_da_confermare(f):
                da_confermare.setdefault(f"unita/{sp['file']}", []).append(f"{n} righe" if n > 1 else "1 riga")
        else:
            grezzi = sp.get("blocchi") or []
        blocchi = [b for b in (blocco(x, inserti, dove + ", spiegazione") for x in grezzi) if b]
        if not any(b["tipo"] == "testo" for b in blocchi):
            errori.append(f"{dove}: la spiegazione non ha testo")
        a["spiegazione"] = {"titolo": sp.get("titolo") or u.get("nome", uid), "blocchi": blocchi}
        if concetti:
            for b in blocchi:
                if b.get("concetto") not in cid:
                    errori.append(f"{dove}, spiegazione: il blocco «{b.get('titolo') or b['tipo']}» non dice a quale concetto serve, o cita un concetto che non c'è")
            for k in cid:
                if not any(b.get("concetto") == k and b["tipo"] == "testo" for b in blocchi):
                    errori.append(f"{dove}: il concetto «{k}» non ha nessun testo nella spiegazione")
        a["prova"] = []
        esercizi_per_unita[uid] = c.get("prova") or []
        for x in c.get("prova") or []:
            e = esercizio(x, dove)
            if e:
                if dei_concetti(x, f"l'esercizio {x.get('id')}"):
                    e["concetti"] = x["concetti"]
                a["prova"].append(e)
        if forma == "concetti":
            # un concetto alla volta: la sua spiegazione e subito gli esercizi che usano solo quel concetto
            a["perConcetti"] = True
            if not concetti:
                errori.append(f"{dove}: con «forma»: «concetti» ogni unità vuole i suoi «concetti»")
            for k in concetti:
                suoi = [x for x in c.get("prova") or [] if (x.get("concetti") or []) == [k.get("id")]]
                dentro = [b["domanda"] for b in blocchi if b.get("concetto") == k.get("id") and b["tipo"] == "domanda"]
                if not suoi and not dentro:
                    avvisi.append(f"{dove}: il concetto «{k.get('id')}» non ha nessun esercizio suo: si legge e non si usa "
                                  f"(un esercizio è di un concetto se in «concetti» ha solo quello)")
                a_scelta = sum(1 for q in dentro + [q for x in suoi if x.get("tipo") == "quiz" for q in x.get("domande") or []]
                               if q.get("tipo") in ("singola", "multipla"))
                if a_scelta > 1:
                    avvisi.append(f"{dove}: il concetto «{k.get('id')}» ha {a_scelta} domande a scelta: mentre si impara ne basta una, "
                                  f"gli altri esercizi fanno fare (classifica, metti in ordine, giusto o no, storia a bivi)")
        if ap := c.get("aperta"):
            if not ap.get("caso") or not ap.get("domanda") or not ap.get("criteri"):
                errori.append(f"{dove}: il caso aperto vuole «caso», «domanda» e «criteri» (che cosa contiene una buona risposta)")
            a["aperta"] = {"caso": ap.get("caso", ""), "domanda": ap.get("domanda", ""), "criteri": ap.get("criteri", [])}
            if dei_concetti(ap, "il caso aperto"):
                a["aperta"]["concetti"] = ap["concetti"]
        if c.get("sai"):
            ha_sai = True
            a["sai"] = []
            mappa_sai = []
            for voce in c["sai"]:
                i = voce.get("domanda") if isinstance(voce, dict) else voce
                if isinstance(voce, dict):
                    for k in (voce.get("concetti") or []) + [y for v2 in (voce.get("per_opzione") or {}).values() for y in v2]:
                        if k not in cid:
                            errori.append(f"{dove}: in «Lo sai già?» la domanda {i} cita il concetto «{k}», che non c'è")
                    mappa_sai.append({"domanda": i, "concetti": voce.get("concetti") or [], "per_opzione": voce.get("per_opzione") or {}})
                q = per_id.get(i)
                if not q or q.get("obiettivo") != uid or q.get("uso") not in ("diagnosi", "verifica"):
                    errori.append(f"{dove}: «Lo sai già?» cita la domanda {i}, che non è nella banca per questa unità (uso diagnosi o verifica)")
                elif q.get("tipo") not in ("singola", "multipla"):
                    errori.append(f"{dove}: «Lo sai già?» usa la domanda {i} di tipo {q.get('tipo')}: qui servono singola o multipla")
                else:
                    a["sai"].append({k: q[k] for k in ("id", "obiettivo", "tipo", "testo", "opzioni")})
            if len(a["sai"]) < 2:
                avvisi.append(f"{dove}: «Lo sai già?» ha meno di due domande: lo strumento non farà mai saltare l'unità")
            if concetti:
                verificati = {k for m in mappa_sai for k in m["concetti"]}
                for k in cid:
                    if k not in verificati:
                        avvisi.append(f"{dove}: nessuna domanda di «Lo sai già?» verifica il concetto «{k}»: quel concetto si farà sempre")
                percorso_concetti[uid] = {"concetti": a["concetti"], "sai": mappa_sai}
        elif concetti and forma != "concetti":
            avvisi.append(f"{dove}: ha i concetti ma non «Lo sai già?»: i concetti non cambiano niente")
        argomenti.append(a)

    # i ritocchi di lingua approvati: le trascrizioni dei video non si toccano, devono restare uguali all'audio
    rit = corso_dir / "ritocchi.json"
    if rit.exists() and (ritocchi := leggi_json(rit)) is not None:
        usati = set()

        def ritocca(x):
            if isinstance(x, dict):
                return {k: (v if k == "trascrizione" else ritocca(v)) for k, v in x.items()}
            if isinstance(x, list):
                return [ritocca(v) for v in x]
            if isinstance(x, str):
                for k, r in enumerate(ritocchi):
                    if r["da"] in x:
                        x = x.replace(r["da"], r["a"]); usati.add(k)
            return x
        argomenti = ritocca(argomenti)
        for k, r in enumerate(ritocchi):
            if k not in usati:
                errori.append(f"ritocchi.json: ritocco non applicato, il testo non c'è più: {r['da'][:70]}")

    tabella_copertura = copertura(argomenti, esercizi_per_unita, domande)
    css, link, logo = aspetto(corso_dir)
    scheda = corso_dir / "scheda.md"
    if not scheda.is_file():
        avvisi.append("manca scheda.md: il tutor non avrà la skill «corso» e non saprà che cosa si insegna")
    elif not scheda.read_text(encoding="utf-8").startswith("---"):
        errori.append("scheda.md: deve cominciare con l'intestazione di una skill (--- name: \"corso\" … ---)")
    if n := righe_da_confermare(scheda):
        da_confermare["scheda.md"] = [f"{n} righe" if n > 1 else "1 riga"]
    cerca_da_confermare(corso, "corso", da_confermare.setdefault("corso.json", []))
    if any(da_confermare.values()):
        avvisi.append("da confermare con il docente prima della consegna: " + "; ".join(f"{dove}: {', '.join(v)}" for dove, v in da_confermare.items() if v))
    if corso.get("caso_prima") and not any(a.get("aperta") for a in argomenti):
        avvisi.append("corso.json: «caso_prima» è acceso ma nessuna unità ha un caso aperto: non cambia niente")
    if errori:
        fine()

    # ---------- si scrive ----------
    dati = {"corso": {"titolo": corso["titolo"], "presentazione": corso.get("presentazione", []),
                      "test": {"domande": n_test} if con_test else None, "gradimento": corso.get("gradimento", True),
                      "videoDaSolo": bool(corso.get("video_parte_da_solo", False)), "testi": corso.get("testi", {}), "durata": corso.get("durata", ""),
                      "casoPrima": bool(corso.get("caso_prima", False)), "forma": forma},
            "argomenti": argomenti}
    pagina = (MODELLO / "pagina/aula-modello.html").read_text(encoding="utf-8")
    for segno, valore in (("__TITOLO__", html.escape(corso["titolo"])), ("__CARATTERE__", link), ("__ASPETTO__", css), ("__LOGO__", logo),
                          ("__CONTENUTI__", json.dumps(dati, ensure_ascii=False, indent=1).replace("</", "<\\/"))):
        if pagina.count(segno) != 1:
            sys.exit(f"il modello della pagina non ha una volta sola il segno {segno}")
        pagina = pagina.replace(segno, valore)
    (pacchetto / "risorse/video").mkdir(parents=True, exist_ok=True)
    (pacchetto / "strumenti").mkdir(exist_ok=True)
    (pacchetto / "risorse/aula.html").write_text(pagina, encoding="utf-8", newline="\n")
    (pacchetto / "risorse/domande.json").write_text(json.dumps({"domande": domande}, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    percorso = {"corso": corso["id"], "versione": corso["versione"], "titolo": corso["titolo"],
                "obiettivi": [{"id": u["id"], "testo": u["obiettivo"], "modulo": u.get("modulo", "")} for u in unita]}
    percorso["verifica"] = {"domande": n_ver, "applicazione": applicazione}
    for o in percorso["obiettivi"]:   # lo strumento che corregge legge da qui i concetti e le domande che li verificano
        o.update(percorso_concetti.get(o["id"], {}))
    if corso.get("soglie"):
        percorso["soglie"] = corso["soglie"]
    (pacchetto / "risorse/percorso.json").write_text(json.dumps(percorso, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    for f in (MODELLO / "pacchetto/strumenti").glob("*.mjs"):
        shutil.copy(f, pacchetto / "strumenti" / f.name)
    for f in DA_COPIARE:
        dest = pacchetto / "risorse/video" / f.name
        if not dest.exists() or dest.stat().st_size != f.stat().st_size:
            shutil.copy(f, dest)
    if (corso_dir / "risorse").is_dir():
        shutil.copytree(corso_dir / "risorse", pacchetto / "risorse", dirs_exist_ok=True)
    if scheda.is_file():
        (pacchetto / "skill/corso").mkdir(parents=True, exist_ok=True)
        shutil.copy(scheda, pacchetto / "skill/corso/SKILL.md")
    if (corso_dir / "ISTRUZIONI.md").is_file():
        shutil.copy(corso_dir / "ISTRUZIONI.md", pacchetto / "ISTRUZIONI.md")
        quale_regia = "quella del corso"
    else:
        n = len(unita)
        testo = regia(corso, {"test": con_test, "sai": ha_sai, "lode": bool(corso.get("lode")) and con_test, "concetti": forma == "concetti"},
                      {"titolo": corso["titolo"], "quanti_argomenti": "un argomento" if n == 1 else f"{n} argomenti",
                       "ids": ", ".join(f"`{i}`" for i in ids), "numero_verifica": n_ver, "applicazione": applicazione, "n_test": n_test,
                       "percorso": percorso_a_parole(corso, forma, argomenti),
                       "destinatari": corso.get("destinatari") or "Chi segue il corso non è uno specialista dell'argomento."})
        if errori:
            fine()
        (pacchetto / "ISTRUZIONI.md").write_text(testo, encoding="utf-8", newline="\n")
        quale_regia = "generata dal modello"
    if (corso_dir / "agente.json").is_file():
        shutil.copy(corso_dir / "agente.json", pacchetto / "agente.json")
    else:
        (pacchetto / "agente.json").write_text(json.dumps(scheda_agente(corso), ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")

    parole = sum(len(re.findall(r"\w+", b.get("testo", ""))) for a in argomenti for b in a["spiegazione"]["blocchi"])
    esercizi = sum(len(a["prova"]) for a in argomenti)
    brani = sum(1 for a in argomenti for b in a["spiegazione"]["blocchi"] if b["tipo"] == "brano")
    print(f"fatto: {len(argomenti)} unità, {parole} parole di spiegazione, {esercizi} esercizi, "
          f"{sum(1 for a in argomenti if 'video' in a)} video o audio in apertura, {brani} brani, banca di {len(domande)} domande ({n_test} di test)")
    print(f"pacchetto: {pacchetto}   regia: {quale_regia}")
    print("copertura (punto della spiegazione: domande che regge | esercizi che lo fanno usare):")
    for (uid, p), (dom, ese) in tabella_copertura.items():
        print(f"  {uid} · {p}: {', '.join(dom)} | {', '.join(ese)}")
    if "--zip" in sys.argv:
        z = pacchetto.parent / f"{corso['id']}-{corso['versione']}.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as arch:
            for f in sorted(p for p in pacchetto.rglob("*") if p.is_file()):
                arch.write(f, f.relative_to(pacchetto).as_posix())
        print(f"zip: {z} ({z.stat().st_size / 1e6:.1f} MB)")
    fine(0)


def fine(codice=None):
    if avvisi:
        print("AVVISI:")
        for a in avvisi:
            print(" -", a)
    if errori:
        print("ERRORI:")
        for e in errori:
            print(" -", e)
    sys.exit(1 if errori else (codice or 0))


if __name__ == "__main__":
    main()
