"""Copia al repo las calificaciones oficiales de las agencias (corre en local, no en la Action).

Fuente: `tir_mercado.calificaciones(todas=True)` de ~/myenv/src, que lee
~/Documents/CEREBRO/data/reference/calificaciones-agencias-AAAA-MM.csv (S&P, Moody's y Fitch, emisor por emisor).
Salida: data/reference/calificaciones.csv, que `exportar_mercado.py` cruza con cada ON por ticker y, si no, por emisor.

Convención (la misma del desk de crédito):
- `internacional`: la mínima de las NOTAS (lo que tiene el bonista). `emisor_int`: la del emisor, solo si difiere.
- `local`: escala nacional (FIX, o Moody's Local si FIX no califica), aparte y nunca mezclada con la internacional.
- Sin internacional y local AA o mejor: la del soberano (B-), con `origen` que lo dice.
- `aviso`: de prensa, solo de Balanz o sin acción de la agencia en 2026.
Correr de nuevo cada vez que cambie el archivo de agencias del cerebro.
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path.home() / "myenv/src"))
import tir_mercado as T  # noqa: E402

SALIDA = Path(__file__).resolve().parent.parent / "data/reference/calificaciones.csv"


def limpio(v):
    return "" if v is None or v != v else " ".join(str(v).replace("\xa0", " ").split())


def main():
    c = T.calificaciones(todas=True)
    filas = []
    for cod, r in c.iterrows():
        intl, em = limpio(r.calificacion_minima), limpio(r.minima_emisor)
        filas.append({"emisor": limpio(r.nombre), "codigo": limpio(cod), "tickers": limpio(r.tickers),
                      "internacional": intl, "emisor_int": em if em and em != intl and r.origen == "agencias" else "",
                      "local": limpio(r.calificacion_local), "origen": limpio(r.origen), "aviso": limpio(r.aviso)})
    with SALIDA.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    print(f"{SALIDA.name}: {len(filas)} emisores, {sum(1 for x in filas if x['internacional'])} con internacional")


if __name__ == "__main__":
    main()
