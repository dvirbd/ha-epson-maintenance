"""Reject accidental household configuration or credentials before publishing."""

import ipaddress
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", ".venv", ".pytest_cache", ".ruff_cache", "__pycache__"}
NETWORKS = tuple(
    ipaddress.ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)
SECRET_PATTERNS = (
    r"gh[pousr]_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}",
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
)


def check():
    failures = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in SKIP for part in path.relative_to(ROOT).parts):
            continue
        if path.name in (".env", ".ha-token.xml", ".ha-token.dpapi") or path.suffix in (
            ".pem",
            ".key",
        ):
            failures.append(str(path.relative_to(ROOT)))
            continue
        data = path.read_bytes().decode("latin-1")
        # This scanner contains RFC1918 ranges by definition; no runtime file may.
        if path.resolve() != Path(__file__).resolve():
            for match in re.finditer(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", data):
                try:
                    address = ipaddress.ip_address(match.group())
                except ValueError:
                    continue
                if any(address in network for network in NETWORKS):
                    failures.append(str(path.relative_to(ROOT)))
                    break
        if any(re.search(pattern, data) for pattern in SECRET_PATTERNS):
            failures.append(str(path.relative_to(ROOT)))
    if failures:
        raise SystemExit("Privacy check failed in files: " + ", ".join(sorted(set(failures))))
    print(
        "Privacy check passed: no private IP configuration, certificate files or credential patterns."
    )


if __name__ == "__main__":
    check()
