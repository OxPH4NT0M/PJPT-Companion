"""Parse Nmap XML output (-oX or -oA) into hosts and open services."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path


def parse_nmap_xml(path: Path) -> list[dict] | None:
    """Return hosts that are up, or None if the file isn't Nmap XML."""
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return None
    if root.tag != "nmaprun":
        return None

    hosts = []
    for host in root.findall("host"):
        state = host.find("status")
        if state is not None and state.get("state") != "up":
            continue
        ip = next((a.get("addr") for a in host.findall("address") if a.get("addrtype") in ("ipv4", "ipv6")), None)
        if not ip:
            continue

        names = [h.get("name") for h in host.findall("hostnames/hostname") if h.get("name")]
        os_match = host.find("os/osmatch")
        os_name = os_match.get("name", "") if os_match is not None else ""

        ports = []
        for port in host.findall("ports/port"):
            port_state = port.find("state")
            if port_state is None or port_state.get("state") != "open":
                continue
            svc = port.find("service")
            get = (lambda k: svc.get(k, "")) if svc is not None else (lambda k: "")
            if not os_name and get("ostype"):
                os_name = get("ostype")
            ports.append({
                "port": int(port.get("portid", "0")),
                "protocol": port.get("protocol", "tcp"),
                "name": get("name"),
                "product": get("product"),
                "version": " ".join(v for v in (get("version"), get("extrainfo")) if v),
            })
        hosts.append({"ip": ip, "hostname": names[0] if names else "", "os": os_name, "ports": ports})
    return hosts
