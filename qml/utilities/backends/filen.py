# -*- coding: utf-8 -*-
#
# Ferry backend definition: Filen (native rclone "filen" backend, since
# rclone v1.73).
#
# Filen is end-to-end encrypted and offers neither WebDAV nor FTP, so none of
# the other backends can reach it - rclone's own backend is the only way in.
#
# Login, as the bundled rclone (v1.74.3) does it: email, password AND an API
# key. All three are required. That version has no login of its own - it
# calls the Filen SDK with the API key only (sdk.NewWithAPIKey), there is no
# config state machine and no question for a two-factor code. The password
# is still needed next to the key: the SDK derives the account's keys from
# it. The API key comes from the Filen CLI ("filen export-api-key").
#
# This also settles two-factor authentication: with the API key, no login
# takes place at all, so an account with 2FA works exactly like one without.
#
# Newer rclone versions (master, after v1.74.3) make the key optional: they
# log in with email and password, ask a "config_2fa" question in the config
# state machine and store the key themselves. That question is only asked
# when no key is given, and Ferry always gives one - so nothing here changes
# when the bundled rclone is updated. Should the key ever become optional
# in the form, config_manager._resolve_answer already maps a question whose
# name contains "2fa" to the "otp" form value.
#
# Filen has no server address. config_manager identifies an account by
# ("url", "user") and requires both, so the remote stores a fixed "url" and
# mirrors the email address in "user" - Ferry's own keys, ignored by rclone
# (sftp.py stores its "url" the same way).
#
# SPDX-License-Identifier: Apache-2.0

# Ferry's account identity for every Filen account - there is only one
# Filen. Never shown in the form; it only has to stay the same on every
# save, or config_manager would read the account as another one and drop
# the sync pairs.
FILEN_URL = "https://filen.io"

BACKEND = {
    "id": "filen",
    "display_name": "Filen",
    "rclone_type": "filen",
    # Not a code in the account form: the API key replaces the login, and
    # with it the second factor (see the header).
    "supports_2fa": False,
    # Filen encrypts everything end to end, but there is no per-folder
    # password the way Seafile has encrypted libraries.
    "supports_encrypted_libraries": False,
    # rclone's filen backend reads and sets modification times of files
    # (Precision 1 ms, SetModTime via UpdateMeta), so bisync gets
    # --conflict-resolve newer.
    "supports_modtime": True,
    # Filen's root holds plain folders.
    "terms": {"key": "folder", "one": "Folder", "many": "Folders"},
    # The account form in the UI is generated from these fields.
    # "key" is the form value's name; build_rclone_config() below maps it to
    # rclone's own option names (email, password, api_key).
    #
    # "required": which fields have to be filled before the form can be
    # saved - True always, "new" only when no account is stored yet (an
    # empty secret on an existing account keeps the stored one). Fields
    # without the key follow the old rule (url and user always, pass for a
    # new account); Filen needs it because it has no "url" field.
    "config_fields": [
        {"key": "user", "text_id": "filen_email",
         "label": "Filen email address", "type": "text",
         "secret": False, "required": True},
        {"key": "pass", "text_id": "password", "label": "Password",
         "type": "password", "secret": True, "required": "new"},
        {"key": "api_key", "text_id": "filen_api_key",
         "label": "API key",
         "description": "Required. Create it with the Filen CLI: log in"
                        " there and run \"filen export-api-key\". With the"
                        " key Ferry does not log in itself, so it works with"
                        " two-factor authentication as well. After changing"
                        " the Filen password, export a new key.",
         "type": "password", "secret": True, "required": "new"},
    ],
}

# rclone v1.74.3 asks no questions for this backend. A newer one asks
# "config_2fa" only when no API key is given (see the header).
AUTH_ANSWERS = {}


def display_url(url):
    """What an overview shows as the "server" of a Filen account."""
    return "filen.io"


def form_url(url, user=None):
    """The value the account form keeps for "url".

    There is no URL field for Filen, but the form still carries the stored
    value to tell an edited account from the stored one - so it has to be
    exactly what build_rclone_config() stores, not the short display form.
    """
    return FILEN_URL


def build_rclone_config(values):
    """Build the rclone option key=value dict from the account form values.

    Secret values are passed through; the config manager runs rclone with
    --obscure so password and API key never land in the config in plain
    text.
    """
    email = (values.get("user") or "").strip()
    config = {
        "email": email,
        # Ferry's own keys - ignored by rclone, used as the account identity
        # by config_manager (see the header).
        "url": FILEN_URL,
        "user": email,
    }
    password = values.get("pass") or ""
    if password:
        # Omitted when empty so an update keeps the stored password.
        config["password"] = password
    api_key = (values.get("api_key") or "").strip()
    if api_key:
        # Omitted when empty so an update keeps the stored key.
        config["api_key"] = api_key
    return config
