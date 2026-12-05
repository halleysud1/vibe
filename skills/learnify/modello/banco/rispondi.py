"""Manda alla pagina una risposta del tutor, come farebbe la piattaforma.
Uso: rispondi.py <file degli eventi> <file json | ->
Il JSON è un elenco di passi, nell'ordine: [{"dati": {...}}, {"testo": "..."}]."""
import sys, json
from pathlib import Path
eventi = Path(sys.argv[1])
risposte = eventi.with_name(eventi.stem + ".risposte.jsonl")
testo = sys.stdin.buffer.read().decode("utf-8") if sys.argv[2] == "-" else Path(sys.argv[2]).read_text(encoding="utf-8")
passi = json.loads(testo)
assert isinstance(passi, list) and all(isinstance(p, dict) for p in passi), "serve un elenco di passi"
with risposte.open("a", encoding="utf-8") as f:
    f.write(json.dumps(passi, ensure_ascii=False) + "\n")
print("mandata:", len(passi), "passi")
