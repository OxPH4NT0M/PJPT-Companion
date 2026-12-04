"""Parsers turn tool output into inventory records."""
from __future__ import annotations

PARSERS = {
    "none": "No parsing (output saved as evidence only)",
    "nmap_xml": "Nmap XML: hosts and open services",
}
