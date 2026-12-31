"""
Punto de entrada principal de la aplicacion web NetAdmin / NetGuard Home IP.
Inicia el servidor web Flask y el Proxy Intermediario HTTP/HTTPS en un mismo
proceso para compartir memoria, cache, version de politicas y cola de eventos.
"""

import os
from app import create_app
from app.extensions import db
from app.services.intermediary_proxy import start_intermediary_proxy_server
from app.services.network_probe_service import detect_local_network_info

app = create_app()


if __name__ == "__main__":
    with app.app_context():
        db.create_all()

    host = os.environ.get("FLASK_RUN_HOST", "0.0.0.0")
    port = int(os.environ.get("FLASK_RUN_PORT", "5000"))
    proxy_port = int(os.environ.get("NETGUARD_PROXY_PORT", "8888"))
    # Depurador desactivado por defecto para no exponer Werkzeug debugger en la LAN
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"

    net_info = detect_local_network_info(port=port)
    server_ips = (net_info["local_ip"],) if net_info.get("is_lan_reachable") else ()
    proxy_srv = start_intermediary_proxy_server(
        app,
        host=host,
        port=proxy_port,
        flask_port=port,
        server_ips=server_ips,
    )

    print("\n============================================================")
    print(" NetAdmin (NetGuard Home IP) - Servidor Local Unificado")
    print(f" - PC Local           : http://127.0.0.1:{port}")
    if net_info.get("is_lan_reachable"):
        print(f" - Telefono WiFi      : {net_info['mobile_url']}")
        print(f" - Portal Cliente     : {net_info['client_status_url']}")
        print(f" - Archivo PAC        : {net_info['pac_url']}")
        print(f" - Recurso WPAD       : {net_info['wpad_url']}")
        if proxy_srv:
            print(f" - Proxy Intermediario: {net_info['local_ip']}:{proxy_port} (mismo proceso)")
        else:
            print(f" - Proxy Intermediario: NO INICIADO (revisar puerto {proxy_port})")
        print(f" - Subred Activa      : {net_info['network_scope']} (Gateway: {net_info['gateway_ip']})")
    print(f" - Modo Debug         : {'ACTIVO' if debug else 'DESACTIVADO (seguro)'}")
    print("============================================================\n")

    app.run(host=host, port=port, debug=debug, use_reloader=False, threaded=True)
