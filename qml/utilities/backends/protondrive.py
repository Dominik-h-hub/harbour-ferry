# -*- coding: utf-8 -*-
#
# Ferry backend definition: Proton Drive (native rclone "protondrive"
# backend).
#
# Proton Drive is end-to-end encrypted and offers neither WebDAV nor FTP, so
# rclone's own backend is the only way in. rclone calls it beta: Proton
# publishes no API documentation, and changes on their side have broken it
# before (see the README for the limits users run into).
#
# Login: email and password, plus - only where the account needs them - a
# second factor and the mailbox password of an account in two-password mode.
# rclone asks no questions in its config state machine for this backend, all
# of it is passed as options. The second factor comes in two forms:
#
# - "2fa": one code, good for one login. rclone then stores session tokens
#   in the remote and uses those; once Proton ends that session, the login
#   fails until the user enters a new code.
# - "otp_secret_key": the secret behind the codes. rclone generates a code
#   whenever it has to log in again, so the background sync keeps working.
#
# rclone prefers "2fa" over the secret, even when the code is long expired -
# so the two never sit in the remote together: entering one empties the other.
#
# Session tokens: rclone prefers them over email and password. Left in place
# while the account is edited, they would keep the remote logged in to the
# *previous* account, and a mistyped new password would pass the connection
# test. build_rclone_config() therefore drops them, and prepare_account()
# puts them back only when nothing about the login changed - which matters
# for accounts with a one-time code, where a new login needs a new code.
#
# Proton Drive has no server address; "url" and "user" are Ferry's own keys
# for the account identity, exactly as in filen.py.
#
# SPDX-License-Identifier: Apache-2.0

# Ferry's account identity for every Proton account. Never shown in the form;
# it has to stay the same, or config_manager would read the account as
# another one and drop the sync pairs.
PROTON_URL = "https://drive.proton.me"

# The options rclone keeps its login session in (internal to rclone).
_SESSION_OPTIONS = ("client_uid", "client_access_token",
                    "client_refresh_token", "client_salted_key_pass")

BACKEND = {
    "id": "protondrive",
    "display_name": "Proton Drive (beta)",
    "rclone_type": "protondrive",
    "supports_2fa": True,
    # Everything is encrypted end to end, but there is no per-folder password
    # the way Seafile has encrypted libraries.
    "supports_encrypted_libraries": False,
    # An upload stores the file's modification time (precision 1 s). It
    # cannot be changed afterwards, but nothing here relies on that: rclone
    # uploads the file again instead.
    "supports_modtime": True,
    "terms": {"key": "folder", "one": "Folder", "many": "Folders"},
    # The account form in the UI is generated from these fields; "key" is
    # the form value's name, build_rclone_config() maps it to rclone's
    # option names. For "required" see filen.py.
    "config_fields": [
        {"key": "user", "text_id": "proton_email",
         "label": "Proton email address", "type": "text",
         "secret": False, "required": True},
        {"key": "pass", "text_id": "password", "label": "Password",
         "type": "password", "secret": True, "required": "new"},
        {"key": "otp", "text_id": "proton_otp",
         "label": "One-time code (OTP)",
         "description": "Only with two-factor authentication. The code is"
                        " good for one login: when Proton ends the session,"
                        " syncing stops until you enter a new one here.",
         "type": "otp", "secret": True, "required": False},
        {"key": "otp_secret", "text_id": "proton_otp_secret",
         "label": "2FA secret key (instead of the code)",
         "description": "Recommended for background sync: Ferry can then log"
                        " in again by itself. It is the key Proton shows"
                        " next to the QR code when you set up two-factor"
                        " authentication, not one of the 6-digit codes."
                        " Stored encrypted on this device.",
         "type": "password", "secret": True, "required": False},
        {"key": "mailbox_pass", "text_id": "proton_mailbox_password",
         "label": "Mailbox password",
         "description": "Only for accounts in two-password mode. Leave it"
                        " empty otherwise.",
         "type": "password", "secret": True, "required": False},
    ],
}

# No interactive questions for this backend (see the header).
AUTH_ANSWERS = {}


def display_url(url):
    """What an overview shows as the "server" of a Proton account."""
    return "drive.proton.me"


def form_url(url, user=None):
    """The value the account form keeps for "url" - see filen.form_url()."""
    return PROTON_URL


def _without_spaces(value):
    # Codes and keys are often shown and copied in groups.
    return "".join((value or "").split())


def build_rclone_config(values):
    """Build the rclone option key=value dict from the account form values.

    Written as for another account: whatever the form leaves empty is
    emptied in the remote too. prepare_account() then keeps the stored
    values where the account is still the same. This way round, a failing
    hook costs a new login instead of mixing two accounts.

    Secret values are passed through; the config manager runs rclone with
    --obscure so they never land in the config in plain text.
    """
    email = (values.get("user") or "").strip()
    secret = _without_spaces(values.get("otp_secret")).upper()
    config = {
        "username": email,
        # Ferry's own keys - ignored by rclone (see the header).
        "url": PROTON_URL,
        "user": email,
        # The secret wins: a stored code would keep rclone from using it.
        "2fa": "" if secret else _without_spaces(values.get("otp")),
        "otp_secret_key": secret,
        "mailbox_password": values.get("mailbox_pass") or "",
        # An upload cut off by a lost connection leaves a draft behind, and
        # Proton then refuses every further upload of that file. On a phone
        # that is an everyday event, so rclone may replace such drafts.
        "replace_existing_draft": "true",
    }
    for key in _SESSION_OPTIONS:
        config[key] = ""
    password = values.get("pass") or ""
    if password:
        # Omitted when empty so an update keeps the stored password.
        config["password"] = password
    return config


def prepare_account(values, params, context):
    """Backend hook: keep stored secrets and session of an unchanged account.

    Returns (params, None) - there is nothing to report on the result page.
    """
    # Local import: config_manager is the one calling this hook.
    import config_manager
    stored = config_manager.get_account_summary() or {}
    if stored.get("backend_id") != BACKEND["id"] \
            or stored.get("user") != params["user"]:
        return params, None

    params = dict(params)
    new_factor = bool(params["2fa"] or params["otp_secret_key"])
    new_mailbox = bool(params["mailbox_password"])
    if not new_factor:
        del params["otp_secret_key"]
    if not new_mailbox:
        del params["mailbox_password"]

    password = params.get("password")
    same_password = not password \
        or password == config_manager.get_account_password()["password"]
    if same_password and not new_factor and not new_mailbox:
        for key in _SESSION_OPTIONS:
            del params[key]
    return params, None
