"""token-audit — registro delle correzioni applicate a un agente, e giudizio del loro effetto.

Un file per agente, `~/.claude/token-audit/correzioni/<agente>.json`: un elenco di voci, una per correzione.
Lo scrive solo questo script (mai il revisore). `controllo_agente.py` lo legge a ogni controllo, misura la
metrica di ogni correzione attiva sulle sole sessioni cominciate dopo `attiva_dal` e ne registra l'esito.
Solo libreria standard. Procedura d'uso: SKILL.md della skill, § Correzione di un agente.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

BASE = Path.home() / ".claude" / "token-audit"
STATI = ("approvata", "applicata", "attiva", "confermata", "parziale", "inefficace", "peggiorata",
         "annullata", "rifiutata")
DA_VERIFICARE = ("attiva", "parziale")        # gli stati che il controllo misura ancora
NON_RIPROPORRE = ("approvata", "applicata", "attiva", "confermata", "parziale", "rifiutata")
VERSI = ("giu", "su")                         # la metrica migliora scendendo o salendo


def percorso(base: Path, agente: str) -> Path:
    return base / "correzioni" / f"{agente}.json"


def carica(base: Path, agente: str) -> list[dict]:
    f = percorso(base, agente)
    if not f.is_file():
        return []
    try:
        dati = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        sys.exit(f"Registro delle correzioni illeggibile: {f} ({e})")
    return dati if isinstance(dati, list) else []


def salva(base: Path, agente: str, voci: list[dict]) -> Path:
    f = percorso(base, agente)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(voci, ensure_ascii=False, indent=1), encoding="utf-8")
    return f


def trova(voci: list[dict], cid: str) -> dict:
    for v in voci:
        if v["id"] == cid:
            return v
    sys.exit(f"Correzione sconosciuta: {cid} (in registro: {', '.join(v['id'] for v in voci) or 'nessuna'})")


def nuovo_id(voci: list[dict], giorno: str) -> str:
    n = 1 + sum(1 for v in voci if v["id"].startswith(giorno + "-"))
    return f"{giorno}-{n}"


def adesso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def aggiungi(base: Path, agente: str, titolo: str, stato: str = "approvata", origine: str = "",
             regole: list[str] | None = None, ricetta: str = "su_misura", metrica: str | None = None,
             prima: float | None = None, atteso: float | None = None, verso: str = "giu",
             risparmio_usd: float | None = None, costo_per_prompt_prima: float | None = None,
             motivo: str = "", commit: str = "", ramo: str = "", file: list[str] | None = None,
             attiva_dal: str | None = None, giorno: str | None = None) -> dict:
    if stato not in STATI:
        sys.exit(f"Stato sconosciuto: {stato} (ammessi: {', '.join(STATI)})")
    if verso not in VERSI:
        sys.exit(f"Verso sconosciuto: {verso} (ammessi: giu, su)")
    voci = carica(base, agente)
    v = {"id": nuovo_id(voci, giorno or adesso()[:10]), "titolo": titolo, "stato": stato, "origine": origine,
         "regole": regole or [], "ricetta": ricetta, "commit": commit, "ramo": ramo, "file": file or [],
         "previsto": {"metrica": metrica, "prima": prima, "atteso": atteso, "verso": verso,
                      "risparmio_usd_periodo": risparmio_usd, "costo_per_prompt_prima": costo_per_prompt_prima},
         "attiva_dal": attiva_dal, "verifiche": [], "motivo": motivo, "registrata": adesso()}
    voci.append(v)
    salva(base, agente, voci)
    return v


def aggiorna(base: Path, agente: str, cid: str, **campi) -> dict:
    voci = carica(base, agente)
    v = trova(voci, cid)
    if "stato" in campi and campi["stato"] not in STATI:
        sys.exit(f"Stato sconosciuto: {campi['stato']} (ammessi: {', '.join(STATI)})")
    for k, x in campi.items():
        if x is not None:
            v[k] = x
    if v["stato"] == "attiva" and not v.get("attiva_dal"):
        v["attiva_dal"] = adesso()
    salva(base, agente, voci)
    return v


# ---------------------------------------------------------------------------
# Giudizio dell'effetto
# ---------------------------------------------------------------------------
def valuta(voce: dict, metriche: dict, prompt_dopo: int, soglie: dict, soglie_controllo: dict) -> dict:
    """L'esito di una correzione attiva, dai numeri delle sole sessioni cominciate dopo `attiva_dal`."""
    p = voce.get("previsto") or {}
    nome, prima, atteso = p.get("metrica"), p.get("prima"), p.get("atteso")
    out = {"prompt_dopo": prompt_dopo, "metrica": nome, "prima": prima, "atteso": atteso}
    if prompt_dopo < soglie.get("prompt_minimi", 5):
        return {**out, "esito": "dati_insufficienti",
                "nota": f"{prompt_dopo} prompt dopo la correzione: troppo pochi per giudicare"}
    misurato = metriche.get(nome) if nome else None
    if nome is None or prima is None or misurato is None:
        return {**out, "esito": "non_misurabile", "nota": "manca la metrica, il valore di prima o il valore di adesso"}
    out["misurato"] = misurato
    su = p.get("verso") == "su"
    ottenuto = (misurato - prima) if su else (prima - misurato)       # > 0: e' migliorata
    if atteso is None:
        atteso_eff = None
        frazione = None
    else:
        atteso_eff = (atteso - prima) if su else (prima - atteso)
        frazione = round(ottenuto / atteso_eff, 3) if atteso_eff > 0 else None
    out["frazione_dell_atteso"] = frazione
    # peggioramento generale: costo per prompt rispetto a prima della correzione
    cpp_prima, cpp = p.get("costo_per_prompt_prima"), metriche.get("costo_per_prompt_usd")
    if cpp_prima and cpp is not None:
        var = (cpp - cpp_prima) / cpp_prima
        out["costo_per_prompt"] = {"prima": cpp_prima, "ora": cpp, "variazione": round(var, 4)}
        if var > soglie_controllo.get("aumento_costo_per_prompt", 0.25):
            return {**out, "esito": "peggiorata", "nota": f"costo per prompt +{var:.0%} dopo la correzione"}
    riferimento = abs(atteso_eff) if atteso_eff else abs(prima) or 1.0
    if ottenuto < -soglie.get("frazione_parziale", 0.1) * riferimento:
        return {**out, "esito": "peggiorata", "nota": "la metrica e' andata nel verso sbagliato"}
    if frazione is None:
        esito = "confermata" if ottenuto > 0 else "inefficace"
    elif frazione >= soglie.get("frazione_confermata", 0.5):
        esito = "confermata"
    elif frazione >= soglie.get("frazione_parziale", 0.1):
        esito = "parziale"
    else:
        esito = "inefficace"
    return {**out, "esito": esito}


def registra_verifica(base: Path, agente: str, cid: str, verifica: dict, giorno: str) -> dict:
    """Aggiunge la verifica del giorno (sostituisce quella dello stesso giorno) e aggiorna lo stato."""
    voci = carica(base, agente)
    v = trova(voci, cid)
    v["verifiche"] = [x for x in v.get("verifiche") or [] if x.get("data") != giorno] + [{"data": giorno, **verifica}]
    if verifica["esito"] in ("confermata", "parziale", "inefficace", "peggiorata"):
        v["stato"] = verifica["esito"]
    salva(base, agente, voci)
    return v


def per_il_revisore(voci: list[dict]) -> list[dict]:
    """Le voci del registro in forma compatta, per il riepilogo dato al revisore."""
    out = []
    for v in voci:
        ult = (v.get("verifiche") or [None])[-1]
        out.append({"id": v["id"], "titolo": v["titolo"], "stato": v["stato"], "regole": v.get("regole") or [],
                    "file": v.get("file") or [], "commit": v.get("commit") or "", "attiva_dal": v.get("attiva_dal"),
                    "previsto": v.get("previsto"), "ultima_verifica": ult, "motivo": v.get("motivo") or "",
                    "da_non_riproporre": v["stato"] in NON_RIPROPORRE})
    return out


# ---------------------------------------------------------------------------
# Riga di comando
# ---------------------------------------------------------------------------
def riga(v: dict) -> str:
    p = v.get("previsto") or {}
    ult = (v.get("verifiche") or [None])[-1]
    pezzi = [f"{v['id']} [{v['stato']}] {v['titolo']}"]
    if p.get("metrica"):
        pezzi.append(f"{p['metrica']}: prima {p.get('prima')}, atteso {p.get('atteso')}")
    if ult:
        pezzi.append(f"verifica del {ult['data']}: {ult['esito']}"
                     + (f" (misurato {ult['misurato']})" if "misurato" in ult else ""))
    if v.get("motivo"):
        pezzi.append(f"motivo: {v['motivo']}")
    return " — ".join(pezzi)


def _lista(s: str | None) -> list[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="token-audit: registro delle correzioni di un agente")
    ap.add_argument("--base", default=str(BASE), help="cartella di token-audit")
    sub = ap.add_subparsers(dest="comando", required=True)

    e = sub.add_parser("elenco", help="le correzioni di un agente, o di tutti")
    e.add_argument("--agente")

    a = sub.add_parser("aggiungi", help="una correzione approvata (o rifiutata, con --stato rifiutata)")
    a.add_argument("--agente", required=True)
    a.add_argument("--titolo", required=True)
    a.add_argument("--stato", default="approvata", choices=STATI)
    a.add_argument("--origine", default="", help="report e riga da cui nasce")
    a.add_argument("--regole", help="AUD-..., separate da virgola")
    a.add_argument("--ricetta", default="su_misura")
    a.add_argument("--metrica", help="nome di una metrica del riepilogo (campo «metriche»)")
    a.add_argument("--prima", type=float)
    a.add_argument("--atteso", type=float)
    a.add_argument("--verso", default="giu", choices=VERSI, help="la metrica migliora scendendo (giu) o salendo (su)")
    a.add_argument("--risparmio-usd", type=float, help="risparmio stimato per periodo, dal report")
    a.add_argument("--costo-per-prompt-prima", type=float)
    a.add_argument("--commit", default="")
    a.add_argument("--ramo", default="")
    a.add_argument("--file", help="file toccati, separati da virgola")
    a.add_argument("--attiva-dal", help="data e ora ISO da cui l'agente gira col codice nuovo")
    a.add_argument("--motivo", default="")

    s = sub.add_parser("stato", help="cambia lo stato di una correzione")
    s.add_argument("--agente", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--stato", required=True, choices=STATI)
    s.add_argument("--commit")
    s.add_argument("--ramo")
    s.add_argument("--file")
    s.add_argument("--attiva-dal", help="con --stato attiva: da quando gira il codice nuovo (default: adesso)")
    s.add_argument("--motivo")

    x = ap.parse_args(argv)
    base = Path(x.base)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if x.comando == "elenco":
        nomi = [x.agente] if x.agente else sorted(f.stem for f in (base / "correzioni").glob("*.json"))
        for nome in nomi:
            voci = carica(base, nome)
            print(f"{nome}: {len(voci)} correzioni")
            for v in voci:
                print("  " + riga(v))
        return 0
    if x.comando == "aggiungi":
        v = aggiungi(base, x.agente, x.titolo, stato=x.stato, origine=x.origine, regole=_lista(x.regole),
                     ricetta=x.ricetta, metrica=x.metrica, prima=x.prima, atteso=x.atteso, verso=x.verso,
                     risparmio_usd=x.risparmio_usd, costo_per_prompt_prima=x.costo_per_prompt_prima,
                     motivo=x.motivo, commit=x.commit, ramo=x.ramo, file=_lista(x.file), attiva_dal=x.attiva_dal)
    else:
        v = aggiorna(base, x.agente, x.id, stato=x.stato, commit=x.commit, ramo=x.ramo,
                     file=_lista(x.file) or None, attiva_dal=x.attiva_dal, motivo=x.motivo)
    print(riga(v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
