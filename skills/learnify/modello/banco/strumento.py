"""Chiama uno strumento del pacchetto come fa la piattaforma.
Uso: strumento.py <cartella del pacchetto> <nome dello strumento> <file json di ingresso | ->
La cartella di sessione è «banco-lavoro» nella cartella da cui si lancia (oppure quella della variabile LAVORO):
va svuotata prima di ogni prova, così il registro di una prova non sporca quella dopo."""
import sys, os, subprocess
from pathlib import Path
PACCHETTO = Path(sys.argv[1]).resolve()
LAVORO = Path(os.environ.get("LAVORO") or Path.cwd() / "banco-lavoro")
LAVORO.mkdir(parents=True, exist_ok=True)
ingresso = sys.stdin.buffer.read() if sys.argv[3] == "-" else Path(sys.argv[3]).read_bytes()
env = dict(os.environ, AGENTE_PACCHETTO=str(PACCHETTO), AGENTE_LAVORO=str(LAVORO))
r = subprocess.run(["node", str(PACCHETTO / "strumenti" / (sys.argv[2] + ".mjs"))], input=ingresso, capture_output=True, env=env)
sys.stdout.buffer.write(r.stdout)
sys.stderr.buffer.write(r.stderr)
sys.exit(r.returncode)
