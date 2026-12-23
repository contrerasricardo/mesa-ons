#!/usr/bin/env python3
"""Datos de mercado para la página: cierre del tablero de BYMA (tablero.bymaeduca.com.ar) a JSON en docs/data/.

Escribe:
  ons.json        ONs hard dollar (segmento «hd»; las de chamomberg que BYMA no trae, con los flujos de chamomberg.com): ley del ISIN, moneda de cobro (chamomberg > ISIN > BYMA), marca de
                  universo chamomberg (lo que distribuye Balanz), cupón, vencimiento, cierre y flujos por 100 de VN original.
  pagos.json      calendario de pagos de esas ONs (fecha, renta, amortización); `corte` queda reservado para la fecha de
                  corte de cupón, que BYMA no publica.
  soberanos.json  soberanos y provinciales en dólares, con sus flujos.
  pesos.json      curva en pesos (LECAP, BONCAP, CER, TAMAR, duales), con sus flujos.
  meta.json       fecha de cierre, liquidación, fuente y conteos.
Flujos: [días desde la liquidación del cierre, capital, renta, ajuste]. Precio de cierre `px`: sucio, en la moneda de los flujos.
Las dollar-linked (pagan en pesos) quedan afuera. Solo BYMA y la lista de chamomberg: corre en GitHub Actions sin la laptop.

Uso: python3 scripts/exportar_mercado.py
"""
import csv
import datetime as dt
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "docs/data"
CHAMO = RAIZ / "data/reference/ons-chamomberg.csv"
MANUALES = RAIZ / "data/reference/flujos-manuales.csv"  # ONs que no están en BYMA ni en chamomberg
LAMINAS = RAIZ / "data/reference/laminas.csv"  # regla de negociación confirmada en el prospecto: manda sobre chamomberg
COBRO = RAIZ / "data/reference/cobro.csv"  # moneda de cobro decidida a mano, manda sobre todo lo demás
CALIF = RAIZ / "data/reference/calificaciones.csv"  # agencias, de scripts/exportar_calificaciones.py (corre en local)
CUPONES = RAIZ / "data/reference/cupones.csv"  # cupón confirmado en el suplemento de precio, cuando BYMA publica otro
URL = "https://tablero.bymaeduca.com.ar/"
CHAMO_WEB = "https://chamomberg.com/"
FICHA_BYMA = "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free/bnown/fichatecnica/especies/general"


def cargar():
    pedido = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(pedido, timeout=90).read().decode("utf-8", "ignore")
    return json.loads(re.search(r'<script id="payload" type="application/json">(.*?)</script>', html, re.S).group(1))


def chamomberg():
    return {r["ticker"]: r for r in csv.DictReader(open(CHAMO))}


def cobro_manual():
    return {r["tk"]: r for r in csv.DictReader(l for l in open(COBRO) if not l.startswith("#"))}


def cobra_en(ticker, isin, byma, chamo):
    # misma regla que CEREBRO/scripts/calculadora_bonos.cobra_en, salvo data/reference/cobro.csv, que manda
    m = cobro_manual().get(ticker)
    if m:
        return m["cobra"], m["fuente"]
    c = chamo.get(ticker, {}).get("paga_chamomberg")
    if c in ("MEP", "CCL"):
        return c, "chamomberg"
    if isin and not isin.startswith("AR"):
        return "CCL", "ISIN"
    return byma, "BYMA"


def flujos_chamomberg():
    """ONs de los datos de chamomberg.com (on-arg-data y on_ny_data): {prefijo del ticker: objeto con `flows` por fecha}.
    Sirve para las ONs que distribuye Balanz y que el tablero de BYMA no trae."""
    principal = urllib.request.urlopen(urllib.request.Request(CHAMO_WEB, headers={"User-Agent": "Mozilla/5.0"}),
                                       timeout=60).read().decode("utf-8", "ignore")
    scripts = re.findall(r'src="/?((?:on-arg-data|on_ny_data)[^"]*\.js[^"]*)"', principal)
    out = {}
    for s in scripts:
        texto = urllib.request.urlopen(urllib.request.Request(CHAMO_WEB + s, headers={"User-Agent": "Mozilla/5.0"}),
                                       timeout=60).read().decode("utf-8", "ignore")
        for m in re.finditer(r'"ticker":\s*"([A-Z0-9]+)"', texto):
            i, prof = texto.rfind("{", 0, m.start()), 0
            for j in range(i, len(texto)):
                prof += (texto[j] == "{") - (texto[j] == "}")
                if prof == 0:
                    break
            try:
                o = json.loads(texto[i:j + 1])
            except ValueError:
                continue
            if o.get("flows"):
                out.setdefault(m.group(1)[:-1], o)
    return out


def denominaciones_byma(tickers):
    """Denominación mínima de la ficha técnica de BYMA (open.bymadata), por ticker; la que no responde queda afuera."""
    def una(tk):
        pedido = urllib.request.Request(FICHA_BYMA, data=json.dumps({"symbol": tk, "Content-Type": "application/json"}).encode(),
                                        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
        try:
            d = json.loads(urllib.request.urlopen(pedido, timeout=30).read()).get("data") or []
            v = d[0].get("denominacionMinima") if d else None
            return tk, float(v) if v else None
        except Exception:
            return tk, None
    out = {}
    for hilos in (8, 2, 1):  # BYMA corta pedidos cuando van muchos juntos: lo que falla se reintenta más despacio
        with ThreadPoolExecutor(hilos) as ex:
            out |= {tk: v for tk, v in ex.map(una, [t for t in tickers if t not in out]) if v}
    return out


def desde_chamomberg(tk, o, fila, liq):
    """ON armada con los flujos de chamomberg (fechas → días desde la liquidación del cierre de BYMA); sin precio de cierre."""
    d0 = dt.date.fromisoformat(liq)
    flujos = [[(dt.date.fromisoformat(f["date"]) - d0).days, f["amortization"], f["interest"], 0.0]
              for f in o["flows"] if dt.date.fromisoformat(f["date"]) > d0]
    return {"tk": tk, "emisor": o.get("company"), "clase": None, "isin": "",
            "ley": "NY" if fila.get("tabla_chamomberg") == "Ley NY" else "ARG",
            "moneda": "USD", "estructura": o.get("type"), "cupon": o.get("coupon"), "frecuencia": o.get("coupons"),
            "vencimiento": o.get("maturity"), "vr": o.get("currentResidual"),
            "cierre": {"px": None, "ytm": None, "dm": None, "adtv_usd": None, "fx": None, "fxr": None},
            "tipo_flujos": "fix", "liq": liq, "flujos": redondear(flujos), "fuente_flujos": "chamomberg"}


def redondear(flujos):
    return [[d, round(c, 6), round(r, 6), round(a, 6)] for d, c, r, a in flujos]


def flujos_cronograma(r, liq):
    """Flujos desde el cronograma de la ficha del tablero (`amo` y `ren`: fecha y monto por 100 de VN original), para los
    bonos que el tablero no calcula (sin entrada en calc.ins): suele pasar con bullets a punto de vencer."""
    if not liq or not (r.get("amo") or r.get("ren")):
        return []
    d0, por = dt.date.fromisoformat(liq), {}
    for clave, pos in (("amo", 0), ("ren", 1)):
        for f, v in r.get(clave) or []:
            dias = (dt.date.fromisoformat(f) - d0).days
            if dias > 0 and v:
                por.setdefault(dias, [0.0, 0.0])[pos] += float(v)
    return redondear([[d, c, x, 0.0] for d, (c, x) in sorted(por.items())])


def instrumento(r, i, liq=None):
    """Campos comunes a todos los bonos. Sin cálculo del tablero, flujos del cronograma de la ficha."""
    if not i and (fl := flujos_cronograma(r, liq)):
        o = instrumento(r, None)
        ytm, dm = tir_duration(fl, o["cierre"]["px"])
        o["cierre"] |= {"ytm": ytm, "dm": dm}
        return o | {"tipo_flujos": "fix", "liq": liq, "flujos": fl, "flujos_de": "cronograma"}
    return {
        "tk": r["tk"], "emisor": r["em"], "clase": r["de"], "isin": r.get("isin") or "",
        "ley": "ARG" if (r.get("isin") or "AR").startswith("AR") else "NY",
        "moneda": r["me"], "estructura": r["est"], "cupon": r.get("cup"), "frecuencia": r.get("fc"),
        "vencimiento": r["fv"], "vr": r.get("vr"),
        "cierre": {"px": i["px"] if i else r.get("px"), "ytm": r.get("ytm"), "dm": r.get("dm"),
                   "adtv_usd": r.get("adtvu"), "fx": r.get("fx"), "fxr": r.get("fxr")},
        "tipo_flujos": i["k"] if i else None,
        "liq": i["liq"] if i else None,
        "flujos": redondear(i["f"]) if i else [],
    }


def tir_duration(flujos, px):
    """TIR efectiva anual (%) y duration modificada con flujos [días, capital, renta, ajuste] y precio sucio; misma convención
    que docs/js/calc.js. Bisección: sin solución, (None, None)."""
    vp = lambda y: sum((c + r + a) / (1 + y) ** (d / 365) for d, c, r, a in flujos)
    lo, hi = -0.9, 10.0
    if not px or not flujos or (vp(lo) - px) * (vp(hi) - px) > 0:
        return None, None
    for _ in range(200):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if vp(m) > px else (lo, m)
    y = (lo + hi) / 2
    mac = sum(d / 365 * (c + r + a) / (1 + y) ** (d / 365) for d, c, r, a in flujos) / vp(y)
    return round(y * 100, 4), round(mac / (1 + y), 4)


def corregir_cupones(bonos):
    """Aplica data/reference/cupones.csv: cupón del suplemento de precio, renta de los flujos reescalada y TIR/duration de
    cierre recalculadas. Devuelve los tickers corregidos."""
    if not CUPONES.exists():
        return []
    with CUPONES.open(newline="", encoding="utf-8") as f:
        ok = {r["tk"].strip().upper(): float(r["cupon"]) for r in csv.DictReader(l for l in f if not l.startswith("#"))}
    hechos = []
    for o in bonos:
        c = ok.get(o["tk"])
        if c is None or not o.get("cupon") or abs(o["cupon"] - c) < 1e-9:
            continue
        k = c / o["cupon"]
        o["cupon_byma"], o["cupon"] = o["cupon"], c
        o["flujos"] = redondear([[d, cap, r * k, a] for d, cap, r, a in o["flujos"]])
        if o["cierre"]["px"]:
            o["cierre"]["ytm"], o["cierre"]["dm"] = tir_duration(o["flujos"], o["cierre"]["px"])
        hechos.append(o["tk"])
    return hechos


def lineas_byma(r):
    a = r.get("adtve") or []
    return {"D": a[1] if len(a) > 1 else None, "C": a[2] if len(a) > 2 else None} if len(a) > 1 else None


UST = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{a}/all"
       "?type=daily_treasury_yield_curve&field_tdr_date_value={a}&page&_format=csv")
PLAZOS_UST = {"1 Mo": 1 / 12, "3 Mo": 0.25, "6 Mo": 0.5, "1 Yr": 1, "2 Yr": 2, "3 Yr": 3, "5 Yr": 5, "7 Yr": 7,
              "10 Yr": 10, "20 Yr": 20, "30 Yr": 30}


def tesoro(cierre):
    """Curva par del Tesoro de EE.UU. (fuente oficial) del último día hábil hasta el cierre de BYMA. Las tasas par son
    semestrales (bond equivalent): se pasan a efectiva anual, la convención de las TIR de la app."""
    c = dt.date.fromisoformat(cierre)
    texto = urllib.request.urlopen(urllib.request.Request(UST.format(a=c.year), headers={"User-Agent": "Mozilla/5.0"}),
                                   timeout=30).read().decode()
    filas = list(csv.DictReader(texto.splitlines()))
    fila = max((f for f in filas if dt.datetime.strptime(f["Date"], "%m/%d/%Y").date() <= c),
               key=lambda f: dt.datetime.strptime(f["Date"], "%m/%d/%Y"))
    curva = [[a, round((1 + float(fila[k]) / 200) ** 2 - 1, 5)] for k, a in PLAZOS_UST.items() if fila.get(k)]
    return {"fecha": dt.datetime.strptime(fila["Date"], "%m/%d/%Y").date().isoformat(), "fuente": "U.S. Treasury, par yield curve",
            "convencion": "efectiva anual (desde la tasa par semestral)", "curva": curva}


def historia(hi, tk):
    """Variación en la ventana del tablero (~21 ruedas): paridad en puntos y TIR en pb, de la serie consolidada."""
    par = [x for x in (hi.get("par") or {}).get(tk) or [] if x]
    tirs = [x for x in (hi.get("v") or {}).get(tk) or [] if x is not None]
    if len(par) < 10 or (hi.get("u") or {}).get(tk) != "TIR":
        return None
    return {"desde": hi["f"][0], "hasta": hi["f"][-1], "par0": par[0], "par": par[-1], "dpar": round(par[-1] - par[0], 2),
            "dtir_pb": round((tirs[-1] - tirs[0]) * 100) if len(tirs) >= 10 else None}


def _nom(s):
    return " ".join(str(s or "").replace("\xa0", " ").split()).upper()


def calificaciones_oficiales(ons):
    """Pega a cada ON la calificación de las agencias (`calif`): internacional = mínima de las notas, la del emisor al lado
    si difiere, la nacional aparte. Cruza por ticker y, si no, por emisor (BYMA y el archivo no siempre listan los mismos
    tickers). Sin fila en el archivo, `calif` queda null y la página usa la de chamomberg rotulada como tal."""
    if not CALIF.exists():
        return 0
    filas = list(csv.DictReader(CALIF.open(encoding="utf-8")))
    por_tk = {tk: f for f in filas for tk in f["tickers"].split()}
    por_nom = {_nom(f["emisor"]): f for f in filas}
    n = 0
    for o in ons:
        f = por_tk.get(o["tk"]) or por_nom.get(_nom(o["emisor"]))
        o["calif"] = {"int": f["internacional"] or None, "emisor": f["emisor_int"] or None, "local": f["local"] or None,
                      "origen": f["origen"] or None, "aviso": f["aviso"] or None} if f else None
        n += f is not None
    return n


def main():
    d = cargar()
    chamo = chamomberg()
    ins = {i["tk"]: i for i in d["calc"]["ins"]}
    fecha, liq = d["on"]["fecha"], d["on"]["fecha_liq"]

    ons = []
    for r in d["on"]["rows"]:
        if r["seg"] != "hd":
            continue
        o = instrumento(r, ins.get(r["tk"]), liq)
        cobro, fuente = cobra_en(r["tk"], o["isin"], r.get("mp"), chamo)
        o |= {"sector": r.get("sec"), "cobra": cobro, "fuente_cobro": fuente, "cobra_byma": r.get("mp"),
              "chamomberg": r["tk"] in chamo,
              "calificacion": (chamo.get(r["tk"]) or {}).get("calificacion_chamomberg") or None,
              "emitido": r.get("mto"), "hist": historia(d["on"].get("histi") or {}, r["tk"])}
        o["fuente_flujos"] = "BYMA" if o["flujos"] else None
        ons.append(o)
    en_byma = {o["tk"] for o in ons}
    faltan = [tk for tk in chamo if tk not in en_byma]
    sin_dato = []
    # chamomberg trae también la lámina mínima (`min`); se pide siempre, y si no responde las ONs quedan sin lámina
    try:
        extra = flujos_chamomberg()
    except Exception as e:
        print(f"⚠ chamomberg no respondió ({type(e).__name__}: {e}): sin lámina mínima ni flujos de chamomberg.")
        extra = {}
    if faltan:
        for tk in faltan:
            o = extra.get(tk[:-1])
            if not o:
                sin_dato.append(tk)
                continue
            fila = chamo[tk]
            ons.append(desde_chamomberg(tk, o, fila, liq) | {
                "sector": None, "cobra": fila.get("paga_chamomberg") or None, "fuente_cobro": "chamomberg",
                "cobra_byma": None, "chamomberg": True, "calificacion": fila.get("calificacion_chamomberg") or None,
                "emitido": None})
    en_base = {o["tk"] for o in ons}
    manuales = {}
    for f in csv.DictReader(open(MANUALES)) if MANUALES.exists() else []:
        if f["ticker"] not in en_base:
            manuales.setdefault(f["ticker"], []).append(f)
    d0 = dt.date.fromisoformat(liq)
    for tk, filas in manuales.items():
        f = filas[0]
        flujos = [[(dt.date.fromisoformat(x["fecha"]) - d0).days, float(x["amortizacion"]), float(x["renta"]), 0.0]
                  for x in filas if dt.date.fromisoformat(x["fecha"]) > d0]
        ons.append({"tk": tk, "emisor": f["emisor"], "clase": f["clase"] or None, "isin": "", "ley": f["ley"],
                    "moneda": "USD", "estructura": "Tasa Fija", "cupon": float(f["cupon"]), "frecuencia": f["frecuencia"],
                    "vencimiento": f["vencimiento"], "vr": 100.0,
                    "cierre": {"px": None, "ytm": None, "dm": None, "adtv_usd": None, "fx": None, "fxr": None},
                    "tipo_flujos": "fix", "liq": liq, "flujos": redondear(flujos), "fuente_flujos": f["fuente"],
                    "sector": None, "cobra": f["cobra"], "fuente_cobro": f["fuente_cobro"], "cobra_byma": None,
                    "chamomberg": tk in chamo, "calificacion": None, "emitido": None})
    # las que no vienen de BYMA traen el nombre corto de chamomberg: se usa el de BYMA del mismo prefijo de ticker
    nombres = {}
    for o in ons:
        if o["fuente_flujos"] == "BYMA":
            for n in (3, 2):
                nombres.setdefault(o["tk"][:n], set()).add(o["emisor"])
    for o in ons:
        if o["fuente_flujos"] != "BYMA":
            for n in (3, 2):
                cand = nombres.get(o["tk"][:n], set())
                if len(cand) == 1:
                    o["emisor"] = next(iter(cand))
                    break
    n_calif = calificaciones_oficiales(ons)
    print(f"calificaciones de agencias: {n_calif} de {len(ons)} ONs")
    # regla de negociación: lámina mínima y de ahí de a `incremento`. El mínimo: laminas.csv (prospecto) > ficha técnica de BYMA
    # > chamomberg. El incremento no lo publica nadie: laminas.csv o null, y la página lo infiere de las cantidades en las puntas
    manual = {}
    if LAMINAS.exists():
        with LAMINAS.open(newline="", encoding="utf-8") as f:
            manual = {r["prefijo"].strip().upper(): r for r in csv.DictReader(r for r in f if not r.startswith("#"))}
    tp = d["tp"]["rows"]
    # líneas en dólares (D = MEP, C = cable) con el nombre que les da BYMA (`adtve`: [pesos, D, C]); varias provinciales
    # no siguen la regla del ticker (BDC33 → BC33D, CO24D → DCO24)
    soberanos = [instrumento(r, ins.get(r["tk"]), d["tp"]["fecha_liq"]) | {"segmento": r["seg"], "lineas_byma": lineas_byma(r)}
                 for r in tp if r["me"] == "USD" and r["seg"] in ("sob", "pro")]
    byma = denominaciones_byma([o["tk"] for o in ons + soberanos])
    for o in ons + soberanos:
        m, ch = manual.get(o["tk"][:-1]), (extra.get(o["tk"][:-1]) or {}).get("min") if o in ons else None
        o["lamina"], o["lamina_fuente"] = ((float(m["minimo"]), "prospecto") if m else (byma[o["tk"]], "BYMA") if o["tk"] in byma
                                           else (ch, "chamomberg") if ch else (None, None))
        o["incremento"] = float(m["incremento"]) if m and m.get("incremento") else None
    # BYMA sigue listando ONs ya vencidas (sin precio de cierre o con VR 0): afuera las que vencieron antes de la liquidación
    ons = [o for o in ons if not o["vencimiento"] or o["vencimiento"] >= liq]
    ons.sort(key=lambda o: (o["emisor"], o["vencimiento"], o["tk"]))
    cupones = corregir_cupones(ons + soberanos)

    # calendario de pagos: ONs, soberanos y provinciales en dólares (los bonos ley NY cobran cable, los de ley argentina MEP)
    pagos = []
    bonos = [(o, "on", o["cobra"]) for o in ons] + [(o, o["segmento"], "CCL" if o["ley"] == "NY" else "MEP") for o in soberanos]
    for o, tipo, cobra in bonos:
        d0 = dt.date.fromisoformat(o["liq"]) if o["liq"] else None
        for dias, cap, renta, _ in o["flujos"]:
            pagos.append({"fecha": (d0 + dt.timedelta(days=dias)).isoformat(), "tk": o["tk"], "emisor": o["emisor"], "tipo": tipo,
                          "ley": o["ley"], "cobra": cobra, "renta": renta, "amortizacion": cap,
                          "total": round(renta + cap, 6), "corte": None})
    pagos.sort(key=lambda p: (p["fecha"], p["emisor"], p["tk"]))
    pesos = [instrumento(r, ins.get(r["tk"])) | {"segmento": r["seg"], "emision": r.get("fe"), "pxa": r.get("pxa"), "par": r.get("par")}
             for r in tp if r["me"] == "ARS" and r["seg"] in ("lec", "fija", "cer", "tam", "dua")]

    SALIDA.mkdir(parents=True, exist_ok=True)
    archivos = {"ons.json": ons, "pagos.json": pagos, "soberanos.json": soberanos, "pesos.json": pesos}
    for nombre, datos in archivos.items():
        (SALIDA / nombre).write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")))
    cau = [x for x in d["din"]["cau"]["c"] if x is not None]
    meta = {"cierre": fecha, "liquidacion": liq, "caucion_tna": cau[-1] / 100 if cau else None, "generado": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "fuente": {"mercado": URL, "cobro": "chamomberg.com > ISIN > BYMA", "vivo": "data912.com (lo pide el navegador)"},
            "conteos": {k: len(v) for k, v in archivos.items()},
            "ons_chamomberg": sum(o["chamomberg"] for o in ons),
            "sin_flujos": [o["tk"] for o in ons if not o["flujos"]],
            "flujos_cronograma": [o["tk"] for o in ons + soberanos if o.get("flujos_de") == "cronograma"],
            "flujos_chamomberg": [o["tk"] for o in ons if o.get("fuente_flujos") == "chamomberg"],
            "flujos_manuales": sorted(manuales),
            "chamomberg_sin_dato": sin_dato,
            "cupon_corregido": cupones}
    meta_previa = SALIDA / "meta.json"
    if meta_previa.exists():  # emisores.json lo escribe otro script: no pisar su fecha
        previa = json.loads(meta_previa.read_text())
        if "emisores" in previa:
            meta["emisores"] = previa["emisores"]
    try:
        meta["tesoro"] = tesoro(fecha)
    except Exception as e:
        print(f"⚠ Tesoro de EE.UU. no respondió ({type(e).__name__}: {e}): queda la curva anterior.")
        if meta_previa.exists() and "tesoro" in json.loads(meta_previa.read_text()):
            meta["tesoro"] = json.loads(meta_previa.read_text())["tesoro"]
    meta_previa.write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    print(f"cierre {fecha} · " + " · ".join(f"{k} {v}" for k, v in meta["conteos"].items())
          + f" · chamomberg {meta['ons_chamomberg']} (flujos de chamomberg: {len(meta['flujos_chamomberg'])})"
          + f" · sin flujos {meta['sin_flujos']} · chamomberg sin dato {sin_dato}")


if __name__ == "__main__":
    main()
