"""Banco di prova: serve la cartella del pacchetto e mette fra la pagina e il tutor un ponte come quello della piattaforma.
Uso: banco_server.py <cartella del pacchetto> <porta> <file degli eventi>"""
import sys, json, re, time
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial

RADICE, PORTA, EVENTI = Path(sys.argv[1]).resolve(), int(sys.argv[2]), Path(sys.argv[3])
RISPOSTE = EVENTI.with_name(EVENTI.stem + ".risposte.jsonl")   # le risposte del tutor, una riga ciascuna (rispondi.py)
PONTE = (Path(__file__).parent / "ponte.js").read_text(encoding="utf-8")
GIRO = Path(__file__).parent / "giro.js"   # il giro automatico: entra nella pagina solo con /banco.html?giro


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
            giro = "<script>" + GIRO.read_text(encoding="utf-8") + "</script>" if "giro" in self.path.partition("?")[2] else ""
            pagina = pagina.replace("</head>", '<script>' + PONTE + "</script>" + giro + "</head>", 1)
            corpo = pagina.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)
            return
        if self.headers.get("Range"):
            return self.un_pezzo()
        super().do_GET()

    def un_pezzo(self):
        """Un pezzo di file («Range»): serve al browser per saltare a un punto di un video o di un audio."""
        f = Path(self.translate_path(self.path))
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers["Range"].strip())
        if not f.is_file() or not m or not (m.group(1) or m.group(2)):
            return super().do_GET()
        peso = f.stat().st_size
        da = int(m.group(1)) if m.group(1) else max(0, peso - int(m.group(2)))
        a = min(int(m.group(2)), peso - 1) if m.group(1) and m.group(2) else peso - 1
        if da > a:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{peso}")
            self.end_headers()
            return
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(str(f)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {da}-{a}/{peso}")
        self.send_header("Content-Length", str(a - da + 1))
        self.end_headers()
        with f.open("rb") as file:
            file.seek(da)
            resto = a - da + 1
            while resto > 0:
                pezzo = file.read(min(resto, 256 * 1024))
                if not pezzo:
                    break
                try:
                    self.wfile.write(pezzo)
                except (BrokenPipeError, ConnectionError):
                    return
                resto -= len(pezzo)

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
