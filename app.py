from __future__ import annotations

import calendar
import os
import uuid
from datetime import datetime

from flask import Flask, jsonify, redirect, render_template, request, session, url_for

from nomina_core import calcular_comprobante_mes, festivos_colombia_anio, mes_anterior

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-github-validador-nomina")

# ... resto de MEMORIA_SESIONES, rutas y funciones ...

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "").lower() in {"1", "true", "yes"}
    app.run(host="0.0.0.0", port=port, debug=debug)

# Estado en memoria por sesión:
# turnos_por_mes: {"YYYY-MM": {"YYYY-MM-DD": {"hora_inicio": str, "hora_fin": str, "es_descanso": bool}}}
MEMORIA_SESIONES: dict[str, dict] = {}


def obtener_estado() -> dict:
    sid = session.get("sid")
    if not sid or sid not in MEMORIA_SESIONES:
        sid = str(uuid.uuid4())
        session["sid"] = sid
        MEMORIA_SESIONES[sid] = {
            "nombre": "",
            "salario_base": 1_750_905.0,
            "dia_corte": 0,  # 0 = mes completo (1..fin de mes)
            "turnos_por_mes": {},
            "compensatorios": set(),
        }
    return MEMORIA_SESIONES[sid]


@app.route("/")
def index():
    estado = obtener_estado()
    hoy = datetime.now()
    anio = request.args.get("anio", type=int) or hoy.year
    mes = request.args.get("mes", type=int) or hoy.month
    mes = max(1, min(12, mes))

    clave_mes = f"{anio:04d}-{mes:02d}"
    turnos_mes = estado["turnos_por_mes"].setdefault(clave_mes, {})

    _, dias_en_mes = calendar.monthrange(anio, mes)
    corte_actual = int(estado.get("dia_corte") or 0)
    corte_efectivo = dias_en_mes if corte_actual <= 0 else min(corte_actual, dias_en_mes)

    anio_prev, mes_prev = mes_anterior(anio, mes)
    clave_prev = f"{anio_prev:04d}-{mes_prev:02d}"
    _, dias_en_mes_prev = calendar.monthrange(anio_prev, mes_prev)
    corte_prev = dias_en_mes_prev if corte_actual <= 0 else min(corte_actual, dias_en_mes_prev)
    turnos_prev = estado["turnos_por_mes"].get(clave_prev, {})

    arrastre_prev_dias = []
    if corte_actual > 0 and corte_prev < dias_en_mes_prev:
        for d in range(corte_prev + 1, dias_en_mes_prev + 1):
            f_str = f"{anio_prev:04d}-{mes_prev:02d}-{d:02d}"
            t = turnos_prev.get(f_str)
            if t:
                arrastre_prev_dias.append({"fecha": f_str, "turno": t})

    primer_dia_semana = datetime(anio, mes, 1).weekday()
    festivos_mes = {
        k: v for k, v in festivos_colombia_anio(anio).items() if k.startswith(f"{clave_mes}-")
    }

    dias_calendario = []
    for dia in range(1, dias_en_mes + 1):
        fecha_str = f"{anio:04d}-{mes:02d}-{dia:02d}"
        turno = turnos_mes.get(fecha_str, {"hora_inicio": "", "hora_fin": "", "es_descanso": False})
        dias_calendario.append({
            "dia": dia,
            "fecha": fecha_str,
            "es_domingo": datetime(anio, mes, dia).weekday() == 6,
            "festivo": festivos_mes.get(fecha_str),
            "es_corte": dia == corte_efectivo,
            "fuera_de_corte": corte_actual > 0 and dia > corte_efectivo,
            "turno": turno,
        })

    comprobante = None
    if estado["nombre"].strip() and estado["salario_base"] > 0:
        comprobante = calcular_comprobante_mes(
            anio,
            mes,
            estado["salario_base"],
            estado["turnos_por_mes"],
            estado["compensatorios"],
            dia_corte=corte_actual,
        )

    return render_template(
        "index.html",
        estado=estado,
        anio=anio,
        mes=mes,
        clave_mes=clave_mes,
        clave_prev=clave_prev,
        dias_en_mes=dias_en_mes,
        corte_actual=corte_actual,
        corte_efectivo=corte_efectivo,
        arrastre_prev_dias=arrastre_prev_dias,
        primer_dia_semana=primer_dia_semana,
        dias_calendario=dias_calendario,
        comprobante=comprobante,
    )


@app.post("/perfil")
def guardar_perfil():
    estado = obtener_estado()
    estado["nombre"] = (request.form.get("nombre") or "").strip()
    salario = float(request.form.get("salario_base") or 0)
    estado["salario_base"] = max(0.0, salario)
    corte = request.form.get("dia_corte", type=int) or 0
    estado["dia_corte"] = max(0, min(31, corte))
    anio = request.form.get("anio", type=int) or datetime.now().year
    mes = request.form.get("mes", type=int) or datetime.now().month
    return redirect(url_for("index", anio=anio, mes=mes))


@app.post("/api/turno")
def api_guardar_turno():
    estado = obtener_estado()
    data = request.get_json(force=True) or {}
    fecha = (data.get("fecha") or "").strip()
    accion = (data.get("accion") or "guardar").strip()

    if not fecha or len(fecha) < 7:
        return jsonify({"error": "Fecha requerida"}), 400

    clave_mes = fecha[:7]
    turnos_mes = estado["turnos_por_mes"].setdefault(clave_mes, {})

    if accion == "limpiar":
        turnos_mes.pop(fecha, None)
        estado["compensatorios"].discard(fecha)
    elif accion == "descanso":
        turnos_mes[fecha] = {"hora_inicio": "", "hora_fin": "", "es_descanso": True}
        estado["compensatorios"].discard(fecha)
    elif accion == "compensatorio":
        turnos_mes[fecha] = {"hora_inicio": "", "hora_fin": "", "es_descanso": True}
        estado["compensatorios"].add(fecha)
    else:
        ini = (data.get("hora_inicio") or "").strip()
        fin = (data.get("hora_fin") or "").strip()
        turnos_mes[fecha] = {"hora_inicio": ini, "hora_fin": fin, "es_descanso": False}
        estado["compensatorios"].discard(fecha)

    return jsonify({
        "ok": True,
        "clave_mes": clave_mes,
        "turnos": turnos_mes,
        "compensatorios": sorted(estado["compensatorios"]),
    })


@app.post("/reset")
def reset_memoria():
    estado = obtener_estado()
    anio = request.form.get("anio", type=int) or datetime.now().year
    mes = request.form.get("mes", type=int) or datetime.now().month
    clave_mes = f"{anio:04d}-{mes:02d}"
    estado["turnos_por_mes"].pop(clave_mes, None)
    estado["compensatorios"] = {f for f in estado["compensatorios"] if not f.startswith(clave_mes)}
    return redirect(url_for("index", anio=anio, mes=mes))


if __name__ == "__main__":
    app.run(debug=True)