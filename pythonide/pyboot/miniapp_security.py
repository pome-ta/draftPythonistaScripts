"""Per-MiniApp capability policy and auditable compatibility profile.

The runner configures this module from the immutable MiniApp manifest before
executing user code.  Existing apps with no declaration keep the legacy
profile; a present declaration (including ``[]``) is least-privilege.
"""

from __future__ import annotations

import builtins
import functools
import importlib
import importlib.util
import json
import os
import threading
import time
from urllib.parse import urlparse, urlsplit

import miniapp_execution_context as _execution_context
from _native_bridge_contract import HTTP_SERVER_LIMITS, HTTP_SERVER_POLICIES


_PROFILE_ENV = "PYTHONIDE_MINIAPP_CAPABILITY_PROFILE"
_CAPABILITIES_ENV = "PYTHONIDE_MINIAPP_CAPABILITIES_JSON"
_HOSTS_ENV = "PYTHONIDE_MINIAPP_NETWORK_HOSTS_JSON"
_ACTIVE_ENV = "PYTHONIDE_MINIAPP_ACTIVE"
_LOCAL_HTTP_BIND_HOST = str(HTTP_SERVER_POLICIES["bindHost"])
_LOCAL_HTTP_HOST_SUFFIX = str(HTTP_SERVER_POLICIES["browserHostSuffix"])
_LOCAL_HTTP_TOKEN_HEX_LENGTH = int(HTTP_SERVER_LIMITS["accessTokenHexLength"])


def _env(name, default=None):
    return _execution_context.get(name, default)

_AUDIT_LOCK = threading.RLock()
_AUDIT_LIMIT = 512
_AUDIT_BY_SESSION = {}
_LOCAL_HTTP_GRANT_LOCK = threading.RLock()
_LOCAL_HTTP_GRANT_BY_SESSION = {}
_GUARD_LOCK = threading.RLock()
_GUARD_OWNERS = set()
_ORIGINAL_IMPORT = None
_ORIGINAL_IMPORT_MODULE = None

_CONTRACT_PATH = os.path.join(
    os.path.dirname(__file__), "miniapp_capability_contract.json"
)
_TRUSTED_RUNTIME_ROOT = os.path.realpath(os.path.dirname(__file__))
with open(_CONTRACT_PATH, "r", encoding="utf-8") as _contract_file:
    _CONTRACT = json.load(_contract_file)


class MiniAppCapabilityError(PermissionError):
    """Raised when a declared MiniApp profile does not grant an operation."""


_CAPABILITY_ALIASES = {
    alias: item["name"]
    for item in _CONTRACT["capabilities"]
    for alias in item.get("aliases", ())
}
_LEGACY_DENIED_CAPABILITIES = frozenset(
    _CAPABILITY_ALIASES.get(
        str(item).strip().lower().replace("-", "_"),
        str(item).strip().lower().replace("-", "_"),
    )
    for item in _CONTRACT.get("legacy_denied_capabilities", ())
)

# Import checks are the compatibility-facing first line of enforcement.  The
# same vocabulary is also consumed by URL/file adapters and can be enforced by
# individual native bridges without inventing module-specific policy names.
_MODULE_CAPABILITIES = {
    name: {
        "all_of": tuple(requirements.get("all_of", ())),
        "any_of": tuple(requirements.get("any_of", ())),
    }
    for name, requirements in _CONTRACT["module_requirements"].items()
}
_LEGACY_NETWORK_SCHEMES = frozenset(_CONTRACT["network"]["legacy_schemes"])
_DECLARED_NETWORK_SCHEMES = frozenset(_CONTRACT["network"]["declared_schemes"])
_HOST_GRANT_IMPORT_MODULES = frozenset(
    str(item) for item in _CONTRACT.get("host_grant_import_modules", ())
)
_MAX_NETWORK_HOST_RULES = int(_CONTRACT["network"]["maximum_host_rules"])
_MAX_NETWORK_HOST_RULES_UTF8_BYTES = int(
    _CONTRACT["network"]["maximum_host_rules_utf8_bytes"]
)


def _network_host_values():
    raw = _env(_HOSTS_ENV, "null")
    try:
        decoded = json.loads(raw)
    except Exception:
        return (), False
    if decoded is None:
        return (), True
    if not isinstance(decoded, list) or len(decoded) > _MAX_NETWORK_HOST_RULES:
        return (), False
    values = []
    utf8_bytes = 0
    for item in decoded:
        value = str(item).strip()
        if not value:
            continue
        utf8_bytes += len(value.encode("utf-8", errors="strict"))
        if utf8_bytes > _MAX_NETWORK_HOST_RULES_UTF8_BYTES:
            return (), False
        values.append(value)
    return tuple(values), True


def _json_array(name):
    raw = _env(name, "null")
    try:
        value = json.loads(raw)
    except Exception:
        value = None
    if not isinstance(value, list):
        return None
    return tuple(str(item).strip() for item in value if str(item).strip())


def profile():
    if _env(_ACTIVE_ENV) != "1":
        return "host"
    explicit = _env(_PROFILE_ENV, "").strip().lower()
    if explicit in {"legacy", "declared"}:
        return explicit
    return "declared" if _json_array(_CAPABILITIES_ENV) is not None else "legacy"


def declared_capabilities():
    values = _json_array(_CAPABILITIES_ENV)
    if values is None:
        return None
    return frozenset(_normalize(item) for item in values)


def allowed_network_hosts():
    values, valid = _network_host_values()
    if not valid:
        return frozenset()
    return frozenset(item.lower().rstrip(".") for item in values)


def network_host_policy_is_valid():
    return _network_host_values()[1]


def network_host_rule_limits():
    return _MAX_NETWORK_HOST_RULES, _MAX_NETWORK_HOST_RULES_UTF8_BYTES


def environment_keys():
    return tuple(_CONTRACT["environment_keys"])


def _normalize(capability):
    value = str(capability).strip().lower().replace("-", "_")
    return _CAPABILITY_ALIASES.get(value, value)


def allows(capability):
    required = _normalize(capability)
    if required in _CONTRACT.get("retired_capabilities", ()):
        return False
    current_profile = profile()
    if current_profile == "host":
        return True
    required = _normalize(capability)
    if current_profile == "legacy":
        return required not in _LEGACY_DENIED_CAPABILITIES
    return required in (declared_capabilities() or ())


def allows_any(capabilities):
    return any(allows(item) for item in capabilities)


def allows_all(capabilities):
    return all(allows(item) for item in capabilities)


def _record(capability, operation, decision, detail=""):
    identity = _session_identity()
    record = {
        "timestamp": time.time(),
        "app_id": _env("PYTHONIDE_MINIAPP_ID", ""),
        "generation": _env("PYTHONIDE_MINIAPP_GENERATION", ""),
        "profile": profile(),
        "capability": str(capability),
        "operation": str(operation),
        "decision": str(decision),
        "detail": str(detail)[:256],
    }
    with _AUDIT_LOCK:
        records = _AUDIT_BY_SESSION.setdefault(identity, [])
        records.append(record)
        if len(records) > _AUDIT_LIMIT:
            del records[:len(records) - _AUDIT_LIMIT]
    try:
        import appui_diagnostics
        appui_diagnostics.record("capability.audit", **record)
    except Exception:
        pass


def require(capability, operation="use", detail=""):
    if allows(capability):
        _record(capability, operation, "allowed", detail)
        return True
    _record(capability, operation, "denied", detail)
    raise MiniAppCapabilityError(
        f"MiniApp capability '{_normalize(capability)}' is required for {operation}. "
        "Add it to miniapp.json capabilities or keep the legacy profile."
    )


def _host_matches(host, rule):
    if rule.startswith("*."):
        suffix = rule[1:]
        return host.endswith(suffix) and host != suffix[1:]
    return host == rule


def _split_http_url(url):
    """Return a normalized HTTP URL tuple or ``None`` without leaking errors."""
    try:
        raw = str(url)
        if raw != raw.strip():
            return None
        parsed = urlsplit(raw)
        hostname = parsed.hostname.lower() if parsed.hostname else ""
        if (
            parsed.scheme.lower() != "http"
            or parsed.username is not None
            or parsed.password is not None
            or not hostname
            or hostname.endswith(".")
            or parsed.port is None
        ):
            return None
        return (
            parsed,
            hostname,
            int(parsed.port),
        )
    except (TypeError, ValueError):
        return None


def _parse_local_http_server_grant(browser_url, universal_url):
    browser = _split_http_url(browser_url)
    universal = _split_http_url(universal_url)
    if browser is None or universal is None:
        return None
    browser_parts, browser_host, browser_port = browser
    universal_parts, universal_host, universal_port = universal
    suffix = _LOCAL_HTTP_HOST_SUFFIX
    if (
        not browser_host.endswith(suffix)
        or browser_parts.path not in {"", "/"}
        or browser_parts.query
        or browser_parts.fragment
        or universal_host != _LOCAL_HTTP_BIND_HOST
        or universal_port != browser_port
        or universal_parts.query
        or universal_parts.fragment
    ):
        return None
    token = browser_host[:-len(suffix)]
    if (
        len(token) != _LOCAL_HTTP_TOKEN_HEX_LENGTH
        or any(character not in "0123456789abcdef" for character in token)
        or universal_parts.path != f"/{token}/"
    ):
        return None
    return {
        "browser_host": browser_host,
        "port": browser_port,
        "universal_host": universal_host,
        "universal_prefix": f"/{token}",
    }


def _register_local_http_server_grant(browser_url, universal_url):
    """Bind both native server URLs to the current declared run identity."""
    identity = _session_identity()
    grant = _parse_local_http_server_grant(browser_url, universal_url)
    if (
        profile() != "declared"
        or not allows("network")
        or not all(identity)
        or grant is None
    ):
        return False
    with _LOCAL_HTTP_GRANT_LOCK:
        # The embedded interpreter has one active MiniApp. Pruning stale
        # identities here prevents an interrupted lifecycle from accumulating
        # unreachable grants even before normal uninstall cleanup runs.
        _LOCAL_HTTP_GRANT_BY_SESSION.clear()
        _LOCAL_HTTP_GRANT_BY_SESSION[identity] = grant
    _record(
        "network",
        "register local HTTP server grant",
        "allowed",
        "browser_origin+universal_path",
    )
    return True


def _revoke_local_http_server_grant(identity=None, reason="stopped"):
    """Revoke this run's local grant; safe to call repeatedly."""
    identity = _session_identity() if identity is None else tuple(identity)
    with _LOCAL_HTTP_GRANT_LOCK:
        removed = _LOCAL_HTTP_GRANT_BY_SESSION.pop(identity, None)
    if removed is not None:
        _record(
            "network",
            "revoke local HTTP server grant",
            "allowed",
            str(reason)[:128],
        )
        return True
    return False


def _allows_local_http_server_url(url):
    split = _split_http_url(url)
    if split is None:
        return False
    parsed, host, port = split
    identity = _session_identity()
    with _LOCAL_HTTP_GRANT_LOCK:
        grant = _LOCAL_HTTP_GRANT_BY_SESSION.get(identity)
        if grant is None:
            return False
        grant = dict(grant)
    if port != grant["port"]:
        return False
    if host == grant["browser_host"]:
        return True
    if host != grant["universal_host"]:
        return False
    prefix = grant["universal_prefix"]
    return parsed.path == prefix or parsed.path.startswith(prefix + "/")


def allows_network_url(url):
    try:
        parsed = urlparse(str(url))
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").lower().rstrip(".")
        # Accessing `.port` is deliberately part of validation: urllib raises
        # for malformed/non-numeric ports, which must be a policy denial rather
        # than an adapter-visible parser exception.
        _ = parsed.port
    except (TypeError, ValueError):
        return False
    if profile() in {"host", "legacy"}:
        return scheme in _LEGACY_NETWORK_SCHEMES and bool(host)
    if not allows("network") or not host:
        return False
    if scheme == "http" and _allows_local_http_server_url(url):
        return True
    if scheme not in _DECLARED_NETWORK_SCHEMES:
        return False
    return any(_host_matches(host, rule) for rule in allowed_network_hosts())


def require_network_url(url, operation="network request"):
    if allows_network_url(url):
        _record("network", operation, "allowed", _redacted_url(url))
        return True
    _record("network", operation, "denied", _redacted_url(url))
    raise MiniAppCapabilityError(
        "This MiniApp is not allowed to access the requested URL. Declared "
        "profiles require HTTPS and an allowedNetworkHosts entry, or a current "
        "http_server URL created by the same MiniApp run."
    )


def require_file_path(
    path,
    operation="file access",
    *,
    write=False,
    allow_root_directory=False,
):
    """Validate a path against the run's workspace or transient read grants."""
    if profile() in {"host", "legacy"}:
        return os.path.realpath(os.path.abspath(os.fspath(path)))
    target = os.path.realpath(os.path.abspath(os.fspath(path)))
    external_root_value = _env(
        "PYTHONIDE_MINIAPP_EXTERNAL_INPUT_ROOT", ""
    )
    external_root = (
        os.path.realpath(os.path.abspath(external_root_value))
        if external_root_value else ""
    )
    try:
        is_external_input = (
            not write
            and bool(external_root)
            and (target != external_root or allow_root_directory)
            and os.path.commonpath((target, external_root)) == external_root
        )
    except (OSError, ValueError):
        is_external_input = False
    if is_external_input:
        _record("external_input", operation, "allowed", "launch_request_path")
        return target
    if not allows("file_system"):
        _record("file_system", operation, "denied", "capability_missing")
        raise MiniAppCapabilityError(
            f"MiniApp capability 'file_system' is required for {operation}."
        )
    data_root_value = _env("PYTHONIDE_MINIAPP_DATA_DIR", "")
    package_root_value = _env("PYTHONIDE_MINIAPP_SOURCE_DIR", "")
    legacy_root_value = _env("PYTHONIDE_MINIAPP_DIR", "")
    if write:
        # New hosts issue a stable, app-ID-scoped data directory. The legacy
        # workspace fallback keeps declared MiniApps usable on older hosts.
        root_values = [data_root_value or legacy_root_value]
    else:
        root_values = [package_root_value, data_root_value, legacy_root_value]
    roots = []
    for value in root_values:
        if not value:
            continue
        root = os.path.realpath(os.path.abspath(value))
        if root not in roots:
            roots.append(root)
    valid = False
    selected_root = ""
    for root in roots:
        try:
            contained = os.path.commonpath((target, root)) == root
        except (OSError, ValueError):
            contained = False
        if contained and (
            target != root or (allow_root_directory and not write)
        ):
            valid = True
            selected_root = root
            break
    if valid and write and os.path.lexists(target):
        valid = os.path.isfile(target) and not os.path.islink(target)
    if not valid:
        _record("file_system", operation, "denied", "outside_workspace")
        raise MiniAppCapabilityError(
            "Declared MiniApps may write only inside their private data "
            "directory and may read only package, data, or explicit grant paths."
        )
    detail = "private_data_path" if selected_root and selected_root == (
        os.path.realpath(os.path.abspath(data_root_value))
        if data_root_value else ""
    ) else "package_path"
    _record("file_system", operation, "allowed", detail)
    return target


def workspace_relative_write_path(path):
    """Return a declared MiniApp write path relative to its private data root.

    The absolute path remains the compatibility contract for older hosts. New
    native bridges use this relative value to resolve the destination from the
    descriptor-backed authority captured for the current run, avoiding a
    second, independently-normalized absolute-path comparison.
    """
    if profile() in {"host", "legacy"}:
        return None
    root_value = _env("PYTHONIDE_MINIAPP_DATA_DIR", "")
    if not root_value:
        # Older hosts do not publish a distinct private-data root and also do
        # not understand the relative destination field.
        return None
    try:
        raw_path = os.fspath(path)
        if not isinstance(raw_path, str):
            raise TypeError("MiniApp native paths must be strings")
        target = os.path.realpath(os.path.abspath(raw_path))
        root = os.path.realpath(os.path.abspath(root_value))
        contained = target != root and os.path.commonpath((target, root)) == root
        relative = os.path.relpath(target, root) if contained else ""
    except (OSError, TypeError, ValueError):
        relative = ""
    components = relative.split(os.sep) if relative else []
    try:
        relative_size = len(relative.encode("utf-8", errors="strict"))
        component_sizes = [
            len(component.encode("utf-8", errors="strict"))
            for component in components
        ]
    except UnicodeEncodeError:
        relative_size = 4_097
        component_sizes = []
    if (
        not components
        or relative_size > 4_096
        or len(component_sizes) != len(components)
        or any(
            not component
            or component in {".", ".."}
            or "\x00" in component
            or "/" in component
            or "\\" in component
            or component_size > 255
            for component, component_size in zip(components, component_sizes)
        )
    ):
        raise MiniAppCapabilityError(
            "The MiniApp write destination cannot be represented safely "
            "relative to its private data directory."
        )
    return "/".join(components)


def _redacted_url(url):
    try:
        parsed = urlparse(str(url))
        host = parsed.hostname
        parsed_port = parsed.port
    except (TypeError, ValueError):
        return "<invalid-url>"
    if not parsed.scheme or not host:
        return "<invalid-url>"
    normalized_host = host.lower()
    path = parsed.path
    localhost_suffix = _LOCAL_HTTP_HOST_SUFFIX
    if (
        normalized_host.endswith(localhost_suffix)
        and _looks_like_local_http_token(
            normalized_host[:-len(localhost_suffix)]
        )
    ):
        normalized_host = "<local-http>"
    elif normalized_host == _LOCAL_HTTP_BIND_HOST:
        segments = path.split("/")
        if len(segments) > 1 and _looks_like_local_http_token(segments[1]):
            segments[1] = "<local-http>"
            path = "/".join(segments)
    port = f":{parsed_port}" if parsed_port else ""
    return f"{parsed.scheme.lower()}://{normalized_host}{port}{path}"


def _looks_like_local_http_token(value):
    return len(value) == _LOCAL_HTTP_TOKEN_HEX_LENGTH and all(
        character in "0123456789abcdef" for character in value.lower()
    )


def audit_snapshot():
    """Return only the current MiniApp's bounded diagnostic audit."""
    with _AUDIT_LOCK:
        return tuple(
            dict(item) for item in _AUDIT_BY_SESSION.get(_session_identity(), ())
        )


def clear_audit():
    """Clear the caller's diagnostic copy; host diagnostics remain separate."""
    with _AUDIT_LOCK:
        _AUDIT_BY_SESSION.pop(_session_identity(), None)


def _session_identity():
    return (
        _env("PYTHONIDE_MINIAPP_ID", ""),
        _env("PYTHONIDE_MINIAPP_GENERATION", ""),
    )


def _is_trusted_runtime_importer(importer_globals):
    if not isinstance(importer_globals, dict):
        return False
    source = importer_globals.get("__file__")
    if not source:
        return False
    try:
        resolved = os.path.realpath(os.path.abspath(os.fspath(source)))
        return os.path.commonpath((resolved, _TRUSTED_RUNTIME_ROOT)) == _TRUSTED_RUNTIME_ROOT
    except (OSError, TypeError, ValueError):
        return False


def _check_module_import(name, operation, importer_globals=None):
    root = str(name).lstrip(".").split(".", 1)[0]
    contract = _MODULE_CAPABILITIES.get(root)
    if not contract:
        return
    # Platform adapters such as network.py legitimately use ctypes internally;
    # granting `network` must not force user code to also receive raw FFI. The
    # adapter's Swift bridge remains the authoritative operation boundary.
    if root in {"ctypes", "_ctypes"} and _is_trusted_runtime_importer(importer_globals):
        return
    all_of = contract["all_of"]
    any_of = contract["any_of"]
    accepted = allows_all(all_of) and (not any_of or allows_any(any_of))
    if (
        not accepted
        and root in _HOST_GRANT_IMPORT_MODULES
        and _env("PYTHONIDE_MINIAPP_EXTERNAL_INPUT_ROOT", "").strip()
    ):
        # Import itself is harmless. These adapters validate every source and
        # destination again at operation time, and the native broker is the
        # authority for the host-issued read-only root. This permits inspecting
        # a shared IPA without granting general workspace writes.
        _record("external_input", operation, "allowed", "host_read_grant")
        return
    required = all_of + any_of
    if profile() == "declared" and not accepted:
        _record("|".join(required), operation, "denied")
        clauses = []
        if all_of:
            clauses.append("all of: " + ", ".join(all_of))
        if any_of:
            clauses.append("one of: " + ", ".join(any_of))
        raise MiniAppCapabilityError(
            f"MiniApp import '{root}' requires {'; '.join(clauses)}"
        )
    _record("|".join(required), operation, "allowed")


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    _check_module_import(name, f"import {name}", globals)
    return _ORIGINAL_IMPORT(name, globals, locals, fromlist, level)


def _guarded_import_module(name, package=None):
    absolute_name = str(name)
    if absolute_name.startswith("."):
        absolute_name = importlib.util.resolve_name(absolute_name, package)
    _check_module_import(absolute_name, f"importlib.import_module {absolute_name}")
    return _ORIGINAL_IMPORT_MODULE(name, package)


def install_import_guard():
    """Acquire an identity-owned import-guard lease for this MiniApp run."""
    global _ORIGINAL_IMPORT, _ORIGINAL_IMPORT_MODULE
    identity = _session_identity()
    with _GUARD_LOCK:
        if identity in _GUARD_OWNERS:
            return profile()
        if not _GUARD_OWNERS:
            _ORIGINAL_IMPORT = builtins.__import__
            _ORIGINAL_IMPORT_MODULE = importlib.import_module
            functools.update_wrapper(_guarded_import, _ORIGINAL_IMPORT)
            functools.update_wrapper(
                _guarded_import_module,
                _ORIGINAL_IMPORT_MODULE,
            )
            builtins.__import__ = _guarded_import
            importlib.import_module = _guarded_import_module
        _GUARD_OWNERS.add(identity)
    with _AUDIT_LOCK:
        _AUDIT_BY_SESSION[identity] = []
    return profile()


def uninstall_import_guard():
    """Release this run's lease and restore the process import function."""
    global _ORIGINAL_IMPORT, _ORIGINAL_IMPORT_MODULE
    identity = _session_identity()
    _revoke_local_http_server_grant(identity, reason="execution_context_ended")
    with _GUARD_LOCK:
        _GUARD_OWNERS.discard(identity)
        if not _GUARD_OWNERS and _ORIGINAL_IMPORT is not None:
            if builtins.__import__ is _guarded_import:
                builtins.__import__ = _ORIGINAL_IMPORT
            if importlib.import_module is _guarded_import_module:
                importlib.import_module = _ORIGINAL_IMPORT_MODULE
            _ORIGINAL_IMPORT = None
            _ORIGINAL_IMPORT_MODULE = None
    with _AUDIT_LOCK:
        _AUDIT_BY_SESSION.pop(identity, None)


__all__ = [
    "MiniAppCapabilityError",
    "profile",
    "declared_capabilities",
    "allowed_network_hosts",
    "environment_keys",
    "allows",
    "require",
    "allows_network_url",
    "require_network_url",
    "require_file_path",
    "audit_snapshot",
    "clear_audit",
    "install_import_guard",
    "uninstall_import_guard",
]
