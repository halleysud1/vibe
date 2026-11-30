"""Test di contratto: i template del plugin contro la versione di Agno fissata in CI.

I template di agentify e guify parlano con Agno e AgentOS attraverso nomi di parametri, formati di
richiesta e tabelle di salvataggio. Se una versione di Agno li cambia, il codice generato non da'
errore: ignora un parametro o riceve un 422. Questi test lo fanno vedere prima del rilascio.

Nessuna chiamata ai modelli: solo costruzione degli oggetti, schema delle route e database locali.
Esegui: pytest tests/contract -q  (servono agno e le librerie dei provider, vedi validate.yml)
"""
from __future__ import annotations

import asyncio
import importlib.machinery
import importlib.util
import logging
import re
import sys
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AGNO_T = ROOT / "skills/agentify/templates/agno"
GUIFY_T = ROOT / "skills/guify/templates/standalone"
TOKEN_AUDIT = ROOT / "skills/token-audit"


def _load(name: str, path: Path):
    # i template finiscono in .template: serve il loader esplicito
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# agentify: _models.py — il ragionamento arriva davvero alla richiesta
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def models():
    return _load("agentify_models", AGNO_T / "_models.py.template")


@pytest.mark.parametrize("model_id", ["claude-opus-5-5", "gpt-5.5", "gemini-3.1-pro-preview",
                                      "deepseek-v4-pro", "glm-5.1"])
@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_reasoning_kwargs_accepted(models, model_id, level, caplog):
    """Nessun fallback: se Agno rifiuta un parametro il factory lo scrive nel log, e qui e' un errore."""
    with caplog.at_level(logging.WARNING):
        m = models.resolve_model(model_id, level)
    assert not [r for r in caplog.records if "ignorato" in r.getMessage()], caplog.text
    assert m.id == model_id


def test_claude_effort_reaches_request(models):
    params = models.resolve_model("claude-opus-5-5", "high").get_request_params()
    assert params.get("thinking") == {"type": "adaptive"}
    assert params.get("output_config") == {"effort": "xhigh"}
    assert "budget_tokens" not in str(params)


def test_openai_compatible_thinking_in_body(models):
    for mid in ("deepseek-v4-pro", "glm-5.1"):
        assert models.resolve_model(mid, "high").extra_body == {"thinking": {"type": "enabled"}}
        assert models.resolve_model(mid, "low").extra_body == {"thinking": {"type": "disabled"}}


# ---------------------------------------------------------------------------
# agentify main.py + guify engine_agentos: POST /teams/{team_id}/runs
# ---------------------------------------------------------------------------
def test_team_has_explicit_id():
    src = (AGNO_T / "main.py.template").read_text(encoding="utf-8")
    block = src[src.index("return Team("):]
    assert re.search(r"^\s*id=", block[:600], re.M), "Team senza id esplicito: i client non sanno l'URL"


@pytest.fixture(scope="module")
def agentos_app():
    from agno.models.anthropic import Claude
    from agno.os import AgentOS
    from agno.team import Team
    team = Team(id="squadra-test", name="Squadra test", members=[], model=Claude(id="claude-opus-5-5"))
    return AgentOS(teams=[team]).get_app()


def test_team_runs_route_is_form(agentos_app):
    spec = agentos_app.openapi()
    op = spec["paths"]["/teams/{team_id}/runs"]["post"]
    content = op["requestBody"]["content"]
    assert "application/json" not in content, "la route ora accetta JSON: rivedi engine_agentos"
    schema = next(iter(content.values()))["schema"]["$ref"].split("/")[-1]
    props = spec["components"]["schemas"][schema]["properties"]
    for field in ("message", "stream", "session_id", "monitor"):
        assert field in props, f"campo {field} sparito da /teams/{{team_id}}/runs"


@pytest.fixture()
def engine_agentos(tmp_path, agentos_app, monkeypatch):
    """engine_agentos.py.template caricato come modulo, con un manifesto finto e httpx sull'app vera."""
    import httpx
    pkg = types.ModuleType("guipkg")
    pkg.__path__ = [str(tmp_path)]
    sys.modules["guipkg"] = pkg
    rbac = types.ModuleType("guipkg.rbac")
    rbac.MANIFEST = {"gui": {"workspace": str(tmp_path)},
                     "agentos": {"base_url": "http://agentos", "team_id": "squadra-test"}}
    sys.modules["guipkg.rbac"] = rbac
    (tmp_path / "engine_agentos.py").write_text(
        (GUIFY_T / "engine_agentos.py.template").read_text(encoding="utf-8"), encoding="utf-8")
    mod = _load("guipkg.engine_agentos", tmp_path / "engine_agentos.py")
    real = httpx.AsyncClient
    monkeypatch.setattr(mod.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.ASGITransport(app=agentos_app), **kw))
    return mod


def test_engine_agentos_request_is_accepted(engine_agentos, monkeypatch):
    """Con un team inesistente AgentOS risponde 404: vuol dire che il form e' stato accettato (un JSON
    darebbe 422 prima ancora di cercare il team)."""
    import httpx
    monkeypatch.setattr(engine_agentos, "TEAM_ID", "team-che-non-esiste")
    with pytest.raises(httpx.HTTPStatusError) as exc:
        asyncio.run(engine_agentos.run_task("ciao"))
    assert exc.value.response.status_code == 404


# ---------------------------------------------------------------------------
# token-audit: sorgente_agno legge le sessioni come Agno le salva davvero
# ---------------------------------------------------------------------------
def test_token_audit_reads_agno_sessions(tmp_path):
    import tomllib
    from agno.db.sqlite import SqliteDb
    from agno.models.message import Message
    from agno.models.metrics import MessageMetrics
    from agno.run.agent import RunOutput
    from agno.run.team import TeamRunOutput
    from agno.session import TeamSession

    db_file = tmp_path / "agent_memory.db"
    now = int(time.time())
    M = MessageMetrics
    lead = Message(role="assistant", content="ok", metrics=M(input_tokens=1200, output_tokens=80, cache_read_tokens=900),
                   tool_calls=[{"id": "t1", "type": "function", "function": {"name": "read", "arguments": "{}"}}])
    tool = Message(role="tool", content="x" * 50, tool_call_id="t1", tool_name="read", tool_call_error=True)
    old = Message(role="assistant", content="vecchio", from_history=True, metrics=M(input_tokens=999, output_tokens=9))
    member = RunOutput(run_id="r-m", agent_id="coder", session_id="s1", model="deepseek-v4-pro", model_provider="DeepSeek",
                       messages=[Message(role="user", content="fai x"),
                                 Message(role="assistant", content="fatto",
                                         metrics=M(input_tokens=500, output_tokens=40, cache_read_tokens=300))])
    run = TeamRunOutput(run_id="r1", team_id="squadra-test", session_id="s1", model="claude-opus-5-5",
                        model_provider="Anthropic", created_at=now, member_responses=[member],
                        messages=[old, Message(role="user", content="ciao"), lead, tool])
    SqliteDb(db_file=str(db_file)).upsert_session(
        TeamSession(session_id="s1", team_id="squadra-test", runs=[run], created_at=now, updated_at=now))

    sys.path.insert(0, str(TOKEN_AUDIT / "scripts"))
    import sorgente_agno as sa
    with open(TOKEN_AUDIT / "config/soglie.toml", "rb") as fh:
        cfg = tomllib.load(fh)
    m = sa.analyze_agno(db_file, "s1", cfg, with_extracts=False)
    t = m["totali"]
    assert t["richieste"] == 2                     # la storia (from_history) non conta
    assert t["cache_read"] == 900 + 300
    assert t["input"] == 1200 + (500 - 300)        # Claude: input senza cache; DeepSeek: input con cache dentro
    assert t["output"] == 120
    assert m["sessione"]["sistema"] == "agno"
    assert {th["id"] for th in m["thread"]} == {"squadra-test", "membro:coder"}


# ---------------------------------------------------------------------------
# agentify telegram_polling: i passi in diretta dallo stream SSE di AgentOS
# ---------------------------------------------------------------------------
def _modello_finto():
    """Un modello Agno senza rete: alla prima chiamata chiede il tool `leggi`, poi risponde."""
    import json
    from dataclasses import dataclass
    from agno.models.base import Model
    from agno.models.response import ModelResponse

    @dataclass
    class Finto(Model):
        id: str = "finto"
        name: str = "Finto"
        provider: str = "Finto"

        def _passo(self, messages):
            if any(m.role == "tool" for m in messages):
                return [ModelResponse(role="assistant", content="Letto: "),
                        ModelResponse(role="assistant", content="tutto bene.")]
            return [ModelResponse(role="assistant", tool_calls=[{
                "id": "t1", "type": "function",
                "function": {"name": "leggi", "arguments": json.dumps({"percorso": "a_b.txt"})}}])]

        def invoke(self, messages, **kw):
            return self._passo(messages)[0]

        async def ainvoke(self, messages, **kw):
            return self._passo(messages)[0]

        def invoke_stream(self, messages, **kw):
            yield from self._passo(messages)

        async def ainvoke_stream(self, messages, **kw):
            for r in self._passo(messages):
                yield r

        def _parse_provider_response(self, r, **kw):
            return r

        def _parse_provider_response_delta(self, r):
            return r

    return Finto()


@pytest.fixture()
def telegram_polling(tmp_path, monkeypatch):
    """telegram_polling.py.template con i placeholder riempiti e un telebot finto (niente rete)."""
    fake = types.ModuleType("telebot")

    class TeleBot:
        def __init__(self, token):
            pass

        def message_handler(self, **kw):
            return lambda f: f

    fake.TeleBot = TeleBot
    monkeypatch.setitem(sys.modules, "telebot", fake)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "finto")
    src = re.sub(r"\{\{.*?\}\}", "agente", (AGNO_T / "telegram_polling.py.template").read_text(encoding="utf-8"))
    path = tmp_path / "telegram_polling.py"
    path.write_text(src, encoding="utf-8")
    return _load("agentify_telegram_polling", path)


def test_telegram_polling_shows_live_steps(telegram_polling):
    """Lo stream vero di AgentOS, passato al bot: un passo per il tool, chiuso con ✓, e la risposta."""
    import httpx
    from agno.os import AgentOS
    from agno.team import Team

    def leggi(percorso: str) -> str:
        """Legge un file."""
        return "contenuto"

    team = Team(id="squadra-stream", name="S", members=[], model=_modello_finto(), tools=[leggi])
    app = AgentOS(teams=[team]).get_app()

    async def righe():
        out = []
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://x") as c:
            async with c.stream("POST", "/teams/squadra-stream/runs",
                                data={"message": "ciao", "stream": "true", "session_id": "s"}) as r:
                assert r.status_code == 200
                async for line in r.aiter_lines():
                    out.append(line)
        return out

    av = telegram_polling.Avanzamento()
    nomi = []
    for nome, dati in telegram_polling.eventi_sse(asyncio.run(righe())):
        nomi.append(nome)
        av.evento(nome, dati)
    for atteso in ("TeamToolCallStarted", "TeamToolCallCompleted", "TeamRunContent", "TeamRunCompleted"):
        assert atteso in nomi, f"AgentOS non manda piu' {atteso}: rivedi telegram_polling ({nomi})"
    assert av.passi == ["✓ leggi a_b.txt"], av.passi
    assert av.risposta() == "Letto: tutto bene."
    assert not av.errore


def test_telegram_polling_marks_failures(telegram_polling):
    av = telegram_polling.Avanzamento()
    tool = {"tool_call_id": "x", "tool_name": "shell", "tool_args": {"cmd": "pytest"}}
    av.evento("ToolCallStarted", {"agent_name": "coder", "tool": tool})
    av.evento("ToolCallCompleted", {"agent_name": "coder", "tool": {**tool, "tool_call_error": True}})
    av.evento("TeamToolCallStarted", {"tool": {"tool_call_id": "d", "tool_name": "delegate_task_to_member",
                                                "tool_args": {"member_id": "coder", "task": "..."}}})
    assert av.passi == ["✗ [coder] shell pytest", "⏳ affidato a coder"]
    av.evento("TeamRunError", {"content": "quota finita"})
    assert av.errore == "quota finita"
