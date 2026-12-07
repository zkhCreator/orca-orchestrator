"""Construct the minimal non-secret environment for synthetic AGY evaluation.

Inputs/Outputs: A mapping of environment variables yields an allowlisted copy.
Boundaries: Does not inspect credential files, log values, or modify the caller.
"""
import os
from urllib.parse import urlsplit


SAFE_NAMES = frozenset({
    "HOME", "PATH", "SHELL", "TMPDIR", "TMP", "TEMP", "LANG", "LC_ALL", "LC_CTYPE",
    "TERM", "COLORTERM", "NO_COLOR", "FORCE_COLOR", "USER", "LOGNAME",
    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "SYSTEMROOT", "WINDIR",
    "LOCALAPPDATA", "APPDATA",
})
PROXY_NAMES = frozenset({
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
})


def agent_environment(source=None):
    source = os.environ if source is None else source
    environment = {name: source[name] for name in SAFE_NAMES if name in source}
    for name in PROXY_NAMES:
        if name not in source:
            continue
        value = source[name]
        try:
            parsed = urlsplit(value)
            if parsed.username is not None or parsed.password is not None:
                continue
        except ValueError:
            continue
        environment[name] = value
    return environment
