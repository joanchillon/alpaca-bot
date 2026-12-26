"""Pinned packages (DECISIONS #44): the server and the GitHub runs install the same versions, all with hashes."""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("requirements.txt", "server/requirements.txt", "requirements-research.txt", "requirements-dev.txt")


def pins(name):
    text = open(os.path.join(ROOT, name), encoding="utf-8").read()
    found = dict(re.findall(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)", text, re.M))
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith(("#", "--hash"))]
    assert all("==" in l for l in lines if not l.startswith(" ")), f"{name}: every package needs an exact version"
    assert text.count("--hash=sha256:") >= len(found), f"{name}: every package needs its hashes"
    return found


def test_server_installs_what_the_bot_installs():
    a = open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8").read()
    b = open(os.path.join(ROOT, "server", "requirements.txt"), encoding="utf-8").read()
    assert a == b


def test_every_file_pinned_and_the_shared_packages_agree():
    seen = {}
    for name in FILES:
        for pkg, ver in pins(name).items():
            assert seen.setdefault(pkg.lower(), ver) == ver, f"{pkg} has two versions"
    assert "requests" in seen


def test_workflows_install_only_pinned_files_and_pin_actions():
    wf = os.path.join(ROOT, ".github", "workflows")
    for f in os.listdir(wf):
        text = open(os.path.join(wf, f), encoding="utf-8").read()
        for cmd in re.findall(r"pip install[^\n]*", text):
            assert re.fullmatch(r"pip install -q( --dry-run)? -r requirements(-research|-dev)?\.txt", cmd.strip()), f
        for use in re.findall(r"uses:\s*(\S+)", text):
            assert re.search(r"@[0-9a-f]{40}$", use), f"{f}: {use} is not pinned to a commit"
