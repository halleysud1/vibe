"""token-audit — sorgente Agno: le sessioni salvate da un agente Agno/AgentOS (per esempio uno scaffoldato
con agentify) invece della trascrizione di Claude Code.

Agno salva ogni sessione in una riga della tabella `agno_sessions` (SqliteDb, di default in
`data/agent_memory.db` negli agenti agentify). La colonna `runs` contiene le esecuzioni: ogni messaggio
dell'assistente ha le sue `metrics` (token in ingresso, in uscita, letti e scritti in cache) e le
chiamate ai tool; i messaggi `tool` hanno il risultato e `tool_call_error`. I messaggi con
`from_history: true` sono la storia rimandata al modello, non chiamate nuove: si saltano.

Attenzione ai token in ingresso: con Claude, Agno salva in `input_tokens` solo la parte NON in cache;
con i provider OpenAI-compatible (OpenAI, DeepSeek, GLM, ...) e con Gemini `input_tokens` comprende gia'
i letti da cache. Qui si riportano tutti alla forma della Messages API.

Formato verificato su Agno 2.6.4. Solo SQLite: per Postgres esporta la tabella o punta una copia.
Solo libreria standard.
"""
from __future__ import annotations

import json
import sqlite3
import time
from collections import Counter
from pathlib import Path

from audit_parser import Analyzer, Pricing, Request, SessionReader, Thread, ToolCall, assemble

TABELLA = "agno_sessions"


def _json(x):
    """La colonna JSON di SqliteDb arriva come testo, a volte codificato due volte."""
    while isinstance(x, (str, bytes)):
        try:
            x = json.loads(x)
        except (TypeError, ValueError):
            return None
    return x


def _connect(db: Path) -> sqlite3.Connection:
    if not db.is_file():
        raise SystemExit(f"Database di Agno non trovato: {db}")
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    if not con.execute("select 1 from sqlite_master where type='table' and name=?", (TABELLA,)).fetchone():
        raise SystemExit(f"{db} non ha la tabella {TABELLA}: non e' un database di sessioni Agno")
    return con


def list_sessions(db: Path, limit: int = 15) -> list[dict]:
    con = _connect(db)
    rows = con.execute(f"select session_id, session_type, coalesce(team_id, agent_id), created_at, "
                       f"coalesce(updated_at, created_at), length(runs) from {TABELLA} "
                       f"order by coalesce(updated_at, created_at) desc limit ?", (limit,)).fetchall()
    return [{"session_id": r[0], "tipo": r[1], "agente": r[2], "creata": r[3], "aggiornata": r[4],
             "dimensione_kb": round((r[5] or 0) / 1e3, 1)} for r in rows]


def _num(x) -> int:
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def _anthropic(provider: str | None, model: str) -> bool:
    return "anthropic" in (provider or "").lower() or model.startswith("claude-")


class AgnoReader:
    def __init__(self, pricing: Pricing):
        self.pricing = pricing
        self.threads: dict[tuple, Thread] = {}
        self.order: list[Thread] = []
        self.seen_runs: set[str] = set()
        self.history_skipped = 0
        self.cost_declared = 0.0
        self.runs = Counter()

    def thread(self, kind: str, name: str) -> Thread:
        key = (kind, name)
        th = self.threads.get(key)
        if th is None:
            th = Thread(id=name if kind == "principale" else f"membro:{name}", kind=kind, path="",
                        meta={"extra": {"agente": name}})
            if kind != "principale":
                th.meta.update({"description": f"membro del team: {name}", "agentType": name,
                                "salta_rotture": True})
            self.threads[key] = th
            self.order.append(th)
        return th

    def run(self, r: dict, main_kind: str, member: bool):
        rid = str(r.get("run_id") or "")
        if rid and rid in self.seen_runs:
            return
        self.seen_runs.add(rid)
        is_member = member or bool(r.get("parent_run_id"))
        name = str((r.get("agent_id") if is_member else (r.get("team_id") or r.get("agent_id"))) or "?")
        th = self.thread("subagente" if is_member else main_kind, name)
        self.runs["membro" if is_member else "principale"] += 1
        model = str(r.get("model") or "?")
        provider = r.get("model_provider")
        if not _anthropic(provider, model):
            # OpenAI-compatible, Gemini: cache automatica del fornitore, nessuna scrittura a pagamento
            self.pricing.models.setdefault(self.pricing.norm(model), {"cache": "automatica"})
        pending_prompts = []
        for m in r.get("messages") or []:
            if not isinstance(m, dict):
                continue
            if m.get("from_history"):
                self.history_skipped += 1
                continue
            ts = m.get("created_at")
            ts = float(ts) if ts else None
            role = m.get("role")
            if role == "user":
                pending_prompts.append((ts, str(m.get("content") or "")))
            elif role == "assistant" and isinstance(m.get("metrics"), dict):
                mt = m["metrics"]
                tin, cr, cw = _num(mt.get("input_tokens")), _num(mt.get("cache_read_tokens")), \
                    _num(mt.get("cache_write_tokens"))
                uncached = tin if _anthropic(provider, model) else max(0, tin - cr - cw)
                usage = {"input_tokens": uncached, "cache_read_input_tokens": cr,
                         "cache_creation_input_tokens": cw, "output_tokens": _num(mt.get("output_tokens"))}
                if mt.get("cost"):
                    self.cost_declared += float(mt["cost"])
                req = Request(key=(rid, m.get("id")), idx=len(th.requests), start_ts=ts, model=model,
                              uuid=m.get("id"), usage=usage)
                th.requests.append(req)
                th.first_ts = th.first_ts or ts
                th.last_ts = ts or th.last_ts
                for p_ts, testo in pending_prompts:
                    if not is_member:
                        th.human_prompts.append((p_ts, req.idx, testo))
                pending_prompts = []
                for tc in m.get("tool_calls") or []:
                    tid = str(tc.get("id") or f"{rid}:{len(th.tools)}")
                    fn = tc.get("function") or {}
                    th.tools[tid] = ToolCall(id=tid, name=str(fn.get("name") or tc.get("tool_name") or "?"),
                                             req_idx=req.idx, input_chars=len(str(fn.get("arguments") or "")))
                    th.tool_order.append(tid)
            elif role == "tool":
                tid = str(m.get("tool_call_id") or "")
                tc = th.tools.get(tid)
                if tc is not None:
                    tc.result_chars = len(str(m.get("content") or ""))
                    tc.is_error = bool(m.get("tool_call_error"))
                    tc.result_req_idx = len(th.requests)
        for mr in r.get("member_responses") or []:
            if isinstance(mr, dict):
                self.run(mr, main_kind, member=True)


def analyze_agno(db: Path, session_id: str, cfg: dict, with_extracts: bool = True) -> dict:
    t0 = time.time()
    con = _connect(db)
    row = con.execute(f"select session_id, session_type, team_id, agent_id, runs, created_at, updated_at "
                      f"from {TABELLA} where session_id = ?", (session_id,)).fetchone()
    if row is None:
        raise SystemExit(f"Sessione {session_id} non trovata in {db}")
    sid, stype, team_id, agent_id, runs, created, updated = row
    runs = _json(runs) or []
    pricing = Pricing(cfg)
    ar = AgnoReader(pricing)
    for r in runs:
        if isinstance(r, dict):
            ar.run(r, "principale", member=False)
    threads = [t for t in ar.order if t.kind == "principale"] + [t for t in ar.order if t.kind != "principale"]
    an = Analyzer(cfg, pricing, SessionReader(pricing), threads, with_extracts)
    an.source = "agno"
    an.run()

    for th in threads:
        ex = th.meta.setdefault("extra", {})
        ex["errori_tool"] = sum(1 for tc in th.tools.values() if tc.is_error)
        th.meta["tool_piu_usati"] = dict(Counter(tc.name for tc in th.tools.values()).most_common(8))
        big = sorted(th.tools.values(), key=lambda tc: -tc.result_chars)[:5]
        ex["risultati_tool_piu_grandi"] = [{"tool": tc.name, "caratteri": tc.result_chars} for tc in big
                                           if tc.result_chars]

    ours = an.total_cost
    if ar.cost_declared > 0:
        controllo = {"costo_sorgente_usd": round(ar.cost_declared, 4), "costo_parser_stessa_finestra_usd": round(ours, 4),
                     "scarto_pct": round((ours - ar.cost_declared) / ar.cost_declared * 100, 2), "confrontabile": True,
                     "nota": "costo registrato da Agno nelle metrics dei messaggi contro quello calcolato coi listini"}
    else:
        controllo = {"costo_sorgente_usd": None, "costo_parser_stessa_finestra_usd": round(ours, 4),
                     "scarto_pct": None, "confrontabile": False,
                     "nota": "Agno non ha registrato costi nelle metrics: nessun confronto possibile"}
    lim = [
        "sorgente: database delle sessioni di Agno. Ci sono numeri, tool e dimensioni dei risultati, ma non le "
        "istruzioni di sistema ne' i file letti, quindi valgono le regole su cache e contesto; tool e sub-agenti "
        "si giudicano dai campi tool_piu_usati, errori_tool e risultati_tool_piu_grandi",
        "i membri del team sono thread `membro:<agente>`: per loro costi, conteggi e tool, non le rotture di cache",
        f"{ar.history_skipped} messaggi di storia rimandati al modello (from_history) saltati: non sono chiamate nuove",
    ]
    sessione = {"id": sid, "sorgente": f"{db}#{sid}", "sistema": "agno", "tipo_sessione": stype,
                "agente": team_id or agent_id, "account": "api",
                "esecuzioni": dict(ar.runs), "dimensione_mb": round(len(json.dumps(runs)) / 1e6, 2)}
    prompts = sorted((p for th in threads if th.kind == "principale" for p in th.human_prompts),
                     key=lambda p: p[0] or 0)
    return assemble(cfg, pricing, an, threads, sessione, lim, controllo,
                    istruzioni={"nota": "le istruzioni dell'agente stanno nel suo codice (agent/main.py, prompts/): "
                                        "nel controllo di un agente si leggono dal codice, non dalla sessione"},
                    prompts=prompts, with_extracts=with_extracts, t0=t0)


class Voce:
    """Una sessione di Agno con la stessa faccia di un file di sessione (stem, stat().st_mtime), per il
    controllo di un agente: una riga del database invece di un file."""

    def __init__(self, db: Path, session_id: str, aggiornata: float | None):
        self.db, self.stem, self._mt = db, session_id, float(aggiornata or 0)

    def stat(self):
        return type("Stat", (), {"st_mtime": self._mt})()

    def __str__(self):
        return f"{self.db}#{self.stem}"


def voci(db: Path, da_ts: float) -> list[Voce]:
    """Le sessioni aggiornate da `da_ts` in poi, dalla piu' vecchia."""
    con = _connect(db)
    rows = con.execute(f"select session_id, coalesce(updated_at, created_at) from {TABELLA} "
                       f"where coalesce(updated_at, created_at) >= ? order by 2", (int(da_ts),)).fetchall()
    return [Voce(db, r[0], r[1]) for r in rows]
