#!/usr/bin/env python3
"""HTTP mínimo de inet.

Responde el origen que ve el socket, ya traducido si el CE hizo NAT,
y la dirección local por la que entró el segmento. No reenvía entre
las dos interfaces: el proceso solo contesta en la que recibió.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Manejador(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, formato: str, *args) -> None:
        origen = self.client_address[0]
        print(f"origen={origen} {self.command} {self.path}", flush=True)

    def do_GET(self) -> None:  # noqa: N802
        local = self.connection.getsockname()[0]
        cuerpo = f"origen={self.client_address[0]} destino={local}\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)


def main() -> None:
    servidor = ThreadingHTTPServer(("0.0.0.0", 80), Manejador)
    print("inet escuchando 0.0.0.0:80", flush=True)
    servidor.serve_forever()


if __name__ == "__main__":
    main()
