from pjpt.runner import placeholders, render
from pjpt.util import strip_ansi


def test_render_quotes_values_and_keeps_shell_expansions():
    tpl = "nmap {target} -oA out --script-args user={user} ${HOME} {missing}"
    assert placeholders(tpl) == ["target", "user", "missing"]
    out = render(tpl, {"target": "10.0.0.5, 10.0.0.6", "user": "a b;rm"})
    assert out == "nmap 10.0.0.5 10.0.0.6 -oA out --script-args user='a b;rm' ${HOME} {missing}"


def test_command_placeholder_is_inserted_raw():
    assert render("{command}", {"command": "echo hi | tee x"}) == "echo hi | tee x"


def test_strip_ansi_keeps_final_progress_line():
    assert strip_ansi("\x1b[32m[+]\x1b[0m ok\r\n10%\r50%\r100%\n") == "[+] ok\n100%\n"


def test_hotkeys_endpoint(client):
    res = client.get("/api/hotkeys").json()
    assert "capture --clipboard" in res["clipboard"] and "PYTHONPATH=" in res["screenshot"]
    assert all(line.startswith("xfconf-query") for line in res["xfce"])
