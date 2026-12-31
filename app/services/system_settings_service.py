"""
Servicio de configuracion persistente del sistema.

Almacena banderas de operacion (como el Modo Lista Blanca Estricta) dentro
de la tabla existente `system_categories` (`category_type="system_setting"`)
para evitar alteraciones de esquema sobre la base de datos MySQL en uso.
"""

from typing import Optional
from flask import current_app
from app.extensions import db
from app.models.category import SystemCategory
from app.services.audit_service import log_audit_event

SETTING_TYPE = "system_setting"
STRICT_WHITELIST_CODE = "strict_whitelist_mode"


def get_strict_whitelist_mode() -> bool:
    """Devuelve True si el Modo Lista Blanca Estricta esta activo para clientes desconocidos."""
    try:
        row = SystemCategory.query.filter_by(
            category_type=SETTING_TYPE,
            code=STRICT_WHITELIST_CODE,
        ).first()
        if row is not None:
            return (row.description or "").strip() == "1"
    except Exception:
        db.session.rollback()

    try:
        return bool(current_app.config.get("STRICT_WHITELIST_MODE", False))
    except RuntimeError:
        return False


def set_strict_whitelist_mode(enabled: bool, user_id: Optional[int] = None) -> bool:
    """Persiste el estado del Modo Lista Blanca Estricta y notifica al proxy en vivo."""
    value = "1" if enabled else "0"
    row = SystemCategory.query.filter_by(
        category_type=SETTING_TYPE,
        code=STRICT_WHITELIST_CODE,
    ).first()

    if row is None:
        row = SystemCategory(
            category_type=SETTING_TYPE,
            code=STRICT_WHITELIST_CODE,
            name="Modo Lista Blanca Estricta",
            description=value,
            is_system_default=True,
            created_by_id=user_id,
        )
        db.session.add(row)
    else:
        row.description = value

    db.session.commit()

    from app.services.intermediary_proxy import bump_proxy_policy_version

    bump_proxy_policy_version()

    state_label = "Activado" if enabled else "Desactivado"
    log_audit_event(
        event_type="WHITELIST_MODE_CHANGED",
        module="system",
        description=(
            f"Modo Lista Blanca Estricta {state_label}: "
            + (
                "los dispositivos desconocidos quedan bloqueados en el proxy hasta ser autorizados."
                if enabled
                else "los dispositivos desconocidos pueden navegar por defecto mientras se registran."
            )
        ),
        severity="security",
        user_id=user_id,
        metadata={"strict_whitelist_enabled": bool(enabled)},
        commit=True,
    )
    return bool(enabled)
