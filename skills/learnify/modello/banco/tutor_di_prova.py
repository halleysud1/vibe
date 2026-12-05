"""Un tutor finto per il giro automatico: fa la parte **meccanica** del tutor, senza giudizio.

Uso: tutor_di_prova.py <cartella del pacchetto> <file degli eventi>

Per ogni azione del discente chiama gli strumenti veri del pacchetto e manda alla pagina ciò che la regia di serie
prevede (le domande della verifica, gli esiti, la fine dell'argomento, il test). Dove il tutor vero scrive un
commento, questo scrive una riga che comincia con «[tutor di prova]».

Serve a provare che pagina e strumenti si parlano: un argomento si apre, si verifica e si chiude; il test si
corregge; il registro si scrive. **Non prova il tutor**: per quello Claude fa il tutor seguendo ISTRUZIONI.md, e il
docente fa il discente. La cartella di sessione è «banco-lavoro» nella cartella da cui si lancia (o LAVORO).
"""
import json, os, subprocess, sys, time
from pathlib import Path

PACCHETTO, EVENTI = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
RISPOSTE = EVENTI.with_name(EVENTI.stem + ".risposte.jsonl")
LAVORO = Path(os.environ.get("LAVORO") or Path.cwd() / "banco-lavoro")
LAVORO.mkdir(parents=True, exist_ok=True)
GIUDIZIO = os.environ.get("GIUDIZIO")
percorso = json.loads((PACCHETTO / "risorse/percorso.json").read_text(encoding="utf-8"))
N_VER = (percorso.get("verifica") or {}).get("domande", 3)
APPLICAZIONE = (percorso.get("verifica") or {}).get("applicazione", 1)
proposte = {}   # per argomento: le domande di verifica già proposte
primo = True


def strumento(nome, ingresso):
    env = dict(os.environ, AGENTE_PACCHETTO=str(PACCHETTO), AGENTE_LAVORO=str(LAVORO))
    r = subprocess.run(["node", str(PACCHETTO / "strumenti" / (nome + ".mjs"))], input=json.dumps(ingresso).encode("utf-8"), capture_output=True, env=env)
    if r.returncode:
        print("ERRORE", nome, r.stderr.decode("utf-8", "replace"), flush=True); return {}
    return json.loads(r.stdout.decode("utf-8"))


def rispondi(*passi):
    with RISPOSTE.open("a", encoding="utf-8") as f:
        f.write(json.dumps([p for p in passi if p], ensure_ascii=False) + "\n")


def registra(agg):
    strumento("scrivi_registro", {"aggiornamento": agg})


def verifica(arg, giro):
    d = strumento("selezione_domande", {"uso": "verifica", "obiettivi": [arg], "numero": N_VER, "applicazione": APPLICAZIONE,
                                         "gia_usate": proposte.get(arg, [])}).get("domande", [])
    proposte.setdefault(arg, []).extend(x["id"] for x in d)
    return {"dati": {"verifica": {"argomento": arg, "giro": giro, "domande": d}}} if d else None


def righe(esito):
    return [{k: x.get(k) for k in ("domanda", "corretta", "risposta_giusta", "spiegazione")} for x in esito.get("domande", [])]


def tratta(ev):
    global primo
    c, tipo = ev.get("corpo") or {}, ev.get("tipo")
    arg = c.get("argomento") if isinstance(c, dict) else None
    # Con GIUDIZIO=<file> il tutor di prova fa solo la parte meccanica: ciò che chiede giudizio (un punto non chiaro,
    # una domanda, la risposta al caso) finisce in quel file e risponde chi fa il tutor vero, con rispondi.py.
    if GIUDIZIO and (tipo == "messaggio" or (tipo == "dati" and c.get("evento") in ("non_chiaro", "domanda", "risposta_aperta"))):
        with open(GIUDIZIO, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return
    if tipo == "messaggio":
        return rispondi({"testo": "[tutor di prova] Qui il tutor vero risponde al messaggio."})
    if tipo == "dati" and c.get("evento") == "inizio":
        agg = {"stato": "apprendimento", "obiettivo": arg}
        if primo:
            agg["inizio"] = int(time.time() * 1000); primo = False
        registra(agg)
        proposte[arg] = []   # l'argomento ricomincia (per esempio dopo aver ricaricato la pagina): le domande tornano tutte
        return rispondi(verifica(arg, 1))
    if tipo == "consegna" and c.get("prova") == "sai_gia":
        e = strumento("calcolo_esito", {"prova": "diagnosi", "proposte": c["proposte"], "risposte": c["risposte"]})
        p = e.get("percorso", "intero")
        proposte[arg] = list(c["proposte"])   # anche qui l'argomento ricomincia
        ob = {"livello_iniziale": {"salta": "già acquisito", "corto": "in parte"}.get(p, "da imparare")}
        if p == "salta":
            ob.update(esito="raggiunto", affidabilita="verificato", tentativi=0)
        registra({"stato": "apprendimento", "obiettivo": arg, "obiettivi": {arg: ob}})
        sai = {"argomento": arg, "percorso": p, "domande": righe(e)}
        if e.get("concetti"):
            sai["concetti"] = e["concetti"]
        return rispondi({"dati": {"sai": sai}}, None if p == "salta" else verifica(arg, 1),
                        {"testo": f"[tutor di prova] Percorso deciso dallo strumento: {p}. Concetti da fare: {(e.get('concetti') or {}).get('da_fare', 'non divisi')}."})
    if tipo == "dati" and c.get("evento") in ("non_chiaro", "domanda"):
        cosa = f"il punto «{c.get('punto')}»" if c.get("evento") == "non_chiaro" else "la tua domanda"
        return rispondi({"testo": f"[tutor di prova] Qui il tutor vero spiega {cosa} in un altro modo."})
    if tipo == "dati" and c.get("evento") == "risposta_aperta":
        return rispondi({"testo": f"[tutor di prova] Qui il tutor vero commenta la risposta. Criteri ricevuti: {len(c.get('criteri') or [])}. Esercizi con errori o aiuti: {len((c.get('fatto') or {}).get('riassunto') or [])}. Prima risposta: {'non prevista' if 'prima' not in c else ('ricevuta' if c['prima'] else 'vuota')}."})
    if tipo == "consegna" and c.get("prova") == "verifica":
        e = strumento("calcolo_esito", {"prova": "verifica", "proposte": c["proposte"], "risposte": c["risposte"]})
        giro, raggiunto = c.get("giro", 1), e.get("esito") == "raggiunto"
        registra({"obiettivi": {arg: {"esito": e.get("esito"), "affidabilita": "verificato", "tentativi": giro, "aiuti": c.get("aiuti") or [],
                                      "esercizi": c.get("esercizi") or []}}})
        passi = [{"dati": {"esito": {"argomento": arg, "giro": giro, "esito": e.get("esito"), "domande": righe(e)}}}]
        dopo = None if raggiunto or giro >= 2 else verifica(arg, giro + 1)
        if dopo:
            passi += [{"testo": f"[tutor di prova] Esito: {e.get('esito')} ({e.get('punteggio')}). Ecco un secondo giro di domande."}, dopo]
        else:
            if not raggiunto:
                registra({"da_riprendere": [arg]})
            passi += [{"dati": {"fine": arg}}, {"testo": f"[tutor di prova] Esito: {e.get('esito')} ({e.get('punteggio')}). L'argomento è chiuso."}]
        return rispondi(*passi)
    if tipo == "dati" and c.get("evento") == "test_inizio":
        d = strumento("selezione_domande", {"uso": "test"}).get("domande", [])
        return rispondi({"dati": {"test": {"domande": d}}}, {"testo": "[tutor di prova] Ecco le domande."})
    if tipo == "consegna" and c.get("prova") == "test":
        e = strumento("calcolo_esito", {"prova": "test", "risposte": c["risposte"]})
        registra({"test": {"esito": e.get("esito"), "lode": False, "punteggio": e.get("punteggio"), "risposte": c["risposte"]}})
        return rispondi({"dati": {"esito_test": {"esito": e.get("esito"), "giuste": e.get("giuste"), "lode": False, "domande": righe(e)}}},
                        {"testo": f"[tutor di prova] Test: {e.get('esito')} ({e.get('punteggio')})."})
    if tipo == "dati" and c.get("evento") == "fine_corso":
        g = c.get("gradimento") or {}
        registra({"gradimento": {"voto": g.get("voto"), "commento": g.get("commento", "")}, "stato": "concluso"})
        print(strumento("leggi_registro", {"formato": "riepilogo"}).get("riepilogo", ""), flush=True)
        return rispondi({"testo": "[tutor di prova] I risultati sono registrati."})
    print("evento non previsto dalla regia di serie:", json.dumps(ev, ensure_ascii=False)[:200], flush=True)
    rispondi({"testo": "[tutor di prova] Evento non previsto."})


visti = len(EVENTI.read_text(encoding="utf-8").splitlines()) if EVENTI.exists() else 0
print("tutor di prova in ascolto su", EVENTI, flush=True)
while True:
    eventi = EVENTI.read_text(encoding="utf-8").splitlines() if EVENTI.exists() else []
    for riga in eventi[visti:]:
        ev = json.loads(riga)
        print("<-", ev.get("tipo"), (ev.get("corpo") or {}).get("evento") or (ev.get("corpo") or {}).get("prova") if isinstance(ev.get("corpo"), dict) else "", flush=True)
        tratta(ev)
    visti = len(eventi)
    time.sleep(0.3)
