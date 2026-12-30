from __future__ import annotations

import calendar
from datetime import datetime, timedelta

HORAS_SEMANALES_MAX = 42.0
HORAS_MES_BASE = 210.0
DIAS_MES_BASE = 30.0

INICIO_NOCTURNO = 19  # 19:00
FIN_NOCTURNO = 6      # 06:00

SMMLV_2026 = 1_750_905.0
AUXILIO_TRANSPORTE_2026 = 249_095.0
TOPE_AUXILIO_SALARIOS = 2.0

PORC_SALUD = 0.04
PORC_PENSION = 0.04

UMBRAL_TURNO_ALMUERZO = 8.0
DESCUENTO_ALMUERZO_HORAS = 1.0


def mes_anterior(anio: int, mes: int) -> tuple[int, int]:
    if mes == 1:
        return anio - 1, 12
    return anio, mes - 1


def calcular_pascua(anio: int) -> datetime:
    a = anio % 19
    b = anio // 100
    c = anio % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return datetime(anio, mes, dia)


def trasladar_lunes(fecha: datetime) -> datetime:
    if fecha.weekday() == 0:
        return fecha
    return fecha + timedelta(days=(7 - fecha.weekday()) % 7)


def festivos_colombia_anio(anio: int) -> dict[str, str]:
    pascua = calcular_pascua(anio)
    festivos = {
        f"{anio}-01-01": "Año Nuevo",
        f"{anio}-05-01": "Día del Trabajo",
        f"{anio}-07-20": "Independencia de Colombia",
        f"{anio}-08-07": "Batalla de Boyacá",
        f"{anio}-12-08": "Inmaculada Concepción",
        f"{anio}-12-25": "Navidad",
        (pascua - timedelta(days=3)).strftime("%Y-%m-%d"): "Jueves Santo",
        (pascua - timedelta(days=2)).strftime("%Y-%m-%d"): "Viernes Santo",
    }
    emiliani = [
        (datetime(anio, 1, 6), "Reyes Magos"),
        (datetime(anio, 3, 19), "San José"),
        (pascua + timedelta(days=43), "Ascensión del Señor"),
        (pascua + timedelta(days=64), "Corpus Christi"),
        (pascua + timedelta(days=71), "Sagrado Corazón"),
        (datetime(anio, 6, 29), "San Pedro y San Pablo"),
        (datetime(anio, 8, 15), "Asunción de la Virgen"),
        (datetime(anio, 10, 12), "Día de la Raza"),
        (datetime(anio, 11, 1), "Todos los Santos"),
        (datetime(anio, 11, 11), "Independencia de Cartagena"),
    ]
    for f, nombre in emiliani:
        festivos[trasladar_lunes(f).strftime("%Y-%m-%d")] = nombre
    return dict(sorted(festivos.items()))


def recargo_dom_fest_vigente(fecha_str: str) -> float:
    dt = datetime.strptime(fecha_str, "%Y-%m-%d").date()
    if dt < datetime(2026, 7, 1).date():
        return 0.80
    if dt < datetime(2027, 7, 1).date():
        return 0.90
    return 1.00


def es_nocturno(dt: datetime) -> bool:
    return dt.hour >= INICIO_NOCTURNO or dt.hour < FIN_NOCTURNO


def _intervalos_con_almuerzo(
    inicio: datetime,
    fin: datetime,
    es_dia_habil_almuerzo: bool,
) -> tuple[list[tuple[datetime, datetime]], float]:
    """Descuenta 1h de almuerzo solo entre semana (no domingos ni festivos) en turnos >= 8h."""
    duracion_h = (fin - inicio).total_seconds() / 3600.0
    es_diurno_puro = (
        inicio.date() == fin.date()
        and inicio.hour >= FIN_NOCTURNO
        and (fin.hour < INICIO_NOCTURNO or (fin.hour == INICIO_NOCTURNO and fin.minute == 0))
    )
    if es_dia_habil_almuerzo and duracion_h >= UMBRAL_TURNO_ALMUERZO and es_diurno_puro:
        mitad = inicio + (fin - inicio) / 2
        medio = timedelta(hours=DESCUENTO_ALMUERZO_HORAS / 2)
        return [(inicio, mitad - medio), (mitad + medio, fin)], DESCUENTO_ALMUERZO_HORAS
    return [(inicio, fin)], 0.0


def _evaluar_rango_fechas(
    fechas_items: list[tuple[str, dict]],
    festivos_por_anio: dict[int, set[str]],
    compensatorios_set: set[str],
    valor_hora: float,
    acum_semana: dict[str, float],
) -> dict:
    horas = {
        "total": 0.0,
        "ordinaria_diurna": 0.0,
        "recargo_nocturno": 0.0,
        "dominical_festivo": 0.0,
        "extra_diurna": 0.0,
        "extra_nocturna": 0.0,
        "extra_dom_fest": 0.0,
        "almuerzo_no_remunerado": 0.0,
    }
    recargos_y_extras = 0.0
    dias_laborados = 0
    dias_descanso = 0
    dias_compensatorios = 0

    for fecha_str, t in sorted(fechas_items, key=lambda x: x[0]):
        if not t:
            continue
        if fecha_str in compensatorios_set:
            dias_compensatorios += 1
        if t.get("es_descanso"):
            dias_descanso += 1
            continue

        ini_s = (t.get("hora_inicio") or "").strip()
        fin_s = (t.get("hora_fin") or "").strip()
        if not ini_s or not fin_s:
            continue

        dias_laborados += 1
        dt_fecha = datetime.strptime(fecha_str, "%Y-%m-%d")
        semana_key = dt_fecha.strftime("%G-W%V")
        acum_semana.setdefault(semana_key, 0.0)

        inicio = datetime.strptime(f"{fecha_str} {ini_s}", "%Y-%m-%d %H:%M")
        fin = datetime.strptime(f"{fecha_str} {fin_s}", "%Y-%m-%d %H:%M")
        if fin <= inicio:
            fin += timedelta(days=1)

        fest_anio = festivos_por_anio.setdefault(dt_fecha.year, set(festivos_colombia_anio(dt_fecha.year).keys()))
        es_dom_o_fest_dia = (dt_fecha.weekday() == 6) or (fecha_str in fest_anio)
        intervalos, h_alm = _intervalos_con_almuerzo(inicio, fin, not es_dom_o_fest_dia)
        horas["almuerzo_no_remunerado"] += h_alm

        for seg_ini, seg_fin in intervalos:
            actual = seg_ini
            while actual < seg_fin:
                siguiente = min(actual + timedelta(minutes=15), seg_fin)
                frac = (siguiente - actual).total_seconds() / 3600.0

                f_actual = actual.strftime("%Y-%m-%d")
                anio_act = actual.year
                fest_act = festivos_por_anio.setdefault(anio_act, set(festivos_colombia_anio(anio_act).keys()))
                noct = es_nocturno(actual)
                es_dom_fest = (actual.weekday() == 6) or (f_actual in fest_act)
                es_extra = acum_semana[semana_key] >= HORAS_SEMANALES_MAX

                rec_df = recargo_dom_fest_vigente(f_actual) if es_dom_fest else 0.0
                rec_noc = 0.35 if noct else 0.0

                if es_extra:
                    factor_adicional = (0.75 if noct else 0.25) + rec_df
                    recargos_y_extras += frac * valor_hora * factor_adicional
                    if es_dom_fest:
                        horas["extra_dom_fest"] += frac
                    elif noct:
                        horas["extra_nocturna"] += frac
                    else:
                        horas["extra_diurna"] += frac
                else:
                    factor_adicional = rec_df + rec_noc
                    recargos_y_extras += frac * valor_hora * factor_adicional
                    if es_dom_fest:
                        horas["dominical_festivo"] += frac
                    elif noct:
                        horas["recargo_nocturno"] += frac
                    else:
                        horas["ordinaria_diurna"] += frac

                horas["total"] += frac
                acum_semana[semana_key] += frac
                actual = siguiente

    return {
        "horas": horas,
        "recargos_y_extras": recargos_y_extras,
        "dias_laborados": dias_laborados,
        "dias_descanso": dias_descanso,
        "dias_compensatorios": dias_compensatorios,
    }


def calcular_comprobante_mes(
    anio: int,
    mes: int,
    salario_base: float,
    turnos_por_mes: dict[str, dict[str, dict]],
    compensatorios_set: set[str] | None = None,
    dia_corte: int = 0,
) -> dict:
    """
    Liquida el ciclo del mes (anio, mes) con corte:
    - Si dia_corte > 0: incluye arrastre del mes anterior (días > corte_prev) + días 1..corte_act del mes actual.
      Los días > corte_act del mes actual quedan reservados como arrastre saliente para el siguiente mes.
    - Si dia_corte == 0: liquida el mes completo (1..dias_en_mes).
    """
    clave_act = f"{anio:04d}-{mes:02d}"
    _, dias_en_mes = calendar.monthrange(anio, mes)
    corte_act = dias_en_mes if not dia_corte or dia_corte <= 0 else min(dia_corte, dias_en_mes)
    es_corte_parcial = corte_act < dias_en_mes

    anio_prev, mes_prev = mes_anterior(anio, mes)
    clave_prev = f"{anio_prev:04d}-{mes_prev:02d}"
    _, dias_en_mes_prev = calendar.monthrange(anio_prev, mes_prev)
    corte_prev = dias_en_mes_prev if not dia_corte or dia_corte <= 0 else min(dia_corte, dias_en_mes_prev)

    turnos_act = turnos_por_mes.get(clave_act, {})
    turnos_prev = turnos_por_mes.get(clave_prev, {})
    compensatorios = compensatorios_set or set()

    arrastre_entrante_items: list[tuple[str, dict]] = []
    if es_corte_parcial:
        for d in range(corte_prev + 1, dias_en_mes_prev + 1):
            f_str = f"{anio_prev:04d}-{mes_prev:02d}-{d:02d}"
            if f_str in turnos_prev:
                arrastre_entrante_items.append((f_str, turnos_prev[f_str]))

    actual_items: list[tuple[str, dict]] = []
    for d in range(1, corte_act + 1):
        f_str = f"{anio:04d}-{mes:02d}-{d:02d}"
        if f_str in turnos_act:
            actual_items.append((f_str, turnos_act[f_str]))

    arrastre_saliente_items: list[tuple[str, dict]] = []
    horas_saliente = 0.0
    dias_saliente = 0
    if es_corte_parcial:
        for d in range(corte_act + 1, dias_en_mes + 1):
            f_str = f"{anio:04d}-{mes:02d}-{d:02d}"
            t = turnos_act.get(f_str)
            if t:
                arrastre_saliente_items.append((f_str, t))
                if not t.get("es_descanso") and (t.get("hora_inicio") or "").strip() and (t.get("hora_fin") or "").strip():
                    dias_saliente += 1
                    ini_p = datetime.strptime(f"{f_str} {t['hora_inicio'].strip()}", "%Y-%m-%d %H:%M")
                    fin_p = datetime.strptime(f"{f_str} {t['hora_fin'].strip()}", "%Y-%m-%d %H:%M")
                    if fin_p <= ini_p:
                        fin_p += timedelta(days=1)
                    horas_saliente += (fin_p - ini_p).total_seconds() / 3600.0

    festivos_por_anio: dict[int, set[str]] = {}
    valor_hora = salario_base / HORAS_MES_BASE
    acum_semana: dict[str, float] = {}

    eval_prev = _evaluar_rango_fechas(arrastre_entrante_items, festivos_por_anio, compensatorios, valor_hora, acum_semana)
    eval_act = _evaluar_rango_fechas(actual_items, festivos_por_anio, compensatorios, valor_hora, acum_semana)

    horas_total = {
        k: round(eval_prev["horas"][k] + eval_act["horas"][k], 2)
        for k in eval_act["horas"]
    }
    recargos_y_extras = eval_prev["recargos_y_extras"] + eval_act["recargos_y_extras"]
    dias_laborados = eval_prev["dias_laborados"] + eval_act["dias_laborados"]
    dias_descanso = eval_prev["dias_descanso"] + eval_act["dias_descanso"]
    dias_compensatorios = eval_prev["dias_compensatorios"] + eval_act["dias_compensatorios"]

    # Base 1-30: si hay corte parcial, contempla días arrastrados del mes anterior + días del ciclo actual
    if es_corte_parcial:
        dias_ciclo_base = eval_prev["dias_laborados"] + eval_prev["dias_descanso"] + corte_act
        salario_proporcional = salario_base * (min(dias_ciclo_base, 30) / DIAS_MES_BASE)
    else:
        salario_proporcional = (
            salario_base * (min(dias_laborados + dias_descanso, 30) / DIAS_MES_BASE)
            if dias_laborados + dias_descanso < 30
            else salario_base
        )

    dias_aux = min(dias_laborados, int(DIAS_MES_BASE))
    aplica_auxilio = salario_base > 0 and salario_base <= (SMMLV_2026 * TOPE_AUXILIO_SALARIOS)
    auxilio_transporte = (AUXILIO_TRANSPORTE_2026 / DIAS_MES_BASE) * dias_aux if aplica_auxilio else 0.0

    ibc = salario_proporcional + recargos_y_extras
    total_devengado = ibc + auxilio_transporte

    ded_salud = ibc * PORC_SALUD
    ded_pension = ibc * PORC_PENSION
    total_deducciones = ded_salud + ded_pension
    neto_pagar = total_devengado - total_deducciones

    fest_anio_act = festivos_colombia_anio(anio)

    return {
        "anio": anio,
        "mes": mes,
        "clave_prev": clave_prev,
        "corte_prev": corte_prev,
        "dias_en_mes": dias_en_mes,
        "dia_corte": corte_act,
        "es_corte_parcial": es_corte_parcial,
        "dias_arrastre_entrante": eval_prev["dias_laborados"],
        "horas_arrastre_entrante": round(eval_prev["horas"]["total"], 2),
        "dias_laborados": dias_laborados,
        "dias_descanso": dias_descanso,
        "dias_compensatorios": dias_compensatorios,
        "dias_posteriores_corte": dias_saliente,
        "horas_posteriores_corte": round(horas_saliente, 2),
        "valor_hora": round(valor_hora, 2),
        "horas": horas_total,
        "recargos_y_extras": round(recargos_y_extras, 2),
        "salario_proporcional": round(salario_proporcional, 2),
        "aplica_auxilio": aplica_auxilio,
        "auxilio_transporte": round(auxilio_transporte, 2),
        "ibc": round(ibc, 2),
        "total_devengado": round(total_devengado, 2),
        "ded_salud": round(ded_salud, 2),
        "ded_pension": round(ded_pension, 2),
        "total_deducciones": round(total_deducciones, 2),
        "neto_pagar": round(neto_pagar, 2),
        "festivos_mes": {k: v for k, v in fest_anio_act.items() if k.startswith(f"{clave_act}-")},
    }