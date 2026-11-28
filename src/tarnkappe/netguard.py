"""Netzsperre: Tarnkappe darf nur mit dem eigenen Rechner oder dem Heimnetz sprechen.

Greift auf Socket-Ebene, damit auch Bibliotheken (Modell-Downloads, Telemetrie) nichts nach draußen senden."""
from __future__ import annotations

import ipaddress
import os
import socket

_installed = False


class BlockedConnection(ConnectionRefusedError):
    pass


def is_local(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not (ip.is_loopback or ip.is_private or ip.is_link_local):
            return False
    return bool(infos)


def install():
    global _installed
    if _installed:
        return
    os.environ.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
                       "DO_NOT_TRACK": "1"})
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def _check(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple):
            if not is_local(str(address[0])):
                raise BlockedConnection(f"Tarnkappe-Netzsperre: Verbindung zu {address[0]} blockiert")

    def connect(self, address):
        _check(self, address)
        return original_connect(self, address)

    def connect_ex(self, address):
        _check(self, address)
        return original_connect_ex(self, address)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    _installed = True
