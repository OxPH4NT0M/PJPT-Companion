"""Scope guard: checks IPs, ranges and hostnames against the engagement scope.

Scope entries can be single IPs, CIDR blocks, ranges (10.0.0.1-10.0.0.50 or
10.0.0.1-50) or domain names (corp.local also covers dc01.corp.local).
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from typing import Callable, Iterable

Network = ipaddress.IPv4Network | ipaddress.IPv6Network

_DOMAIN_RE = re.compile(r"^(?:\*\.)?\.?([a-z0-9_-]+(?:\.[a-z0-9_-]+)*)\.?$")
_IPISH_RE = re.compile(r"[\d./:\s-]+")
_IP_TOKEN_RE = re.compile(
    r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2})|-(\d{1,3}(?:\.\d{1,3}){3}|\d{1,3}))?(?![\w.])"
)

SEVERITY = {"in": 0, "self": 0, "unknown": 1, "partial": 2, "out": 3, "excluded": 4, "invalid": 5}


@dataclass
class Verdict:
    target: str
    status: str  # in | self | unknown | partial | out | excluded | invalid
    reason: str

    @property
    def ok(self) -> bool:
        return self.status in ("in", "self")

    def as_dict(self) -> dict:
        return {"target": self.target, "status": self.status, "reason": self.reason, "ok": self.ok}


def parse_networks(entry: str) -> list[Network]:
    """Parse an IP, CIDR block or dash range into networks. Raises ValueError."""
    entry = entry.strip()
    if "/" in entry:
        return [ipaddress.ip_network(entry, strict=False)]
    if "-" in entry:
        start_s, end_s = (part.strip() for part in entry.split("-", 1))
        start = ipaddress.ip_address(start_s)
        if "." in end_s or ":" in end_s:
            end = ipaddress.ip_address(end_s)
        else:
            if start.version != 4:
                raise ValueError(f"Short ranges only work for IPv4: {entry}")
            end = ipaddress.ip_address(".".join(start_s.split(".")[:3] + [end_s]))
        if end.version != start.version or end < start:
            raise ValueError(f"Range end must come after its start: {entry}")
        return list(ipaddress.summarize_address_range(start, end))  # type: ignore[arg-type]
    return [ipaddress.ip_network(str(ipaddress.ip_address(entry)))]


def parse_entry(entry: str) -> tuple[str, object]:
    raw = entry.strip()
    if not raw or raw.startswith("#"):
        return ("skip", None)
    try:
        return ("nets", parse_networks(raw))
    except ValueError:
        if _IPISH_RE.fullmatch(raw):
            raise ValueError(f"Not a valid IP, range or CIDR: {raw}") from None
    match = _DOMAIN_RE.match(raw.lower())
    if not match:
        raise ValueError(f"Not a valid scope entry: {raw}")
    return ("domain", match.group(1))


def clean_entries(entries: Iterable[str]) -> list[str]:
    """Validate scope entries and drop blanks; raises ValueError on the first bad one."""
    cleaned = []
    for entry in entries:
        kind, _ = parse_entry(entry)
        if kind != "skip":
            cleaned.append(entry.strip())
    return cleaned


def worst(verdicts: list[Verdict], label: str | None = None) -> Verdict:
    pick = max(verdicts, key=lambda v: SEVERITY[v.status])
    return Verdict(label or pick.target, pick.status, pick.reason)


class Scope:
    def __init__(self, ranges: Iterable[str], exclusions: Iterable[str] = (), own: Iterable[str] = ()):
        nets, self.domains = self._load(ranges)
        self.nets = list(ipaddress.collapse_addresses([n for n in nets if n.version == 4])) + list(
            ipaddress.collapse_addresses([n for n in nets if n.version == 6])
        )
        self.ex_nets, self.ex_domains = self._load(exclusions)
        self.own = set()
        for item in own:
            try:
                self.own.add(ipaddress.ip_address(str(item).strip()))
            except ValueError:
                continue

    @staticmethod
    def _load(entries: Iterable[str]) -> tuple[list[Network], list[str]]:
        nets: list[Network] = []
        domains: list[str] = []
        for entry in entries:
            kind, value = parse_entry(entry)
            if kind == "nets":
                nets.extend(value)  # type: ignore[arg-type]
            elif kind == "domain":
                domains.append(value)  # type: ignore[arg-type]
        return nets, domains

    @property
    def empty(self) -> bool:
        return not self.nets and not self.domains

    def check_network(self, net: Network, label: str | None = None) -> Verdict:
        label = label or str(net)
        if net.num_addresses == 1:
            addr = net.network_address
            if addr.is_loopback or addr in self.own:
                return Verdict(label, "self", "Your own machine")
        for ex in self.ex_nets:
            if ex.version == net.version and net.overlaps(ex):
                if net.subnet_of(ex):  # type: ignore[arg-type]
                    return Verdict(label, "excluded", f"Excluded by {ex}")
                return Verdict(label, "partial", f"Range includes excluded addresses ({ex})")
        same = [n for n in self.nets if n.version == net.version]
        if any(net.subnet_of(n) for n in same):  # type: ignore[arg-type]
            return Verdict(label, "in", "In scope")
        if any(net.overlaps(n) for n in same):
            return Verdict(label, "partial", "Only part of this range is in scope")
        if self.empty:
            return Verdict(label, "out", "No scope ranges have been entered yet")
        return Verdict(label, "out", "Not in any scope range")

    def check_hostname(self, name: str) -> Verdict:
        host = name.strip().lower().rstrip(".")
        for domain in self.ex_domains:
            if host == domain or host.endswith("." + domain):
                return Verdict(name, "excluded", f"Excluded by {domain}")
        for domain in self.domains:
            if host == domain or host.endswith("." + domain):
                return Verdict(name, "in", f"In scope via {domain}")
        return Verdict(name, "unknown", "Hostname isn't covered by a scope domain, so it can't be verified")

    def check_target(self, target: str, resolve: Callable[[str], str | None] | None = None) -> list[Verdict]:
        verdicts = []
        for token in re.split(r"[\s,]+", target.strip()):
            if not token:
                continue
            try:
                nets = parse_networks(token)
            except ValueError:
                nets = None
            if nets is not None:
                verdicts.append(worst([self.check_network(n, token) for n in nets], token))
                continue
            if _IPISH_RE.fullmatch(token):
                verdicts.append(Verdict(token, "invalid", "Not a valid IP, range or CIDR"))
                continue
            verdict = self.check_hostname(token)
            if verdict.status == "unknown" and resolve:
                ip = resolve(token)
                if ip:
                    verdict = self.check_network(ipaddress.ip_network(ip), token)
                    verdict.reason += f" (resolved to {ip} from your host list)"
            verdicts.append(verdict)
        return verdicts

    def check_command(self, command: str) -> list[Verdict]:
        """Check every IPv4 address, CIDR or range that appears in a command line."""
        seen: dict[str, Verdict] = {}
        for match in _IP_TOKEN_RE.finditer(command):
            token = match.group(0)
            if token in seen:
                continue
            try:
                nets = parse_networks(token)
            except ValueError:
                seen[token] = Verdict(token, "invalid", "Not a valid IP, range or CIDR")
                continue
            seen[token] = worst([self.check_network(n, token) for n in nets], token)
        return list(seen.values())
