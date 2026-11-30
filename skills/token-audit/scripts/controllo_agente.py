"""token-audit — controllo di un agente: tutte le sue sessioni di un periodo, in un riepilogo.

Legge l'elenco degli agenti (`~/.claude/token-audit/agenti.toml`), analizza con le funzioni del parser
ogni sessione del periodo (trascrizioni Claude Code / Agent SDK, sessioni di un agente Agno, logbook di Rob),
somma i risultati
in un `riepilogo.json` compatto, lo confronta con il controllo precedente dello storico, misura l'effetto
delle correzioni attive del registro (`correzioni.py`) e decide se c'e' da avvisare. Solo libreria standard.
Procedura d'uso: SKILL.md della skill, § Controllo di un agente.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import tomllib
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import correzioni as reg  # noqa: E402
from audit_parser import DEFAULT_CONFIG, analyze, iso, parse_ts  # noqa: E402

SCHEMA = "agente-2"
BASE = Path.home() / ".claude" / "token-audit"


# ---------------------------------------------------------------------------
# Elenco degli agenti e sorgenti
# ---------------------------------------------------------------------------
def carica_agenti(path: Path) -> tuple[dict, dict]:
    if not path.is_file():
        sys.exit(f"Elenco degli agenti non trovato: {path} (vedi SKILL.md, «Controllo di un agente»)")
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    agenti = data.get("agenti") or {}
    if not agenti:
        sys.exit(f"Nessun agente in {path}: serve almeno un blocco [agenti.<nome>]")
    for nome, a in agenti.items():
        if not a.get("cartella"):
            sys.exit(f"agente {nome}: manca «cartella»")
    return data.get("impostazioni") or {}, agenti


def sorgenti(agente: dict, claude_dir: Path, da_ts: float, ora: float, attive_s: int) -> tuple[list, list]:
    """Le sessioni del periodo: [(tipo, percorso)], e quelle saltate perche' probabilmente in corso."""
    trovate, attive = [], []
    proj = claude_dir / "projects"
    visti = set()
    for patt in agente.get("sessioni") or []:
        for d in sorted(proj.glob(patt)):
            if not d.is_dir():
                continue
            for f in d.glob("*.jsonl"):
                if f in visti:
                    continue
                visti.add(f)
                mt = f.stat().st_mtime
                if mt < da_ts:
                    continue
                (attive if ora - mt < attive_s else trovate).append(("claude-code", f))
    if agente.get("rob"):
        import sorgente_rob as sr
        for f in sr.logbook_files(Path(agente["cartella"])):
            mt = f.stat().st_mtime
            if mt < da_ts:
                continue
            s = sr.summary(f)
            if not (s.get("chiamate") or s.get("costo_altri")):
                continue                    # solo totali Claude: le sessioni Claude si leggono dalle trascrizioni
            (attive if ora - mt < attive_s else trovate).append(("rob", f))
    if agente.get("agno"):
        import sorgente_agno as sa
        db = Path(agente["agno"])
        db = db if db.is_absolute() else Path(agente["cartella"]) / db
        for v in sa.voci(db, da_ts):
            (attive if ora - v.stat().st_mtime < attive_s else trovate).append(("agno", v))
    trovate.sort(key=lambda x: x[1].stat().st_mtime)
    return trovate, attive


def analizza(tipo: str, f: Path, cfg: dict) -> dict:
    if tipo == "rob":
        import sorgente_rob as sr
        return sr.analyze_rob(f, cfg, with_extracts=False)
    if tipo == "agno":
        import sorgente_agno as sa
        return sa.analyze_agno(f.db, f.stem, cfg, with_extracts=False)
    return analyze(f, cfg, Path.home(), with_extracts=False)


# ---------------------------------------------------------------------------
# Riepilogo
# ---------------------------------------------------------------------------
def riepilogo(nome: str, agente: dict, giorni: int, cfg: dict, claude_dir: Path, attive_s: int = 7200,
              max_sessioni: int = 400, ora: float | None = None, dal_ts: float | None = None) -> dict:
    """`dal_ts`: solo le sessioni COMINCIATE da quel momento (verifica di una correzione, §13.4)."""
    t0 = time.time()
    ora = ora or time.time()
    da_ts = dal_ts if dal_ts is not None else ora - giorni * 86400
    trovate, attive = sorgenti(agente, claude_dir, da_ts, ora, attive_s)
    troncate = max(0, len(trovate) - max_sessioni)
    trovate = trovate[-max_sessioni:]

    tot = Counter()
    voci = Counter()
    hit_num = hit_den = 0.0
    picchi, compattazioni, riprese_usd, riprese_n = [], 0, 0.0, 0
    regole = defaultdict(lambda: {"casi": 0, "spreco_usd": 0.0, "sessioni": 0})
    modelli = defaultdict(lambda: {"richieste": 0, "costo_usd": 0.0})
    tool = defaultdict(lambda: {"chiamate": 0, "token_risultati": 0, "errori": 0})
    candidati, sessioni, errori = [], [], []
    limitazioni = Counter()
    per_sorgente, vuote = Counter(), Counter()
    istruzioni, ultima_cc = None, 0.0
    spreco = 0.0
    prima_del_dal = 0

    for tipo, f in trovate:
        try:
            m = analizza(tipo, f, cfg)
        except Exception as e:  # una sessione illeggibile non ferma il controllo
            errori.append({"sessione": f.stem, "errore": f"{type(e).__name__}: {str(e)[:200]}"})
            continue
        t = m["totali"]
        if dal_ts is not None and (parse_ts((m.get("sessione") or {}).get("inizio")) or f.stat().st_mtime) < dal_ts:
            prima_del_dal += 1              # cominciata prima: gira ancora col codice vecchio
            continue
        if not t.get("richieste"):
            vuote[tipo] += 1                # es. logbook di Rob con i soli totali (prima del 23/11/2026)
            continue
        per_sorgente[tipo] += 1
        data = datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d")
        for k in ("richieste", "input", "cache_creation", "cache_creation_5m", "cache_creation_1h", "cache_read",
                  "total_input", "output"):
            tot[k] += t.get(k) or 0
        tot["costo_usd"] += t.get("costo_usd") or 0.0
        voci.update(t.get("costo_per_voce") or {})
        if t.get("cache_hit_rate") is not None:
            hit_num += t["cache_hit_rate"] * t["total_input"]
            hit_den += t["total_input"]
        principali = [th for th in m["thread"] if th["tipo"] == "principale"]
        prompt = sum(th.get("prompt_utente") or 0 for th in principali)
        tot["prompt_utente"] += prompt
        picco = max((th["picco_contesto"] for th in principali), default=0)
        picchi.append(picco)
        compattazioni += sum(len(th.get("compattazioni") or []) for th in principali)
        for th in principali:
            if th.get("costo_riprese_oltre_1h_usd"):
                riprese_usd += th["costo_riprese_oltre_1h_usd"]
                riprese_n += 1
        for rid, x in (m.get("riepilogo_regole") or {}).items():
            r = regole[rid]
            r["casi"] += x.get("occorrenze", 0)
            r["spreco_usd"] += x.get("spreco_usd") or 0.0
            r["sessioni"] += 1
        spreco += (m.get("spreco_recuperabile") or {}).get("usd") or 0.0
        for mm in m.get("modelli") or []:
            modelli[mm["id"]]["richieste"] += mm["richieste"]
            modelli[mm["id"]]["costo_usd"] += mm["costo_usd"] or 0.0
        for nome_t, x in (m.get("tool") or {}).items():
            for k in tool[nome_t]:
                tool[nome_t][k] += x.get(k) or 0
        for c in m.get("candidati") or []:
            candidati.append({"sessione": f.stem[:12], "data": data, "regola": c["regola"],
                              "spreco_usd": c.get("spreco_usd"), "evidenza": str(c.get("evidenza") or "")[:220],
                              **({"causa": c["causa_probabile"]} if c.get("causa_probabile") else {})})
        for x in m.get("limitazioni") or []:
            limitazioni[x[:160]] += 1
        regole_s = sorted((m.get("riepilogo_regole") or {}).items(), key=lambda kv: -(kv[1].get("spreco_usd") or 0))
        sessioni.append({"sessione": f.stem[:12], "sorgente": tipo, "data": data,
                         "costo_usd": round(t.get("costo_usd") or 0.0, 4), "richieste": t["richieste"],
                         "prompt_utente": prompt, "cache_hit_rate": t.get("cache_hit_rate"), "picco_contesto": picco,
                         "regole": {rid: round(x.get("spreco_usd") or 0, 4) for rid, x in regole_s[:3]}})
        if tipo == "claude-code" and f.stat().st_mtime > ultima_cc:
            ultima_cc, istruzioni = f.stat().st_mtime, m.get("istruzioni")

    costo = tot["costo_usd"]
    prompt = tot["prompt_utente"]
    totali = {
        "sessioni": sum(per_sorgente.values()), "richieste": tot["richieste"], "prompt_utente": prompt,
        "costo_usd": round(costo, 4),
        "costo_per_voce": {k: round(voci[k], 4) for k in ("input", "scrittura_cache", "lettura_cache", "output")},
        "costo_per_prompt_usd": round(costo / prompt, 4) if prompt else None,
        "cache_hit_rate": round(hit_num / hit_den, 4) if hit_den else None,
        "token": {k: tot[k] for k in ("input", "cache_creation", "cache_creation_5m", "cache_creation_1h",
                                      "cache_read", "total_input", "output")},
        "spreco_recuperabile_usd": round(spreco, 4),
        "quota_spreco": round(spreco / costo, 4) if costo else None,
        "nota": "hit rate: media delle sessioni (senza cold start) pesata sui token in ingresso; lo spreco somma i "
                "candidati di tutte le sessioni e puo' contare due volte cause sovrapposte",
    }
    soglia_ctx = ((cfg.get("regole", {}).get("AUD-CTX-02") or {}).get("token_alert_assoluto") or {}).get("valore", 100_000)
    contesto = {
        "picco_mediano": int(statistics.median(picchi)) if picchi else None,
        "picco_massimo": max(picchi) if picchi else None,
        "sessioni_oltre_soglia": sum(1 for p in picchi if p > soglia_ctx), "soglia": soglia_ctx,
        "compattazioni": compattazioni,
        "riprese_oltre_1h": {"thread": riprese_n, "costo_usd": round(riprese_usd, 4)},
    }
    candidati.sort(key=lambda c: -(c["spreco_usd"] or 0))
    sessioni.sort(key=lambda s: -s["costo_usd"])
    res = {
        "schema_version": SCHEMA,
        "agente": {"nome": nome, "cartella": agente["cartella"], "codice": agente.get("codice") or [],
                   "note": agente.get("note") or "", "sorgenti": {"sessioni": agente.get("sessioni") or [],
                                                                    "rob": bool(agente.get("rob")),
                                                                    "agno": agente.get("agno") or ""}},
        "periodo": {"da": iso(da_ts), "a": iso(ora),
                    "giorni": round((ora - da_ts) / 86400, 1) if dal_ts is not None else giorni,
                    **({"solo_cominciate_dal": iso(dal_ts), "cominciate_prima": prima_del_dal}
                       if dal_ts is not None else {})},
        "sessioni": {"analizzate": dict(per_sorgente), "senza_richieste_dettagliate": dict(vuote),
                     "nota": "senza richieste dettagliate: trascrizioni vuote o interrotte, o logbook di Rob con i soli "
                             "totali (precedenti alle righe chiamata_modello); non sono sessioni di sviluppo",
                     "saltate_in_corso": len(attive),
                     "oltre_il_massimo": troncate, "errori": errori[:10]},
        "totali": totali,
        "contesto": contesto,
        "regole": {rid: {**x, "spreco_usd": round(x["spreco_usd"], 4)}
                   for rid, x in sorted(regole.items(), key=lambda kv: -kv[1]["spreco_usd"])},
        "candidati_principali": candidati[:15],
        "sessioni_peggiori": sessioni[:8],
        "modelli": {k: {"richieste": x["richieste"], "costo_usd": round(x["costo_usd"], 4)}
                    for k, x in sorted(modelli.items(), key=lambda kv: -kv[1]["costo_usd"])},
        "tool": dict(sorted(tool.items(), key=lambda kv: -kv[1]["token_risultati"])[:12]),
        "istruzioni": compatta_istruzioni(istruzioni),
        "limitazioni": [f"{x} (in {n} sessioni)" if n > 1 else x for x, n in limitazioni.most_common(12)],
    }
    res["metriche"] = metriche(res)
    res["_tempo_s"] = round(time.time() - t0, 1)
    return res


def metriche(r: dict) -> dict:
    """I numeri con cui si giudica una correzione (§13.4), normalizzati perche' settimane con carichi diversi
    restino confrontabili. Tutti scendono quando si migliora, tranne `cache_hit_rate`."""
    t, c = r["totali"], r["contesto"]
    prompt, scritti = t["prompt_utente"], t["token"]["cache_creation"]

    def per_prompt(x):
        return round(x / prompt, 4) if prompt else None
    m = {
        "costo_per_prompt_usd": t["costo_per_prompt_usd"],
        "cache_hit_rate": t["cache_hit_rate"],
        "quota_cache_1h": round(t["token"]["cache_creation_1h"] / scritti, 4) if scritti else None,
        "picco_mediano": c["picco_mediano"],
        "riprese_oltre_1h_per_prompt_usd": per_prompt(c["riprese_oltre_1h"]["costo_usd"]),
        "spreco_per_prompt_usd": per_prompt(t["spreco_recuperabile_usd"]),
    }
    for rid, x in r["regole"].items():
        m[f"spreco_per_prompt_usd:{rid}"] = per_prompt(x["spreco_usd"])
    for nome_t, x in r["tool"].items():
        if x["chiamate"]:
            m[f"token_risultati_per_chiamata:{nome_t}"] = round(x["token_risultati"] / x["chiamate"], 1)
    return m


def compatta_istruzioni(ist: dict | None) -> dict | None:
    if not ist:
        return None
    out = {k: v for k, v in ist.items() if k != "claude_md"}
    if "claude_md" in ist:
        out["claude_md"] = [{k: x.get(k) for k in ("path", "righe", "direttive_stimate") if k in x}
                            for x in ist["claude_md"]][:10]
    return out


# ---------------------------------------------------------------------------
# Storico, confronto, avviso
# ---------------------------------------------------------------------------
def voce_storico(r: dict) -> dict:
    return {"schema_version": SCHEMA, "data": r["periodo"]["a"][:10], "periodo": r["periodo"],
            "totali": {k: v for k, v in r["totali"].items() if k != "nota"},
            "contesto": r["contesto"],
            "regole": {rid: {"casi": x["casi"], "spreco_usd": x["spreco_usd"]} for rid, x in r["regole"].items()},
            "metriche": r.get("metriche") or {},
            "correzioni": [{"id": c["id"], "stato": c["stato"], "esito": (c.get("ultima_verifica") or {}).get("esito")}
                           for c in r.get("correzioni") or []]}


def precedente(cartella: Path, oggi: str) -> dict | None:
    if not cartella.is_dir():
        return None
    for f in sorted(cartella.glob("*.json"), reverse=True):
        if f.stem < oggi:
            try:
                return json.loads(f.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
    return None


def confronto(r: dict, prec: dict | None) -> dict | None:
    if prec is None:
        return None
    a, b = r["totali"], prec["totali"]

    def var(k):
        x, y = a.get(k), b.get(k)
        return round((x - y) / y, 4) if x is not None and y else None
    ra, rb = r["regole"], prec.get("regole") or {}
    return {
        "precedente": prec["data"],
        "costo_usd": {"ora": a["costo_usd"], "prima": b.get("costo_usd"), "variazione": var("costo_usd")},
        "costo_per_prompt_usd": {"ora": a["costo_per_prompt_usd"], "prima": b.get("costo_per_prompt_usd"),
                                 "variazione": var("costo_per_prompt_usd")},
        "cache_hit_rate": {"ora": a["cache_hit_rate"], "prima": b.get("cache_hit_rate"),
                           "punti": round((a["cache_hit_rate"] - b["cache_hit_rate"]) * 100, 1)
                           if a["cache_hit_rate"] is not None and b.get("cache_hit_rate") is not None else None},
        "quota_spreco": {"ora": a["quota_spreco"], "prima": b.get("quota_spreco")},
        "picco_mediano": {"ora": r["contesto"]["picco_mediano"], "prima": (prec.get("contesto") or {}).get("picco_mediano")},
        "compattazioni": {"ora": r["contesto"]["compattazioni"], "prima": (prec.get("contesto") or {}).get("compattazioni")},
        "regole_nuove": {rid: ra[rid]["spreco_usd"] for rid in ra if rid not in rb},
        "regole_sparite": sorted(rid for rid in rb if rid not in ra),
        "regole_variate": {rid: {"ora": ra[rid]["spreco_usd"], "prima": rb[rid]["spreco_usd"]}
                           for rid in ra if rid in rb and abs(ra[rid]["spreco_usd"] - rb[rid]["spreco_usd"]) >= 0.5},
    }


def avviso(r: dict, conf: dict | None, soglie: dict) -> dict:
    t = r["totali"]
    # una correzione che non ha funzionato si segnala anche in una settimana con pochi dati
    motivi = [f"correzione {c['id']} «{c['titolo']}»: {c['ultima_verifica']['esito']}, valutare di tornare indietro"
              for c in r.get("correzioni") or []
              if (c.get("ultima_verifica") or {}).get("esito") in ("inefficace", "peggiorata")
              and c["ultima_verifica"].get("data") == r["periodo"]["a"][:10]]
    if t["prompt_utente"] < soglie.get("prompt_minimi", 5):
        return {"si": bool(motivi), "motivi": motivi or [f"pochi dati: {t['prompt_utente']} prompt nel periodo"]}
    if conf is None:
        motivi.append("primo controllo: fa da base per i prossimi")
    else:
        v = conf["costo_per_prompt_usd"]["variazione"]
        if v is not None and v > soglie.get("aumento_costo_per_prompt", 0.25):
            motivi.append(f"costo per prompt +{v:.0%} rispetto al {conf['precedente']}")
        p = conf["cache_hit_rate"]["punti"]
        if p is not None and p < -soglie.get("calo_hit_rate_punti", 5):
            motivi.append(f"hit rate della cache {p:+.1f} punti")
        nuove = {k: x for k, x in conf["regole_nuove"].items() if x >= soglie.get("regola_nuova_usd", 1.0)}
        if nuove:
            motivi.append("problemi nuovi: " + ", ".join(f"{k} (${x:.2f})" for k, x in nuove.items()))
    if (t["spreco_recuperabile_usd"] >= soglie.get("spreco_minimo_usd", 2.0)
            and (t["quota_spreco"] or 0) >= soglie.get("spreco_minima_quota", 0.10)):
        motivi.append(f"risparmio da prendere: ${t['spreco_recuperabile_usd']:.2f} stimati "
                      f"({t['quota_spreco']:.0%} del costo del periodo)")
    return {"si": bool(motivi), "motivi": motivi or ["nessun peggioramento e nessun risparmio sopra soglia"]}


def controlla(nome: str, agente: dict, giorni: int, cfg: dict, claude_dir: Path, base: Path,
              salva_storico: bool = True, ora: float | None = None, attive_s: int = 7200) -> dict:
    r = riepilogo(nome, agente, giorni, cfg, claude_dir, attive_s=attive_s, ora=ora)
    cartella = base / "storico" / nome
    oggi = r["periodo"]["a"][:10]
    prec = precedente(cartella, oggi)
    r["confronto"] = confronto(r, prec)
    r["correzioni"] = verifica_correzioni(nome, agente, cfg, claude_dir, base, oggi, scrivi=salva_storico,
                                          ora=ora, attive_s=attive_s)
    r["avviso"] = avviso(r, r["confronto"], cfg.get("controllo_agente") or {})
    if salva_storico and r["totali"]["sessioni"]:
        cartella.mkdir(parents=True, exist_ok=True)
        (cartella / f"{oggi}.json").write_text(json.dumps(voce_storico(r), ensure_ascii=False, indent=1),
                                               encoding="utf-8")
    return r


def verifica_correzioni(nome: str, agente: dict, cfg: dict, claude_dir: Path, base: Path, oggi: str,
                        scrivi: bool = True, ora: float | None = None, attive_s: int = 7200) -> list[dict]:
    """Per ogni correzione attiva: la sua metrica sulle sole sessioni cominciate dopo `attiva_dal`, e l'esito.
    Restituisce il registro in forma compatta, per il riepilogo e per il revisore."""
    voci = reg.carica(base, nome)
    for v in voci:
        dal = parse_ts(v.get("attiva_dal"))
        if v["stato"] not in reg.DA_VERIFICARE or dal is None:
            continue
        dopo = riepilogo(nome, agente, 0, cfg, claude_dir, attive_s=attive_s, ora=ora, dal_ts=dal)
        ver = reg.valuta(v, dopo["metriche"], dopo["totali"]["prompt_utente"],
                         cfg.get("verifica_correzioni") or {}, cfg.get("controllo_agente") or {})
        ver["sessioni_dopo"] = dopo["totali"]["sessioni"]
        if scrivi:
            reg.registra_verifica(base, nome, v["id"], ver, oggi)
        else:                                   # prova senza scrivere: l'esito si vede solo nel riepilogo
            v["verifiche"] = (v.get("verifiche") or []) + [{"data": oggi, **ver}]
    return reg.per_il_revisore(reg.carica(base, nome) if scrivi else voci)


def riga(r: dict) -> str:
    t = r["totali"]
    hit = f"{t['cache_hit_rate']:.1%}" if t["cache_hit_rate"] is not None else "n/d"
    pp = f"${t['costo_per_prompt_usd']:.3f}" if t["costo_per_prompt_usd"] is not None else "n/d"
    av = "AVVISO: " + "; ".join(r["avviso"]["motivi"]) if r["avviso"]["si"] else r["avviso"]["motivi"][0]
    testo = (f"{r['agente']['nome']}: {t['sessioni']} sessioni, {t['prompt_utente']} prompt, ${t['costo_usd']:.2f} "
             f"({pp} a prompt), hit {hit}, spreco stimato ${t['spreco_recuperabile_usd']:.2f} — {av}")
    for c in r.get("correzioni") or []:
        u = c.get("ultima_verifica")
        if u and u.get("data") == r["periodo"]["a"][:10]:
            mis = f", {u['metrica']} {u['prima']} -> {u['misurato']}" if "misurato" in u else ""
            testo += f"\n  correzione {c['id']} «{c['titolo']}»: {u['esito']}{mis}"
    return testo


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="token-audit: controllo di un agente su un periodo")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--elenco", action="store_true", help="agenti, sessioni nel periodo, ultimo controllo")
    g.add_argument("--agente", help="nome dell'agente in agenti.toml")
    g.add_argument("--tutti", action="store_true", help="tutti gli agenti (il controllo settimanale)")
    ap.add_argument("--agenti", help="elenco degli agenti (default ~/.claude/token-audit/agenti.toml)")
    ap.add_argument("--giorni", type=int, help="ampiezza del periodo (default: impostazioni.giorni, poi 7)")
    ap.add_argument("--dal", help="data, o data e ora ISO: solo le sessioni cominciate da allora (misura a mano di "
                                  "una correzione; non scrive lo storico e non confronta)")
    ap.add_argument("--out", help="file del riepilogo (con --agente; default stdout)")
    ap.add_argument("--out-dir", help="cartella dei riepiloghi (con --tutti): riepilogo-<agente>.json")
    ap.add_argument("--senza-storico", action="store_true", help="non scrivere lo storico (prove)")
    ap.add_argument("--base", default=str(BASE), help="cartella di token-audit (storico, agenti.toml)")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--claude-dir", default=str(Path.home() / ".claude"))
    ap.add_argument("--active-window", type=int, default=7200, help="secondi: piu' recenti di cosi' = in corso")
    a = ap.parse_args(argv)
    base = Path(a.base)
    imp, agenti = carica_agenti(Path(a.agenti) if a.agenti else base / "agenti.toml")
    giorni = a.giorni or int(imp.get("giorni", 7))
    with open(a.config, "rb") as fh:
        cfg = tomllib.load(fh)
    claude_dir = Path(a.claude_dir)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if a.elenco:
        ora = time.time()
        for nome, ag in agenti.items():
            trov, att = sorgenti(ag, claude_dir, ora - giorni * 86400, ora, a.active_window)
            n = Counter(t for t, _ in trov)
            st = sorted((base / "storico" / nome).glob("*.json"))
            print(f"{nome}: {sum(n.values())} sessioni negli ultimi {giorni} giorni "
                  f"({', '.join(f'{k} {v}' for k, v in n.items()) or 'nessuna'}), {len(att)} in corso; "
                  f"ultimo controllo: {st[-1].stem if st else 'mai'}")
        print(f"report in: {imp.get('cartella_report') or base / 'reports'}")
        return 0

    nomi = list(agenti) if a.tutti else [a.agente]
    for nome in nomi:
        if nome not in agenti:
            sys.exit(f"Agente sconosciuto: {nome} (in elenco: {', '.join(agenti)})")
    dal_ts = None
    if a.dal:
        dal_ts = parse_ts(a.dal if "T" in a.dal else a.dal + "T00:00:00")
        if dal_ts is None:
            sys.exit(f"--dal non e' una data ISO: {a.dal}")
    for nome in nomi:
        if dal_ts is not None:
            r = riepilogo(nome, agenti[nome], giorni, cfg, claude_dir, attive_s=a.active_window, dal_ts=dal_ts)
            r["confronto"], r["correzioni"] = None, reg.per_il_revisore(reg.carica(base, nome))
            r["avviso"] = {"si": False, "motivi": [f"misura dal {a.dal}: nessun confronto"]}
        else:
            r = controlla(nome, agenti[nome], giorni, cfg, claude_dir, base, salva_storico=not a.senza_storico,
                          attive_s=a.active_window)
        testo = json.dumps(r, ensure_ascii=False, indent=1)
        if a.tutti and a.out_dir:
            Path(a.out_dir).mkdir(parents=True, exist_ok=True)
            out = Path(a.out_dir) / f"riepilogo-{nome}.json"
        else:
            out = Path(a.out) if a.out else None
        if out:
            out.write_text(testo, encoding="utf-8")
            print(riga(r))
            print(f"  riepilogo: {out} (~{int(len(testo) / 3.5):,} token, {r['_tempo_s']} s)")
        else:
            print(testo)
    if a.tutti:
        print(f"report in: {imp.get('cartella_report') or base / 'reports'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
