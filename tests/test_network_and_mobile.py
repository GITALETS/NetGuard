"""
Pruebas automatizadas del Monitor de Red en Vivo, Detección LAN/QR,
Evaluación por IP en Tiempo Real y Vistas Móviles.
"""

from datetime import datetime, timedelta
import pytest
from app.models.user import utc_now_naive
from app.services.device_service import create_device
from app.services.network_probe_service import detect_local_network_info, evaluate_live_device_access
from app.services.policy_service import create_policy
from app.services.schedule_service import create_schedule
from tests.conftest import extract_csrf_token


def test_detect_local_network_info_structure():
    """Verifica que la detección automática de red devuelva estructura completa sin fallos."""
    info = detect_local_network_info(port=5000)
    assert "local_ip" in info
    assert "network_scope" in info
    assert "scan_cidr" in info
    assert "gateway_ip" in info
    assert "mobile_url" in info
    assert "client_status_url" in info
    assert info["port"] == 5000


def test_evaluate_live_device_access_hierarchy_and_intermittency(app, admin_user):
    """Comprueba evaluación en vivo por IP: sin registro, autorizado, bloqueado, horario global e intermitencia."""
    with app.app_context():
        # 1. IP no registrada
        unreg = evaluate_live_device_access("192.168.8.99")
        assert unreg["found"] is False
        assert unreg["verdict_code"] == "unregistered"

        # 2. Dispositivo autorizado + política con intermitencia (10 min activo / 5 min pausa)
        dev_phone = create_device(
            {
                "name": "Celular Demo",
                "ip_address": "192.168.8.40",
                "network_scope": "192.168.8.0/24",
                "device_type": "smartphone",
                "admin_status": "authorized",
            },
            user_id=admin_user,
        )

        # Sin políticas ni horarios -> allowed
        base_eval = evaluate_live_device_access("192.168.8.40")
        assert base_eval["found"] is True
        assert base_eval["verdict_code"] == "allowed"

        # Crear política intermitente iniciada hace exactamente 12 minutos en UTC
        now_utc = utc_now_naive()
        start_utc = now_utc - timedelta(minutes=12)
        create_policy(
            {
                "name": "Control YouTube",
                "device_id": dev_phone.id,
                "policy_type": "intermittent_intermediary",
                "action": "restrict",
                "priority": 10,
                "valid_from": start_utc.strftime("%Y-%m-%d %H:%M"),
                "target_scope": "specific_domain",
                "target_domain": "youtube.com",
                "is_intermittent": True,
                "interval_active_minutes": 10,
                "interval_pause_minutes": 5,
            },
            user_id=admin_user,
        )

        # A los 12 minutos (de ciclo 10 activo + 5 pausa) debe caer en fase de pausa
        eval_pause = evaluate_live_device_access(
            "192.168.8.40",
            utc_ref_dt=start_utc + timedelta(minutes=12),
        )
        assert eval_pause["verdict_code"] == "intermittent_pause"
        assert eval_pause["intermittent_status"]["phase"] == "pause_window"
        assert eval_pause["intermittent_status"]["target"] == "youtube.com"

        # A los 4 minutos del inicio debe caer en ventana activa
        eval_active = evaluate_live_device_access(
            "192.168.8.40",
            utc_ref_dt=start_utc + timedelta(minutes=4),
        )
        assert eval_active["verdict_code"] == "restricted"
        assert eval_active["intermittent_status"]["phase"] == "active_window"

        # 3. Horario global restringido vs equipo bloqueado
        dev_blocked = create_device(
            {
                "name": "Equipo Bloqueado",
                "ip_address": "192.168.8.41",
                "network_scope": "192.168.8.0/24",
                "device_type": "tablet",
                "admin_status": "blocked",
            },
            user_id=admin_user,
        )
        create_schedule(
            {
                "label": "Pausa General Cena",
                "device_id": "all",
                "days_of_week": [0, 1, 2, 3, 4, 5, 6],
                "start_time": "00:00",
                "end_time": "23:59",
                "window_behavior": "restricted_window",
                "is_active": True,
            },
            user_id=admin_user,
        )
        # El equipo autorizado entra en pausa por horario global
        eval_sched = evaluate_live_device_access("192.168.8.40", local_ref_dt=datetime(2026, 11, 25, 18, 0))
        assert eval_sched["verdict_code"] == "schedule_paused"

        # El equipo bloqueado mantiene su estado 'blocked' sin dejarse anular por horarios globales
        eval_blk = evaluate_live_device_access("192.168.8.41", local_ref_dt=datetime(2026, 11, 25, 18, 0))
        assert eval_blk["verdict_code"] == "blocked"
        assert dev_blocked.admin_status == "blocked"


def test_network_routes_and_mobile_client_portal(client, auth_client, monkeypatch):
    """Comprueba las rutas HTTP del Monitor en Vivo, portal móvil público /mi-acceso y prellenado de dispositivo."""
    # Portal público accesible desde otro celular sin sesión
    public_resp = client.get("/network/mi-acceso")
    assert public_resp.status_code == 200
    assert "Verificación en Vivo por IP" in public_resp.get_data(as_text=True)

    api_resp = client.get("/network/api/evaluate")
    assert api_resp.status_code == 200
    assert api_resp.get_json()["success"] is True

    # Cuando el proxy local reenvia X-Forwarded-For desde localhost, debe respetarse la IP del telefono real
    proxied_resp = client.get(
        "/network/api/evaluate",
        headers={"X-Forwarded-For": "192.168.1.77"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert proxied_resp.status_code == 200
    assert proxied_resp.get_json()["ip_address"] == "192.168.1.77"

    # Monitor autenticado
    mon_resp = auth_client.get("/network/")
    assert mon_resp.status_code == 200
    mon_html = mon_resp.get_data(as_text=True)
    assert "Monitor en Vivo y Acceso Móvil" in mon_html
    assert "mobile-bottom-nav" in mon_html
    assert mon_html.count("<a ") + mon_html.count("<a>") + mon_html.count("<a\n") == mon_html.count("</a>")
    assert mon_html.count("<div ") + mon_html.count("<div>") + mon_html.count("<div\n") == mon_html.count("</div>")

    csrf_token = extract_csrf_token(mon_html)

    # Simular respuesta determinista de ping para evitar dependencia de latencia de red en pruebas
    monkeypatch.setattr(
        "app.routes.network.ping_host",
        lambda ip, timeout_ms=900: {
            "ip_address": ip,
            "online": True,
            "latency_ms": 12.5,
            "detail": "En línea (respuesta ICMP en 12.5 ms)",
            "checked_at": "12:00:00",
        },
    )
    ping_resp = auth_client.post(
        "/network/ping",
        json={"ip_address": "192.168.8.25"},
        headers={"X-CSRFToken": csrf_token},
    )
    assert ping_resp.status_code == 200
    ping_json = ping_resp.get_json()
    assert ping_json["online"] is True
    assert ping_json["latency_ms"] == 12.5

    # Prellenado automático al abrir /devices/new desde escáner Wi-Fi
    prefill_resp = auth_client.get(
        "/devices/new?ip=192.168.8.33&mac=AA:BB:CC:DD:EE:11&scope=192.168.8.0/24&name=Celular%20Invitado"
    )
    assert prefill_resp.status_code == 200
    prefill_html = prefill_resp.get_data(as_text=True)
    assert "192.168.8.33" in prefill_html
    assert "192.168.8.0/24" in prefill_html
    assert "Celular Invitado" in prefill_html

    # Reasignación rápida en 1 clic (/network/assign-ip) cuando un equipo guardado cambia de IP en otra red
    with auth_client.application.app_context():
        saved = create_device(
            {
                "name": "Celular Viajero",
                "ip_address": "192.168.1.50",
                "network_scope": "192.168.1.0/24",
                "device_type": "smartphone",
                "admin_status": "authorized",
            }
        )
        saved_id = saved.id

    assign_resp = auth_client.post(
        "/network/assign-ip",
        data={
            "csrf_token": csrf_token,
            "device_id": str(saved_id),
            "ip_address": "172.20.10.6",
            "mac_address": "AA:BB:CC:11:22:33",
            "network_scope": "172.20.10.0/28",
        },
        follow_redirects=True,
    )
    assert assign_resp.status_code == 200
    assert "ahora está vinculado a la IP 172.20.10.6" in assign_resp.get_data(as_text=True)
    with auth_client.application.app_context():
        from app.extensions import db
        from app.models.device import Device

        updated_saved = db.session.get(Device, saved_id)
        assert updated_saved.ip_address == "172.20.10.6"
        assert updated_saved.network_scope == "172.20.10.0/28"
        assert updated_saved.mac_address == "AA:BB:CC:11:22:33"


def test_intermediary_proxy_decision_engine(app, auth_client):
    """Verifica las decisiones reales del Proxy Intermediario por IP, Modo Estudio, Bloqueo e Intermitencia."""
    from app.services.intermediary_proxy import bump_proxy_policy_version, evaluate_proxy_request

    with app.app_context():
        dev = create_device(
            {
                "name": "Android Proxy Demo",
                "ip_address": "172.20.10.9",
                "network_scope": "172.20.10.0/28",
                "device_type": "smartphone",
                "admin_status": "authorized",
            }
        )
        dev_id = dev.id
        bump_proxy_policy_version()

        # 1. Autorizado: permite todo
        assert evaluate_proxy_request("172.20.10.9", "www.youtube.com")["allowed"] is True
        assert evaluate_proxy_request("172.20.10.9", "es.wikipedia.org")["allowed"] is True

        # 2. Bloqueado: corta internet real pero mantiene acceso a NetGuard local
        dev.admin_status = "blocked"
        from app.extensions import db
        db.session.commit()
        bump_proxy_policy_version()

        assert evaluate_proxy_request("172.20.10.9", "www.youtube.com")["allowed"] is False
        assert evaluate_proxy_request("172.20.10.9", "www.google.com")["allowed"] is False
        assert evaluate_proxy_request("172.20.10.9", "172.20.10.4", target_port=5000, server_ips=("172.20.10.4",))["allowed"] is True

    # 3. Modo Estudio vía Control Familiar: bloquea YouTube/TikTok pero permite Wikipedia
    detail_resp = auth_client.get(f"/devices/{dev_id}")
    csrf_tok = extract_csrf_token(detail_resp.get_data(as_text=True))
    auth_client.post(
        f"/devices/{dev_id}/family-access",
        data={"csrf_token": csrf_tok, "mode": "study"},
        follow_redirects=True,
    )

    with app.app_context():
        assert evaluate_proxy_request("172.20.10.9", "m.youtube.com")["allowed"] is False
        assert evaluate_proxy_request("172.20.10.9", "rr3---sn.googlevideo.com")["allowed"] is False
        assert evaluate_proxy_request("172.20.10.9", "www.tiktok.com")["allowed"] is False
        assert evaluate_proxy_request("172.20.10.9", "v16.tiktokcdn-us.com")["allowed"] is False
        assert evaluate_proxy_request("172.20.10.9", "es.wikipedia.org")["allowed"] is True

    # 4. Verificar que la vista Control Familiar muestra Modo Estudio activo (y NO Pausa Temporal)
    study_resp = auth_client.post(
        f"/devices/{dev_id}/family-access",
        data={"csrf_token": csrf_tok, "mode": "study"},
        follow_redirects=True,
    )
    study_html = study_resp.get_data(as_text=True)
    assert "Modo Estudio y Tareas Activo" in study_html
    assert "En Pausa Temporal" not in study_html

    # 5. Pausa Temporal vía Control Familiar: detiene todo Internet y marca En Pausa Temporal
    pause_resp = auth_client.post(
        f"/devices/{dev_id}/family-access",
        data={"csrf_token": csrf_tok, "mode": "pause"},
        follow_redirects=True,
    )
    pause_html = pause_resp.get_data(as_text=True)
    assert "Pausa Temporal Activa" in pause_html
    assert "Modo Estudio Activo" not in pause_html
    with app.app_context():
        assert evaluate_proxy_request("172.20.10.9", "www.google.com")["allowed"] is False
        assert evaluate_proxy_request("172.20.10.9", "es.wikipedia.org")["allowed"] is False

    # 6. Verificar que no aparece texto academico en pie de pagina ni badges Fase 2
    assert "Proyecto de Tesis" not in study_html
    assert "Fase 2" not in study_html
    dash_html = auth_client.get("/").get_data(as_text=True)
    assert "Proyecto de Tesis" not in dash_html
    assert "Control Wi-Fi del Hogar" in dash_html


def test_wifi_qr_generator_and_proxy_pac(auth_client, client):
    """Verifica el endpoint de QR Wi-Fi estandar y la entrega de configuracion automatica PAC."""
    pac_resp = client.get("/network/proxy.pac")
    assert pac_resp.status_code == 200
    assert "FindProxyForURL" in pac_resp.get_data(as_text=True)

    mon_html = auth_client.get("/network/").get_data(as_text=True)
    csrf_tok = extract_csrf_token(mon_html)
    qr_resp = auth_client.post(
        "/network/wifi-qr",
        json={"ssid": "MiniModem_Tesis", "password": "ClaveSegura123", "security": "WPA"},
        headers={"X-CSRFToken": csrf_tok},
    )
    assert qr_resp.status_code == 200
    qr_data = qr_resp.get_json()
    assert qr_data["success"] is True
    assert qr_data["ssid"] == "MiniModem_Tesis"
    assert "<svg" in qr_data["qr_svg"]


def test_strict_whitelist_domain_scope_priority_and_temp_allow(app, admin_user):
    """Comprueba lista blanca estricta, alcance por dominio, prioridad allow/block y vencimiento temporal."""
    from app.extensions import db
    from app.models.policy import AccessPolicy
    from app.services.intermediary_proxy import bump_proxy_policy_version, evaluate_proxy_request
    from app.services.system_settings_service import get_strict_whitelist_mode, set_strict_whitelist_mode

    with app.app_context():
        # 1. Lista blanca desactivada por defecto: IP desconocida pasa
        assert get_strict_whitelist_mode() is False
        assert evaluate_proxy_request("10.0.0.99", "example.com")["action_code"] == "UNREGISTERED_PASS"

        # Activar lista blanca estricta: IP desconocida bloqueada, pero panel local sigue accesible
        set_strict_whitelist_mode(True, user_id=admin_user)
        assert get_strict_whitelist_mode() is True
        unknown_denied = evaluate_proxy_request("10.0.0.99", "example.com")
        assert unknown_denied["allowed"] is False
        assert unknown_denied["action_code"] == "DENY_WHITELIST_UNKNOWN"
        assert evaluate_live_device_access("10.0.0.99")["verdict_code"] == "whitelist_blocked"
        assert evaluate_live_device_access("10.0.0.99")["strict_whitelist_enabled"] is True

        self_panel = evaluate_proxy_request("10.0.0.99", "192.168.1.10", target_port=5000, server_ips=("192.168.1.10",))
        assert self_panel["allowed"] is True
        assert self_panel["action_code"] == "NETGUARD_SELF"

        # Volver a desactivar para probar reglas de equipos registrados
        set_strict_whitelist_mode(False, user_id=admin_user)

        now_utc = utc_now_naive()
        vf_str = (now_utc - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")

        # 2. Bloqueo por dominio especifico: NO bloquea todo el internet ni YouTube
        dev_dom = create_device(
            {
                "name": "Equipo Dominio",
                "ip_address": "10.0.0.10",
                "network_scope": "10.0.0.0/24",
                "device_type": "smartphone",
                "admin_status": "authorized",
            },
            user_id=admin_user,
        )
        pol_blk_dom = create_policy(
            {
                "name": "Bloquear Example Org",
                "device_id": dev_dom.id,
                "policy_type": "navigation_restriction",
                "action": "block",
                "priority": 30,
                "valid_from": vf_str,
                "target_scope": "specific_domain",
                "target_domain": "example.org",
            },
            user_id=admin_user,
        )
        bump_proxy_policy_version()
        ev_dom = evaluate_live_device_access("10.0.0.10")
        assert ev_dom["verdict_code"] == "restricted"
        assert evaluate_proxy_request("10.0.0.10", "www.example.org")["allowed"] is False
        assert evaluate_proxy_request("10.0.0.10", "www.example.net")["allowed"] is True
        assert evaluate_proxy_request("10.0.0.10", "www.youtube.com")["allowed"] is True

        # 3. Restriccion por dominio especifico: NO inyecta lista de Modo Estudio
        pol_blk_dom.status = "revoked"
        db.session.commit()
        pol_res_dom = create_policy(
            {
                "name": "Restringir Example Org",
                "device_id": dev_dom.id,
                "policy_type": "navigation_restriction",
                "action": "restrict",
                "priority": 30,
                "valid_from": vf_str,
                "target_scope": "specific_domain",
                "target_domain": "example.org",
            },
            user_id=admin_user,
        )
        bump_proxy_policy_version()
        ev_res = evaluate_live_device_access("10.0.0.10")
        assert ev_res["verdict_code"] == "restricted"
        assert ev_res["verdict_label"] == "Filtro por Dominio Activo"
        assert evaluate_proxy_request("10.0.0.10", "example.org")["allowed"] is False
        assert evaluate_proxy_request("10.0.0.10", "example.net")["allowed"] is True
        assert evaluate_proxy_request("10.0.0.10", "www.youtube.com")["allowed"] is True

        # 4. Prioridad: allow (1) gana sobre block (50), pero admin_status="blocked" siempre prevalece
        pol_res_dom.status = "revoked"
        db.session.commit()
        create_policy(
            {
                "name": "Bloqueo Baja Prioridad",
                "device_id": dev_dom.id,
                "policy_type": "permanent_access",
                "action": "block",
                "priority": 50,
                "valid_from": vf_str,
                "target_scope": "all_traffic",
            },
            user_id=admin_user,
        )
        create_policy(
            {
                "name": "Permiso Alta Prioridad",
                "device_id": dev_dom.id,
                "policy_type": "permanent_access",
                "action": "allow",
                "priority": 1,
                "valid_from": vf_str,
                "target_scope": "all_traffic",
            },
            user_id=admin_user,
        )
        bump_proxy_policy_version()
        assert evaluate_live_device_access("10.0.0.10")["verdict_code"] == "allowed"
        assert evaluate_proxy_request("10.0.0.10", "example.net")["allowed"] is True
        assert evaluate_proxy_request("10.0.0.10", "example.net")["action_code"] == "ALLOW_POLICY_PRIORITY"

        dev_dom.admin_status = "blocked"
        db.session.commit()
        bump_proxy_policy_version()
        assert evaluate_live_device_access("10.0.0.10")["verdict_code"] == "blocked"
        assert evaluate_proxy_request("10.0.0.10", "example.net")["allowed"] is False

        # 5. Permiso temporal sobre dispositivo pending y vencimiento automatico
        dev_pending = create_device(
            {
                "name": "Invitado Pendiente",
                "ip_address": "10.0.0.20",
                "network_scope": "10.0.0.0/24",
                "device_type": "smartphone",
                "admin_status": "pending",
            },
            user_id=admin_user,
        )
        now_utc = utc_now_naive()
        temp_pol = create_policy(
            {
                "name": "Pase Invitado 30m",
                "device_id": dev_pending.id,
                "policy_type": "temporary_access",
                "action": "allow",
                "priority": 5,
                "target_scope": "all_traffic",
                "valid_from": (now_utc - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M"),
                "valid_until": (now_utc + timedelta(minutes=25)).strftime("%Y-%m-%d %H:%M"),
            },
            user_id=admin_user,
        )
        bump_proxy_policy_version()
        assert evaluate_live_device_access("10.0.0.20", utc_ref_dt=now_utc)["verdict_code"] == "allowed"
        assert evaluate_proxy_request("10.0.0.20", "example.com")["allowed"] is True

        # Evaluacion simulada despues del vencimiento
        assert evaluate_live_device_access("10.0.0.20", utc_ref_dt=now_utc + timedelta(minutes=40))["verdict_code"] == "pending"

        # Auto-expiracion persistida en BD cuando utc_ref_dt es None
        temp_pol_row = db.session.get(AccessPolicy, temp_pol.id)
        temp_pol_row.valid_until = now_utc - timedelta(minutes=1)
        db.session.commit()
        bump_proxy_policy_version()
        assert evaluate_live_device_access("10.0.0.20")["verdict_code"] == "pending"
        assert db.session.get(AccessPolicy, temp_pol.id).status == "expired"
        assert evaluate_proxy_request("10.0.0.20", "example.com")["allowed"] is False


def test_pwa_root_routes_settings_security_and_html_balance(app, client, auth_client, monkeypatch):
    """Verifica rutas raiz PAC/WPAD/PWA, RBAC de ajustes sensibles y balance de etiquetas HTML."""
    from html.parser import HTMLParser
    from app.services.user_service import create_user

    # Rutas publicas PAC/WPAD/PWA
    for path, expected_sub in (
        ("/wpad.dat", "FindProxyForURL"),
        ("/proxy.pac", "FindProxyForURL"),
        ("/manifest.webmanifest", "NetAdmin"),
        ("/sw.js", "SERVICE_WORKER"),
    ):
        resp = client.get(path)
        assert resp.status_code == 200, f"Fallo en {path}"
        body = resp.get_data(as_text=True)
        if path != "/sw.js":
            assert expected_sub in body
        else:
            assert "self.addEventListener" in body
            assert resp.headers.get("Service-Worker-Allowed") == "/"

    # Admin puede alternar lista blanca y reiniciar proxy (mockeado)
    settings_html = auth_client.get("/settings/").get_data(as_text=True)
    csrf_tok = extract_csrf_token(settings_html)
    wl_resp = auth_client.post(
        "/settings/whitelist",
        data={"csrf_token": csrf_tok, "enabled": "1"},
        follow_redirects=True,
    )
    assert wl_resp.status_code == 200
    assert "Modo Lista Blanca Estricta activado" in wl_resp.get_data(as_text=True)

    monkeypatch.setattr("app.routes.settings.restart_intermediary_proxy_server", lambda flask_app=None: True)
    rp_resp = auth_client.post(
        "/settings/restart-proxy",
        data={"csrf_token": csrf_tok},
        follow_redirects=True,
    )
    assert rp_resp.status_code == 200
    assert "Proxy Intermediario reiniciado correctamente" in rp_resp.get_data(as_text=True)

    # Balance estructural HTML en todos los modulos principales
    void_tags = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    class _TagBalanceParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack = []
            self.errors = []

        def handle_starttag(self, tag, attrs):
            if tag not in void_tags:
                self.stack.append(tag)

        def handle_endtag(self, tag):
            if tag in void_tags:
                return
            if not self.stack:
                self.errors.append(f"Cierre sin apertura: </{tag}>")
                return
            if self.stack[-1] == tag:
                self.stack.pop()
            else:
                self.errors.append(f"Desajuste: esperado </{self.stack[-1]}>, recibido </{tag}>")

    for route in ("/", "/devices/", "/network/", "/policies/", "/schedules/", "/audit/", "/users/", "/settings/"):
        resp = auth_client.get(route)
        assert resp.status_code == 200, f"Ruta fallo: {route}"
        parser = _TagBalanceParser()
        parser.feed(resp.get_data(as_text=True))
        assert not parser.errors, f"Errores HTML en {route}: {parser.errors[:5]}"
        assert not parser.stack, f"Etiquetas abiertas sin cerrar en {route}: {parser.stack[-5:]}"


@pytest.mark.parametrize("role_name", ["auditor", "operator"])
def test_non_admin_roles_cannot_toggle_whitelist_or_restart_proxy(client, app, role_name):
    """Verifica que auditor y operator reciban HTTP 403 al intentar alterar lista blanca o reiniciar proxy."""
    from app.services.user_service import create_user

    with app.app_context():
        create_user(
            username=f"usr_{role_name}_test",
            email=f"{role_name}@tesis.local",
            full_name=f"Usuario {role_name}",
            password="ClaveSeguraRole123!",
            role=role_name,
            is_active=True,
        )
    login_page = client.get("/auth/login").get_data(as_text=True)
    login_csrf = extract_csrf_token(login_page)
    login_ok = client.post(
        "/auth/login",
        data={"csrf_token": login_csrf, "username": f"usr_{role_name}_test", "password": "ClaveSeguraRole123!"},
        follow_redirects=True,
    )
    assert login_ok.status_code == 200
    role_csrf = extract_csrf_token(client.get("/settings/").get_data(as_text=True))
    assert client.post("/settings/whitelist", data={"csrf_token": role_csrf, "enabled": "0"}).status_code == 403
    assert client.post("/settings/restart-proxy", data={"csrf_token": role_csrf}).status_code == 403




