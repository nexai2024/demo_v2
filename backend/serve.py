"""Container entrypoint: one uvicorn server listening on IPv4 and IPv6.

`uvicorn --host 0.0.0.0` binds IPv4 only, so a platform healthcheck that probes
the container's private IPv6 address gets `connect: connection refused` even
though the app is up. `--host ::` is not a safe replacement either: it is
dual-stack on a kernel with `ipv6.bindv6only=0` (Linux default) but IPv6-only
where that sysctl is 1 (macOS).

This binds both sockets explicitly and hands them to uvicorn, so IPv4 and IPv6
clients always reach the same app, on any host.
"""
import os
import socket

import uvicorn

from server import app


def _bind(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if family is socket.AF_INET6:
        # Keep the v6 socket to v6 only; the v4 socket above already covers v4.
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    sock.bind((host, port))
    sock.set_inheritable(True)
    return sock


def main() -> None:
    port = int(os.environ.get("PORT") or 8080)
    sockets = [_bind("0.0.0.0", port)]
    try:
        sockets.append(_bind("::", port))
    except OSError as exc:
        # No IPv6 on this host/namespace: IPv4 alone still serves every client
        # that reaches us through the platform proxy.
        print(f"serve: IPv6 bind failed ({exc}); serving IPv4 only", flush=True)
    # uvicorn does not log the bound address when it is handed sockets, so say
    # it here: this is the line to look for in container logs when a platform
    # probe reports that nothing is listening.
    print(f"serve: listening on 0.0.0.0:{port} (PORT={port})", flush=True)
    uvicorn.Server(uvicorn.Config(app)).run(sockets=sockets)


if __name__ == "__main__":
    main()
