import ipaddress

import pytest

from pjpt.scope import Scope, clean_entries, parse_networks


def net(s):
    return ipaddress.ip_network(s)


def test_parse_ranges():
    assert parse_networks("10.0.0.5") == [net("10.0.0.5/32")]
    assert parse_networks("10.0.0.0/24") == [net("10.0.0.0/24")]
    assert sum(n.num_addresses for n in parse_networks("10.0.0.1-50")) == 50
    assert sum(n.num_addresses for n in parse_networks("10.0.0.250-10.0.1.5")) == 12
    with pytest.raises(ValueError):
        parse_networks("10.0.0.50-10")


def test_clean_entries_rejects_bad_ips_but_accepts_domains():
    assert clean_entries(["10.0.0.0/24", "", "# comment", "corp.local"]) == ["10.0.0.0/24", "corp.local"]
    with pytest.raises(ValueError):
        clean_entries(["10.0.0.300"])


def test_check_network_and_exclusions():
    scope = Scope(["10.0.0.0/24"], ["10.0.0.1"], own=["10.10.14.2"])
    assert scope.check_network(net("10.0.0.5/32")).status == "in"
    assert scope.check_network(net("10.0.0.1/32")).status == "excluded"
    assert scope.check_network(net("10.0.0.0/24")).status == "partial"
    assert scope.check_network(net("10.0.1.5/32")).status == "out"
    assert scope.check_network(net("10.10.14.2/32")).status == "self"
    assert scope.check_network(net("127.0.0.1/32")).status == "self"


def test_adjacent_scope_blocks_cover_a_spanning_range():
    scope = Scope(["10.0.0.0/25", "10.0.0.128/25"])
    assert scope.check_network(net("10.0.0.0/24")).status == "in"


def test_hostnames():
    scope = Scope(["corp.local"], ["mail.corp.local"])
    assert scope.check_hostname("DC01.corp.local").status == "in"
    assert scope.check_hostname("mail.corp.local").status == "excluded"
    assert scope.check_hostname("example.com").status == "unknown"
    verdicts = Scope(["10.0.0.0/24"]).check_target("web01", resolve=lambda n: "10.0.0.7")
    assert verdicts[0].status == "in"


def test_check_command_finds_every_ip():
    scope = Scope(["10.0.0.0/24"])
    found = {v.target: v.status for v in scope.check_command("nmap -p 445 10.0.0.5 10.0.1.9 10.0.0.1-20 -oA out")}
    assert found == {"10.0.0.5": "in", "10.0.1.9": "out", "10.0.0.1-20": "in"}


def test_empty_scope_is_never_ok():
    verdict = Scope([]).check_network(net("10.0.0.5/32"))
    assert verdict.status == "out" and "No scope" in verdict.reason
