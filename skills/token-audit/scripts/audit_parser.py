#!/usr/bin/env python3
"""token-audit — parser deterministico delle sessioni Claude Code.

Legge una trascrizione JSONL di Claude Code (piu' i file dei sub-agenti), ricostruisce le
richieste API, calcola token, costi e metriche di cache, rileva le anomalie candidate e
scrive un metrics.json compatto per l'auditor LLM.

Solo libreria standard (Python >= 3.11). Lettura in streaming, riga per riga.

Uso:
  python audit_parser.py --session <percorso.jsonl | id-sessione> [--out metrics.json]
  python audit_parser.py --latest --project <cartella-progetto | nome-cartella-in-projects>
  python audit_parser.py --list --project <...>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import tomllib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

SCHEMA_VERSION = "1"
HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE.parent / "config" / "soglie.toml"

READ_ONLY_TOOLS = {"Read", "Grep", "Glob", "WebFetch", "WebSearch", "LS", "NotebookRead"}
SHELL_TOOLS = {"Bash", "PowerShell"}
# Attachment che, comparendo tra due richieste, possono spiegare una rottura del prefisso.
CAUSE_ATTACHMENTS = {
    "deferred_tools_delta", "mcp_instructions_delta", "agent_listing_delta", "skill_listing",
    "edited_text_file", "date_change", "instructions", "plan_mode", "auto_mode", "model",
}


# ---------------------------------------------------------------------------
# Utilita'
# ---------------------------------------------------------------------------
def parse_ts(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def v(x):
    """Valore di una soglia del config: accetta sia {valore=...} sia il numero nudo."""
    return x["valore"] if isinstance(x, dict) and "valore" in x else x


def content_chars(content) -> int:
    if content is None:
        return 0
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        n = 0
        for b in content:
            if isinstance(b, dict):
                if b.get("type") == "text":
                    n += len(b.get("text") or "")
                elif b.get("type") == "image":
                    n += 5000  # stima grossolana per un'immagine (~1.4K token); dichiarata in limitazioni
                else:
                    n += len(json.dumps(b, ensure_ascii=False))
            else:
                n += len(str(b))
        return n
    return len(json.dumps(content, ensure_ascii=False))


def short(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9]{20,}|xox[abp]-[A-Za-z0-9\-]{10,}|AKIA[0-9A-Z]{16}"
    r"|(?i:(?:api[_-]?key|token|password|secret|bearer)\s*[:=]\s*)['\"]?[^\s'\"]{8,})"
)


def mask(s: str) -> str:
    return SECRET_RE.sub("[MASCHERATO]", s or "")


# ---------------------------------------------------------------------------
# Listino
# ---------------------------------------------------------------------------
class Pricing:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.models = dict(cfg["modelli"])   # copia: i prezzi dichiarati da una sorgente non toccano il config
        c = cfg["anthropic_cache"]
        self.w5 = v(c["write_5m"])
        self.w1 = v(c["write_1h"])
        self.read_default = v(c["read_default"])
        n = cfg.get("normalizzazione_id", {})
        self.suffixes = n.get("rimuovi_suffissi", [])
        self.strip_date = n.get("rimuovi_data_finale", True)
        self.ignore = set(n.get("ignora_modelli", []))
        self.unknown: set[str] = set()
        self.declared: set[str] = set()   # modelli con i prezzi presi dalla sorgente, non da soglie.toml

    def norm(self, model: str | None) -> str:
        m = (model or "").strip()
        for s in self.suffixes:
            if m.endswith(s):
                m = m[: -len(s)]
        if self.strip_date:
            m = re.sub(r"-\d{8}$", "", m)
        return m

    def model(self, model: str) -> dict | None:
        m = self.models.get(self.norm(model))
        if not m or "input" not in m:
            self.unknown.add(model)
            return None
        return m

    def prices(self, model: str, speed: str | None, prompt_tokens: int):
        """(P_in, P_out, read_mult) oppure None se il modello non e' a listino."""
        m = self.model(model)
        if m is None:
            return None
        p_in, p_out = m["input"], m["output"]
        for f in m.get("fasce", []):
            if prompt_tokens > f["oltre_token_prompt"]:
                p_in, p_out = f["input"], f["output"]
        if speed == "fast" and "fast" in m:
            p_in, p_out = m["fast"]["input"], m["fast"]["output"]
        return p_in, p_out, m.get("read_mult", self.read_default)

    def window(self, model: str) -> int | None:
        m = self.models.get(self.norm(model))
        return m.get("finestra") if m else None

    def cache_mode(self, model: str) -> str:
        """esplicita (Anthropic: scrittura a pagamento, TTL scelto) | automatica (OpenAI, DeepSeek e simili:
        nessun costo di scrittura, durata decisa dal fornitore)."""
        m = self.models.get(self.norm(model)) or {}
        return m.get("cache", "esplicita")

    def register(self, model: str, entry: dict) -> None:
        """Prezzi dichiarati dalla sorgente (es. il listino di Rob) per un modello che soglie.toml non ha.
        Il listino di soglie.toml, se c'e', vince."""
        key = self.norm(model)
        if key not in self.models or "input" not in self.models[key]:
            self.models[key] = entry
            self.unknown.discard(model)
            self.declared.add(key)


# ---------------------------------------------------------------------------
# Strutture
# ---------------------------------------------------------------------------
@dataclass
class ToolCall:
    id: str
    name: str
    req_idx: int                 # richiesta che ha emesso la chiamata
    path: str | None = None
    input_chars: int = 0
    offset: int | None = None
    limit: int | None = None
    command: str | None = None
    input_preview: str | None = None
    # risultato
    result_chars: int = 0
    result_req_idx: int | None = None  # prima richiesta che vede il risultato
    is_error: bool = False
    result_type: str | None = None     # create/update/text/file_unchanged...
    num_lines: int | None = None
    total_lines: int | None = None
    changed_chars: int | None = None   # caratteri delle righe cambiate (Write update)
    agent_id: str | None = None
    uuid: str | None = None


@dataclass
class Request:
    key: tuple
    idx: int
    start_ts: float | None
    model: str
    uuid: str | None = None
    request_ref: str | None = None
    effort: str | None = None
    speed: str | None = None
    ttl_requested: str | None = None
    usage: dict = field(default_factory=dict)
    shape_hash: str | None = None
    tool_ids: list = field(default_factory=list)
    # calcolati
    inp: int = 0
    cw: int = 0
    cw5: int = 0
    cw1: int = 0
    cr: int = 0
    out: int = 0
    total_input: int = 0
    cost: float | None = None
    cost_parts: dict = field(default_factory=dict)
    prices: tuple | None = None
    cache_mode: str = "esplicita"


@dataclass
class Thread:
    id: str
    kind: str                         # principale | subagente | sidechain
    path: str
    meta: dict = field(default_factory=dict)
    requests: list = field(default_factory=list)
    req_by_key: dict = field(default_factory=dict)
    tools: dict = field(default_factory=dict)        # tool_use_id -> ToolCall
    tool_order: list = field(default_factory=list)
    events: list = field(default_factory=list)       # (req_idx_successivo, ts, tipo, dettaglio)
    compactions: list = field(default_factory=list)  # dict
    human_prompts: list = field(default_factory=list)  # (ts, req_idx_successivo, testo)
    plan_signals: list = field(default_factory=list)   # (req_idx, ts, descrizione)
    last_non_assistant_ts: float | None = None
    first_ts: float | None = None
    last_ts: float | None = None


# ---------------------------------------------------------------------------
# Lettura in streaming
# ---------------------------------------------------------------------------
class SessionReader:
    def __init__(self, pricing: Pricing):
        self.pricing = pricing
        self.limitations: list[str] = []
        self.bad_lines = 0
        self.unknown_types: Counter = Counter()
        self.versions: Counter = Counter()
        self.api_requests: dict[str, dict] = {}   # id -> {ts, shapeHash, model, ttl}
        self.shapes: dict[str, dict] = {}         # shapeHash -> riassunto (no testo)
        self.cost_states: dict = {}               # startTime -> ultimo cost-state
        self.oauth = None
        self.cwd = None
        self.session_id = None
        self.has_image = False
        self._last_ts = None

    KNOWN_TYPES = {
        "assistant", "user", "attachment", "system", "api-request", "api-request-shape",
        "api-request-blob", "cost-state", "file-history-snapshot", "file-history-delta",
        "queue-operation", "last-prompt", "relocated", "atis-latch", "custom-title", "agent-name",
        "tools-used", "mode", "ai-title", "bridge-session", "summary", "permission-mode",
    }

    def read_thread(self, th: Thread):
        try:
            fh = open(th.path, encoding="utf-8", errors="replace")
        except OSError as e:
            self.limitations.append(f"impossibile leggere {th.path}: {e}")
            return
        with fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    self.bad_lines += 1
                    continue
                if not isinstance(e, dict):
                    self.bad_lines += 1
                    continue
                self._event(th, e)

    def _event(self, th: Thread, e: dict):
        t = e.get("type")
        if t not in self.KNOWN_TYPES:
            self.unknown_types[t] += 1
        if e.get("version"):
            self.versions[e["version"]] += 1
        if not self.cwd and e.get("cwd"):
            self.cwd = e["cwd"]
        if not self.session_id and e.get("sessionId"):
            self.session_id = e["sessionId"]
        ts = parse_ts(e.get("timestamp"))
        if ts is not None:
            th.first_ts = ts if th.first_ts is None else min(th.first_ts, ts)
            th.last_ts = ts if th.last_ts is None else max(th.last_ts, ts)

        # Nei file principali di versioni vecchie i sub-agenti stanno inline con isSidechain.
        if th.kind == "principale" and e.get("isSidechain") and t in ("assistant", "user", "attachment"):
            target = th.meta.setdefault("_sidechain", Thread(id="sidechain", kind="sidechain", path=th.path))
            if t == "assistant":
                self._assistant(target, e, ts)
            elif t == "user":
                self._user(target, e, ts)
            return

        if t == "assistant":
            self._assistant(th, e, ts)
        elif t == "user":
            self._user(th, e, ts)
            th.last_non_assistant_ts = ts or th.last_non_assistant_ts
        elif t == "attachment":
            a = e.get("attachment") or {}
            at = a.get("type")
            if at in CAUSE_ATTACHMENTS:
                th.events.append((len(th.requests), ts, at, None))
            if at == "plan_mode":
                th.plan_signals.append((len(th.requests), ts, "attachment plan_mode"))
            th.last_non_assistant_ts = ts or th.last_non_assistant_ts
        elif t == "system":
            if e.get("subtype") == "compact_boundary":
                md = e.get("compactMetadata") or {}
                th.compactions.append({
                    "req_idx": len(th.requests), "ts": ts, "trigger": md.get("trigger"),
                    "pre_tokens": md.get("preTokens"), "post_tokens": md.get("postTokens"),
                })
                th.events.append((len(th.requests), ts, "compact_boundary", md.get("trigger")))
        elif t == "api-request":
            params = e.get("params") or {}
            ttls = {((c.get("value") or {}).get("ttl") or "5m") for c in (e.get("cacheControl") or [])}
            betas = params.get("betas") or []
            if self.oauth is None and betas:
                self.oauth = any("oauth" in b for b in betas)
            self.api_requests[e.get("id")] = {
                "ts": ts, "shape": e.get("shapeHash"), "model": params.get("model"),
                "ttl": "1h" if "1h" in ttls else ("5m" if ttls else None),
            }
        elif t == "api-request-shape":
            h = e.get("shapeHash")
            if h and h not in self.shapes:
                s = e.get("shape") or {}
                tools = s.get("tools") or []
                names = [x.get("name") for x in tools if isinstance(x, dict)]
                self.shapes[h] = {
                    "tool_names": names,
                    "tools_chars": len(json.dumps(tools, ensure_ascii=False)),
                    "system_chars": len(json.dumps(s.get("system") or [], ensure_ascii=False)),
                    "deferred": sum(1 for x in tools if isinstance(x, dict) and x.get("defer_loading")),
                }
        elif t == "cost-state":
            # il cost-state non ha timestamp: vale l'ultimo visto nel file
            self.cost_states[e.get("startTime")] = {**e, "_ts": self._last_ts}
        if ts is not None:
            self._last_ts = ts

    def _assistant(self, th: Thread, e: dict, ts):
        m = e.get("message") or {}
        model = m.get("model") or ""
        if model in self.pricing.ignore:
            return
        key = (m.get("id"), e.get("requestId"))
        if key == (None, None):
            key = ("uuid", e.get("uuid"))
        r = th.req_by_key.get(key)
        if r is None:
            start = None
            ref = e.get("requestRef")
            if ref and ref in self.api_requests:
                start = self.api_requests[ref]["ts"]
            if start is None:
                start = th.last_non_assistant_ts or ts
            r = Request(key=key, idx=len(th.requests), start_ts=start, model=model, uuid=e.get("uuid"),
                        request_ref=ref, effort=e.get("effort"), ttl_requested=e.get("promptCacheRequested"))
            if ref and ref in self.api_requests:
                r.shape_hash = self.api_requests[ref]["shape"]
                r.ttl_requested = r.ttl_requested or self.api_requests[ref]["ttl"]
            th.req_by_key[key] = r
            th.requests.append(r)
        u = m.get("usage")
        if u:
            r.usage = u  # l'ultima riga del gruppo ha l'usage definitivo
            r.speed = u.get("speed") or r.speed
        for c in m.get("content") or []:
            if not isinstance(c, dict) or c.get("type") != "tool_use":
                continue
            inp = c.get("input") or {}
            tc = ToolCall(id=c.get("id"), name=c.get("name") or "?", req_idx=r.idx, uuid=e.get("uuid"),
                          input_chars=len(json.dumps(inp, ensure_ascii=False)))
            tc.path = inp.get("file_path") or inp.get("notebook_path") or inp.get("path")
            tc.offset, tc.limit = inp.get("offset"), inp.get("limit")
            if tc.name in SHELL_TOOLS:
                tc.command = str(inp.get("command") or "")
            elif tc.name.startswith("mcp__"):
                tc.input_preview = short(json.dumps(inp, ensure_ascii=False), 200)
            if tc.name in ("EnterPlanMode", "ExitPlanMode"):
                th.plan_signals.append((r.idx, ts, f"tool {tc.name}"))
            if tc.id and tc.id not in th.tools:
                th.tools[tc.id] = tc
                th.tool_order.append(tc.id)
                r.tool_ids.append(tc.id)

    def _user(self, th: Thread, e: dict, ts):
        m = e.get("message") or {}
        content = m.get("content")
        if e.get("permissionMode") == "plan":
            th.plan_signals.append((len(th.requests), ts, "permissionMode plan"))
        tur = e.get("toolUseResult")
        has_tool_result = False
        if isinstance(content, list):
            for b in content:
                if not isinstance(b, dict) or b.get("type") != "tool_result":
                    continue
                has_tool_result = True
                tc = th.tools.get(b.get("tool_use_id"))
                if tc is None:
                    continue
                tc.result_chars += content_chars(b.get("content"))
                if isinstance(b.get("content"), list) and any(
                        isinstance(x, dict) and x.get("type") == "image" for x in b["content"]):
                    self.has_image = True
                tc.is_error = bool(b.get("is_error"))
                if tc.result_req_idx is None:
                    tc.result_req_idx = len(th.requests)
                if isinstance(tur, dict):
                    tc.result_type = tur.get("type") or tc.result_type
                    f = tur.get("file") if isinstance(tur.get("file"), dict) else None
                    if f:
                        tc.num_lines = f.get("numLines")
                        tc.total_lines = f.get("totalLines")
                    if tur.get("agentId"):
                        tc.agent_id = tur.get("agentId")
                    if tc.name == "Write" and tur.get("type") == "update":
                        tc.changed_chars = patch_changed_chars(tur.get("structuredPatch"))
        if not has_tool_result and not e.get("isMeta") and e.get("userType", "external") == "external":
            text = content if isinstance(content, str) else " ".join(
                b.get("text", "") for b in (content or []) if isinstance(b, dict) and b.get("type") == "text")
            text = text.strip()
            if text and not text.startswith("<") and th.kind == "principale":
                th.human_prompts.append((ts, len(th.requests), text))


def patch_changed_chars(patch) -> int | None:
    if not isinstance(patch, list):
        return None
    n = 0
    for h in patch:
        for ln in (h.get("lines") or []) if isinstance(h, dict) else []:
            if isinstance(ln, str) and ln[:1] in "+-":
                n += len(ln)
    return n


# ---------------------------------------------------------------------------
# Calcoli
# ---------------------------------------------------------------------------
def compute_request(r: Request, pricing: Pricing):
    u = r.usage or {}
    r.inp = int(u.get("input_tokens") or 0)
    r.cw = int(u.get("cache_creation_input_tokens") or 0)
    r.cr = int(u.get("cache_read_input_tokens") or 0)
    r.out = int(u.get("output_tokens") or 0)
    cc = u.get("cache_creation") or {}
    if cc:
        # Il totale cache_creation_input_tokens fa fede: il dettaglio per TTL a volte non torna di qualche token.
        r.cw1 = min(int(cc.get("ephemeral_1h_input_tokens") or 0), r.cw)
        r.cw5 = r.cw - r.cw1
    elif r.ttl_requested == "1h":
        r.cw1 = r.cw
    else:
        r.cw5 = r.cw
    r.total_input = r.inp + r.cw + r.cr
    r.cache_mode = pricing.cache_mode(r.model)
    p = pricing.prices(r.model, r.speed, r.total_input)
    r.prices = p
    if p is None:
        r.cost = None
        return
    p_in, p_out, rm = p
    w5, w1 = (1.0, 1.0) if r.cache_mode == "automatica" else (pricing.w5, pricing.w1)
    parts = {
        "input": r.inp * p_in / 1e6,
        "scrittura_cache": (r.cw5 * w5 + r.cw1 * w1) * p_in / 1e6,
        "lettura_cache": r.cr * rm * p_in / 1e6,
        "output": r.out * p_out / 1e6,
    }
    r.cost_parts = parts
    r.cost = sum(parts.values())


class Analyzer:
    def __init__(self, cfg: dict, pricing: Pricing, reader: SessionReader, threads: list[Thread],
                 with_extracts: bool = True):
        self.cfg = cfg
        self.p = pricing
        self.reader = reader
        self.threads = threads
        self.with_extracts = with_extracts
        self.cpt = cfg["stima_token"]["caratteri_per_token"]
        self.R = cfg["regole"]
        self.cands: list[dict] = []
        self.extracts: list[dict] = []
        self.llm_rules: list[str] = []
        self.total_cost = 0.0
        self.source = "claude-code"       # claude-code | rob | agno: decide quali regole si possono applicare

    def tok(self, chars: int) -> int:
        return int(round((chars or 0) / self.cpt))

    def rule(self, rid: str, key: str):
        return v(self.R[rid][key])

    def wm(self, r: Request) -> float:
        """Moltiplicatore di scrittura in cache della richiesta."""
        if r.cache_mode == "automatica":
            return 1.0
        return self.p.w1 if r.cw1 > r.cw5 else self.p.w5

    def ttl_s(self, r: Request) -> int:
        c = self.cfg["anthropic_cache"]
        return c["ttl_1h_s"] if (r.cw1 > 0 or r.ttl_requested == "1h") else c["ttl_5m_s"]

    # -- costo di un blocco di token rimasto in contesto ------------------------
    def replay_cost(self, th: Thread, tokens: int, from_idx: int | None) -> float:
        """Costo di T token entrati nel contesto alla richiesta from_idx: una scrittura in cache
        piu' una lettura per ogni richiesta successiva fino alla prossima compattazione."""
        if tokens <= 0 or from_idx is None or from_idx >= len(th.requests):
            return 0.0
        end = len(th.requests)
        for c in th.compactions:
            if c["req_idx"] > from_idx:
                end = min(end, c["req_idx"])
        r0 = th.requests[from_idx]
        if not r0.prices:
            return 0.0
        p_in, _, rm = r0.prices
        n_after = max(0, end - from_idx - 1)
        write = self.wm(r0)
        return tokens * p_in * (write + rm * n_after) / 1e6

    def add(self, rid, th, reqs, evidence, waste_tok, waste_usd, cause=None, uuids=None, extra=None):
        self.cands.append({
            "regola": rid, "thread": th.id,
            "richieste": [f"#{i}" for i in dict.fromkeys(reqs)][:6],
            "uuid": [u for u in (uuids or []) if u][:3],
            "evidenza": evidence,
            "causa_probabile": cause,
            "spreco_token": int(waste_tok),
            "spreco_usd": round(waste_usd, 4) if waste_usd is not None else None,
            **(extra or {}),
        })

    def extract(self, rif: str, text: str):
        if self.with_extracts and len(self.extracts) < self.cfg["output"]["max_estratti"]:
            self.extracts.append({"rif": rif, "testo": mask(short(text, self.cfg["output"]["lunghezza_estratto"]))})

    # -- regole -----------------------------------------------------------------
    def run(self):
        for th in self.threads:
            for r in th.requests:
                compute_request(r, self.p)
                if r.cost is not None:
                    self.total_cost += r.cost
        if self.source != "claude-code":
            # Sorgenti esterne (logbook di Rob, sessioni di Agno): numeri di ogni chiamata, ma non le
            # istruzioni ne' i file letti come li vede Claude Code: valgono solo le regole su cache e contesto.
            for th in self.threads:
                if not th.requests or th.meta.get("salta_rotture"):
                    continue
                self.cache_breaks(th)
                self.cache_01(th)
                if th.kind == "principale":
                    self.ctx_02(th)
            return
        for th in self.threads:
            if not th.requests:
                continue
            self.cache_breaks(th)
            self.cache_01(th)
            self.cache_04_ttl1h(th)
            if th.kind == "principale":  # i sub-agenti vivono un solo compito: compattarli non ha senso
                self.ctx_02(th)
            self.tool_01(th)
            self.tool_02(th)
            self.tool_03(th)
            self.tool_04(th)
            if th.kind == "principale":
                self.sub_01_inline(th)
                self.sub_02(th)
        self.sub_01_agents()
        self.ctx_04()

    def cache_breaks(self, th: Thread):
        R = "AUD-CACHE-02"
        drop, peak, min_ctx = (self.rule(R, "calo_lettura_pct"), self.rule(R, "picco_scrittura_pct"),
                               self.rule(R, "contesto_min_token"))
        c04 = self.R["AUD-CACHE-04"]
        gap_max = v(c04["gap_max_s"])
        win_pct = self.rule("AUD-CACHE-05", "contesto_max_pct_per_compact_prematuro")
        th.meta["rotture"] = Counter()
        long_resumes = []
        self._cache_breaks_loop(th, drop, peak, min_ctx, gap_max, win_pct, long_resumes)
        self.long_resumes(th, long_resumes)

    def long_resumes(self, th: Thread, items: list):
        """Riprese dopo pause oltre l'ora con contesto grande: nessun TTL le copre, ma compattare o
        chiudere prima della pausa avrebbe fatto riscrivere un contesto piccolo invece di quello intero."""
        R = self.R["AUD-CACHE-04"]
        min_ctx = v(R.get("ripresa_contesto_min_token", 50_000))
        # Dimensione del contesto dopo una compattazione: quella osservata nella sessione se c'e'
        # (include system, tool e file riallegati), altrimenti il valore del config.
        floor = self.post_compaction_floor(th)
        small = floor["contesto"] if floor else v(R.get("contesto_dopo_compattazione_token", 20_000))
        big = [(i, r, rw, g) for i, r, rw, g in items if rw > max(min_ctx, small * 1.5)]
        if not big:
            return
        tok = usd = 0
        for i, r, rw, g in big:
            avoid = rw - small
            tok += avoid
            if r.prices:
                wm = self.wm(r)
                usd += avoid * r.prices[0] * wm / 1e6
        gaps_h = sorted(g / 3600 for *_, g in big)
        self.add("AUD-CACHE-04", th, [i for i, *_ in big],
                 f"{len(big)} riprese (su {len(items)} pause oltre 1 ora) con contesto sopra {int(max(min_ctx, small * 1.5)):,} token, "
                 f"pausa mediana {gaps_h[len(gaps_h) // 2]:.1f} h: "
                 f"riscritti in media {sum(rw for _, _, rw, _ in big) // len(big):,} token per ripresa; compattando prima della "
                 f"pausa se ne sarebbero riscritti ~{small:,} "
                 + ("(contesto mediano osservato dopo le compattazioni di questa sessione)" if floor else "(valore di config: nessuna compattazione nella sessione)"),
                 tok, usd, "ripresa di una sessione con contesto grande dopo una pausa lunga", [big[0][1].uuid])

    def post_compaction_floor(self, th: Thread) -> dict | None:
        """Contesto e prefisso cachato della prima richiesta utile dopo ogni compattazione (mediane).
        Il cache_read di quella richiesta approssima il prefisso stabile (system + tool)."""
        if "floor" in th.meta:
            return th.meta["floor"]
        ctx, pref = [], []
        for c in th.compactions:
            for r in th.requests[c["req_idx"]: c["req_idx"] + 3]:
                if r.total_input > 0:
                    ctx.append(r.total_input)
                    pref.append(r.cr)
                    break
        med = lambda xs: sorted(xs)[len(xs) // 2]
        th.meta["floor"] = {"contesto": med(ctx), "prefisso_cachato": med(pref), "campioni": len(ctx)} if ctx else None
        return th.meta["floor"]

    def _cache_breaks_loop(self, th, drop, peak, min_ctx, gap_max, win_pct, long_resumes):
        # Cache automatica (OpenAI, DeepSeek...): niente scritture da guardare. La rottura e' la lettura che
        # crolla mentre il contesto non si e' accorciato; se il thread non legge mai dalla cache, il
        # fornitore non la offre (o non la riporta) e non c'e' nulla da rompere: lo copre AUD-CACHE-01.
        if any(r.cache_mode == "automatica" for r in th.requests):
            if any(r.cr for r in th.requests):
                self._cache_breaks_auto(th, drop, min_ctx)
            return
        for i in range(1, len(th.requests)):
            p, r = th.requests[i - 1], th.requests[i]
            base = p.total_input
            if base < min_ctx or not (r.cr < drop * base and r.cw > peak * base):
                continue
            rewritten = min(r.cw, base + p.out)
            gap = (r.start_ts - p.start_ts) if (r.start_ts and p.start_ts) else None
            waste_usd = 0.0
            if r.prices:
                p_in, _, rm = r.prices
                wm = self.wm(r)
                waste_usd = rewritten * p_in * (wm - rm) / 1e6
            between = [ev for ev in th.events if ev[0] == i]
            comp = [c for c in th.compactions if c["req_idx"] == i]
            changed = [f for f, a, b in (("model", self.p.norm(p.model), self.p.norm(r.model)),
                                         ("effort", p.effort, r.effort), ("speed", p.speed, r.speed))
                       if a and b and a != b]
            gap_txt = f"{gap / 60:.1f} min" if gap is not None else "n/d"
            ev_txt = f"cache_read {r.cr:,} su contesto precedente {base:,}; riscritti {r.cw:,} token; gap {gap_txt}"
            if comp:
                c = comp[0]
                th.meta["rotture"]["compattazione"] += 1
                win = self.p.window(r.model) or 0
                pre = c.get("pre_tokens") or base
                if c.get("trigger") == "manual" and win and pre < win_pct * win:
                    self.add("AUD-CACHE-05", th, [i], f"/compact manuale a {pre:,} token ({pre / win:.0%} della finestra); " + ev_txt,
                             rewritten, waste_usd, "compattazione manuale", [r.uuid])
                continue  # le compattazioni automatiche sono attese: entrano in AUD-CTX-02
            # Prima il tempo: se la cache era comunque scaduta, un cambio di modello non costa nulla in piu'.
            if gap is not None and gap > self.ttl_s(p):
                if gap <= gap_max:
                    th.meta["rotture"]["ttl_scaduto"] += 1
                    self.add("AUD-CACHE-04", th, [i], f"pausa di {gap_txt} con TTL {'1h' if self.ttl_s(p) > 300 else '5m'}; " + ev_txt,
                             rewritten, waste_usd, "TTL scaduto durante la pausa", [r.uuid])
                else:
                    th.meta["rotture"]["pausa_oltre_1h"] += 1
                    th.meta["costo_riprese_oltre_1h"] = th.meta.get("costo_riprese_oltre_1h", 0.0) + waste_usd
                    long_resumes.append((i, r, rewritten, gap))
                continue
            if changed:
                th.meta["rotture"]["cambio_" + "_".join(changed)] += 1
                desc = ", ".join("{}: {} → {}".format(f, getattr(p, f), getattr(r, f)) for f in changed)
                self.add("AUD-CACHE-03", th, [i - 1, i], desc + "; " + ev_txt,
                         rewritten, waste_usd, "cambio " + "/".join(changed), [r.uuid])
                continue
            cause = None
            if r.shape_hash and p.shape_hash and r.shape_hash != p.shape_hash:
                a = set(self.reader.shapes.get(p.shape_hash, {}).get("tool_names", []))
                b = set(self.reader.shapes.get(r.shape_hash, {}).get("tool_names", []))
                diff = []
                if b - a:
                    diff.append("tool aggiunti: " + ", ".join(sorted(b - a))[:200])
                if a - b:
                    diff.append("tool rimossi: " + ", ".join(sorted(a - b))[:200])
                cause = "cambio di tools/system (shapeHash)" + (f" — {'; '.join(diff)}" if diff else " — testo di system cambiato")
            elif between:
                cause = "evento: " + ", ".join(sorted({ev[2] for ev in between}))
            th.meta["rotture"]["prefisso"] += 1
            self.add("AUD-CACHE-02", th, [i], ev_txt, rewritten, waste_usd, cause or "sconosciuta", [r.uuid])

    def _cache_breaks_auto(self, th: Thread, drop: float, min_ctx: int):
        """Rotture con cache automatica: i token del contesto di prima che tornano pagati a prezzo pieno.
        La durata della cache la decide il fornitore (minuti per OpenAI, ore per DeepSeek): una pausa e'
        una causa possibile, non una regola di TTL da proporre."""
        for i in range(1, len(th.requests)):
            p, r = th.requests[i - 1], th.requests[i]
            base = p.total_input
            if base < min_ctx or r.total_input < 0.5 * base or r.cr >= drop * base:
                continue
            rewritten = max(0, min(base, r.total_input) - r.cr)
            waste_usd = rewritten * r.prices[0] * (1 - r.prices[2]) / 1e6 if r.prices else 0.0
            gap = (r.start_ts - p.start_ts) if (r.start_ts and p.start_ts) else None
            gap_txt = f"{gap / 60:.1f} min" if gap is not None else "n/d"
            ev_txt = (f"letti dalla cache {r.cr:,} su contesto precedente {base:,}; {rewritten:,} token pagati a prezzo "
                      f"pieno; gap {gap_txt}; cache automatica del fornitore")
            if any(c["req_idx"] == i for c in th.compactions):
                th.meta["rotture"]["compattazione"] += 1
                continue
            changed = [f for f, a, b in (("model", self.p.norm(p.model), self.p.norm(r.model)),
                                         ("effort", p.effort, r.effort)) if a and b and a != b]
            if changed:
                th.meta["rotture"]["cambio_" + "_".join(changed)] += 1
                desc = ", ".join("{}: {} → {}".format(f, getattr(p, f), getattr(r, f)) for f in changed)
                self.add("AUD-CACHE-03", th, [i - 1, i], desc + "; " + ev_txt, rewritten, waste_usd,
                         "cambio " + "/".join(changed), [r.uuid])
                continue
            if gap is not None and gap > self.cfg["anthropic_cache"]["ttl_5m_s"]:
                th.meta["rotture"]["pausa"] += 1
                cause = (f"pausa di {gap_txt}: la cache automatica del fornitore puo' essere scaduta "
                         "(durata non dichiarata nei dati)")
            else:
                th.meta["rotture"]["prefisso"] += 1
                cause = "prefisso cambiato fra due chiamate ravvicinate (istruzioni, strumenti o messaggi riscritti)"
            self.add("AUD-CACHE-02", th, [i], ev_txt, rewritten, waste_usd, cause, [r.uuid])

    def cache_01(self, th: Thread):
        n_min = self.rule("AUD-CACHE-01", "richieste_consecutive_senza_cache")
        run = []
        for r in th.requests + [None]:
            if r is not None and r.cw == 0 and r.cr == 0 and r.total_input > 0:
                run.append(r)
                continue
            # Un fornitore senza sconto sulla lettura (o senza cache) non ha niente da recuperare qui.
            no_discount = bool(run) and all(not x.prices or x.prices[2] >= 1 for x in run)
            if len(run) >= n_min and not no_discount:
                waste = 0.0
                for x in run:
                    if x.prices:
                        p_in, _, rm = x.prices
                        waste += x.inp * p_in * (1 - rm) / 1e6
                self.add("AUD-CACHE-01", th, [x.idx for x in run],
                         f"{len(run)} richieste consecutive senza scritture ne' letture in cache "
                         f"(prefisso medio {sum(x.total_input for x in run) // len(run):,} token)",
                         sum(x.inp for x in run), waste, None, [run[0].uuid])
            run = []

    def cache_04_ttl1h(self, th: Thread):
        reqs = th.requests
        w1 = sum(r.cw1 for r in reqs)
        if not w1:
            return
        gaps = [(b.start_ts - a.start_ts) for a, b in zip(reqs, reqs[1:]) if a.start_ts and b.start_ts]
        n_min = self.rule("AUD-CACHE-04", "richieste_min_per_ttl_1h")
        long_gaps = [g for g in gaps if g > self.cfg["anthropic_cache"]["ttl_5m_s"]]
        if long_gaps and len(reqs) >= n_min:
            th.meta["ttl_1h_utile_pause"] = len(long_gaps)
            return
        # Con una sola richiesta nessuna cache si ripaga: il confronto e' con l'input non cachato (1x).
        alt = 1.0 if len(reqs) == 1 else self.p.w5
        waste = 0.0
        for r in reqs:
            if r.prices and r.cw1:
                waste += r.cw1 * r.prices[0] * (self.p.w1 - alt) / 1e6
        if len(reqs) == 1:
            why, better = "la sessione ha una sola richiesta", "nessuna scrittura in cache sarebbe servita"
        elif len(reqs) < n_min:
            why, better = f"la sessione ha solo {len(reqs)} richieste", "il TTL 5m sarebbe bastato"
        else:
            why, better = "nessuna pausa supera i 5 minuti", "il TTL 5m sarebbe bastato"
        self.add("AUD-CACHE-04", th, [r.idx for r in reqs if r.cw1][:6],
                 f"TTL 1h usato ({w1:,} token scritti a 2x) ma {why}: {better}",
                 w1, waste, "TTL 1h non necessario")

    def ctx_02(self, th: Thread):
        R = "AUD-CTX-02"
        abs_t = self.rule(R, "token_alert_assoluto")
        pct = self.rule(R, "riempimento_alert_pct")
        over, waste, errs_over, errs_under, over_tok = [], 0.0, 0, 0, 0
        for r in th.requests:
            win = self.p.window(r.model) or 0
            thr = min(abs_t, pct * win) if win else abs_t
            if r.total_input > thr:
                over.append(r)
                over_tok += int(r.total_input - thr)
                if r.prices:
                    waste += (r.total_input - thr) * r.prices[0] * r.prices[2] / 1e6
        for tc in th.tools.values():
            if tc.is_error and tc.req_idx < len(th.requests):
                if th.requests[tc.req_idx].total_input > abs_t:
                    errs_over += 1
                else:
                    errs_under += 1
        th.meta["errori_tool_sopra_soglia"] = errs_over
        th.meta["errori_tool_sotto_soglia"] = errs_under
        if not over:
            return
        auto = [c for c in th.compactions if c.get("trigger") == "auto"]
        manual = [c for c in th.compactions if c.get("trigger") != "auto"]
        peak = max(r.total_input for r in th.requests)
        n_req_over = sum(1 for r in th.requests if r.total_input > abs_t)
        rate_over = errs_over / max(1, n_req_over)
        rate_under = errs_under / max(1, len(th.requests) - n_req_over)
        floor = self.post_compaction_floor(th)
        floor_txt = (f"dopo ogni compattazione il contesto riparte da ~{floor['contesto']:,} token, di cui ~{floor['prefisso_cachato']:,} "
                     f"di prefisso fisso (system, tool, istruzioni): sotto quel livello si scende solo alleggerendo il prefisso; "
                     if floor else "")
        self.add(R, th, [over[0].idx, over[-1].idx],
                 f"{len(over)} richieste su {len(th.requests)} oltre {abs_t:,} token (picco {peak:,}); "
                 f"compattazioni automatiche {len(auto)}, manuali {len(manual)}; "
                 f"errori tool per richiesta: {rate_over:.2f} sopra soglia vs {rate_under:.2f} sotto; " + floor_txt
                 + "spreco = contesto oltre soglia riletto a ogni richiesta (limite superiore: esclude il costo delle compattazioni in piu')",
                 over_tok, waste,
                 "contesto mantenuto oltre la soglia di costo/qualita' per gran parte della sessione"
                 + (f" (le compattazioni automatiche scattano intorno a {int(sum(c['pre_tokens'] or 0 for c in auto) / len(auto)):,} token)" if auto else ""),
                 [over[0].uuid])
        if len(th.human_prompts) > 1:
            self.llm_rules.append("AUD-CTX-02:task_misti")

    def tool_01(self, th: Thread):
        base = self.rule("AUD-TOOL-01", "token_edit_base")
        seen_paths = set()
        for tid in th.tool_order:
            tc = th.tools[tid]
            if tc.name == "Write" and tc.path:
                existing = tc.result_type == "update" or (tc.result_type is None and tc.path in seen_paths)
                if existing:
                    t_write = self.tok(tc.input_chars)
                    changed = tc.changed_chars
                    t_edit = (2 * self.tok(changed) + base) if changed is not None else None
                    if t_edit is None or t_write > 2 * t_edit:
                        saved = t_write - (t_edit or base)
                        r = th.requests[tc.req_idx]
                        usd = 0.0
                        if r.prices:
                            usd = saved * r.prices[1] / 1e6 + self.replay_cost(th, saved, tc.req_idx + 1)
                        self.add("AUD-TOOL-01", th, [tc.req_idx],
                                 f"Write su file esistente {Path(tc.path).name}: ~{t_write:,} token scritti"
                                 + (f", righe cambiate ~{self.tok(changed):,} token" if changed is not None else ""),
                                 saved, usd, None, [tc.uuid])
            if tc.path and tc.name in ("Read", "Write", "Edit", "MultiEdit"):
                seen_paths.add(tc.path)

    def tool_02(self, th: Thread):
        R = "AUD-TOOL-02"
        long_lines = self.rule(R, "righe_file_lungo")
        target = self.rule(R, "righe_lettura_mirata")
        edit_tools = ("Write", "Edit", "MultiEdit", "NotebookEdit")
        comp_idx = [c["req_idx"] for c in th.compactions]
        order = [th.tools[t] for t in th.tool_order]

        def since_compaction(idx: int) -> int | None:
            prev = [ci for ci in comp_idx if ci <= idx]
            return idx - max(prev) if prev else None
        last_read: dict[str, int] = {}
        modified_since: set[str] = set()
        for pos, tc in enumerate(order):
            if tc.name in edit_tools and tc.path:
                modified_since.add(tc.path)
            if tc.name != "Read" or not tc.path or tc.result_type == "file_unchanged":
                continue
            t_res = self.tok(tc.result_chars)
            lines = tc.num_lines or 0
            full = tc.offset is None and tc.limit is None
            if full and (tc.total_lines or lines) > long_lines and lines > long_lines:
                # Lettura seguita da una modifica dello stesso file prima di rileggerlo: spesso necessaria.
                edited_after = False
                for nxt in order[pos + 1:]:
                    if nxt.path == tc.path and nxt.name == "Read":
                        break
                    if nxt.path == tc.path and nxt.name in edit_tools:
                        edited_after = True
                        break
                saved = int(t_res * (1 - target / lines)) if lines else 0
                self.add(R, th, [tc.req_idx], f"Read integrale di {Path(tc.path).name}: {lines} righe, ~{t_res:,} token, senza offset/limit"
                         + ("; seguita da una modifica dello stesso file" if edited_after else ""),
                         saved, self.replay_cost(th, saved, tc.result_req_idx), "lettura integrale", [tc.uuid],
                         {"seguita_da_modifica": edited_after, "righe_file": tc.total_lines or lines,
                          "richieste_dall_ultima_compattazione": since_compaction(tc.req_idx)})
            prev = last_read.get(tc.path)
            # Una compattazione tra le due letture toglie il file dal contesto: rileggerlo e' legittimo.
            compacted = prev is not None and any(prev < ci <= tc.req_idx for ci in comp_idx)
            if prev is not None and tc.path not in modified_since and not compacted:
                self.add(R, th, [prev, tc.req_idx], f"rilettura di {Path(tc.path).name} non modificato (~{t_res:,} token)",
                         t_res, self.replay_cost(th, t_res, tc.result_req_idx), "rilettura", [tc.uuid],
                         {"richieste_dall_ultima_compattazione": since_compaction(tc.req_idx)})
            last_read[tc.path] = tc.req_idx
            modified_since.discard(tc.path)

    def tool_03(self, th: Thread):
        R = "AUD-TOOL-03"
        alert = self.rule(R, "token_output_alert")
        filtered = self.rule(R, "token_output_filtrato")
        for tid in th.tool_order:
            tc = th.tools[tid]
            if not (tc.name in SHELL_TOOLS or tc.name.startswith("mcp__")):
                continue
            t_res = self.tok(tc.result_chars)
            if t_res > alert:
                saved = t_res - filtered
                what = tc.command[:200] if tc.command else (tc.input_preview or tc.name)
                self.add(R, th, [tc.req_idx], f"{tc.name} ha restituito ~{t_res:,} token ({tc.result_chars:,} caratteri)",
                         saved, self.replay_cost(th, saved, tc.result_req_idx), None, [tc.uuid])
                self.extract(f"AUD-TOOL-03 {th.id} #{tc.req_idx}", f"{tc.name}: {what}")

    REDIRECT_RE = re.compile(r"(?<![0-9&=<>-])>>?\s*([\"']?)([^\s\"'&|;<>]+)\1")
    SOURCE_EXT = {".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".java", ".kt", ".go", ".rs", ".rb", ".php",
                  ".cs", ".c", ".h", ".cpp", ".hpp", ".swift", ".sh", ".ps1", ".sql", ".html", ".css", ".scss",
                  ".vue", ".svelte", ".md", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml"}

    def shell_write_targets(self, cmd: str) -> list[str]:
        """File sorgente che il comando scrive: destinazioni di redirect con estensione sorgente,
        oppure modifiche in place (sed -i, Set-Content, Out-File, Add-Content, tee) su file sorgente."""
        R = self.R["AUD-TOOL-04"]
        excl = R["percorsi_esclusi"]
        targets = []
        for m in self.REDIRECT_RE.finditer(cmd):
            targets.append(m.group(2))
        for m in re.finditer(r"(?:sed\s+-i\S*\s+(?:'[^']*'|\"[^\"]*\"|\S+)\s+|Set-Content\s+(?:-Path\s+)?|Out-File\s+(?:-FilePath\s+)?|Add-Content\s+(?:-Path\s+)?|\btee\s+(?:-a\s+)?)([\"']?)([^\s\"'|;]+)\1", cmd):
            targets.append(m.group(2))
        out = []
        for t in targets:
            if any(x.lower() in t.lower() for x in excl):
                continue
            if Path(t).suffix.lower() in self.SOURCE_EXT:
                out.append(t)
        return out

    def tool_04(self, th: Thread):
        hooks = getattr(self, "_hooks", {}) or {}
        found = []
        for tid in th.tool_order:
            tc = th.tools[tid]
            if tc.name not in SHELL_TOOLS or not tc.command:
                continue
            targets = self.shell_write_targets(tc.command)
            if targets:
                found.append((tc, targets))
        if not found:
            return
        if hooks.get("presenti"):
            for tc, targets in found:
                self.add("AUD-TOOL-04", th, [tc.req_idx], f"{tc.name} scrive {', '.join(Path(t).name for t in targets[:3])} "
                         f"aggirando gli hook PostToolUse su Edit/Write", 0, 0.0, "hook aggirati", [tc.uuid])
                self.extract(f"AUD-TOOL-04 {th.id} #{tc.req_idx}", tc.command)
        else:
            # Senza hook su Edit/Write non c'e' nulla da aggirare: solo statistica, nessun candidato.
            th.meta["scritture_shell_su_file_sorgente"] = len(found)

    def ctx_01(self, files: list[dict]):
        R = "AUD-CTX-01"
        max_lines = self.rule(R, "claude_md_righe_max")
        max_dir = self.rule(R, "direttive_max")
        max_depth = self.rule(R, "profondita_import_max")
        main = next((t for t in self.threads if t.kind == "principale" and t.requests), None)
        if not main:
            return
        total_lines = sum(f["righe"] + sum(i["righe"] for i in f.get("import", [])) for f in files)
        total_dir = sum(f["direttive_stimate"] + sum(i["direttive_stimate"] for i in f.get("import", [])) for f in files)
        total_chars = sum(f.get("caratteri", 0) + sum(i.get("caratteri", 0) for i in f.get("import", [])) for f in files)
        depth = max((f.get("profondita_max", 0) for f in files), default=0)
        issues = []
        if total_lines > max_lines:
            issues.append(f"{total_lines} righe complessive (soglia {max_lines})")
        if total_dir > max_dir:
            issues.append(f"~{total_dir} direttive (soglia {max_dir})")
        if depth > max_depth:
            issues.append(f"import @ annidati fino a {depth} livelli (soglia {max_depth})")
        if not issues:
            return
        excess_tok = int(self.tok(total_chars) * max(0, total_lines - max_lines) / total_lines) if total_lines else 0
        self.add(R, main, [0], "file di istruzioni caricati: " + "; ".join(issues)
                 + " — " + ", ".join(f"{Path(f['path']).name} ({f['righe']} righe)" for f in files),
                 excess_tok, self.replay_cost(main, excess_tok, 0), "istruzioni persistenti sovradimensionate")

    def sub_01_inline(self, th: Thread):
        R = "AUD-SUB-01"
        thr = self.rule(R, "pareggio_token")
        n_min = self.rule(R, "esplorazione_min_chiamate")
        summary = self.rule(R, "riassunto_subagente_token")
        run: list[ToolCall] = []

        def flush():
            tokens = sum(self.tok(x.result_chars) for x in run)
            if len(run) >= n_min and tokens > thr:
                saved = tokens - summary
                self.add(R, th, [run[0].req_idx, run[-1].req_idx],
                         f"esplorazione inline: {len(run)} chiamate di sola lettura ({Counter(x.name for x in run).most_common(3)}) "
                         f"per ~{tokens:,} token prima di una modifica",
                         saved, self.replay_cost(th, saved, run[-1].result_req_idx), "esplorazione da delegare", [run[0].uuid])

        for tid in th.tool_order:
            tc = th.tools[tid]
            if tc.name in READ_ONLY_TOOLS:
                run.append(tc)
            elif tc.name in ("Edit", "Write", "MultiEdit", "NotebookEdit", "Agent", "Task") or tc.name in SHELL_TOOLS:
                flush()
                run = []
        flush()

    def sub_01_agents(self):
        R = "AUD-SUB-01"
        thr = self.rule(R, "pareggio_token")
        for th in self.threads:
            if th.kind != "subagente" or not th.requests:
                continue
            first, last = th.requests[0], th.requests[-1]
            added = last.total_input + last.out - first.total_input
            th.meta["token_aggiunti"] = added
            if added < thr:
                init = first.cost or 0.0
                self.add(R, th, [0, last.idx],
                         f"sub-agente '{short(th.meta.get('description', ''), 80)}' ({th.meta.get('agentType', '?')}, {first.model}): "
                         f"lavoro aggiunto ~{added:,} token, sotto il pareggio di {thr:,}; avvio ~{first.total_input:,} token",
                         first.total_input, init, "sub-agente per micro-compito", [first.uuid])

    def sub_02(self, th: Thread):
        if not th.plan_signals:
            return
        self.llm_rules.append("AUD-SUB-02")
        idx = th.plan_signals[0][0]
        prev = [p for p in th.human_prompts if p[1] <= idx]
        if prev:
            self.extract(f"AUD-SUB-02 prompt prima del plan mode (richiesta #{idx})", prev[-1][2])

    def ctx_04(self):
        R = "AUD-CTX-04"
        main = next((t for t in self.threads if t.kind == "principale" and t.requests), None)
        if not main:
            return
        r0 = main.requests[0]
        shape = self.reader.shapes.get(r0.shape_hash) if r0.shape_hash else None
        if not shape:
            self.reader.limitations.append("AUD-CTX-04: forma del prefisso (api-request-shape) assente in questa versione di Claude Code: schemi dei tool non misurabili")
            return
        names = shape["tool_names"]
        mcp = [n for n in names if n and n.startswith("mcp__")]
        t_tools = self.tok(shape["tools_chars"])
        main.meta["prefisso"] = {"tool_caricati": len(names), "tool_mcp": len(mcp), "token_schemi_tool": t_tools,
                                 "token_system": self.tok(shape["system_chars"]), "server_mcp": sorted({n.split("__")[1] for n in mcp})}
        if len(mcp) > self.rule(R, "tool_max_senza_defer") or (mcp and t_tools > self.rule(R, "token_schemi_max")):
            mcp_tokens = int(t_tools * len(mcp) / max(1, len(names)))
            usd = self.replay_cost(main, mcp_tokens, 0)
            self.add(R, main, [0], f"{len(names)} tool caricati all'avvio (~{t_tools:,} token di schemi), di cui {len(mcp)} MCP "
                     f"da {len(main.meta['prefisso']['server_mcp'])} server, senza caricamento differito",
                     mcp_tokens, usd, "server MCP caricati per intero")

    # -- confezione dei candidati -----------------------------------------------
    def finalize(self):
        cl = self.cfg["classificazione"]
        tot = self.total_cost or 0.0
        for c in self.cands:
            q = (c["spreco_usd"] / tot) if (tot and c["spreco_usd"] is not None) else 0.0
            c["quota_costo"] = round(q, 4)
            c["severita_suggerita"] = "Alta" if q >= cl["severita"]["alta_min"] else ("Media" if q >= cl["severita"]["media_min"] else "Bassa")
        per_rule = defaultdict(list)
        for c in self.cands:
            per_rule[c["regola"]].append(c)
        out, omitted = [], {}
        k = self.cfg["output"]["max_candidati_per_regola"]
        for rid, lst in per_rule.items():
            lst.sort(key=lambda c: -(c["spreco_usd"] or 0))
            out.extend(lst[:k])
            if len(lst) > k:
                omitted[rid] = {"omessi": len(lst) - k,
                                "spreco_usd_omesso": round(sum(c["spreco_usd"] or 0 for c in lst[k:]), 4),
                                "spreco_token_omesso": sum(c["spreco_token"] for c in lst[k:])}
        out.sort(key=lambda c: -(c["spreco_usd"] or 0))
        kt = self.cfg["output"]["max_candidati_totali"]
        rule_totals = {rid: {"occorrenze": len(lst), "spreco_usd": round(sum(c["spreco_usd"] or 0 for c in lst), 4),
                             "spreco_token": sum(c["spreco_token"] for c in lst)} for rid, lst in per_rule.items()}
        return out[:kt], omitted, rule_totals


# ---------------------------------------------------------------------------
# File di istruzioni e hook
# ---------------------------------------------------------------------------
DIRECTIVE_RE = re.compile(r"^\s*([-*+]|\d+[.)])\s+\S")
IMPORT_RE = re.compile(r"(?:^|\s)@([~./\w][\w./\\~-]*\.\w+)")


def scan_claude_md(cwd: str | None, home: Path) -> list[dict]:
    files = []
    cands = [home / ".claude" / "CLAUDE.md"]
    if cwd:
        p = Path(cwd)
        chain = [p, *p.parents]
        for d in reversed(chain):
            if d == home or d == d.parent:
                continue
            cands += [d / "CLAUDE.md", d / ".claude" / "CLAUDE.md", d / "CLAUDE.local.md"]
    seen = set()

    def visit(f: Path, depth: int, root: dict | None):
        try:
            key = f.resolve()
        except OSError:
            return
        if key in seen or not f.is_file():
            return
        seen.add(key)
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        lines = text.splitlines()
        info = {"path": str(f), "righe": len(lines), "caratteri": len(text),
                "direttive_stimate": sum(1 for ln in lines if DIRECTIVE_RE.match(ln)), "profondita_import": depth}
        if root is None:
            info["import"] = []
            files.append(info)
            root = info
        else:
            root["import"].append(info)
            root["profondita_max"] = max(root.get("profondita_max", 0), depth)
        if depth < 5:
            for m in IMPORT_RE.finditer(text):
                target = m.group(1)
                tp = Path(os.path.expanduser(target)) if target.startswith("~") else (f.parent / target)
                visit(tp, depth + 1, root)

    for f in cands:
        visit(f, 0, None)
    return files


def scan_hooks(cwd: str | None, home: Path) -> dict:
    """Ci sono hook PostToolUse su Edit/Write? (se si', scrivere via shell li aggira)"""
    paths = [home / ".claude" / "settings.json"]
    if cwd:
        paths += [Path(cwd) / ".claude" / "settings.json", Path(cwd) / ".claude" / "settings.local.json"]
    found = []
    for pth in paths:
        try:
            d = json.loads(pth.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for h in (d.get("hooks") or {}).get("PostToolUse") or []:
            m = str(h.get("matcher") or "")
            if re.search(r"Edit|Write|\*|^$", m):
                found.append({"file": str(pth), "matcher": m})
    return {"presenti": bool(found), "dettaglio": found}


# ---------------------------------------------------------------------------
# Selezione delle sessioni
# ---------------------------------------------------------------------------
def projects_dir(claude_dir: Path) -> Path:
    return claude_dir / "projects"


def project_slug(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def project_dirs(claude_dir: Path, project: str) -> list[Path]:
    """Cartella del progetto in ~/.claude/projects piu' quelle che ne estendono il nome
    (worktree e sottocartelle, che Claude Code salva come progetti separati)."""
    base = projects_dir(claude_dir)
    if not re.search(r"[\\/:]", project) and (base / project).is_dir():
        slug = project
    else:
        p = Path(project)
        slug = project_slug(str(p.resolve()) if p.exists() else project)
    return sorted(d for d in base.iterdir() if d.is_dir() and (d.name == slug or d.name.startswith(slug + "-")))


def list_sessions(claude_dir: Path, project: str) -> list[Path]:
    out = []
    for d in project_dirs(claude_dir, project):
        out += [f for f in d.glob("*.jsonl")]
    return sorted(out, key=lambda f: f.stat().st_mtime, reverse=True)


def resolve_session(claude_dir: Path, s: str) -> Path:
    p = Path(s)
    if p.is_file():
        return p
    hits = list(projects_dir(claude_dir).glob(f"*/{s}.jsonl"))
    if not hits:
        sys.exit(f"Sessione non trovata: {s}")
    return hits[0]


def build_threads(path: Path) -> list[Thread]:
    threads = [Thread(id="main", kind="principale", path=str(path))]
    sub_dir = path.with_suffix("") / "subagents"
    if sub_dir.is_dir():
        for f in sorted(sub_dir.glob("agent-*.jsonl")):
            meta = {}
            mf = f.with_name(f.stem + ".meta.json")
            if mf.is_file():
                try:
                    meta = json.loads(mf.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    pass
            threads.append(Thread(id=f.stem, kind="subagente", path=str(f), meta=dict(meta)))
    return threads


def hit_rate_warm(threads: list[Thread]) -> float | None:
    """Cache hit rate escludendo la prima richiesta di ogni thread (cold start)."""
    cr = ti = 0
    for th in threads:
        for r in th.requests[1:]:
            cr += r.cr
            ti += r.total_input
    return round(cr / ti, 4) if ti else None


def cost_check(reader: SessionReader, threads: list[Thread], total_cost: float, pricing: Pricing) -> dict | None:
    """Confronta il costo calcolato con i cost-state che Claude Code scrive nella trascrizione.

    Un cost-state e' cumulativo per PROCESSO (startTime) fino al momento in cui e' scritto. Nell'app
    desktop un processo serve piu' sessioni, quindi il confronto e' valido solo se il processo non ha
    servito altre sessioni: lo si capisce dai modelli del cost-state che questa sessione non ha usato."""
    starts = sorted(s for s in reader.cost_states if isinstance(s, (int, float)))
    if not starts:
        return None
    reqs = [r for th in threads for r in th.requests if r.start_ts is not None]
    our_models = {pricing.norm(r.model) for r in reqs}
    cc_total, ours, foreign = 0.0, 0.0, {}
    for i, s in enumerate(starts):
        cs = reader.cost_states[s]
        lo = s / 1000.0
        hi = cs.get("_ts") or float("inf")
        cc = float(cs.get("totalCostUSD") or 0)
        cc_total += cc
        ours += sum(r.cost or 0 for r in reqs if lo <= r.start_ts <= hi)
        for m, u in (cs.get("modelUsage") or {}).items():
            c = float((u or {}).get("costUSD") or 0)
            if pricing.norm(m) not in our_models and cc and c / cc > 0.02:
                foreign[pricing.norm(m)] = round(c, 2)
    res = {
        "costo_claude_code_usd": round(cc_total, 4),
        "costo_parser_stessa_finestra_usd": round(ours, 4),
        "scarto_pct": round((ours - cc_total) / cc_total * 100, 2) if cc_total else None,
        "quota_sessione_coperta": round(ours / total_cost, 4) if total_cost else None,
    }
    if foreign:
        res["confrontabile"] = False
        res["nota"] = ("processo condiviso con altre sessioni (il cost-state contiene modelli non usati qui: "
                       + ", ".join(f"{m} ${c}" for m, c in foreign.items()) + "): lo scarto non e' significativo")
    else:
        res["confrontabile"] = True
        res["nota"] = ("confronto nella finestra coperta dal cost-state; uno scarto di pochi punti conferma prezzi e "
                       "deduplica (resta la possibilita' che il processo abbia servito altre sessioni con gli stessi modelli)")
    return res


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def analyze(path: Path, cfg: dict, home: Path, with_extracts: bool = True) -> dict:
    """Una sessione Claude Code (o di un'app sull'Agent SDK, che scrive lo stesso formato)."""
    t0 = time.time()
    pricing = Pricing(cfg)
    reader = SessionReader(pricing)
    threads = build_threads(path)
    for th in list(threads):
        reader.read_thread(th)
        sc = th.meta.pop("_sidechain", None)
        if sc is not None and sc.requests:
            threads.append(sc)
    an = Analyzer(cfg, pricing, reader, threads, with_extracts)
    an._hooks = scan_hooks(reader.cwd, home)
    claude_md = scan_claude_md(reader.cwd, home)
    an.run()
    an.ctx_01(claude_md)

    lim = list(dict.fromkeys(reader.limitations))
    if reader.bad_lines:
        lim.append(f"{reader.bad_lines} righe JSON non leggibili saltate")
    if reader.unknown_types:
        lim.append("tipi di evento non riconosciuti (ignorati): " + ", ".join(f"{k}×{n}" for k, n in reader.unknown_types.most_common(8)))
    if not reader.api_requests:
        lim.append("record api-request assenti (Claude Code < 2.1.3xx?): inizio richiesta stimato dall'evento precedente, cause di rottura senza shapeHash")
    reqs = [r for th in threads for r in th.requests]
    if sum(r.cw for r in reqs) and not any((r.usage or {}).get("cache_creation") for r in reqs):
        lim.append("dettaglio TTL delle scritture assente: assunto 5m")
    if reader.has_image:
        lim.append("risultati con immagini: dimensione stimata a 5.000 caratteri ciascuna")
    lim.append("conversione caratteri→token stimata a {} caratteri/token per output dei tool e file".format(an.cpt))
    lim.append("CLAUDE.md e hook letti nello stato attuale del disco, non com'erano durante la sessione")

    if reader.oauth is True:
        account = "abbonamento"
    elif reader.oauth is False:
        account = "api"
    elif sum(r.cw1 for r in reqs) > 0:
        # Claude Code usa il TTL 1h di default solo con l'abbonamento; via API serve una variabile esplicita.
        account = "abbonamento_probabile"
    else:
        account = "sconosciuto"
    sessione = {
        "id": reader.session_id or path.stem, "sorgente": str(path), "sistema": "claude-code",
        "versione_cc": reader.versions.most_common(1)[0][0] if reader.versions else None,
        "cwd": reader.cwd, "account": account, "dimensione_mb": round(path.stat().st_size / 1e6, 1),
    }
    return assemble(cfg, pricing, an, threads, sessione, lim,
                    controllo=cost_check(reader, threads, an.total_cost, pricing),
                    istruzioni={"claude_md": claude_md, "hook_post_edit_write": an._hooks},
                    prompts=threads[0].human_prompts, with_extracts=with_extracts, t0=t0)


def iso(ts):
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds") if ts else None


def assemble(cfg: dict, pricing: Pricing, an: Analyzer, threads: list[Thread], sessione: dict, lim: list[str],
             controllo: dict | None, istruzioni: dict, prompts: list, with_extracts: bool, t0: float,
             extra: dict | None = None) -> dict:
    """Il metrics.json, uguale per tutte le sorgenti: il revisore legge sempre la stessa forma."""
    cands, omitted, rule_totals = an.finalize()
    tot = Counter()
    cost_parts = Counter()
    models = defaultdict(lambda: {"richieste": 0, "costo_usd": 0.0})
    for th in threads:
        for r in th.requests:
            tot.update({"richieste": 1, "input": r.inp, "cache_creation": r.cw, "cache_creation_5m": r.cw5,
                        "cache_creation_1h": r.cw1, "cache_read": r.cr, "output": r.out, "total_input": r.total_input})
            cost_parts.update(r.cost_parts)
            mm = models[pricing.norm(r.model)]
            mm["richieste"] += 1
            mm["costo_usd"] += r.cost or 0.0
    cl = cfg["classificazione"]
    total_cost = an.total_cost
    waste_total = sum(x["spreco_usd"] for x in rule_totals.values())

    thread_out = []
    for th in threads:
        if not th.requests:
            continue
        rs = th.requests[1:] if len(th.requests) > 1 else th.requests
        ti = sum(r.total_input for r in rs)
        hit = (sum(r.cr for r in rs) / ti) if ti else None
        peak_r = max(th.requests, key=lambda r: r.total_input)
        win = pricing.window(peak_r.model)
        gaps = [(b.start_ts - a.start_ts) for a, b in zip(th.requests, th.requests[1:]) if a.start_ts and b.start_ts]
        tools = Counter(tc.name for tc in th.tools.values())
        thread_out.append({
            "id": th.id, "tipo": th.kind,
            "modelli": dict(Counter(pricing.norm(r.model) for r in th.requests)),
            "effort": dict(Counter(r.effort for r in th.requests if r.effort)),
            "richieste": len(th.requests),
            "cache_hit_rate": round(hit, 4) if hit is not None else None,
            "picco_contesto": peak_r.total_input,
            "picco_pct": round(peak_r.total_input / win, 4) if win else None,
            "gap_max_s": int(max(gaps)) if gaps else 0,
            "gap_max_min": round(max(gaps) / 60, 1) if gaps else 0,
            "nota_picco": "picco = token in ingresso della richiesta piu' grande; i pre_tokens delle compattazioni "
                          "includono anche l'ultimo output e i risultati dei tool in attesa, quindi possono superarlo; "
                          "i post_tokens contano solo il riassunto, mentre dopo_compattazione.contesto e' l'ingresso reale "
                          "della richiesta successiva (riassunto + prefisso fisso + file riallegati)",
            "pause_oltre_5m": sum(1 for g in gaps if g > 300),
            "compattazioni": [{"richiesta": f"#{c['req_idx']}", **{k: c.get(k) for k in ("trigger", "pre_tokens", "post_tokens")}}
                              for c in th.compactions][:30],
            "rotture_cache": dict(th.meta.get("rotture", {})),
            "costo_riprese_oltre_1h_usd": round(th.meta.get("costo_riprese_oltre_1h", 0.0), 4),
            "dopo_compattazione": th.meta.get("floor"),
            "scritture_shell_su_file_sorgente": th.meta.get("scritture_shell_su_file_sorgente", 0),
            "costo_usd": round(sum(r.cost or 0 for r in th.requests), 4),
            "tool_piu_usati": dict(tools.most_common(8)) or th.meta.get("tool_piu_usati", {}),
            "prompt_utente": len(th.human_prompts),
            **({"descrizione": short(th.meta.get("description", ""), 100), "agent_type": th.meta.get("agentType"),
                "lanciato_da_tool_use": th.meta.get("toolUseId"), "token_aggiunti": th.meta.get("token_aggiunti")}
               if th.kind == "subagente" else {}),
            **({"prefisso": th.meta["prefisso"]} if "prefisso" in th.meta else {}),
            "errori_tool": {"sopra_soglia_contesto": th.meta.get("errori_tool_sopra_soglia", 0),
                            "sotto_soglia_contesto": th.meta.get("errori_tool_sotto_soglia", 0),
                            "nota": "valori assoluti; i tassi per richiesta sono nell'evidenza di AUD-CTX-02"},
            **th.meta.get("extra", {}),
        })

    tool_stats = defaultdict(lambda: {"chiamate": 0, "token_risultati": 0, "errori": 0})
    for th in threads:
        for tc in th.tools.values():
            s = tool_stats[tc.name]
            s["chiamate"] += 1
            s["token_risultati"] += an.tok(tc.result_chars)
            s["errori"] += int(tc.is_error)
    tool_stats = dict(sorted(tool_stats.items(), key=lambda kv: -kv[1]["token_risultati"])[:20])

    lim = list(lim)
    if pricing.unknown:
        lim.append("modelli senza prezzi a listino (costo non calcolato): " + ", ".join(sorted(pricing.unknown)))
    if pricing.declared:
        lim.append("prezzi presi dal listino della sorgente, non da soglie.toml (non verificati qui): "
                   + ", ".join(sorted(pricing.declared)))

    first_ts = min((t.first_ts for t in threads if t.first_ts), default=None)
    last_ts = max((t.last_ts for t in threads if t.last_ts), default=None)
    step = max(1, len(prompts) // cfg["output"]["max_prompt_utente"]) if prompts else 1
    sessione = {**sessione, "inizio": iso(first_ts), "fine": iso(last_ts),
                "durata_s": int(last_ts - first_ts) if first_ts and last_ts else None, "tempo_analisi_s": None}

    return {
        "schema_version": SCHEMA_VERSION,
        "sessione": sessione,
        "limitazioni": lim,
        "classificazione": {k: {kk: vv for kk, vv in val.items() if kk != "nota"} for k, val in cl.items()},
        "modelli": [{"id": k, "richieste": x["richieste"], "costo_usd": round(x["costo_usd"], 4),
                     "finestra": pricing.window(k), "cache": pricing.cache_mode(k)} for k, x in models.items()],
        "totali": {**{k: tot[k] for k in ("richieste", "input", "cache_creation", "cache_creation_5m", "cache_creation_1h",
                                           "cache_read", "total_input", "output")},
                   "costo_usd": round(total_cost, 4),
                   "costo_per_voce": {k: round(cost_parts[k], 4) for k in ("input", "scrittura_cache", "lettura_cache", "output")},
                   "cache_hit_rate": hit_rate_warm(threads),
                   "nota_hit_rate": "cache_hit_rate esclude la prima richiesta di ogni thread (cold start); e' il valore da riportare. "
                                    "cache_hit_rate_con_cold_start include anche quelle.",
                   "cache_hit_rate_con_cold_start": round(tot["cache_read"] / tot["total_input"], 4) if tot["total_input"] else None},
        "controllo_costo": controllo,
        "thread": thread_out,
        "tool": tool_stats,
        "istruzioni": istruzioni,
        "riepilogo_regole": rule_totals,
        "soglie_usate": {rid: {k: {"valore": x["valore"], "natura": x.get("natura")}
                               for k, x in cfg["regole"].get(rid, {}).items() if isinstance(x, dict) and "valore" in x}
                         for rid in rule_totals},
        "spreco_recuperabile": {"usd": round(waste_total, 4),
                                "quota_costo": round(waste_total / total_cost, 4) if total_cost else None,
                                "nota": "somma degli sprechi stimati di tutti i candidati: puo' contare due volte cause sovrapposte; l'auditor la rivede"},
        "candidati": cands,
        "candidati_omessi": omitted,
        "da_valutare_llm": sorted(set(an.llm_rules)),
        "prompt_utente": [{"ts": iso(p[0]), "richiesta": p[1], "testo": mask(short(p[2], 120))} for p in prompts[::step]][: cfg["output"]["max_prompt_utente"]] if with_extracts else [],
        "estratti": an.extracts,
        **(extra or {}),
        "_tempo": round(time.time() - t0, 2),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Parser delle sessioni Claude Code per token-audit")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--session", help="percorso del .jsonl oppure id della sessione")
    g.add_argument("--latest", action="store_true", help="l'ultima sessione del progetto (serve --project)")
    g.add_argument("--list", action="store_true", help="elenca le sessioni del progetto (serve --project)")
    ap.add_argument("--project", help="cartella del progetto o nome della cartella in ~/.claude/projects")
    ap.add_argument("--exclude", action="append", default=[], help="id di sessione da escludere con --latest (es. quella in corso)")
    ap.add_argument("--active-window", type=int, default=120,
                    help="con --latest salta le sessioni scritte negli ultimi N secondi: probabilmente sono ancora in corso (0 = non saltarle)")
    ap.add_argument("--limit", type=int, default=15, help="quante sessioni mostrare con --list")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--claude-dir", default=str(Path.home() / ".claude"))
    ap.add_argument("--out", help="file di output (default: stdout)")
    ap.add_argument("--no-extracts", action="store_true", help="non esportare estratti di testo ne' prompt utente")
    ap.add_argument("--rob", help="cartella di Rob: analizza il suo logbook (modelli non Claude) invece delle "
                                  "trascrizioni di Claude Code; --session accetta il file o il nome del logbook")
    ap.add_argument("--agno", help="database SQLite delle sessioni di un agente Agno/AgentOS (es. un agente "
                                   "agentify: data/agent_memory.db); --session accetta l'id della sessione")
    a = ap.parse_args(argv)

    with open(a.config, "rb") as fh:
        cfg = tomllib.load(fh)
    claude_dir = Path(a.claude_dir)
    if a.rob and a.agno:
        ap.error("--rob e --agno sono alternativi")
    if a.rob:
        return main_rob(a, cfg)
    if a.agno:
        return main_agno(a, cfg)
    if a.list or a.latest:
        if not a.project:
            ap.error("--list e --latest richiedono --project")
        sessions = [s for s in list_sessions(claude_dir, a.project) if s.stem not in a.exclude]
        now = time.time()

        def active(s: Path) -> bool:
            return a.active_window > 0 and now - s.stat().st_mtime < a.active_window

        if a.list:
            sys.stdout.reconfigure(encoding="utf-8")
            for s in sessions[: a.limit]:
                st = s.stat()
                flag = "  [in corso?]" if active(s) else ""
                print(f"{datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}  {st.st_size / 1e6:8.1f} MB  {s.stem}  ({s.parent.name}){flag}")
            if len(sessions) > a.limit:
                print(f"... altre {len(sessions) - a.limit} sessioni (usa --limit)")
            return 0
        skipped = [s for s in sessions if active(s)]
        sessions = [s for s in sessions if not active(s)]
        if not sessions:
            sys.exit("Nessuna sessione conclusa trovata per il progetto")
        for s in skipped:
            print(f"saltata la sessione {s.stem}: modificata da meno di {a.active_window} s, probabilmente in corso", file=sys.stderr)
        path = sessions[0]
    else:
        path = resolve_session(claude_dir, a.session)

    t0 = time.time()
    res = analyze(path, cfg, Path.home(), with_extracts=not a.no_extracts)
    return write_out(a, res, t0)


def main_rob(a, cfg: dict) -> int:
    """Sorgente Rob: un file di logbook per esecuzione, in <Rob>/data/logbook/<giorno>/."""
    import sorgente_rob as sr
    rob = Path(a.rob)
    if (a.list or a.latest) and not sr.logbook_dir(rob).is_dir():
        sys.exit(f"Nessun logbook in {sr.logbook_dir(rob)}: --rob deve indicare la cartella di Rob")
    now = time.time()

    def active(f: Path) -> bool:
        return a.active_window > 0 and now - f.stat().st_mtime < a.active_window

    if a.list or a.latest:
        files = [f for f in sr.logbook_files(rob) if f.stem not in a.exclude]
        if a.list:
            sys.stdout.reconfigure(encoding="utf-8")
            shown = 0
            for f in files:
                s = sr.summary(f)
                if not (s.get("chiamate") or s.get("costo_altri") or s.get("costo_claude")):
                    continue
                flag = "  [in corso?]" if active(f) else ""
                print(f"{datetime.fromtimestamp(f.stat().st_mtime):%Y-%m-%d %H:%M}  {f.parent.name}/{f.stem}  "
                      f"chat {s.get('chat', 0)}, chiamate dettagliate {s.get('chiamate', 0)}, "
                      f"richieste modelli non Claude {s.get('costo_altri', 0)}, richieste Claude {s.get('costo_claude', 0)}{flag}")
                shown += 1
                if shown >= a.limit:
                    break
            return 0
        for f in files:
            s = sr.summary(f)
            if active(f):
                print(f"saltato il logbook {f.stem}: modificato da meno di {a.active_window} s, Rob probabilmente e' aperto",
                      file=sys.stderr)
                continue
            if s.get("chiamate") or s.get("costo_altri"):
                path = f
                break
        else:
            sys.exit("Nessun logbook concluso con richieste a modelli non Claude")
    else:
        path = sr.resolve(rob, a.session)
    t0 = time.time()
    return write_out(a, sr.analyze_rob(path, cfg, with_extracts=not a.no_extracts), t0)


def main_agno(a, cfg: dict) -> int:
    """Sorgente Agno: una riga di agno_sessions per sessione, nel database dell'agente."""
    import sorgente_agno as sa
    db = Path(a.agno)
    now = time.time()
    if a.list or a.latest:
        rows = [r for r in sa.list_sessions(db, limit=max(a.limit, 50)) if r["session_id"] not in a.exclude]
        if a.list:
            sys.stdout.reconfigure(encoding="utf-8")
            for r in rows[: a.limit]:
                flag = "  [in corso?]" if a.active_window > 0 and now - (r["aggiornata"] or 0) < a.active_window else ""
                print(f"{datetime.fromtimestamp(r['aggiornata'] or 0):%Y-%m-%d %H:%M}  {r['dimensione_kb']:8.1f} KB  "
                      f"{r['session_id']}  ({r['tipo']} {r['agente']}){flag}")
            return 0
        rows = [r for r in rows if not (a.active_window > 0 and now - (r["aggiornata"] or 0) < a.active_window)]
        if not rows:
            sys.exit("Nessuna sessione conclusa nel database di Agno")
        session_id = rows[0]["session_id"]
    else:
        session_id = a.session
    t0 = time.time()
    return write_out(a, sa.analyze_agno(db, session_id, cfg, with_extracts=not a.no_extracts), t0)


def write_out(a, res: dict, t0: float) -> int:
    res["sessione"]["tempo_analisi_s"] = round(time.time() - t0, 2)
    res.pop("_tempo", None)
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"metrics scritto in {a.out} ({len(text):,} caratteri, ~{int(len(text) / 3.5):,} token) "
              f"in {res['sessione']['tempo_analisi_s']} s", file=sys.stderr)
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
