import json
import os
import re
from datetime import datetime, timedelta, timezone
from flask import Flask, jsonify, request

app = Flask(__name__)

ARCHIVO_DB = os.environ.get("ARCHIVO_DB", "licencias_servidor_db.json")
MAX_DIAS = 15
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "BEB-ADMIN-2026")


def ahora_utc():
    return datetime.now(timezone.utc)


def cargar_db():
    if not os.path.exists(ARCHIVO_DB):
        return {}
    try:
        with open(ARCHIVO_DB, "r", encoding="utf-8") as f:
            raw = f.read().strip()
            if not raw:
                return {}
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def guardar_db(data):
    with open(ARCHIVO_DB, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def normalizar_clave(raw):
    s = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\ufeff]", "", str(raw or "")).strip().upper()
    alfa = re.sub(r"[^A-Z0-9]", "", s)
    if alfa.startswith("BEB") and len(alfa) >= 11:
        c = alfa[3:11]
        return f"BEB-{c[:4]}-{c[4:8]}"
    return s


def calcular_estado(lic):
    if lic.get("bloqueado", False):
        return False, "BLOQUEADA", 0, "CUENTA BLOQUEADA: Contacta al administrador."

    vence_str = lic.get("vence_en", "")
    if not vence_str:
        return False, "SIN_VIGENCIA", 0, "Credencial sin fecha de vigencia."

    try:
        vence = datetime.fromisoformat(vence_str)
        if vence.tzinfo is None:
            vence = vence.replace(tzinfo=timezone.utc)
        diff = (vence - ahora_utc()).total_seconds()
        if diff <= 0:
            return False, "VENCIDA", 0, "CUENTA VENCIDA (15 DÍAS): Solicita renovación."
        dias_rest = min(MAX_DIAS, int(diff // 86400) + (1 if diff % 86400 > 0 else 0))
        return True, "ACTIVA", dias_rest, "Credencial activa"
    except Exception:
        return False, "ERROR_FECHA", 0, "Fecha de vigencia inválida."


@app.get("/")
def inicio():
    return jsonify({"ok": True, "servicio": "Servidor de Licencias Bebidas 2.0", "max_dias": MAX_DIAS})


@app.post("/api/validar")
def api_validar():
    body = request.get_json(silent=True) or {}
    clave = normalizar_clave(body.get("clave", ""))
    spreadsheet_id = str(body.get("spreadsheet_id", "")).strip()

    if not clave:
        return jsonify({"valida": False, "bloqueado": True, "dias_restantes": 0, "motivo": "Credencial vacía."}), 400

    db = cargar_db()
    lic = db.get(clave)

    if lic is None:
        # Registra nueva credencial con 15 días por defecto
        vence_iso = (ahora_utc() + timedelta(days=MAX_DIAS)).isoformat()
        lic = {
            "cliente": "",
            "spreadsheet_id": spreadsheet_id,
            "bloqueado": False,
            "creada_en": ahora_utc().isoformat(),
            "vence_en": vence_iso,
        }
        db[clave] = lic
        guardar_db(db)
    elif spreadsheet_id and not lic.get("spreadsheet_id"):
        lic["spreadsheet_id"] = spreadsheet_id
        db[clave] = lic
        guardar_db(db)

    valida, estado_txt, dias_rest, motivo = calcular_estado(lic)
    return jsonify({
        "valida": valida,
        "bloqueado": bool(lic.get("bloqueado", False)),
        "estado": estado_txt,
        "dias_restantes": dias_rest,
        "vence_en": lic.get("vence_en", ""),
        "motivo": motivo,
    })


@app.post("/api/admin/accion")
def api_admin_accion():
    body = request.get_json(silent=True) or {}
    token = str(body.get("token", "")).strip()
    if token != ADMIN_TOKEN:
        return jsonify({"ok": False, "error": "Token de administrador inválido."}), 401

    clave = normalizar_clave(body.get("clave", ""))
    accion = str(body.get("accion", "")).strip().lower()
    cliente = body.get("cliente")
    dias = int(body.get("dias", MAX_DIAS) or MAX_DIAS)
    dias = max(1, min(MAX_DIAS, dias))

    if not clave:
        return jsonify({"ok": False, "error": "Credencial requerida."}), 400

    db = cargar_db()
    lic = db.get(clave) or {
        "cliente": "",
        "spreadsheet_id": "",
        "bloqueado": False,
        "creada_en": ahora_utc().isoformat(),
        "vence_en": (ahora_utc() + timedelta(days=MAX_DIAS)).isoformat(),
    }

    if accion == "renovar":
        lic["bloqueado"] = False
        lic["vence_en"] = (ahora_utc() + timedelta(days=dias)).isoformat()
    elif accion == "bloquear":
        lic["bloqueado"] = True
    elif accion == "desbloquear":
        lic["bloqueado"] = False
        valida_actual, _, _, _ = calcular_estado(lic)
        if not valida_actual:
            lic["vence_en"] = (ahora_utc() + timedelta(days=MAX_DIAS)).isoformat()
    else:
        return jsonify({"ok": False, "error": "Acción no válida (renovar, bloquear, desbloquear)."}), 400

    if cliente is not None:
        lic["cliente"] = str(cliente).strip()

    db[clave] = lic
    guardar_db(db)

    valida, estado_txt, dias_rest, motivo = calcular_estado(lic)
    return jsonify({
        "ok": True,
        "clave": clave,
        "valida": valida,
        "bloqueado": lic["bloqueado"],
        "estado": estado_txt,
        "dias_restantes": dias_rest,
        "vence_en": lic["vence_en"],
        "motivo": motivo,
    })


if __name__ == "__main__":
    puerto = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=puerto)