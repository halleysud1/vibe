"""Banco di prova: serve la cartella del pacchetto e mette fra la pagina e il tutor un ponte come quello della piattaforma.
Uso: banco_server.py <cartella del pacchetto> <porta> <file degli eventi>"""
import sys, json, time
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial

RADICE, PORTA, EVENTI = Path(sys.argv[1]).resolve(), int(sys.argv[2]), Path(sys.argv[3])
RISPOSTE = EVENTI.with_name(EVENTI.stem + ".risposte.jsonl")   # le risposte del tutor, una riga ciascuna (rispondi.py)
PONTE = (Path(__file__).parent / "ponte.js").read_text(encoding="utf-8")


class Banco(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.split("?")[0] == "/__risposte":
            corpo = RISPOSTE.read_bytes() if RISPOSTE.exists() else b""
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)
            return
        if self.path.split("?")[0] == "/banco.html":
            pagina = (RADICE / "risorse" / "aula.html").read_text(encoding="utf-8")
            pagina = pagina.replace("</head>", '<script>' + PONTE + "</script></head>", 1)
            corpo = pagina.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)
            return
        super().do_GET()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            ev = json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            ev = {"tipo": "illeggibile"}
        ev["ora"] = time.strftime("%H:%M:%S")
        with EVENTI.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        self.send_response(204)
        self.end_headers()


ThreadingHTTPServer(("127.0.0.1", PORTA), partial(Banco, directory=str(RADICE))).serve_forever()
