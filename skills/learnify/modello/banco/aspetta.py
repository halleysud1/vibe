"""Aspetta che il discente faccia qualcosa: stampa gli eventi dopo il numero dato ed esce. Uso: aspetta.py <file> <quanti già letti>"""
import sys, time
from pathlib import Path
f, visti = Path(sys.argv[1]), int(sys.argv[2])
while True:
    righe = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    if len(righe) > visti:
        time.sleep(0.4)   # una raffica (per esempio messaggio + dati) arriva insieme
        righe = f.read_text(encoding="utf-8").splitlines()
        print("TOTALE", len(righe))
        for r in righe[visti:]:
            print(r)
        break
    time.sleep(0.2)
