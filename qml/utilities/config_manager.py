#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# Ferry - rclone configuration manager.
# Creates/updates the account remote via rclone's non-interactive config
# state machine (handles the seafile 2FA question), keeps rclone.conf
# encrypted with the password from the credential store, and runs the
# connection test.
#
# SPDX-License-Identifier: Apache-2.0

import json
import os
import re
import threading
import time

import backend_manager
import common
import credential_store
import settings_manager
import ssh_hostkey

try:
    import pyotherside
    HAVE_PYOTHERSIDE = True
except ImportError:
    HAVE_PYOTHERSIDE = False

log = common.make_logger("config")

# One server account: a single, fixed remote name.
REMOTE_NAME = "ferry"
_MAX_STATE_STEPS = 12

# rclone options that hold a secret and go through --obscure. Most backends
# call the password "pass"; rclone's filen backend calls it "password" and
# has an "api_key" next to it, protondrive a mailbox password and a 2FA
# secret. A secret written without --obscure would be stored as given - and
# rclone, which reveals it on use, could not read it.
_SECRET_OPTIONS = ("pass", "password", "api_key", "mailbox_password",
                   "otp_secret_key")

# The rclone options a stored login password may sit under (see above).
_PASSWORD_OPTIONS = ("pass", "password")


def _status(message):
    """Push a progress message to the UI and the log."""
    log("status: %s" % message)
    if HAVE_PYOTHERSIDE:
        pyotherside.send("account-status", message)


def rclone_conf_path():
    return os.path.join(common.config_dir(), "rclone.conf")


def is_config_encrypted():
    path = rclone_conf_path()
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.readline().startswith("# Encrypted rclone configuration File")
    except OSError:
        return False


# Process cache for the parsed configuration state. 'rclone config dump' is
# the most repeated call in the app - opening the settings or the account
# page asks for the account summary several times, and each call spawns an
# rclone process. The cache key is the rclone.conf fingerprint, so a config
# rewritten by rclone invalidates it by itself; the write paths below drop it
# explicitly as well (a rewrite within the same mtime tick would go unnoticed).
_CACHE_LOCK = threading.Lock()
_config_cache = {"key": None, "rc": -1, "out": "", "encrypted": False}


def _conf_fingerprint():
    try:
        st = os.stat(rclone_conf_path())
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def invalidate_config_cache():
    """Forget the cached config dump (after any write to rclone.conf)."""
    with _CACHE_LOCK:
        _config_cache["key"] = None


def _config_state():
    """Return (rc, dump_output, encrypted, from_cache) of the rclone.conf."""
    fingerprint = _conf_fingerprint()
    if fingerprint is None:
        return -2, "no configuration file", False, False
    with _CACHE_LOCK:
        if _config_cache["key"] == fingerprint:
            log("config dump served from cache")
            return (_config_cache["rc"], _config_cache["out"],
                    _config_cache["encrypted"], True)
    encrypted = is_config_encrypted()
    rc, out = _run_rclone(["config", "dump"], timeout=30)
    if rc == 0:
        with _CACHE_LOCK:
            _config_cache.update({"key": fingerprint, "rc": rc, "out": out,
                                  "encrypted": encrypted})
    else:
        invalidate_config_cache()
    return rc, out, encrypted, False


def _rclone_env():
    env = {}
    password = credential_store.get_config_password(create=False)
    if password:
        env["RCLONE_CONFIG_PASS"] = password
    # Host key verification for SFTP, for every rclone call this app makes.
    # The remote written by backends/sftp.py carries the same setting; the
    # environment covers accounts that were saved before it did - without it
    # rclone would silently accept any host key on those (see ssh_hostkey).
    env["RCLONE_SFTP_KNOWN_HOSTS_FILE"] = ssh_hostkey.ensure_file()
    algorithms = ssh_hostkey.trusted_algorithms()
    if algorithms:
        # Which of its host keys the server should present. Without this
        # rclone asks for the algorithm its SSH library prefers, which is
        # rarely the one Ferry trusted - see ssh_hostkey.key_algorithms.
        # rclone reads an option from the environment *before* the config
        # file, so this is more than the fallback for accounts written
        # before the remote carried the option: it has to name something the
        # stored keys can verify, which is why it comes out of the same file
        # instead of being a fixed list.
        env["RCLONE_SFTP_HOST_KEY_ALGORITHMS"] = algorithms
    if settings_manager.get("insecure_tls"):
        # The "Accept self-signed certificates" switch of the account form.
        # Set here rather than written into the remote: this function feeds
        # every rclone process the app starts - the config commands, the
        # remote browser, the sync engine and the background helper - so the
        # switch cannot be in effect for the setup and missing for a sync.
        # Two variables, because they are two different checks: the global
        # one covers everything speaking HTTPS (webdav/Nextcloud, Seafile),
        # while rclone's ftp backend builds its own TLS configuration and
        # only reads its own option.
        env["RCLONE_NO_CHECK_CERTIFICATE"] = "true"
        env["RCLONE_FTP_NO_CHECK_CERTIFICATE"] = "true"
    # FTPS uploads stay on TLS 1.2. With TLS 1.3 the server sends session
    # tickets on the data connection, which an upload never reads; closing it
    # with unread data resets the connection, and a server that is still
    # busy reading answers "426 Data connection: ..." after the file was sent
    # completely (seen with Synology's FTP server). Set here rather than in
    # backends/ftp.py so that existing accounts get it too. No effect on
    # plain FTP or any other backend.
    env["RCLONE_FTP_DISABLE_TLS13"] = "true"
    return env


def _run_rclone(args, timeout=60, input_text=None, log_args=True):
    rclone, origin = common.find_rclone()
    if not rclone:
        return -2, "rclone binary %s" % origin
    os.makedirs(common.config_dir(), exist_ok=True)
    # --ask-password=false: without it rclone would prompt interactively for
    # the config password when RCLONE_CONFIG_PASS is unavailable and block
    # until the timeout.
    cmd = [rclone, "--config", rclone_conf_path(), "--ask-password=false"] + args
    return common.run_cmd(cmd, timeout=timeout, input_text=input_text,
                          env_extra=_rclone_env(), logger=log, log_args=log_args)


def run_rclone(args, timeout=60, input_text=None, log_args=True):
    """Public wrapper for other modules (remote browser, sync engine)."""
    return _run_rclone(args, timeout=timeout, input_text=input_text,
                       log_args=log_args)


def build_rclone_command(args):
    """Return (cmd_list, env) for long-running rclone processes (Popen)."""
    rclone, origin = common.find_rclone()
    if not rclone:
        raise RuntimeError("rclone binary %s" % origin)
    env = os.environ.copy()
    env.update(_rclone_env())
    return [rclone, "--config", rclone_conf_path(), "--ask-password=false"] + args, env


def friendly_error(output, fallback=None):
    """Public alias for UI-facing error mapping.

    fallback names the operation that failed ("Sync failed - ...") for the
    case where nothing in the output is recognised; without it the message
    stays generic. It used to read "Connection test failed" everywhere,
    which was wrong for every caller except the connection test itself.
    """
    return _friendly_error(output, fallback)


def _parse_json(output):
    """Extract the JSON object from rclone output (may be prefixed by
    NOTICE log lines)."""
    start = output.find("{")
    end = output.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(output[start:end + 1])
    except ValueError:
        return None


def _format_answer(value):
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


def _resolve_answer(option, values, backend):
    """Find the answer for an interactive rclone config question.

    Returns (answer, source) or (None, reason).
    """
    name = option.get("Name", "")
    # 1. Direct match: a form value with the same key as the question.
    if name in values and values[name] not in (None, ""):
        return _format_answer(values[name]), "form field %r" % name
    # 2. Backend-provided mapping (e.g. seafile 2FA question -> otp field).
    auth_map = getattr(backend, "AUTH_ANSWERS", {})
    if name in auth_map:
        key = auth_map[name]
        if values.get(key) not in (None, ""):
            return _format_answer(values[key]), "mapped field %r" % key
    # 3. Heuristic: anything that smells like a one-time code.
    lowered = name.lower()
    if any(hint in lowered for hint in ("2fa", "otp", "totp", "code")):
        if values.get("otp") not in (None, ""):
            return _format_answer(values["otp"]), "otp heuristic"
    # 4. Question default.
    if option.get("Default") is not None:
        return _format_answer(option["Default"]), "question default"
    return None, "no answer available for question %r (help: %s)" \
        % (name, (option.get("Help") or "")[:200])


def _run_config_state_machine(backend, params, values, update):
    """Drive 'rclone config create/update --non-interactive' to completion.

    Returns (ok, message).
    """
    base = ["config", "update", REMOTE_NAME] if update \
        else ["config", "create", REMOTE_NAME, backend.BACKEND["rclone_type"]]
    for key, value in params.items():
        base.append("%s=%s" % (key, value))
    base += ["--non-interactive"]
    if any(key in params for key in _SECRET_OPTIONS):
        base += ["--obscure"]

    log("config state machine start (update=%s, options: %s)"
        % (update, sorted(params.keys())))
    extra = []
    for step in range(_MAX_STATE_STEPS):
        rc, out = _run_rclone(base + extra, timeout=90, log_args=False)
        if rc != 0:
            return False, "rclone config failed (rc=%d): %s" % (rc, out[:400])
        response = _parse_json(out)
        if response is None:
            # No JSON usually means the command completed without questions.
            log("state machine step %d: no JSON in output, assuming done" % step)
            invalidate_config_cache()
            return True, "configuration written"
        error = response.get("Error") or ""
        if error:
            log("state machine reported error: %s" % error[:300])
        option = response.get("Option")
        state = response.get("State") or ""
        if not option:
            log("state machine finished after %d step(s)" % (step + 1))
            invalidate_config_cache()
            return True, "configuration written"
        answer, source = _resolve_answer(option, values, backend)
        secret_question = bool(option.get("IsPassword"))
        log("state machine question %r (state %r) -> %s"
            % (option.get("Name"), state[:60],
               ("answered from " + source) if answer is not None else source))
        if answer is None:
            return False, "configuration needs an answer for %r - %s" \
                % (option.get("Name"), source)
        extra = ["--continue", "--state", state, "--result", answer]
        if secret_question:
            extra += ["--obscure"] if "--obscure" not in base else []
    return False, "configuration did not finish within %d steps" % _MAX_STATE_STEPS


def _ensure_encrypted():
    """Encrypt rclone.conf with the stored config password."""
    if is_config_encrypted():
        log("rclone.conf already encrypted")
        return True, "already encrypted"
    password = credential_store.get_config_password(create=True)
    rc, out = _run_rclone(["config", "encryption", "set"], timeout=30,
                          input_text="%s\n%s\n" % (password, password))
    invalidate_config_cache()
    if rc != 0 or not is_config_encrypted():
        return False, "config encryption failed (rc=%d): %s" % (rc, out[:300])
    log("rclone.conf encrypted")
    return True, "encrypted"


def get_account_summary():
    """Return account info for the UI, or None if not configured."""
    if not os.path.exists(rclone_conf_path()):
        log("no rclone.conf - account not configured")
        return None
    rc, out, encrypted, cached = _config_state()
    if rc != 0:
        log("config dump failed (rc=%d): %s" % (rc, out[:200]))
        if encrypted \
                and credential_store.get_config_password(create=False) is None:
            return {"error": "Configuration is encrypted but its password is not"
                             " accessible in this session (see log)."
                             " Start the app from the launcher, or remove and"
                             " re-add the account."}
        return {"error": "Stored configuration could not be read"
                         " - remove the account and set it up again."}
    dump = _parse_json(out) or {}
    remote = dump.get(REMOTE_NAME)
    if not remote:
        log("rclone.conf has no %r remote" % REMOTE_NAME)
        return None
    summary = {
        "backend": remote.get("type", ""),
        "vendor": remote.get("vendor", ""),
        "url": remote.get("url", ""),
        "user": remote.get("user", ""),
        "use_2fa": str(remote.get("2fa", "")).lower() == "true",
        # Not part of the remote (see _rclone_env); read back from the app
        # settings so the account form shows the state it is actually in.
        "insecure_tls": bool(settings_manager.get("insecure_tls")),
        "encrypted": encrypted,
    }
    # Which backend module the remote belongs to (the account form preselects
    # it, so an existing account is not silently rewritten to another type).
    # The whole remote goes in, not just type and vendor: pCloud and a plain
    # WebDAV server produce the same pair and are told apart by the marker
    # Ferry stored in the remote itself.
    summary["backend_id"] = backend_manager.backend_id_for_remote(
        summary["backend"], summary["vendor"], remote)
    # Backend wording for the UI: Seafile has libraries, Nextcloud folders.
    summary["terms"] = backend_manager.get_terms(summary["backend_id"])
    # Three shapes of the same address, and they are not interchangeable:
    # "url" is what rclone works with, "display_url" is the short read-only
    # form for an overview line, and "form_url" is what the account form may
    # show - it is saved again, so it has to rebuild "url" exactly.
    summary["display_url"] = backend_manager.display_url(
        summary["backend_id"], summary["url"])
    summary["form_url"] = backend_manager.form_url(
        summary["backend_id"], summary["url"], summary["user"])
    if not cached:
        # On a cache hit the "served from cache" line above already records
        # that the summary was asked for; repeating the whole account here
        # only fills the log.
        log("account summary: backend=%s vendor=%s id=%s url=%s user=%s"
            " 2fa=%s encrypted=%s insecure_tls=%s"
            % (summary["backend"], summary["vendor"], summary["backend_id"],
               summary["url"], summary["user"], summary["use_2fa"],
               summary["encrypted"], summary["insecure_tls"]))
    return summary


def get_account_password():
    """Return {"password", "token_only"} for the settings form.

    With 2FA enabled rclone's seafile backend exchanges the password for an
    auth token at setup time and does NOT store the password - in
    that case token_only is True and there is nothing to reveal. The value
    is decoded with 'rclone reveal' and never written to the log."""
    result = {"password": "", "token_only": False}
    if not os.path.exists(rclone_conf_path()):
        return result
    rc, out, _encrypted, _cached = _config_state()
    if rc != 0:
        return result
    remote = (_parse_json(out) or {}).get(REMOTE_NAME) or {}
    obscured = ""
    for key in _PASSWORD_OPTIONS:
        if remote.get(key):
            obscured = remote[key]
            break
    if not obscured:
        result["token_only"] = bool(remote.get("auth_token"))
        log("no stored password in config (token_only=%s)" % result["token_only"])
        return result
    rc, out = _run_rclone(["reveal", obscured], timeout=15, log_args=False)
    if rc != 0 or not out:
        log("reveal failed (rc=%d)" % rc)
        return result
    log("account password revealed for the settings form (value not logged)")
    # Output may contain NOTICE lines merged in; the value is the last line.
    result["password"] = out.strip().splitlines()[-1]
    return result


def setup_and_test_background(backend_id, values):
    """Run setup_and_test detached; the result arrives via the
    'account-result' event (used by the account result page, which is shown
    while the work is still running)."""
    def worker():
        result = setup_and_test(backend_id, values)
        if HAVE_PYOTHERSIDE:
            pyotherside.send("account-result", result)

    threading.Thread(target=worker, name="ferry-account").start()
    return True


def test_connection_background():
    """Re-run only the connection test detached ('Test again' on the account
    result page); the result arrives via the 'account-result' event."""
    def worker():
        ok, message, details, libraries = test_connection()
        result = _result(ok, message, details,
                         [{"title": "Connection test", "ok": ok,
                           "detail": message}], libraries)
        if HAVE_PYOTHERSIDE:
            pyotherside.send("account-result", result)

    threading.Thread(target=worker, name="ferry-retest").start()
    return True


def _backend_info(backend_info=None):
    """The BACKEND dict of the account, as far as it can be determined."""
    if backend_info:
        return backend_info
    summary = get_account_summary() or {}
    backend_id = summary.get("backend_id") or ""
    if not backend_id:
        return {}
    try:
        return backend_manager.get_backend(backend_id).BACKEND
    except Exception as e:
        log("backend definition for %r unavailable: %s" % (backend_id, e))
        return {}


def _terms(backend_info=None):
    """Container wording for the messages ("libraries" / "folders")."""
    terms = (backend_info or {}).get("terms")
    if terms:
        return terms
    summary = get_account_summary() or {}
    return summary.get("terms") or backend_manager.DEFAULT_TERMS


# rclone answers a WebDAV path that does not exist on the server with a plain
# "directory not found" - the same wording it uses for a folder that really
# was deleted, which is why the message alone cannot say what to do. At the
# root of a freshly saved account it always means the account's own path is
# wrong, and only the backend knows what that path is made of
# (BACKEND["not_found_hint"]).
_NOT_FOUND_MARKERS = ("directory not found", "object not found",
                      "couldn't find the directory")


# Failures that mean the run never reached the server, or lost it on the
# way. What they have in common is that they say nothing about the files on
# either side: no listing was compared, nothing was deleted, nothing is out
# of step. A caller that runs on a schedule can simply try again.
_UNREACHABLE_MARKERS = (
    "client conn could not be established",   # http2: no connection at all
    "dial tcp",
    "connection refused",
    "connection reset by peer",
    "network is unreachable",
    "no route to host",
    "no such host",
    "name or service not known",
    "temporary failure in name resolution",
    "server misbehaving",
    "tls handshake timeout",
    "i/o timeout",
    "deadline exceeded",
    "502 bad gateway",
    "503 service unavailable",
    "504 gateway timeout",
)


def looks_unreachable(output):
    #True when rclone could not reach the server, or lost it mid-run.
    lowered = output.lower()
    return any(marker in lowered for marker in _UNREACHABLE_MARKERS)


def looks_like_missing_path(output):
    """True when rclone failed because the path is not on the server.

    Public because the diagnostics report classifies its own listing probe
    with it - a report that says "the path does not exist" instead of
    quoting an rclone line is what makes a support case readable.
    """
    lowered = output.lower()
    return any(marker in lowered for marker in _NOT_FOUND_MARKERS) \
        or bool(re.search(r"\b404\b", lowered))


def test_connection(backend_info=None):
    """List the remote root.

    Returns (ok, message, details, entries) where entries is the list of
    top-level directory names on the remote - libraries on Seafile, plain
    folders elsewhere. The wording of the message and the hint for a missing
    path follow the backend definition (BACKEND["terms"],
    BACKEND["not_found_hint"]); without one they are looked up from the
    stored account.
    """
    _status("Testing connection...")
    info = _backend_info(backend_info)
    words = _terms(info)
    rc, out = _run_rclone(["lsjson", "%s:" % REMOTE_NAME], timeout=90)
    if rc == 0:
        # lsjson prints a JSON array, possibly preceded by NOTICE log lines.
        start, end = out.find("["), out.rfind("]")
        listing = []
        if 0 <= start < end:
            try:
                listing = json.loads(out[start:end + 1])
            except ValueError:
                log("could not parse lsjson output")
        names = [e.get("Name", "?") for e in listing if e.get("IsDir")]
        files = len(listing) - len(names)
        label = words["one"] if len(names) == 1 else words["many"]
        message = "Connection OK - %d %s found" % (len(names), label.lower())
        details = ", ".join(names[:8]) + (" ..." if len(names) > 8 else "")
        if not names:
            # The main page lists folders only, so an empty folder list looks
            # exactly like a broken connection while the test says "OK". Say
            # what was actually seen instead of leaving the user with a green
            # tick and an empty screen.
            message = "Connection OK - no %s found" % words["many"].lower()
            details = ("the account works, but there are no %s in the remote"
                       " root" % words["many"].lower())
            if files:
                details += " - it holds %d file(s)" % files
        log("connection test OK: %d %s, %d file(s) (%s)"
            % (len(names), words["many"].lower(), files, details))
        return True, message, details, names
    if looks_like_missing_path(out) and info.get("not_found_hint"):
        # Authentication got through and the server answered - what failed is
        # the path, so the login advice below would send the user the wrong
        # way. Checked before _friendly_error() for that reason.
        log("connection test FAILED (rc=%d): path not found: %s" % (rc, out[:500]))
        return False, info["not_found_hint"], out[:600], []
    friendly = _friendly_error(out, "Connection test failed - see details.")
    log("connection test FAILED (rc=%d): %s" % (rc, out[:500]))
    return False, friendly, out[:600], []


# An unusable command line makes rclone print its usage text instead of a
# server error. That text describes flags ("--password", "--ca-cert",
# "--timeout") and therefore contains most of the words the checks below look
# for, so it has to be recognised before them - and it is never something the
# user can fix: Ferry built the wrong argument list.
_USAGE_MARKERS = ("unknown flag", "unknown shorthand flag", "unknown command",
                  "flag needs an argument", "invalid argument for")

_GENERIC_ERROR = "The operation failed - see the details."

_CONFIG_MARKERS = ("decrypt config",)


def _usage_detail(output):
    """The one line naming what rclone rejected, without the usage dump."""
    lines = output.splitlines()
    marker = "fatal error:"
    for line in reversed(lines):
        position = line.lower().find(marker)
        if position >= 0:
            return line[position + len(marker):].strip()
    for line in reversed(lines):
        lowered = line.lower()
        if any(m in lowered for m in _USAGE_MARKERS):
            return line.strip()
    return "unsupported option"


def _friendly_error(output, fallback=None):
    lowered = output.lower()
    if any(marker in lowered for marker in _USAGE_MARKERS):
        # Naming the rejected option is what makes a bug report usable.
        return ("Internal error: rclone rejected the command (%s)."
                " Please report this." % _usage_detail(output))
    if any(marker in lowered for marker in _CONFIG_MARKERS):
        # rclone could not decrypt its own configuration - it never reached
        # the server at all. Every one of these messages contains the word
        # "password" ("unable to decrypt configuration and not allowed to ask
        # for password"), so without this check they end up as "Login failed"
        # below and send the user to change credentials that are fine.
        return ("The stored configuration could not be read - its password is"
                " not accessible in this session. Start the app from the"
                " launcher; if that does not help, remove the account and set"
                " it up again.")
    # "knownhosts:" with the colon is the Go library's own error prefix -
    # the option name known_hosts_file appears in a config dump as well and
    # must not be read as a failure.
    if "knownhosts: key mismatch" in lowered:
        return ("The server's SSH host key has changed - Ferry did not send"
                " your password. Ask the server's owner whether that was"
                " intended; if the server was reinstalled, remove the account"
                " and set it up again.")
    if "knownhosts:" in lowered:
        return ("The server's SSH host key is not trusted yet - please open"
                " the account settings and save the account again.")
    if "captcha" in lowered or "human verification" in lowered:
        # Proton's bot protection: the credentials were not even checked, so
        # "check your password" would send the user the wrong way.
        return ("The service asks for a CAPTCHA, which Ferry cannot show."
                " Log in once with a browser on the same network, wait a"
                " while and try again.")
    if "no such host" in lowered or "name or service not known" in lowered:
        return "Server not found - please check the server URL."
    if "connection refused" in lowered:
        return "Connection refused - please check the URL and port."
    if looks_unreachable(lowered):
        # Everything the list covers that has no message of its own above:
        # a refused HTTP/2 handshake, a reset connection, a gateway error.
        # Without this they fell through to the generic fallback, which sent
        # the user to the log to find out that the phone had simply been
        # offline.
        return ("The server could not be reached - please check your network"
                " connection and whether the server is online.")
    if "unknown authority" in lowered or "self-signed" in lowered \
            or "self signed" in lowered:
        # The everyday case for a self-hosted server: the certificate is not
        # signed by a public authority. Naming the switch is the whole point
        # of the message - without it the error is a dead end.
        return ("The server's certificate is not signed by a known authority."
                " If this is your own server with a self-signed certificate,"
                " switch on \"Accept self-signed certificates\" in the"
                " account settings.")
    if "certificate" in lowered or "x509" in lowered:
        return "TLS certificate problem - please check the server certificate."
    if "timeout" in lowered or "deadline exceeded" in lowered:
        return "Connection timed out - please check your network and the URL."
    if "no space left" in lowered or "insufficient storage" in lowered \
            or "quota" in lowered:
        return "Not enough space - the transfer was not completed."
    if "permission denied" in lowered or re.search(r"\b403\b", lowered):
        return "Access denied - the account may not have rights to this folder."
    if looks_like_missing_path(output):
        # The server answered, so the login is not the problem - saying so
        # keeps this out of the "check your password" dead end below. What
        # exactly is missing depends on the caller, so the wording stays
        # neutral here; the connection test replaces it with the backend's
        # own hint (BACKEND["not_found_hint"]).
        return ("The folder was not found on the server. It may have been"
                " renamed or removed - if this is a new account, check the"
                " server URL in the account settings.")
    if re.search(r"\b401\b", lowered) or "authentication" in lowered \
            or "two-factor" in lowered or "login" in lowered \
            or "password" in lowered:
        # \b401\b rather than a plain substring: a transfer log is full of byte
        # counts, and "4013 Bytes" must not be read as an auth failure.
        return "Login failed - please check username, password and OTP."
    return fallback or _GENERIC_ERROR


def _pin_host_key_algorithm(params, key_type):
    """Ask the server for the key Ferry verified, not for its favourite one.

    The server picks which host key to present from the algorithms the
    client offers, and the trusted key is the only one Ferry can check
    against - so the remote asks for that algorithm (ssh_hostkey.
    key_algorithms explains why an RSA key means three of them). It is
    written into params here rather than in backends/sftp.build_rclone_config
    because that runs before the key is known: on first contact there is
    nothing stored yet when the account is built.
    """
    option = ssh_hostkey.algorithms_option(key_type)
    if option:
        params["host_key_algorithms"] = option


def _verify_host_key(params):
    """Check the SSH host key of the server the account points at.

    Returns (ok, message, detail) for the step list and, when the key is
    good, adds the matching host_key_algorithms to params - which is why
    this runs before the configuration is written. Trust on first use: the
    first key seen is stored and its fingerprint reported, so the user can
    compare it with the server's own. A key that does not match the stored
    one stops the setup - that is what an intercepted connection looks like,
    and it must not be waved through.
    """
    host = params.get("host")
    port = params.get("port") or ssh_hostkey.DEFAULT_PORT
    result = ssh_hostkey.check_host(host, port)
    state = result["state"]
    if state == "trusted":
        # The key on the wire is the stored one in this state, so its type
        # is the stored key's type.
        _pin_host_key_algorithm(params, result["key_type"])
        return True, "", "known key %s %s" % (result["key_type"],
                                              result["fingerprint"])
    if state == "new":
        ssh_hostkey.trust(host, port, result["key_type"], result["key"])
        _pin_host_key_algorithm(params, result["key_type"])
        return True, "", ("%s %s - trusted from now on. Please compare it with"
                          " the fingerprint of your server."
                          % (result["key_type"], result["fingerprint"]))
    if state == "changed":
        return (False,
                "The server's SSH host key has changed - not connecting",
                "expected %s, the server offered %s. Either the server was"
                " reinstalled, or someone is intercepting the connection."
                " If the change is genuine, remove the account and set it up"
                " again." % (result["stored_fingerprint"],
                             result["fingerprint"]))
    return (False, "The server's SSH host key could not be checked",
            "%s - the account was not saved, because without the host key"
            " the password would go to an unverified server."
            % result.get("error", "the server did not answer"))


def _reset_local_state(reason):
    """Drop everything that belongs to the account being replaced.

    Sync pairs reference remote paths of that account and would fail on the
    next run, the bisync listings describe its remote side, and the encrypted
    library registry holds keys that no longer fit - so a new account starts
    from scratch. Returns the number of removed sync pairs.

    The imports are local: sync_engine imports this module, so pulling it in
    at module level would be circular.
    """
    pairs = 0
    try:
        import sync_pairs
        pairs = sync_pairs.delete_all_pairs()
    except Exception as e:
        log("clearing the sync pairs failed: %s" % e)
    try:
        import sync_engine
        sync_engine.reset_state()
    except Exception as e:
        log("clearing the bisync state failed: %s" % e)
    try:
        import enc_libraries
        enc_libraries.forget_all()
    except Exception as e:
        log("clearing the encrypted library registry failed: %s" % e)
    log("local state reset (%s): %d sync pair(s) removed" % (reason, pairs))
    return pairs


def _account_identity(backend, url, user):
    """The pair that says which account a remote points at.

    Compared on the rclone level - the values that end up in rclone.conf -
    so a backend that rewrites the URL (Nextcloud builds the WebDAV endpoint
    from what the user types) does not look changed on every save. Only a
    trailing slash is normalised away; anything else is taken literally,
    because the fields are prefilled from the stored account and every edit
    is therefore deliberate.

    A backend whose URL carries more than the address says so itself via an
    account_identity() function: Nextcloud puts the user ID into the path,
    and that ID is resolved from the server, so its spelling can change
    without the account being another one.
    """
    identity = getattr(backend, "account_identity", None)
    if identity is not None:
        try:
            return identity(url, user)
        except Exception as e:
            log("account_identity() of backend %r failed: %s"
                % (backend.BACKEND.get("id"), e))
    return ((url or "").strip().rstrip("/"), (user or "").strip())


def _account_identity_changed(backend, existing, params):
    """True when the saved values point at another server or user."""
    return _account_identity(backend, existing.get("url"), existing.get("user")) \
        != _account_identity(backend, params.get("url"), params.get("user"))


def _required_form_fields(backend, update):
    """The form keys that must be filled before the account is written.

    A field says so with "required" (True: always, "new": only while no
    account is stored - an empty secret on an update keeps the stored one).
    Without that key the old rule applies, which is the one the account form
    has always enforced: the password for a new account. url and user are
    checked on the rclone side by the caller, so they are left out here.
    """
    keys = []
    for field in backend.BACKEND.get("config_fields", []):
        key = field.get("key")
        if key in ("url", "user"):
            continue
        required = field.get("required",
                             "new" if key == "pass" else False)
        if required is True or (required == "new" and not update):
            keys.append(key)
    return keys


def _account_info():
    """Account fields for the result page; never raises, empty when unknown."""
    try:
        summary = get_account_summary() or {}
    except Exception as e:
        log("account info for the result page failed: %s" % e)
        return {}
    return {} if summary.get("error") else summary


def _result(ok, message, details, steps, libraries=None):
    """The payload the account result page renders."""
    return {"ok": bool(ok), "message": message, "details": details,
            "steps": steps, "libraries": libraries or [],
            "account": _account_info()}


def _prepare_account(backend, values, params, insecure_tls):
    """Run a backend's optional prepare_account() hook.

    The hook may correct the rclone options against the live server before
    they are written (Nextcloud resolves the user ID for the WebDAV path).
    Returns (params, step); a backend without the hook, and any failure
    inside it, leave params untouched - the hook is a correction, never a
    condition for saving the account.
    """
    prepare = getattr(backend, "prepare_account", None)
    if prepare is None:
        return params, None
    _status("Checking the account with the server...")
    try:
        prepared, step = prepare(values, params,
                                 {"insecure_tls": bool(insecure_tls)})
    except Exception as e:
        log("prepare_account() of backend %r failed: %s"
            % (backend.BACKEND.get("id"), e))
        return params, None
    return (prepared or params), step


def _unreadable_config_replaceable():
    """Whether an rclone.conf that cannot be read may be replaced.

    Returns (ok, message, detail). Only one situation is safe: rclone itself
    reported that it cannot decrypt the file, and the password Ferry will
    encrypt the new file with is one that stays. Everything else keeps the
    file as it is:

    - Sailfish Secrets did not answer. The password may still be there; a
      new one would go to the file fallback, and Secrets' old value would
      replace it on the next start - the new configuration would be
      unreadable as well (credential_store.config_password_state).
    - The file is not encrypted, or rclone failed for another reason (a
      timeout, a missing binary). The configuration is probably fine, and
      replacing it would throw away a working account.
    """
    if not is_config_encrypted():
        return (False, "The stored configuration could not be read.",
                "It is not encrypted, so this is not a password problem."
                " Remove the account (pull-down menu) and set it up again.")
    state = credential_store.config_password_state()
    log("unreadable rclone.conf: config password %s" % state)
    if state == "unavailable":
        return (False, "The password of the stored configuration is not"
                       " accessible in this session.",
                "Sailfish Secrets did not answer. Close Ferry, start it from"
                " the app grid and try again. Nothing was changed.")
    if state == "missing":
        # Every store was asked and none holds a password: the old file can
        # never be decrypted again, and the new one gets a fresh password
        # in the store that answered.
        return True, "", ""
    rc, out = _run_rclone(["config", "dump"], timeout=30, log_args=False)
    if rc == 0:
        invalidate_config_cache()
        return (False, "The stored configuration can be read again.",
                "Open the account page again to edit the account."
                " Nothing was changed.")
    if any(marker in out.lower() for marker in _CONFIG_MARKERS):
        # A password is stored but it does not fit this file. The new file
        # is encrypted with the stored one, so the two belong together again.
        return True, "", ""
    return (False, _friendly_error(out, "The stored configuration could not"
                                        " be read."),
            "Nothing was changed. " + out[:300])


def _set_aside_unreadable_config():
    """Rename an rclone.conf that cannot be decrypted, so a new one can be
    written. Kept as a backup instead of deleted - should the password turn
    up again, the old account is still there.

    Returns (ok, detail).
    """
    path = rclone_conf_path()
    backup = "%s.unreadable-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
    try:
        os.rename(path, backup)
    except OSError as e:
        log("could not set aside unreadable rclone.conf: %s" % e)
        return False, str(e)
    invalidate_config_cache()
    log("unreadable rclone.conf moved to %s" % backup)
    return True, ("the previous configuration could not be decrypted and"
                  " was kept as %s" % os.path.basename(backup))


def setup_and_test(backend_id, values):
    """Save the account and run the connection test.

    Called from the AccountPage. Returns
    {ok, message, details, steps, libraries, account} - the extra fields feed
    the account result page.
    """
    steps = []
    try:
        backend = backend_manager.get_backend(backend_id)
        params = backend.build_rclone_config(values)

        # 'rclone config update' cannot change a remote's type, so switching
        # the account to another backend means recreating it from scratch.
        existing = get_account_summary() or {}
        # The stored rclone.conf exists but cannot be read (usually its
        # password is no longer available from Sailfish Secrets). An error
        # summary is not an account: treating it as one sent the form into
        # 'rclone config update', which has to decrypt the very file it
        # cannot read and fails every time. It is handled as a new account
        # instead; the file is set aside once the input is complete.
        unreadable = bool(existing.get("error"))
        if unreadable:
            ok, message, detail = _unreadable_config_replaceable()
            if not ok:
                steps.append({"title": "Read stored configuration",
                              "ok": False, "detail": detail})
                return _result(False, message, detail, steps)
            existing = {}
        stored_type = existing.get("backend") or ""
        switching = bool(stored_type) \
            and stored_type != backend.BACKEND["rclone_type"]
        update = bool(existing) and not switching

        missing = [k for k in ("url", "user") if not params.get(k)]
        missing += [k for k in _required_form_fields(backend, update)
                    if k not in missing and values.get(k) in (None, "")]
        if missing:
            steps.append({"title": "Check input", "ok": False,
                          "detail": "missing: %s" % ", ".join(missing)})
            return _result(False, "Please fill in: %s" % ", ".join(missing),
                           "", steps)
        steps.append({"title": "Check input", "ok": True, "detail": "complete"})

        if unreadable:
            # The user is entering the full account right now, so the
            # unreadable file is renamed and the remote created from scratch.
            # Sync pairs are kept: re-entering the same account must not
            # cost them.
            ok, detail = _set_aside_unreadable_config()
            steps.append({"title": "Replace unreadable configuration",
                          "ok": ok, "detail": detail})
            if not ok:
                return _result(False, "The stored configuration could not"
                               " be replaced", detail, steps)
            # The pairs stay, but not what bisync remembers about the remote
            # side: whether this is the same server and user cannot be
            # checked against an unreadable file. Stale listings against
            # another server read as "everything was deleted there" and
            # would be carried over to the device; without them the next
            # run is a resync, a union copy that deletes nothing.
            try:
                import sync_engine
                sync_engine.reset_state()
                steps.append({"title": "Reset sync state", "ok": True,
                              "detail": "sync pairs kept - their next run"
                                        " compares both sides from scratch"})
            except Exception as e:
                log("clearing the bisync state failed: %s" % e)

        # Before the first connection: the seafile state machine already logs
        # in to fetch its auth token, and the connection test at the end runs
        # against the same setting - saving it later would test something
        # other than what the account ends up with. Backends without the
        # switch (SFTP has no TLS) send no value, which turns it back off:
        # the setting belongs to the account, and this is another one.
        insecure_tls = bool(values.get("insecure_tls"))
        previous_insecure_tls = bool(settings_manager.get("insecure_tls"))
        settings_manager.set_setting("insecure_tls", insecure_tls)
        account_stored = False
        try:
            if insecure_tls:
                steps.append({"title": "Certificate check", "ok": True,
                              "detail": "switched off - any certificate is"
                                        " accepted for this account"})

            params, step = _prepare_account(backend, values, params,
                                            insecure_tls)
            if step:
                steps.append(step)

            account_changed = update and bool(existing.get("url")) \
                and _account_identity_changed(backend, existing, params)

            if backend.BACKEND.get("verify_host_key"):
                _status("Checking the SSH host key...")
                ok, message, detail = _verify_host_key(params)
                steps.append({"title": "Verify SSH host key", "ok": ok,
                              "detail": detail})
                if not ok:
                    return _result(False, message, detail, steps)

            if switching:
                _status("Switching backend...")
                rc, out = _run_rclone(["config", "delete", REMOTE_NAME],
                                      timeout=30)
                invalidate_config_cache()
                if rc != 0:
                    steps.append({"title": "Switch backend", "ok": False,
                                  "detail": out[:300]})
                    return _result(False, "Switching the backend failed",
                                   out[:300], steps)
                removed_pairs = _reset_local_state("backend switch")
                steps.append({"title": "Switch backend", "ok": True,
                              "detail": "replaced the previous %s remote,"
                                        " removed %d sync pair(s)"
                                        % (stored_type, removed_pairs)})

            _status("Writing rclone configuration...")
            ok, message = _run_config_state_machine(backend, params,
                                                    values, update)
            steps.append({"title": ("Update account" if update
                                    else "Create account"),
                          "ok": ok, "detail": message})
            if not ok:
                return _result(False, "Saving the account failed",
                               message, steps)
            account_stored = True

            if account_changed:
                removed_pairs = _reset_local_state("account change")
                steps.append({"title": "Reset sync state", "ok": True,
                              "detail": "server or user changed - removed %d"
                              " sync pair(s) and the stored bisync"
                              " state" % removed_pairs})

            _status("Encrypting configuration...")
            ok, message = _ensure_encrypted()
            steps.append({"title": "Encrypt configuration", "ok": ok,
                          "detail": message})
            if not ok:
                return _result(False, "Encrypting the configuration failed",
                               message, steps)

            ok, message, details, libraries = test_connection(backend.BACKEND)
            steps.append({"title": "Connection test", "ok": ok,
                          "detail": message})
            return _result(ok, message, details, steps, libraries)
        finally:
            if not account_stored:
                settings_manager.set_setting("insecure_tls",
                                             previous_insecure_tls)
    except Exception as e:
        log("setup_and_test unexpected error: %s" % e)
        steps.append({"title": "Unexpected error", "ok": False,
                      "detail": str(e)})
        return _result(False, "Unexpected error", str(e), steps)


def delete_account():
    """Remove the account: config file, config password and every local sync
    pair, so the next account starts from scratch."""
    removed = []
    for path in (rclone_conf_path(),):
        if os.path.exists(path):
            os.remove(path)
            removed.append(path)
    credential_store.delete_config_password()
    # The trusted SSH host keys belong to the account that is going away.
    ssh_hostkey.forget_all()
    # So does a switched off certificate check: the next account must not
    # silently inherit it.
    settings_manager.set_setting("insecure_tls", False)
    invalidate_config_cache()
    pairs = _reset_local_state("account removed")
    log("account deleted (removed: %s, %d sync pair(s))"
        % (removed or "nothing", pairs))
    return {"ok": True, "pairs_removed": pairs}
