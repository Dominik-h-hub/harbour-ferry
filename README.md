<!-- markdownlint-disable MD041 -->
<p align="center">
    <a href="https://github.com/Dominik-h-hub/harbour-ferry/actions/workflows/build.yaml"><img alt="GitHub Action" src="https://github.com/Dominik-h-hub/harbour-ferry/actions/workflows/build.yaml/badge.svg"></a>
    <a href="https://hosted.weblate.org/projects/harbour-ferry/"><img alt="Crowdin" src="https://hosted.weblate.org/widget/harbour-ferry/svg-badge.svg?native=1"></a>
<br>
    <img alt="Logo" src="icons/172x172/harbour-ferry.png" width="100">
    <br>
    <b>Ferry Sync for Sailfish OS</b><br>
    <b>(Cloud File Sync)</b>
</p>

## Introduction

Ferry Sync is a native file sync and cloud browser app for Sailfish OS: connect it to your cloud server, browse your files, and keep local folders synchronized in both directions.

[rclone](https://rclone.org) is the transfer and sync engine.

<p align="center">
<a href="https://github.com/Dominik-h-hub/harbour-ferry/releases"><img src="docs/images/get-it-on-logos/direct-rpm-download.png" alt="Direct RPM Download" height="55"></a>
<a href="https://openrepos.net/content/domih/ferry-sync-cloud-file-sync"><img src="docs/images/get-it-on-logos/get-it-on-openrepos.png" alt="Get it on OpenRepos" height="55"></a>
<!-- <a href="https://store.jolla.com"><img src="docs/images/get-it-on-logos/get-it-on-jollaStore.png" alt="Get it on the Jolla Store" height="55"></a>-->
<a href="https://sailfishos-chum.github.io/apps/harbour-ferry/"><img src="docs/images/get-it-on-logos/get-it-on-chum.png" alt="Get it on CHUM" height="55"></a>

</p>

## Features

- **Two-way folder sync** (`rclone bisync`) per sync pair — whole folder or just a single file
- **Upload only (one-way)** (`rclone copy`) per sync pair — pushes a local folder to the remote and never deletes anything there; for camera or document backups
- **Download only (one-way)** (`rclone copy`) per sync pair — pulls a remote folder onto the device and never deletes anything locally
- **Upload and delete from device** (`rclone move`) per sync pair
- **Do not transfer again** (option for one-way pairs) — files already transferred are remembered and not transferred again
- **Currently implemented backends**: **Seafile**, **Nextcloud**, **WebDAV**, **pCloud**, **Filen**, **Proton Drive** (beta), **SFTP** and **FTP/FTPS**
- **Remote browser**: navigate your libraries/folders, create folders, upload, download, rename and delete
- **Open files directly on the device**: built-in text viewer, text editor and image viewer
- **file browser for uploads and sync pairs** — every folder below home, the SD card and the file system root; hidden files on demand, all file types, multi-select
- **Background sync via systemd user timer**: every 5 / 15 / 30 minutes, ... — or manual only
- **Pause a sync pair** from its context menu; paused pairs are skipped by the timer and the command line
- **Network rule**: Wi-Fi only or Wi-Fi and mobile data; runs are skipped when offline
- **Safety limit against mass deletion**: a run that wants to delete unusually much is aborted and waits for your explicit confirmation ("Force sync")
- **Global exclude patterns**, editable line by line (`*.tmp`, `.thumbnails/**`, …)
- **Per-run sync logs** viewable in the app, plus a permanent **diagnostics page** for support cases
- **Cover action** "Sync now" with status at a glance
- **My Backup support**: settings, sync pairs, SSH host keys, the list of encrypted libraries and the "Do not transfer again" lists are included in Sailfish OS backups
- **Translations via [Weblate](https://hosted.weblate.org/projects/harbour-ferry/)**: EN, DE, NO, SV, FR, NL, ET

<img src="docs/images/local-sync.png" alt="Local Sync" width=200px> <img src="docs/images/remote-sync.png" alt="Remote Sync" width=200px> <img src="docs/images/settings-1.png" alt="Settings view" width=200px>

For more screenshots, see [docs/images/](docs/images/) in the GitHub repository.

### Backends: FTP/FTPS and SFTP

Both are set up with a single server field; the port is optional
(`host:2121`). FTP defaults to encrypted FTPS - put `ftp://` in front of the
address to fall back to plain, unencrypted FTP. What the protocols cost you:

- **FTP carries no reliable modification times**, and rclone cannot compare
  checksums over FTP either, so all a two-way pair can compare is the file
  size: a conflict keeps both versions instead of preferring the newer file,
  and a change that leaves the size untouched goes unnoticed. Upload-only
  pairs do not have that gap - they re-upload everything that changed
  locally since their last successful run, whatever the size says.
  Download-only pairs do: the server side has no times to go by, so they
  compare sizes as well.
- **SFTP** logs in with username and password; key files are not supported
  yet. The server's SSH host key is verified: the key seen while
  setting the account up is stored and its fingerprint shown, so it can
  be compared with the server's own, and a server that later presents a
  different key is refused instead of being given the password.

### Backend: WebDAV

For a server that speaks plain WebDAV with HTTP Basic authentication -
Apache's `mod_dav`, nginx, dufs, `rclone serve webdav`, a NAS share. The
whole address goes into one field, including the path the share is served
under and a port where it is not the default of the scheme
(`https://dav.example.com:8443/dav`); without a scheme Ferry uses `https`.
Nextcloud and pCloud have their own entries in the backend list - they put
their own conventions on top of WebDAV (the user ID in the path, fixed
regional endpoints) and are set up there, not here.

Plain WebDAV carries no modification times (rclone only sets them for the
vendors that understand the `X-OC-Mtime` header), so a two-way pair compares
sizes: a conflict keeps both versions instead of preferring the newer file.
Upload-only pairs are not affected; download-only pairs compare sizes too,
so a server-side edit that keeps the size is not downloaded. A self-signed
certificate is accepted
via the switch in the account form.

### Backend: Filen

[Filen](https://filen.io) is end-to-end encrypted and has no WebDAV or FTP
access, so Ferry uses rclone's native `filen` backend. The account form asks
for three things: the email address, the password and an **API key**. The
key is required by the bundled rclone and comes from the
[Filen CLI](https://github.com/FilenCloudDienste/filen-cli): log in there and
run `filen export-api-key`. With the key no interactive login takes place,
so accounts with two-factor authentication work the same way as accounts
without. After changing the Filen password, export a new key and enter it in
the account form. Filen keeps modification times, so a conflict in a two-way
pair is resolved in favour of the newer file.

### Backend: Proton Drive (beta)

[Proton Drive](https://proton.me/drive) is end-to-end encrypted, so Ferry uses
rclone's native [`protondrive` backend](https://rclone.org/protondrive/).
rclone calls it beta and Proton does not officially support it: keep a second
copy of important files.

- **Before the first login**, open Proton Drive once in a browser. This
  creates the encryption keys that rclone needs.
- **Two-factor authentication**: enter either a one-time code or the 2FA
  secret key. A code is good for one login only, so syncing stops when Proton
  ends the session. With the secret key Ferry logs in again by itself. The
  key is stored in the encrypted configuration, but whoever gets hold of it
  together with the password has both factors.
- **Mailbox password**: only for accounts in two-password mode.
- **"CAPTCHA" error**: Proton's bot protection blocked the login. Log in with
  a browser on the same network and try again later.
- **"Folder not found"**: rclone cannot open folders that were created or
  renamed with the newer Proton desktop apps (3.x), although they show up in
  the listing ([rclone #9622](https://github.com/rclone/rclone/issues/9622)).
  Create the folder for a sync pair in Ferry instead.

## Supported Backends

For a full list of backends the engine can talk to, please refer to
[rclone.org/overview](https://rclone.org/overview/).

If you want to use a backend that is not yet implemented and it is on the list
above, please [create an issue](https://github.com/Dominik-h-hub/harbour-ferry/issues)
and I will add it.

Adding one new backend: every provider is a single Python module in
[qml/utilities/backends/](qml/utilities/backends/). The account form, the
wording of the remote browser ("libraries" vs. "folders") and the sync engine
are all generated from that definition.

### Triggering a sync from the command line

Scripts, cron jobs or other (unsandboxed) apps can start a sync without
opening Ferry. Run the commands as the device user (`defaultuser`), not as
root. The same rules apply as for the background timer: the network rule is
honored, paused pairs are left alone, and while a run is already in progress
(in the app or in the background) the new one is skipped instead of running
twice. There is deliberately no way to force a sync past the safety
limit from here; that confirmation stays in the app.

All sync pairs, through the background service:

```sh
systemctl --user start harbour-ferry-sync.service              # waits until done
systemctl --user start --no-block harbour-ferry-sync.service   # returns at once
```

`systemctl` reports success either way; the result of each pair shows up in
the app and in `journalctl --user -u harbour-ferry-sync.service`.

For a single pair, or when a script needs the result, call the helper
directly - from a terminal on the device, in your user session:

```sh
python3 /usr/share/harbour-ferry/helper/sync_helper.py                  # all pairs
python3 /usr/share/harbour-ferry/helper/sync_helper.py --pair "Taxes"   # one pair
```

`--pair` takes the pair's name as shown in the app, or its id (from
`journalctl` or the sync log). A name that several pairs share is refused -
use the id then. The helper prints one result line per pair and exits with:

| Exit code | Meaning |
|---|---|
| 0 | every pair that ran was synced (paused pairs do not count) |
| 1 | at least one pair failed |
| 2 | skipped: network rule, another run in progress, or the requested pair is paused |
| 3 | `--pair` matched no pair, or more than one |
| 64 | invalid arguments |

### Diagnosing a frozen app

If Ferry stops responding, it can write out where its Python code is
stuck - in every thread, even when the interpreter itself is blocked. Run
these as the device user (`defaultuser`) in a terminal on the device while
the app is frozen:

```sh
pgrep -af harbour-ferry     # find the app process: ".../sailfish-qml harbour-ferry"
kill -USR1 <pid>            # the app keeps running, nothing is changed
cat ~/.local/share/harbour-ferry/harbour-ferry/logs/stack-dump.log
```

Every signal adds one dump to the file, so a second one a few seconds
later shows whether the app is really stuck or just busy. Attach the file
to the bug report.

Only send the signal to the app process (or to the background helper,
`.../sync_helper.py`): another process - the launcher, for example - is
terminated by `SIGUSR1`, so do not use `pkill -f harbour-ferry`.

Note for developers: under the Qt Creator debugger, flight mode (or any
loss of the Wi-Fi connection to the PC) cuts the connection the app writes
its output to. The app then freezes or exits - that is the debug session,
not Ferry; started normally, the app is not affected.

## Technical Information

- Qt 5.6.3 (Sailfish OS Silica UI) + Python 3 backend via PyOtherSide — no C++,
  no Java
- **rclone** as the one and only transfer and sync engine, bundled in the RPM
  (aarch64, armv7hl, i486); currently v1.76.1, see
  [rclone-binaries/](rclone-binaries/README.md) for how to update it
- Background sync as a short-lived systemd user timer — no permanent daemon, no
  battery drain
- Credentials are stored through the Sailfish Secrets API; the rclone config
  itself is encrypted with rclone's own config encryption, so no plaintext
  credentials land on disk
- Sandboxing is disabled (`Sandboxing=Disabled`): inside the jail the Secrets
  daemon socket is invisible and `systemctl`/`python3` cannot be executed, which
  makes background sync and secure credential storage impossible
- Tested on:
  - Fairphone 4 - Sailfish OS 5.0.0.62
  - Emulator - Sailfish OS 5.0.0.62

## Contributing to the project

We are happy about any contribution to the project, whether it's bug fixes, new
features, translations or documentation.

## Localization

All language/regional translations are managed via [hosted.weblate.org](https://hosted.weblate.org/projects/harbour-ferry/)

If you want to contribute or create a new translations, please submit them via Weblate and don't submit them as pull requests.

Thanks for your consideration and contribution!

## License

This project is licensed under the Apache License 2.0 - see [LICENSE](LICENSE).

The packages additionally contain the rclone binary, which is licensed under
the MIT license. Its license notice ships with the package, see
[licenses/rclone-LICENSE.txt](licenses/rclone-LICENSE.txt).

## AI Information

AI (Claude) was used to:

- Generate comments in the code
- Generate technical documentation
- Code review and refactoring
- Debugging and testing support

## Trademark Disclaimer

Sailfish OS and the Sailfish OS logo are trademarks of Jolla Group Ltd.
Seafile is a trademark of Seafile Ltd. Nextcloud is a trademark of Nextcloud
GmbH. This project is not affiliated with, endorsed by or sponsored by any of
them.
