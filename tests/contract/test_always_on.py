"""Test di contratto dell'agente sempre attivo (agentify 5.6.0): coda, worker unico, timer,
approvazioni che riprendono la run, memoria a file, chiavi nascoste ai comandi.

Lo scaffold vero (template renderizzati con Jinja) va in una cartella temporanea come pacchetto
`agent`; AgentOS 2.6.4 gira in processo con un modello finto che chiama i tool: nessuna rete,
nessuna chiave. Esegui: pytest tests/contract -q
"""
from __future__ import annotations

import asyncio
import importlib
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AGNO_T = ROOT / "skills/agentify/templates/agno"
CONTESTO = {"identity": {"name": "Squadra Test", "role": "Agente di prova."}, "permissions": {}}
TEAM = "squadra-test"
CMD = 'python -c "print(6*7)"'   # con i permessi di default e' "propose": serve l'approvazione

FILE = {
    "tools/guard.py": "tools/guard.py.template",
    "tools/shell.py": "tools/shell.py.template",
    "tools/timers.py": "tools/timers.py.template",
    "runtime/__init__.py": "runtime/__init__.py.template",
    "runtime/store.py": "runtime/store.py.template",
    "runtime/utente.py": "runtime/utente.py.template",
    "runtime/memoria.py": "runtime/memoria.py.template",
    "runtime/agentos_client.py": "runtime/agentos_client.py.template",
    "runtime/worker.py": "runtime/worker.py.template",
}


@pytest.fixture()
def scaffold(tmp_path, monkeypatch):
    """I moduli dello scaffold renderizzati in tmp_path/agent, importabili come `agent.*`."""
    import jinja2
    env = jinja2.Environment(keep_trailing_newline=True)
    pkg = tmp_path / "agent"
    for dest, src in FILE.items():
        out = pkg / dest
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(env.from_string((AGNO_T / src).read_text(encoding="utf-8")).render(**CONTESTO),
                       encoding="utf-8")
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "tools" / "__init__.py").write_text("", encoding="utf-8")   # niente registry completo
    monkeypatch.setenv("AGENT_RUNTIME_DB", str(tmp_path / "data" / "runtime.db"))
    monkeypatch.setenv("AGENT_MEMORIA_DIR", str(tmp_path / "data" / "memoria"))
    monkeypatch.setenv("REVISIONE_MEMORIA_ORE", "24")
    monkeypatch.chdir(tmp_path)
    for name in [m for m in sys.modules if m == "agent" or m.startswith("agent.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    yield types_ns(
        guard=importlib.import_module("agent.tools.guard"),
        shell=importlib.import_module("agent.tools.shell"),
        timers=importlib.import_module("agent.tools.timers"),
        store=importlib.import_module("agent.runtime.store"),
        utente=importlib.import_module("agent.runtime.utente"),
        memoria=importlib.import_module("agent.runtime.memoria"),
        client=importlib.import_module("agent.runtime.agentos_client"),
        worker=importlib.import_module("agent.runtime.worker"),
        root=tmp_path,
    )
    for name in [m for m in sys.modules if m == "agent" or m.startswith("agent.")]:
        sys.modules.pop(name, None)


def types_ns(**kw):
    import types
    return types.SimpleNamespace(**kw)


# ---------------------------------------------------------------------------
# chiavi nascoste ai processi lanciati dai tool
# ---------------------------------------------------------------------------
def test_ambiente_figlio_senza_segreti(scaffold, monkeypatch):
    for k in ("OPENAI_API_KEY", "TELEGRAM_BOT_TOKEN", "DB_PASSWORD", "ANTHROPIC_API_KEY", "INBOX_TOKEN"):
        monkeypatch.setenv(k, "segreto")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    env = scaffold.guard.ambiente_figlio()
    assert "PATH" in env and env.get("LC_ALL") == "C.UTF-8"
    assert not [k for k in env if "KEY" in k.upper() or "TOKEN" in k.upper() or "PASSWORD" in k.upper()]
    # e il comando lanciato dal tool shell non le vede
    monkeypatch.setitem(scaffold.guard.PERMISSIONS, "shell", {"python*": "allow"})
    out = scaffold.shell.run_shell('python -c "import os; print(os.environ.get(\'OPENAI_API_KEY\'))"')
    assert out.splitlines()[-1] == "None", out


# ---------------------------------------------------------------------------
# store: coda, timer, approvazioni, turno
# ---------------------------------------------------------------------------
def test_coda_doppioni_gruppi_e_ripresa(scaffold):
    s = scaffold.store.Store()
    assert s.aggiungi_evento("u1", "messaggio", "a", "telegram", "c:1")
    assert s.aggiungi_evento("u1", "messaggio", "a", "telegram", "c:1") is None      # doppione
    s.aggiungi_evento("u2", "messaggio", "x", "telegram", "c:2")
    s.aggiungi_evento("u1", "messaggio", "b", "telegram", "c:3")
    g = s.prossimo_gruppo()
    assert [e.testo for e in g] == ["a", "b"] and g[0].utente == "u1"             # un utente, in una run
    assert s.recupera() == 2                                                       # il worker e' caduto
    g = s.prossimo_gruppo()
    assert [e.testo for e in g] == ["a", "b"]
    assert s.fallito(g, "boom") is False                                           # riprova piu' tardi
    assert [e.utente for e in s.prossimo_gruppo()] == ["u2"]                       # u1 aspetta
    assert s.prossimo_gruppo() == []


def test_fallimento_definitivo(scaffold):
    st = scaffold.store
    s = st.Store()
    s.aggiungi_evento("u1", "messaggio", "a", "t", "1")
    for i in range(st.TENTATIVI_MAX):
        g = s.prossimo_gruppo(ora=time.time() + 10_000 * (i + 1))
        definitivo = s.fallito(g, "boom")
    assert definitivo is True and s.conta().get("fallito") == 1


def test_timer_idempotenti_e_ricorrenti(scaffold):
    s = scaffold.store.Store()
    ora = time.time()
    s.aggiungi_timer("u1", "ricontrolla", ora - 1)
    s.aggiungi_timer("u1", "ogni ora", ora - 1, ogni_s=3600)
    assert s.scatta_timer(ora) == 2
    assert s.scatta_timer(ora) == 0                       # stesso istante: nessun doppione
    attivi = s.timer_attivi("u1")
    assert len(attivi) == 1 and attivi[0]["scade"] > ora  # il ricorrente passa alla prossima ora
    assert sorted(e.tipo for e in s.prossimo_gruppo()) == ["promemoria", "promemoria"]


def test_approvazione_usata_una_volta(scaffold):
    s = scaffold.store.Store()
    aid = s.proponi("u1", "shell", {"command": CMD, "reason": "a"})
    assert s.proponi("u1", "shell", {"command": CMD, "reason": "b"}) == aid        # stessa azione
    assert s.usa_approvazione("u1", "shell", {"command": CMD}) is None             # non ancora decisa
    assert s.decidi(aid, True, "u1")["stato"] == "approvata"
    assert s.decidi(aid, True, "u1") is None                                       # doppio clic
    assert s.usa_approvazione("u2", "shell", {"command": CMD}) is None             # non e' di u2
    assert s.usa_approvazione("u1", "shell", {"command": CMD})["stato"] == "approvata"
    assert s.usa_approvazione("u1", "shell", {"command": CMD}) is None             # una volta sola
    assert [e.tipo for e in s.prossimo_gruppo()] == ["approvazione"]               # la risposta e' un evento


def test_turno_di_un_solo_worker(scaffold):
    s = scaffold.store.Store()
    assert s.prendi_turno("w1", 60) and not s.prendi_turno("w2", 60)
    assert s.prendi_turno("w1", 60)                       # rinnovo
    s.lascia_turno("w1")
    assert s.prendi_turno("w2", 60)


# ---------------------------------------------------------------------------
# worker + AgentOS 2.6.4 + modello finto: il ciclo completo
# ---------------------------------------------------------------------------
def _modello(log: list):
    from agno.models.base import Model
    from agno.models.response import ModelResponse

    def chiama(nome, args):
        return [ModelResponse(role="assistant", tool_calls=[{
            "id": f"t{len(log)}", "type": "function", "function": {"name": nome, "arguments": json.dumps(args)}}])]

    @dataclass
    class Finto(Model):
        id: str = "finto"
        name: str = "Finto"
        provider: str = "Finto"

        def _passo(self, messages):
            sistema = next((str(m.content) for m in messages if m.role == "system"), "")
            utente = next((str(m.content) for m in reversed(messages) if m.role == "user"), "")
            esiti = [m for m in messages if m.role == "tool"]
            log.append({"utente": utente, "sistema": sistema})
            if esiti:
                return [ModelResponse(role="assistant", content="esito: " + str(esiti[-1].content)[:300])]
            if "Promemoria" in utente:
                return [ModelResponse(role="assistant", content="[nessun messaggio]")]
            if "ricordami" in utente:
                return chiama("ricordami", {"nota": "ricontrolla il deploy", "tra_minuti": 60})
            if "deploy" in utente or "APPROVATO" in utente:
                return chiama("run_shell", {"command": CMD, "reason": "deploy"})
            if "annota" in utente:
                return chiama("memoria_scrivi", {"file": "note", "testo": "preferisce risposte brevi"})
            if "memoria?" in utente:
                return [ModelResponse(role="assistant",
                                      content="memoria: " + ("si" if "preferisce risposte brevi" in sistema else "no"))]
            return [ModelResponse(role="assistant", content="ricevuto")]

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


class CanaleFinto:
    def __init__(self):
        self.esiti, self.approvazioni = [], []

    def inizio(self, rispondi_a, visibile):
        canale = self

        class M:
            def passi(self, av):
                pass

            def fine(self, testo):
                canale.esiti.append(("fine", testo, visibile))

            def silenzio(self):
                canale.esiti.append(("silenzio", "", visibile))

            def errore(self, testo):
                canale.esiti.append(("errore", testo, visibile))
        return M()

    def chiedi_approvazione(self, rispondi_a, a):
        self.approvazioni.append(a)


@pytest.fixture()
def ciclo(scaffold):
    import httpx
    from agno.os import AgentOS
    from agno.team import Team
    log: list = []
    team = Team(id=TEAM, name="Squadra Test", members=[], model=_modello(log),
                instructions=scaffold.memoria.istruzioni_con_memoria("Sei un agente di prova."),
                tools=[scaffold.shell.run_shell, *scaffold.timers.TIMER_TOOLS, *scaffold.memoria.MEMORIA_TOOLS],
                tool_hooks=[scaffold.utente.con_utente])
    app = AgentOS(teams=[team]).get_app()
    store = scaffold.store.Store()
    canale = CanaleFinto()
    w = scaffold.worker.Worker(store, {"finto": canale}, team_id=TEAM, base_url="http://agentos",
                               transport=httpx.ASGITransport(app=app))

    def giro():
        return asyncio.run(w.un_giro())

    def scrivi(utente, testo, n):
        return store.aggiungi_evento(utente, "messaggio", testo, "finto", str(n), rispondi_a={"canale": "finto"})
    return types_ns(store=store, canale=canale, giro=giro, scrivi=scrivi, log=log, s=scaffold)


def test_messaggi_di_seguito_una_sola_risposta(ciclo):
    ciclo.scrivi("u1", "ciao", 1)
    ciclo.scrivi("u1", "ci sei?", 2)
    assert ciclo.giro() and not ciclo.giro()
    assert len(ciclo.canale.esiti) == 1 and ciclo.canale.esiti[0][:2] == ("fine", "ricevuto")
    assert "Sono arrivati 2" in ciclo.log[0]["utente"]


def test_promemoria_dell_agente_per_l_utente_della_run(ciclo):
    ciclo.scrivi("u1", "ricordami di ricontrollare", 1)
    ciclo.giro()
    timer = ciclo.store.timer_attivi("u1")
    assert [t["nota"] for t in timer] == ["ricontrolla il deploy"]   # l'utente arriva al tool da run_context
    with ciclo.store._con() as c:                                     # passa un'ora
        c.execute("update timer set scade=? where id=?", (time.time() - 1, timer[0]["id"]))
    ciclo.giro()                                                      # il worker lo fa scattare
    assert len(ciclo.canale.esiti) == 2                               # sul canale della chat, non nel log
    assert ciclo.canale.esiti[-1][0] == "silenzio"                    # niente da dire: nessun messaggio
    assert ciclo.canale.esiti[-1][2] is False                         # e nessun messaggio di stato


def test_approvazione_in_chat_riprende_la_run(ciclo):
    ciclo.scrivi("u1", "fai il deploy", 1)
    ciclo.giro()
    assert len(ciclo.canale.approvazioni) == 1, ciclo.canale.esiti   # chiesta all'utente a fine run
    a = ciclo.canale.approvazioni[0]
    assert a["tool"] == "shell" and a["dettaglio"]["command"] == CMD
    ciclo.store.decidi(a["id"], True, "u1", rispondi_a={"canale": "finto"})
    ciclo.giro()                                                     # la risposta torna come evento
    assert ciclo.canale.esiti[-1][0] == "fine" and "42" in ciclo.canale.esiti[-1][1], ciclo.canale.esiti
    ciclo.scrivi("u1", "rifai il deploy", 2)                         # l'approvazione valeva una volta
    ciclo.giro()
    assert len(ciclo.canale.approvazioni) == 2


def test_memoria_scritta_e_caricata_nella_run_dopo(ciclo):
    ciclo.scrivi("u1", "annota che preferisco risposte brevi", 1)
    ciclo.giro()
    note = ciclo.s.memoria.cartella("u1") / "note.md"
    assert note.read_text(encoding="utf-8").strip() == "preferisce risposte brevi"
    ciclo.scrivi("u1", "memoria?", 2)
    ciclo.giro()
    assert ciclo.canale.esiti[-1][1] == "memoria: si"                 # nel prompt di sistema della run
    assert "preferisce risposte brevi" not in ciclo.log[-1]["utente"] # non nel messaggio
    revisione = [t for t in ciclo.store.timer_attivi("u1") if t["nome"] == "revisione-memoria"]
    assert len(revisione) == 1                                        # revisione periodica fissata
    ciclo.scrivi("u2", "memoria?", 3)
    ciclo.giro()
    assert ciclo.canale.esiti[-1][1] == "memoria: no"                 # la memoria e' per utente


def test_agentos_giu_l_evento_torna_in_coda(scaffold):
    import httpx
    store = scaffold.store.Store()
    canale = CanaleFinto()

    def rifiuta(request):
        raise httpx.ConnectError("giu'")
    w = scaffold.worker.Worker(store, {"finto": canale}, team_id=TEAM, base_url="http://agentos",
                               transport=httpx.MockTransport(rifiuta))
    store.aggiungi_evento("u1", "messaggio", "ciao", "finto", "1", rispondi_a={"canale": "finto"})
    asyncio.run(w.un_giro())
    assert store.conta() == {"in_attesa": 1} and canale.esiti == []  # riprova, l'utente non vede errori


def test_eventi_sse_reali_e_passi(scaffold):
    """Lo stream vero di AgentOS passato all'Avanzamento: un passo per il tool, chiuso con ✓."""
    av = scaffold.client.Avanzamento()
    tool = {"tool_call_id": "x", "tool_name": "shell", "tool_args": {"cmd": "pytest"}}
    av.evento("ToolCallStarted", {"agent_name": "coder", "tool": tool})
    av.evento("ToolCallCompleted", {"agent_name": "coder", "tool": {**tool, "tool_call_error": True}})
    av.evento("TeamToolCallStarted", {"tool": {"tool_call_id": "d", "tool_name": "delegate_task_to_member",
                                                "tool_args": {"member_id": "coder", "task": "..."}}})
    assert av.passi == ["✗ [coder] shell pytest", "⏳ affidato a coder"]
    righe = ["event: TeamRunContent", 'data: {"content": "a"}', "", "event: TeamRunCompleted",
             'data: {"content": "ab"}', ""]
    for nome, dati in scaffold.client.eventi_sse(righe):
        av.evento(nome, dati)
    assert av.risposta() == "ab"


def test_telegram_polling_si_importa(scaffold, monkeypatch, tmp_path):
    """Il bot renderizzato si importa (telebot finto): coda, worker e canale collegati."""
    import types
    import jinja2
    fake = types.ModuleType("telebot")
    tipi = types.ModuleType("telebot.types")

    class TeleBot:
        def __init__(self, token):
            pass

        def message_handler(self, **kw):
            return lambda f: f

        def callback_query_handler(self, **kw):
            return lambda f: f

    fake.TeleBot = TeleBot
    tipi.InlineKeyboardButton = tipi.InlineKeyboardMarkup = object
    fake.types = tipi
    monkeypatch.setitem(sys.modules, "telebot", fake)
    monkeypatch.setitem(sys.modules, "telebot.types", tipi)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "finto")
    dest = tmp_path / "agent" / "interfaces"
    dest.mkdir(parents=True)
    (dest / "__init__.py").write_text("", encoding="utf-8")
    src = (AGNO_T / "telegram_polling.py.template").read_text(encoding="utf-8")
    (dest / "telegram_polling.py").write_text(jinja2.Environment().from_string(src).render(**CONTESTO),
                                              encoding="utf-8")
    tp = importlib.import_module("agent.interfaces.telegram_polling")
    assert tp.TEAM_ID == TEAM and tp.utente_di(5) == "telegram:5"
