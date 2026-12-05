"""Inventario della cartella dei contenuti che il docente fornisce.

Elenca ogni file con il suo tipo, il suo peso e una misura (parole, slide,
pagine, durata), e segnala cio' che va chiarito con il docente prima di
cominciare. Non modifica niente. Solo libreria standard, Python >= 3.9.

Uso:
    python inventario.py <cartella dei contenuti> [--json <file di uscita>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
import zipfile
from pathlib import Path

TIPI = {
    "testo": {".md", ".txt", ".rtf", ".html", ".htm"},
    "documento": {".pdf", ".docx", ".odt", ".doc"},
    "presentazione": {".pptx", ".odp", ".ppt", ".key"},
    "video": {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"},
    "audio": {".mp3", ".wav", ".m4a", ".ogg", ".flac"},
    "immagine": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"},
    "dati": {".json", ".csv", ".xlsx", ".xls", ".ods", ".yaml", ".yml", ".xml"},
    "sottotitoli": {".srt", ".vtt"},
}
# Formati che gli strumenti di lettura di solito non aprono: vanno convertiti.
DA_CONVERTIRE = {".doc", ".ppt", ".key", ".xls", ".rtf"}
SALTA_CARTELLE = {".git", "__pycache__", "node_modules", ".claude", ".venv"}
SALTA_FILE = {"thumbs.db", ".ds_store", "desktop.ini"}
# Parole che, nel nome di un file, fanno pensare a domande gia' pronte.
SPIE_DOMANDE = ("domand", "quiz", "test", "verific", "question", "esercizi")
LIMITE_IMPRONTA = 300 * 1024 * 1024  # oltre questo peso non si cercano i doppioni


def tipo_di(p: Path) -> str:
    est = p.suffix.lower()
    for nome, estensioni in TIPI.items():
        if est in estensioni:
            return nome
    return "altro"


def peso_leggibile(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def conta_parole(testo: str) -> int:
    return len(testo.split())


def parole_da_xml(dati: bytes) -> int:
    testo = re.sub(r"<[^>]+>", " ", dati.decode("utf-8", errors="ignore"))
    return conta_parole(testo)


def misura_docx(p: Path) -> str:
    with zipfile.ZipFile(p) as z:
        return f"{parole_da_xml(z.read('word/document.xml'))} parole"


def misura_pptx(p: Path) -> str:
    with zipfile.ZipFile(p) as z:
        slide = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        parole = sum(parole_da_xml(z.read(n)) for n in slide)
    return f"{len(slide)} slide, {parole} parole"


def misura_pdf(p: Path) -> str:
    dati = p.read_bytes()
    pagine = len(re.findall(rb"/Type\s*/Page(?![s\w])", dati))
    return f"circa {pagine} pagine" if pagine else "pagine non contate"


def durata_mp4(p: Path) -> float | None:
    """Percorre i blocchi del file fino a 'moov' e legge la durata da 'mvhd'.

    Non cerca la parola 'mvhd' in tutto il file: dentro i dati del video la
    stessa sequenza di byte puo' comparire per caso. None se non la trova.
    """
    fine = p.stat().st_size
    with p.open("rb") as f:
        pos = 0
        while pos + 8 <= fine:
            f.seek(pos)
            lung, nome = struct.unpack(">I4s", f.read(8))
            testa = 8
            if lung == 1:
                lung = struct.unpack(">Q", f.read(8))[0]
                testa = 16
            elif lung == 0:
                lung = fine - pos
            if lung < testa:
                return None
            if nome == b"moov":
                dentro = f.read(min(lung - testa, 1024 * 1024))
                i = dentro.find(b"mvhd")
                if i < 0 or len(dentro) < i + 36:
                    return None
                if dentro[i + 4] == 1:
                    scala, durata = struct.unpack(">IQ", dentro[i + 24:i + 36])
                else:
                    scala, durata = struct.unpack(">II", dentro[i + 16:i + 24])
                return durata / scala if scala else None
            pos += lung
    return None


def durata_leggibile(secondi: float) -> str:
    minuti, resto = divmod(int(round(secondi)), 60)
    return f"{minuti} min {resto:02d} s" if minuti else f"{resto} s"


def impronta(p: Path) -> str:
    h = hashlib.sha1()
    with p.open("rb") as f:
        for pezzo in iter(lambda: f.read(1024 * 1024), b""):
            h.update(pezzo)
    return h.hexdigest()


def esamina(radice: Path) -> dict:
    voci, avvisi = [], []
    per_impronta: dict[str, str] = {}
    file = sorted(
        p for p in radice.rglob("*")
        if p.is_file()
        and not (set(p.relative_to(radice).parts[:-1]) & SALTA_CARTELLE)
        and p.name.lower() not in SALTA_FILE
        and not p.name.startswith("~$")
    )
    nomi_testi = {p.with_suffix("") for p in file if tipo_di(p) in ("testo", "sottotitoli")}

    for p in file:
        rel = p.relative_to(radice).as_posix()
        tipo, est, peso = tipo_di(p), p.suffix.lower(), p.stat().st_size
        voce = {"file": rel, "tipo": tipo, "byte": peso, "misura": "", "note": []}

        if peso == 0:
            voce["note"].append("vuoto")
            avvisi.append(f"{rel}: il file e' vuoto")
        try:
            if tipo in ("testo", "sottotitoli") or est in (".json", ".csv", ".yaml", ".yml"):
                testo = p.read_text(encoding="utf-8", errors="ignore")
                voce["misura"] = f"{conta_parole(testo)} parole"
            elif est == ".docx":
                voce["misura"] = misura_docx(p)
            elif est == ".pptx":
                voce["misura"] = misura_pptx(p)
            elif est == ".pdf":
                voce["misura"] = misura_pdf(p)
            elif est in (".mp4", ".mov", ".m4v", ".m4a"):
                secondi = durata_mp4(p)
                voce["secondi"] = secondi
                voce["misura"] = durata_leggibile(secondi) if secondi else "durata non letta"
        except Exception as e:  # un file rovinato non deve fermare l'inventario
            voce["note"].append("non si legge")
            avvisi.append(f"{rel}: non si legge ({type(e).__name__})")

        if est in DA_CONVERTIRE:
            voce["note"].append("formato da convertire")
            avvisi.append(f"{rel}: formato {est}, va convertito o esportato dal docente")
        if tipo == "altro":
            voce["note"].append("tipo non riconosciuto")
        if tipo in ("video", "audio"):
            # la trascrizione puo' avere lo stesso nome del file, oppure la parola «trascri» nel nome
            vicine = [q.name for q in file if q.parent == p.parent and tipo_di(q) in ("testo", "sottotitoli")
                      and ("trascri" in q.name.lower() or "transcri" in q.name.lower())]
            if p.with_suffix("") in nomi_testi:
                voce["note"].append("ha un testo con lo stesso nome")
            elif vicine:
                voce["note"].append("forse trascritto in: " + ", ".join(vicine))
                avvisi.append(f"{rel}: nessun testo con lo stesso nome, ma accanto c'e' {', '.join(vicine)}: "
                              "chiedere al docente se e' la sua trascrizione, e chi l'ha fatta")
            else:
                voce["note"].append("senza trascrizione")
                avvisi.append(f"{rel}: nessuna trascrizione con lo stesso nome")
        if 0 < peso <= LIMITE_IMPRONTA:
            h = impronta(p)
            if h in per_impronta:
                voce["note"].append(f"uguale a {per_impronta[h]}")
                avvisi.append(f"{rel}: e' una copia di {per_impronta[h]}")
            else:
                per_impronta[h] = rel
        voci.append(voce)

    totali: dict[str, int] = {}
    for v in voci:
        totali[v["tipo"]] = totali.get(v["tipo"], 0) + 1
    if not any(s in v["file"].lower() for v in voci for s in SPIE_DOMANDE):
        avvisi.append("nessun file, dal nome, sembra contenere domande gia' pronte")
    cartelle = sorted({Path(v["file"]).parts[0] for v in voci if "/" in v["file"]})
    return {"cartella": str(radice), "file": voci, "totali": totali,
            "sottocartelle": cartelle, "avvisi": avvisi}


def stampa(r: dict) -> None:
    print(f"# Inventario di {r['cartella']}\n")
    print("Totali: " + ", ".join(f"{n} {t}" for t, n in sorted(r["totali"].items())) + ".")
    if r["sottocartelle"]:
        print("Sottocartelle: " + ", ".join(r["sottocartelle"]) + ".")
    print("\n| File | Tipo | Peso | Misura | Note |")
    print("|---|---|---|---|---|")
    for v in r["file"]:
        print(f"| {v['file']} | {v['tipo']} | {peso_leggibile(v['byte'])} | "
              f"{v['misura']} | {'; '.join(v['note'])} |")
    print("\n## Da chiarire con il docente\n")
    if not r["avvisi"]:
        print("- niente da segnalare")
        return
    # Gli avvisi dello stesso genere si raggruppano: dodici righe uguali non si leggono.
    gruppi: dict[str, list[str]] = {}
    for a in r["avvisi"]:
        nome, sep, motivo = a.partition(": ")
        gruppi.setdefault(motivo if sep else a, []).append(nome if sep else "")
    for motivo, nomi in gruppi.items():
        if nomi == [""]:
            print(f"- {motivo}")
        elif len(nomi) <= 3:
            for n in nomi:
                print(f"- {n}: {motivo}")
        else:
            print(f"- {len(nomi)} file ({', '.join(nomi[:3])}, ...): {motivo}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Inventario della cartella dei contenuti del docente.")
    ap.add_argument("cartella")
    ap.add_argument("--json", dest="uscita", help="scrive anche l'inventario in questo file JSON")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    radice = Path(a.cartella).expanduser().resolve()
    if not radice.is_dir():
        print(f"La cartella non esiste: {radice}", file=sys.stderr)
        return 2
    r = esamina(radice)
    if not r["file"]:
        print(f"La cartella e' vuota: {radice}", file=sys.stderr)
        return 1
    stampa(r)
    if a.uscita:
        Path(a.uscita).write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
