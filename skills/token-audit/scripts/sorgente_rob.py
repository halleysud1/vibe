"""token-audit — sorgente Rob: il logbook di Rob invece della trascrizione di Claude Code.

Rob (robotic operated browser) scrive un logbook per ogni esecuzione in
`<Rob>/data/logbook/<AAAA-MM-GG>/<sessione>.jsonl`, una riga JSON per evento: {n, ts, sessione, tipo, dati}.
Per i modelli non Claude (motore Agno, collegamenti con chiave o locali) ogni chiamata al modello lascia
una riga `chiamata_modello` con soli numeri: token in ingresso (compresi i letti da cache), letti e
scritti in cache, in uscita, durata, ruolo (principale | sotto_agente | riassunto) e i prezzi del
listino di Rob. Le conversazioni restano cifrate e non si leggono: niente testo dei risultati dei tool.

Le chat sul motore Claude non passano da qui: l'Agent SDK scrive la trascrizione in ~/.claude/projects
e si analizzano come una sessione Claude Code; il metrics.json le elenca in `sessioni_claude`.

Unita' di analisi: un file di logbook (un'esecuzione di Rob). Un thread per chat e collegamento, perche'
Rob tiene una conversazione per ciascuna coppia; i sotto-agenti e i riassunti di una chat vanno in
thread a parte.
"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from pathlib import Path

from audit_parser import (Analyzer, Pricing, Request, SessionReader, Thread, ToolCall, assemble,
                          parse_ts)

ESITI_OK = {"ok"}


def logbook_dir(rob: Path) -> Path:
    """<Rob>/data/logbook; accetta anche la cartella del logbook stessa."""
    for d in (rob / "data" / "logbook", rob / "logbook", rob):
        if d.is_dir() and any(d.glob("*/*.jsonl")):
            return d
    return rob / "data" / "logbook"


def logbook_files(rob: Path) -> list[Path]:
    return sorted(logbook_dir(rob).glob("*/*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)


def resolve(rob: Path | None, s: str) -> Path:
    p = Path(s)
    if p.is_file():
        return p
    if rob is not None:
        hits = list(logbook_dir(rob).glob(f"*/{s}.jsonl")) or list(logbook_dir(rob).glob(f"*/*{s}*.jsonl"))
        if hits:
            return hits[0]
    raise SystemExit(f"Logbook di Rob non trovato: {s}")


def summary(f: Path) -> dict:
    """Quanto c'e' da analizzare in un file: chiamate dettagliate, richieste con solo il totale, chat Claude."""
    out = Counter()
    chats = set()
    with open(f, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if '"chiamata_modello"' in line:
                out["chiamate"] += 1
            elif '"tipo": "costo"' in line or '"tipo":"costo"' in line:
                try:
                    d = json.loads(line).get("dati") or {}
                except json.JSONDecodeError:
                    continue
                out["costo_claude" if is_claude(d) else "costo_altri"] += 1
                chats.add(d.get("chat"))
    out["chat"] = len(chats - {None})
    return dict(out)


class RobReader:
    def __init__(self, pricing: Pricing):
        self.pricing = pricing
        self.threads: dict[tuple, Thread] = {}
        self.order: list[Thread] = []
        self.limitations: list[str] = []
        self.bad_lines = 0
        self.session_id = None
        self.run_start: dict[tuple, int | None] = {}       # (chat, coll) -> prima richiesta della richiesta in corso
        self.pending_prompts: dict[str, list] = defaultdict(list)
        self.last_main: dict[str, tuple] = {}              # chat -> (chat, coll) dell'ultima chiamata principale
        self.costo_altri: dict[tuple, Counter] = defaultdict(Counter)
        self.esiti: dict[tuple, Counter] = defaultdict(Counter)
        self.costo_claude: dict[str, dict] = {}
        self.senza_dettaglio: dict[tuple, Counter] = defaultdict(Counter)
        self.freni: dict[str, Counter] = defaultdict(Counter)
        self.motori: dict[str, str] = {}
        self.accessi: Counter = Counter()
        self.dettagliate: set[tuple] = set()               # (chat, coll) con righe chiamata_modello

    def thread(self, chat: str, coll: str, ruolo: str) -> Thread:
        key = (chat, coll, ruolo)
        th = self.threads.get(key)
        if th is None:
            base = f"{chat}:{coll}"
            if ruolo == "principale":
                th = Thread(id=base, kind="principale", path="")
            elif ruolo == "riassunto":
                th = Thread(id=base + "/riassunti", kind="subagente", path="",
                            meta={"description": "riassunti della compattazione", "agentType": "riassunto",
                                  "salta_rotture": True})
            else:
                th = Thread(id=base + "/sotto-agenti", kind="subagente", path="",
                            meta={"description": "sotto-agenti (Task) della chat, tutti insieme", "agentType": "sotto_agente",
                                  "salta_rotture": True})
            th.meta.setdefault("extra", {}).update({"chat": chat, "collegamento": coll})
            self.threads[key] = th
            self.order.append(th)
        return th

    def read(self, path: Path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    self.bad_lines += 1
                    continue
                if not isinstance(r, dict) or not isinstance(r.get("dati"), dict):
                    self.bad_lines += 1
                    continue
                self.session_id = self.session_id or r.get("sessione")
                self.event(r)

    def event(self, r: dict):
        t, d, ts = r.get("tipo"), r["dati"], parse_ts(r.get("ts"))
        chat = str(d.get("chat") or "")
        if t == "chiamata_modello":
            self.call(r, d, ts, chat)
        elif t == "costo":
            if not is_claude(d):
                # i Rob di prima del collegamento per servizio non scrivevano il collegamento: vale il modello
                k = (chat, str(d.get("collegamento") or d.get("modello") or "?"))
                c = self.costo_altri[k]
                c.update({"richieste": 1, "token_in": num(d.get("token_in")), "turni": num(d.get("turni"))})
                c["usd_micro"] += int(round(float(d.get("usd") or 0) * 1e6))
                self.esiti[k][str(d.get("esito") or "?")] += 1
                if k not in self.dettagliate or self.run_start.get(k) is None:
                    # una richiesta senza righe di dettaglio: Rob di prima dell'evento chiamata_modello
                    s = self.senza_dettaglio[k]
                    s.update({"richieste": 1, "token_in": num(d.get("token_in")), "token_out": num(d.get("token_out")),
                              "token_cache_letti": num(d.get("token_cache_letti")), "turni": num(d.get("turni"))})
                    s["usd_micro"] += int(round(float(d.get("usd") or 0) * 1e6))
                    s.setdefault("modello", d.get("modello"))
                self.run_start[k] = None
            else:
                sid = str(d.get("sessione") or "?")
                e = self.costo_claude.setdefault(sid, {"sessione_cc": sid, "chat": chat, "modello": d.get("modello"),
                                                       "richieste": 0, "usd": 0.0})
                e["richieste"] += 1
                e["usd"] = round(e["usd"] + float(d.get("usd") or 0), 4)
        elif t == "utente" and chat:
            self.pending_prompts[chat].append((ts, str(d.get("testo") or "")))
        elif t == "tool" and chat and chat in self.last_main:
            th = self.thread(*self.last_main[chat], "principale")
            tid = f"n{r.get('n')}"
            esito = str(d.get("esito") or "")
            th.tools[tid] = ToolCall(id=tid, name=str(d.get("strumento") or "?"),
                                     req_idx=max(0, len(th.requests) - 1), is_error=esito not in ESITI_OK)
            th.tool_order.append(tid)
        elif t == "freno" and chat:
            self.freni[chat][str(d.get("freno") or "?")] += 1
        elif t == "motore" and chat:
            self.motori[chat] = str(d.get("motore") or "")

    def call(self, r: dict, d: dict, ts: float | None, chat: str):
        coll = str(d.get("collegamento") or "?")
        model = str(d.get("modello") or "?")
        ruolo = str(d.get("ruolo") or "principale")
        k = (chat, coll)
        self.dettagliate.add(k)
        if d.get("accesso"):
            self.accessi[str(d["accesso"])] += 1
        # Rob parla con questi modelli coi protocolli chat/responses: cache automatica anche senza prezzi
        self.pricing.models.setdefault(self.pricing.norm(model), {"cache": "automatica"})
        pin = d.get("prezzo_in")
        if pin is not None:
            pin = float(pin)
            pcl = d.get("prezzo_cache_letti")
            self.pricing.register(model, {
                "input": pin, "output": float(d.get("prezzo_out") or 0),
                "read_mult": (float(pcl) / pin) if (pcl is not None and pin) else 1.0,
                "cache": "automatica", "finestra": num(d.get("contesto")) or None,
                "natura": "listino di Rob"})
        tin, letti, scritti = num(d.get("token_in")), num(d.get("token_cache_letti")), num(d.get("token_cache_scritti"))
        usage = {"input_tokens": max(0, tin - letti - scritti), "cache_read_input_tokens": letti,
                 "cache_creation_input_tokens": scritti, "output_tokens": num(d.get("token_out"))}
        ms = d.get("ms")
        start = (ts - num(ms) / 1000) if (ts is not None and ms not in (None, "")) else ts
        th = self.thread(chat, coll, ruolo)
        req = Request(key=(r.get("sessione"), r.get("n")), idx=len(th.requests), start_ts=start, model=model,
                      uuid=f"n{r.get('n')}", usage=usage)
        th.requests.append(req)
        th.first_ts = th.first_ts or start
        th.last_ts = ts or th.last_ts
        if ruolo == "principale":
            self.last_main[chat] = k
            # una richiesta nuova comincia dal primo giro (il contatore si azzera a ogni richiesta)
            if self.run_start.get(k) is None or num(d.get("giro")) == 1:
                self.run_start[k] = req.idx
            for p_ts, testo in self.pending_prompts.pop(chat, []):
                th.human_prompts.append((p_ts, req.idx, testo))
        elif ruolo == "riassunto":
            # La compattazione di Agno avviene all'inizio della richiesta; la riga del riassunto arriva alla fine.
            main = self.threads.get((chat, coll, "principale"))
            i = self.run_start.get(k)
            if main is not None and i is not None and not any(c["req_idx"] == i for c in main.compactions):
                # pre_tokens si completa dopo la lettura, quando i totali delle richieste sono calcolati
                main.compactions.append({"req_idx": i, "trigger": "auto", "pre_tokens": None, "post_tokens": None, "ts": ts})


def is_claude(d: dict) -> bool:
    """Un evento costo del motore Claude porta l'id della sessione del CLI; gli altri motori no."""
    return bool(d.get("sessione")) and not d.get("collegamento")


def num(x) -> int:
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def analyze_rob(path: Path, cfg: dict, with_extracts: bool = True) -> dict:
    t0 = time.time()
    pricing = Pricing(cfg)
    rr = RobReader(pricing)
    rr.read(path)
    # i totali di input servono gia' a lettura (pre_tokens delle compattazioni): calcolo minimo qui
    for th in rr.order:
        for q in th.requests:
            u = q.usage
            q.total_input = u["input_tokens"] + u["cache_read_input_tokens"] + u["cache_creation_input_tokens"]
    for th in rr.order:
        for c in th.compactions:
            i = c["req_idx"]
            if c.get("pre_tokens") is None and i > 0:
                c["pre_tokens"] = th.requests[i - 1].total_input
    threads = [t for t in rr.order if t.kind == "principale"] + [t for t in rr.order if t.kind != "principale"]
    an = Analyzer(cfg, pricing, SessionReader(pricing), threads, with_extracts)
    an.source = "rob"
    an.run()

    # --- per thread: richieste dell'operatore, esiti, freni ---
    for th in threads:
        ex = th.meta.setdefault("extra", {})
        k = (ex["chat"], ex["collegamento"])
        if th.kind == "principale":
            ex["richieste_operatore"] = rr.costo_altri[k]["richieste"]
            ex["esiti_richieste"] = dict(rr.esiti[k])
            ex["freni"] = dict(rr.freni.get(ex["chat"], {}))
            ex["errori_tool"] = sum(1 for tc in th.tools.values() if tc.is_error)
            th.meta["tool_piu_usati"] = dict(Counter(tc.name for tc in th.tools.values()).most_common(8))

    # --- controllo: le righe per chiamata devono sommare gli eventi costo delle stesse chat ---
    tin_calls = sum(q.total_input for th in threads for q in th.requests)
    det = [k for k in rr.costo_altri if k in rr.dettagliate]
    tin_costo = sum(rr.costo_altri[k]["token_in"] - rr.senza_dettaglio[k]["token_in"] for k in det)
    usd_rob = sum(rr.costo_altri[k]["usd_micro"] - rr.senza_dettaglio[k]["usd_micro"] for k in det) / 1e6
    ours = an.total_cost
    if usd_rob > 0:
        scarto = round((ours - usd_rob) / usd_rob * 100, 2)
        controllo = {"costo_sorgente_usd": round(usd_rob, 4), "costo_parser_stessa_finestra_usd": round(ours, 4),
                     "scarto_pct": scarto, "confrontabile": True,
                     "nota": "costo che Rob ha registrato negli eventi costo (listino di Rob, solo collegamenti a consumo) "
                             "contro il costo calcolato qui dalle righe per chiamata; i token in ingresso: "
                             f"{tin_calls:,} dalle chiamate, {tin_costo:,} dagli eventi costo"}
    elif not tin_costo:
        controllo = {"costo_sorgente_usd": None, "costo_parser_stessa_finestra_usd": round(ours, 4), "scarto_pct": None,
                     "confrontabile": False,
                     "nota": "gli eventi costo delle chat con righe per chiamata mancano o non riportano token: niente da confrontare"}
    else:
        scarto = round((tin_calls - tin_costo) / tin_costo * 100, 2)
        controllo = {"costo_sorgente_usd": 0.0, "costo_parser_stessa_finestra_usd": round(ours, 4),
                     "scarto_pct": scarto, "confrontabile": tin_costo > 0,
                     "nota": "nessun costo in dollari registrato da Rob (abbonamento o modello locale): lo scarto e' sui token "
                             f"in ingresso, {tin_calls:,} dalle righe per chiamata contro {tin_costo:,} dagli eventi costo"}

    lim = [
        "sorgente: logbook di Rob. Le conversazioni sono cifrate e non vengono lette: niente risultati dei tool ne' "
        "istruzioni, quindi AUD-TOOL-01..04, AUD-SUB-01/02, AUD-CTX-01 e AUD-CTX-04 non si applicano",
        "cache automatica del fornitore (OpenAI, DeepSeek e simili): niente costo di scrittura e durata decisa dal "
        "fornitore, quindi le regole sul TTL (AUD-CACHE-04) non si applicano",
        "un file di logbook copre una sola esecuzione di Rob: una chat cominciata prima o continuata dopo compare solo in parte",
        "i sotto-agenti di una chat sono in un solo thread, come i riassunti: per loro solo costi e conteggi, non le rotture di cache",
        "contesto della finestra dalla scheda del modello nel listino di Rob (puo' mancare: allora vale la soglia assoluta)",
    ]
    if rr.bad_lines:
        lim.append(f"{rr.bad_lines} righe JSON non leggibili saltate")
    nd = {k: v for k, v in rr.senza_dettaglio.items() if v["richieste"]}
    if nd:
        lim.append(f"{sum(v['richieste'] for v in nd.values())} richieste di modelli non Claude senza righe chiamata_modello "
                   "(Rob precedente all'evento): solo i totali, in richieste_senza_dettaglio, fuori dalle regole")
    if rr.costo_claude:
        lim.append(f"{len(rr.costo_claude)} sessioni sul motore Claude: hanno la trascrizione in ~/.claude/projects e si "
                   "analizzano a parte con --session <sessione_cc> (elenco in sessioni_claude)")
    acc = set(rr.accessi)
    account = ("api" if acc == {"chiave"} else "abbonamento" if acc == {"abbonamento"} else
               "locale" if acc == {"locale"} else "misto" if acc else "sconosciuto")
    sessione = {"id": rr.session_id or path.stem, "sorgente": str(path), "sistema": "rob",
                "account": account, "dimensione_mb": round(path.stat().st_size / 1e6, 2),
                "accessi": dict(rr.accessi)}
    prompts = sorted((p for th in threads if th.kind == "principale" for p in th.human_prompts), key=lambda p: p[0] or 0)
    extra = {
        "sessioni_claude": sorted(rr.costo_claude.values(), key=lambda e: -e["usd"])[:20],
        "richieste_senza_dettaglio": [
            {"chat": k[0], "collegamento": k[1], "modello": v.get("modello"), **{x: v[x] for x in
             ("richieste", "token_in", "token_cache_letti", "token_out", "turni")}, "usd": round(v["usd_micro"] / 1e6, 4),
             "cache_hit_rate": round(v["token_cache_letti"] / v["token_in"], 4) if v["token_in"] else None}
            for k, v in nd.items()][:20],
    }
    return assemble(cfg, pricing, an, threads, sessione, lim, controllo,
                    istruzioni={"nota": "Rob non usa CLAUDE.md ne' hook: le istruzioni sono sue e cifrate"},
                    prompts=prompts, with_extracts=with_extracts, t0=t0, extra=extra)
