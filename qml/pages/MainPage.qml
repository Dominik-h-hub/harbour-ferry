/*
 * Ferry - main page with two tabs:
 * left "Local syncs", right "Remote" (top level of the remote; tapping an
 * entry opens the remote browser). What that top level is called comes from
 * the backend: libraries on Seafile, folders on Nextcloud (Terminology.qml).
 * Custom tab bar (Qt 5.6 compatible), pinned to the bottom of the page so
 * the labels stay clear of the device notch.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

import QtQuick 2.0
import Sailfish.Silica 1.0
import io.thp.pyotherside 1.5

Page {
    id: page
    allowedOrientations: Orientation.All

    property int currentTab: 0
    property bool loading: false
    property string lastGlobalRun: ""
    property string skipBanner: ""
    property bool anySafetyAbort: false
    // Set while the timer helper (or the command line) is running a sync in
    // its own process: no events arrive from there, so the list asks for the
    // run state more often (see the refresh timer).
    property bool externalRun: false

    // Same file types as the remote browser opens (RemoteBrowserPage).
    function isTextFile(name) {
        return /\.(txt|md)$/i.test(name);
    }

    function isImageFile(name) {
        return /\.(jpe?g|png|gif|bmp|webp)$/i.test(name);
    }
    property bool remoteLoaded: false
    property string remoteError: ""
    // Separate from "loading": that one is shared with the sync pair
    // refresh, which runs right before the remote listing when the page
    // becomes active again.
    property bool remoteLoading: false
    // Backend wording for the remote top level ({key, one, many} from Python).
    property var remoteTerms: ({})

    Terminology {
        id: terms
        source: page.remoteTerms
    }

    onStatusChanged: {
        if (status === PageStatus.Active) {
            python.refresh();
            if (currentTab === 1) {
                python.loadLibraries();
            }
        }
    }

    onCurrentTabChanged: {
        if (currentTab === 1 && !remoteLoaded) {
            python.loadLibraries();
        }
    }

    // Direction between local (left) and remote (right); twoWay is what a
    // two-way pair shows in that place.
    function modeArrow(mode, twoWay) {
        if (mode === "push") {
            return "→";
        }
        if (mode === "pull") {
            return "←";
        }
        if (mode === "move") {
            // Upload and delete from device.
            return "⇒";
        }
        return twoWay;
    }

    ListModel { id: pairsModel }
    ListModel { id: libsModel }

    // --- Tab bar -----------------------------------------------------------

    Row {
        id: tabBar
        anchors.bottom: parent.bottom
        width: parent.width
        height: Theme.itemSizeMedium
        z: 1

        Repeater {
            model: [qsTr("Local syncs"), qsTr("Remote")]

            delegate: BackgroundItem {
                width: tabBar.width / 2
                height: tabBar.height
                onClicked: page.currentTab = index

                Label {
                    anchors.centerIn: parent
                    text: modelData
                    font.pixelSize: Theme.fontSizeLarge
                    color: page.currentTab === index ? Theme.highlightColor
                                                     : Theme.secondaryColor
                }

                Rectangle {
                    anchors.top: parent.top
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: parent.width - 2 * Theme.paddingLarge
                    height: Math.round(Theme.paddingSmall / 2) + 1
                    radius: height / 2
                    color: Theme.highlightColor
                    visible: page.currentTab === index
                }
            }
        }
    }

    // Thin divider so list content scrolling up to the bar stays readable.
    Rectangle {
        anchors.bottom: tabBar.top
        width: parent.width
        height: 1
        z: 1
        color: Theme.secondaryColor
        opacity: 0.4
    }

    // --- Left tab: local syncs ----------------------------------------------

    SilicaListView {
        id: localView
        visible: page.currentTab === 0
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: tabBar.top
        clip: true
        model: pairsModel

        header: Column {
            width: localView.width

            Item { width: 1; height: Theme.itemSizeSmall }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                visible: page.skipBanner.length > 0
                wrapMode: Text.WordWrap
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.highlightColor
                text: qsTr("Last sync skipped: %1").arg(page.skipBanner)
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                visible: page.anySafetyAbort
                wrapMode: Text.WordWrap
                font.pixelSize: Theme.fontSizeSmall
                color: "#ff9955"
                text: qsTr("Sync paused: unusually many changes - long-press the pair and choose 'Force sync' to confirm")
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                visible: page.lastGlobalRun.length > 0
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.secondaryColor
                text: qsTr("Last full sync: %1").arg(page.lastGlobalRun)
            }

            Item { width: 1; height: Theme.paddingLarge }
        }

        PullDownMenu {
            MenuItem {
                text: qsTr("Settings")
                onClicked: pageStack.push(Qt.resolvedUrl("SettingsPage.qml"))
            }
            MenuItem {
                text: qsTr("New sync pair")
                onClicked: pageStack.push(Qt.resolvedUrl("SyncPairEditorPage.qml"))
            }
            MenuItem {
                text: qsTr("Sync now")
                enabled: pairsModel.count > 0
                onClicked: python.syncAll()
            }
        }

        ViewPlaceholder {
            enabled: pairsModel.count === 0 && !page.loading && page.currentTab === 0
            text: qsTr("No sync pairs yet")
            hintText: qsTr("Pull down to create one")
        }

        delegate: ListItem {
            id: listItem
            contentHeight: pairColumn.height + 2 * Theme.paddingMedium
            menu: contextMenu

            function requestDeletion() {
                remorseAction(qsTr("Deleting sync pair"), function() {
                    python.deletePair(pair_id);
                });
            }

            function requestTransferReset() {
                remorseAction(qsTr("Resetting transfer list"), function() {
                    python.resetTransferList(pair_id);
                });
            }

            function requestLockDeletion() {
                remorseAction(qsTr("Deleting lock file"), function() {
                    python.deleteLockFile(pair_id);
                });
            }

            Image {
                id: typeIcon
                x: Theme.horizontalPageMargin
                anchors.verticalCenter: parent.verticalCenter
                source: pair_type === "folder" ? "image://theme/icon-m-folder"
                                               : "image://theme/icon-m-file-other"
            }

            // Status at the right edge: a spinner while the pair runs, an
            // ellipsis while it waits for its turn in a "Sync all" run, and
            // the result of the last run otherwise. The spinner sits on top
            // of the glyph, which keeps the space it takes in the layout.
            BusyIndicator {
                anchors.centerIn: statusGlyph
                size: BusyIndicatorSize.Small
                running: model.running
                visible: model.running
            }

            Label {
                id: statusGlyph
                anchors.right: parent.right
                anchors.rightMargin: Theme.horizontalPageMargin
                anchors.verticalCenter: parent.verticalCenter
                font.pixelSize: Theme.fontSizeLarge
                opacity: running ? 0.0 : 1.0
                text: running ? "⇄"
                    : queued ? "…"
                    : (paused ? "⏸"
                    : (last_ok === "ok" ? "✓"
                    : (last_ok === "fail" ? "✗" : "•")))
                color: running ? Theme.highlightColor
                     : queued ? Theme.secondaryHighlightColor
                     : (paused ? "#ff9955"
                     : (last_ok === "ok" ? "#66cc66"
                     : (last_ok === "fail" ? "#ff6666" : Theme.secondaryColor)))
            }

            Column {
                id: pairColumn
                anchors.left: typeIcon.right
                anchors.leftMargin: Theme.paddingLarge
                anchors.right: statusGlyph.left
                anchors.rightMargin: Theme.paddingLarge
                anchors.verticalCenter: parent.verticalCenter

                Label {
                    width: parent.width
                    text: pair_name.length > 0 ? pair_name : local_name
                    truncationMode: TruncationMode.Fade
                    color: listItem.highlighted ? Theme.highlightColor : Theme.primaryColor
                }

                Label {
                    width: parent.width
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.secondaryColor
                    truncationMode: TruncationMode.Fade
                    // The arrow marks a one-way pair (→ upload, ← download);
                    // two-way pairs stay unmarked, so the default case adds
                    // no noise. A custom name replaces the local name in the
                    // first line, so both sides move here - with an arrow
                    // either way.
                    text: pair_name.length > 0
                          ? local_name + " " + page.modeArrow(pair_mode, "↔") + " "
                            + remote_name
                          : (pair_mode === "bisync" ? ""
                                                    : page.modeArrow(pair_mode, "") + " ")
                            + remote_name
                }

                Label {
                    // Own line: next to "local ↔ remote" it would fade out.
                    width: parent.width
                    font.pixelSize: Theme.fontSizeExtraSmall
                    color: Theme.secondaryColor
                    truncationMode: TruncationMode.Fade
                    visible: last_run.length > 0
                    text: last_run
                }

                Label {
                    // While the pair runs or waits, that is what it says -
                    // not the message of its previous run.
                    readonly property string current:
                        running ? qsTr("Syncing ...")
                                : (queued ? qsTr("Waiting to sync ...") : "")
                    width: parent.width
                    font.pixelSize: Theme.fontSizeExtraSmall
                    color: current.length > 0 ? Theme.secondaryHighlightColor
                         : (last_ok === "fail" ? "#ff6666" : "#ff9955")
                    wrapMode: Text.WordWrap
                    visible: text.length > 0
                    text: current.length > 0 ? current : message
                }
            }

            Component {
                id: contextMenu
                ContextMenu {
                    MenuItem {
                        text: qsTr("Sync this pair")
                        enabled: !running && !queued
                        onClicked: python.syncPair(pair_id, false)
                    }
                    MenuItem {
                        visible: safety_abort
                        text: qsTr("Force sync (confirm big change)")
                        enabled: !running
                        onClicked: python.syncPair(pair_id, true)
                    }
                    MenuItem {
                        visible: paused && !safety_abort
                        text: qsTr("Resume")
                        onClicked: python.resumePair(pair_id)
                    }
                    MenuItem {
                        // Keeps the timer from retrying a pair that cannot
                        // succeed right now; "Sync this pair" still works.
                        visible: !paused
                        text: qsTr("Pause sync")
                        onClicked: python.pausePair(pair_id)
                    }
                    MenuItem {
                        // Only offered when rclone named the lock that
                        // blocked the last run - never a guess.
                        visible: lock_blocked
                        text: qsTr("Delete lock file")
                        enabled: !running
                        onClicked: listItem.requestLockDeletion()
                    }
                    MenuItem {
                        // The next run compares every file against the
                        // destination again and transfers what is missing.
                        visible: skip_transferred
                        text: qsTr("Transfer missing files again")
                        enabled: !running
                        onClicked: listItem.requestTransferReset()
                    }
                    MenuItem {
                        text: qsTr("Show log")
                        onClicked: pageStack.push(Qt.resolvedUrl("SyncLogPage.qml"),
                                                  { pairId: pair_id })
                    }
                    MenuItem {
                        text: qsTr("Edit")
                        onClicked: pageStack.push(Qt.resolvedUrl("SyncPairEditorPage.qml"),
                                                  { pairId: pair_id })
                    }
                    MenuItem {
                        text: qsTr("Delete")
                        onClicked: listItem.requestDeletion()
                    }
                }
            }
        }

        VerticalScrollDecorator { }
    }

    // --- Right tab: remote top level overview --------------------------------

    SilicaListView {
        id: remoteView
        visible: page.currentTab === 1
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: tabBar.top
        clip: true
        model: libsModel

        // Keeps the first entry clear of the status bar / notch area.
        header: Item { width: remoteView.width; height: Theme.itemSizeSmall }

        PullDownMenu {
            MenuItem {
                text: qsTr("Settings")
                onClicked: pageStack.push(Qt.resolvedUrl("SettingsPage.qml"))
            }
            MenuItem {
                // The root as a folder of its own: upload, download, rename
                // and delete for the files in it live on the browser page.
                // Not on Seafile, whose root is the list of libraries.
                visible: terms.key !== "library"
                text: qsTr("Open root folder")
                onClicked: pageStack.push(Qt.resolvedUrl("RemoteBrowserPage.qml"),
                                          { remotePath: "" })
            }
            MenuItem {
                text: terms.createTitle
                onClicked: {
                    var dialog = pageStack.push(newLibraryDialog);
                    dialog.accepted.connect(function() {
                        python.makeLibrary(dialog.libraryName);
                    });
                }
            }
            MenuItem {
                text: qsTr("Refresh")
                onClicked: python.loadLibraries()
            }
        }

        ViewPlaceholder {
            enabled: libsModel.count === 0 && !page.loading && page.currentTab === 1
            text: page.remoteError.length > 0 ? page.remoteError : terms.none
            hintText: page.remoteError.length > 0
                      ? qsTr("Check the account settings, then pull down to refresh")
                      : terms.createHint
        }

        delegate: ListItem {
            id: libItem
            width: remoteView.width
            contentHeight: Theme.itemSizeMedium
            menu: is_dir ? null : rootFileMenu
            onClicked: {
                if (is_dir) {
                    pageStack.push(Qt.resolvedUrl("RemoteBrowserPage.qml"),
                                   { remotePath: path });
                } else {
                    openMenu();
                }
            }

            Image {
                id: libIcon
                x: Theme.horizontalPageMargin
                anchors.verticalCenter: parent.verticalCenter
                source: !is_dir ? "image://theme/icon-m-file-other"
                      : (encrypted ? "image://theme/icon-m-device-lock"
                                   : "image://theme/icon-m-folder")
            }

            Label {
                id: libName
                anchors.left: libIcon.right
                anchors.leftMargin: Theme.paddingLarge
                anchors.right: parent.right
                anchors.rightMargin: Theme.horizontalPageMargin
                anchors.verticalCenter: parent.verticalCenter
                anchors.verticalCenterOffset: is_dir ? 0 : -Theme.paddingMedium
                text: name
                truncationMode: TruncationMode.Fade
                color: libItem.highlighted ? Theme.highlightColor : Theme.primaryColor
            }

            Label {
                visible: !is_dir
                anchors.left: libName.left
                anchors.top: libName.bottom
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.secondaryColor
                text: (size >= 0 ? Format.formatFileSize(size) + "  " : "") + mtime
            }

            // A file in the root: viewing and editing open their own pages;
            // everything that transfers or changes it lives on the browser
            // page, which has the transfer panel and the confirmations.
            Component {
                id: rootFileMenu
                ContextMenu {
                    MenuItem {
                        visible: page.isTextFile(name) || page.isImageFile(name)
                        text: qsTr("View")
                        onClicked: pageStack.push(
                            Qt.resolvedUrl(page.isTextFile(name) ? "TextViewerPage.qml"
                                                                 : "ImageViewerPage.qml"),
                            { remotePath: path, fileName: name })
                    }
                    MenuItem {
                        visible: page.isTextFile(name)
                        text: qsTr("Edit")
                        onClicked: pageStack.push(Qt.resolvedUrl("TextEditorPage.qml"),
                                                  { remotePath: path, fileName: name })
                    }
                    MenuItem {
                        text: qsTr("Open root folder")
                        onClicked: pageStack.push(Qt.resolvedUrl("RemoteBrowserPage.qml"),
                                                  { remotePath: "" })
                    }
                }
            }
        }

        VerticalScrollDecorator { }
    }

    BusyIndicator {
        anchors.centerIn: parent
        size: BusyIndicatorSize.Large
        running: page.loading && ((page.currentTab === 0 && pairsModel.count === 0)
                                  || (page.currentTab === 1 && libsModel.count === 0))
    }

    Component {
        id: newLibraryDialog
        Dialog {
            allowedOrientations: Orientation.All
            property string libraryName: nameField.text

            Column {
                width: parent.width
                DialogHeader { title: terms.createTitle }
                TextField {
                    id: nameField
                    width: parent.width
                    label: qsTr("Name")
                    placeholderText: qsTr("Name")
                    focus: true
                    EnterKey.iconSource: "image://theme/icon-m-enter-accept"
                    EnterKey.onClicked: accept()
                }
            }
        }
    }

    // Pick up results of background (timer) runs while the page is visible.
    // While another process syncs, the list follows it every few seconds.
    Timer {
        interval: page.externalRun ? 3000 : 30000
        repeat: true
        running: page.status === PageStatus.Active
        onTriggered: python.refresh()
    }

    Python {
        id: python

        function baseName(path) {
            var parts = path.replace(/\/+$/, "").split("/");
            return parts.length > 0 ? parts[parts.length - 1] : path;
        }

        // Set once every module is imported. The page turns active (and its
        // refresh timer starts) before that, and a call into a module that
        // is not imported yet fails - the import chain below refreshes
        // itself when it is done.
        property bool ready: false

        function refresh() {
            if (!ready) {
                return;
            }
            page.loading = true;
            // The run state first: the list is rebuilt from the store, and
            // without it every pair would read as "not running" - a pair
            // still transferring a large file showed the tick of its
            // previous run.
            call('sync_engine.run_state', [], function(state) {
                state = state || {running: "", queued: [], external: false};
                page.externalRun = !!state.external;
                buildList(state);
            });
        }

        function buildList(state) {
            var queued = {};
            for (var q = 0; q < state.queued.length; q++) {
                queued[state.queued[q]] = true;
            }
            call('sync_pairs.get_store', [], function(store) {
                page.loading = false;
                page.lastGlobalRun = store.last_global_run || "";
                page.skipBanner = store.last_skip || "";
                var abort = false;
                pairsModel.clear();
                // Sorted by the name shown in the list (own name, else the
                // local base name), case-insensitive; the id keeps pairs
                // with the same name in a stable order.
                var pairs = store.pairs.slice(0);
                pairs.sort(function(a, b) {
                    var na = ((a.name || "").trim() || baseName(a.local || "")).toLowerCase();
                    var nb = ((b.name || "").trim() || baseName(b.local || "")).toLowerCase();
                    var c = na.localeCompare(nb);
                    if (c !== 0) {
                        return c;
                    }
                    return String(a.id).localeCompare(String(b.id));
                });
                for (var i = 0; i < pairs.length; i++) {
                    var pair = pairs[i];
                    if (pair.safety_abort) {
                        abort = true;
                    }
                    pairsModel.append({
                        pair_id: pair.id,
                        pair_type: pair.type,
                        // Unknown or missing modes are two-way, as in
                        // sync_pairs.pair_mode().
                        pair_mode: (pair.mode === "push" || pair.mode === "pull"
                                    || pair.mode === "move")
                                   ? pair.mode : "bisync",
                        pair_name: (pair.name || "").trim(),
                        local_name: baseName(pair.local),
                        // A pair on the remote root stores "/".
                        remote_name: baseName(pair.remote) || "/",
                        last_run: pair.last_run || "",
                        message: (pair.last_message && pair.last_message !== "OK")
                                 ? pair.last_message
                                 : (pair.paused ? qsTr("Paused - long-press to resume") : ""),
                        paused: !!pair.paused,
                        safety_abort: !!pair.safety_abort,
                        lock_blocked: !!pair.lock_blocked,
                        skip_transferred: !!pair.skip_transferred
                                          && (pair.mode === "push" || pair.mode === "pull"),
                        running: pair.id === state.running,
                        queued: !!queued[pair.id] && pair.id !== state.running,
                        last_ok: pair.last_ok === true ? "ok"
                               : (pair.last_ok === false ? "fail" : "never")
                    });
                }
                page.anySafetyAbort = abort;
            });
        }

        function loadLibraries() {
            if (page.remoteLoading) {
                // A listing is already on its way - a second one would only
                // repeat the same remote round trip.
                return;
            }
            page.remoteLoading = true;
            page.loading = true;
            page.remoteError = "";
            call('remote_browser.list_dir', [""], function(result) {
                page.remoteLoading = false;
                page.loading = false;
                page.remoteLoaded = true;
                libsModel.clear();
                if (result.ok) {
                    // Files in the root are listed as well - on every
                    // backend but Seafile the root is an ordinary folder, and
                    // a Seafile root holds nothing but libraries anyway.
                    for (var i = 0; i < result.entries.length; i++) {
                        libsModel.append(result.entries[i]);
                    }
                } else {
                    page.remoteError = result.message;
                }
            });
        }

        function makeLibrary(name) {
            call('remote_browser.make_dir', ["", name], function(result) {
                Notices.show(result.ok ? terms.created : result.message);
                loadLibraries();
            });
        }

        function findIndex(pairId) {
            for (var i = 0; i < pairsModel.count; i++) {
                if (pairsModel.get(i).pair_id === pairId) {
                    return i;
                }
            }
            return -1;
        }

        // Marks every pair as waiting right away - the run reports its own
        // queue a moment later (sync-queued), and a run that is skipped
        // clears it again with sync-all-finished.
        function markQueued(ids) {
            for (var i = 0; i < pairsModel.count; i++) {
                var item = pairsModel.get(i);
                var waiting = ids === null ? !item.paused
                                           : ids.indexOf(item.pair_id) >= 0;
                if (waiting && !item.running) {
                    pairsModel.setProperty(i, "queued", true);
                }
            }
        }

        function syncAll() {
            Notices.show(qsTr("Synchronization started"));
            markQueued(null);
            call('sync_engine.run_all_async', [], function() {});
        }

        function syncPair(pairId, force) {
            call('sync_engine.run_pair_async', [pairId, force], function() {});
        }

        function resumePair(pairId) {
            call('sync_pairs.update_pair', [pairId, { paused: false }], function() {
                refresh();
            });
        }

        function pausePair(pairId) {
            call('sync_pairs.update_pair', [pairId, { paused: true }], function() {
                refresh();
            });
        }

        function deleteLockFile(pairId) {
            call('sync_engine.delete_lock_file', [pairId], function(result) {
                Notices.show(result.busy
                             ? qsTr("A sync is running - try again when it has finished")
                             : (!result.ok ? result.message
                             : (result.removed > 0 ? qsTr("Lock file deleted")
                                                   : qsTr("No lock file found"))));
                refresh();
            });
        }

        function resetTransferList(pairId) {
            call('sync_engine.reset_transfer_list', [pairId], function(result) {
                Notices.show(result.busy
                             ? qsTr("A sync is running - try again when it has finished")
                             : (!result.ok ? result.message
                                           : qsTr("Missing files are transferred at the next sync")));
                refresh();
            });
        }

        function deletePair(pairId) {
            call('sync_pairs.delete_pair', [pairId], function() {
                Notices.show(qsTr("Sync pair deleted"));
                refresh();
            });
        }

        function loadTerms() {
            call('config_manager.get_account_summary', [], function(summary) {
                page.remoteTerms = (summary && summary.terms) ? summary.terms : ({});
            });
        }

        function applyStartTab() {
            // Start page from the settings (default: local syncs). Only at
            // app start - later changes apply the next time the app opens.
            call('settings_manager.get', ['start_tab'], function(tab) {
                if (tab === "remote") {
                    page.currentTab = 1;
                }
            });
        }

        function checkFirstRun() {
            // First-start wizard: open the account dialog
            // directly when no account is configured yet.
            call('config_manager.get_account_summary', [], function(summary) {
                page.remoteTerms = (summary && summary.terms) ? summary.terms : ({});
                if (!summary && pageStack.depth === 1) {
                    Notices.show(qsTr("Welcome! Please set up your account first."));
                    pageStack.push(Qt.resolvedUrl("AccountPage.qml"));
                }
            });
        }

        Component.onCompleted: {
            addImportPath(Qt.resolvedUrl('../utilities'));

            setHandler('sync-queued', function(info) {
                markQueued(info.pairs || []);
            });

            setHandler('sync-status', function(info) {
                var index = findIndex(info.pair);
                if (index >= 0) {
                    pairsModel.setProperty(index, "running", !!info.running);
                    pairsModel.setProperty(index, "queued", false);
                    if (!info.running) {
                        // Picks up the result, and keeps the pairs that
                        // are still waiting marked (refresh asks the run).
                        refresh();
                    }
                }
            });

            setHandler('sync-all-finished', function(info) {
                if (info.skipped) {
                    Notices.show(qsTr("Sync skipped: %1").arg(info.reason));
                } else if (info.stopped) {
                    // Connection lost or server down during the run - the
                    // remaining pairs were not started.
                    Notices.show(qsTr("Sync stopped: %1").arg(info.reason));
                } else {
                    Notices.show(qsTr("Synchronization finished"));
                }
                refresh();
            });

            setHandler('settings-applied', function(result) {
                Notices.show(result.message);
            });

            setHandler('account-result', function(result) {
                // The result is shown on the AccountTestPage; this page just
                // has to pick up the new account - including its wording,
                // which changes with the backend.
                loadTerms();
                page.remoteLoaded = false;
                if (page.currentTab === 1) {
                    python.loadLibraries();
                }
            });

            importModule('sync_pairs', function() {
                importModule('sync_engine', function() {
                    importModule('remote_browser', function() {
                        importModule('config_manager', function() {
                            importModule('settings_manager', function() {
                                ready = true;
                                applyStartTab();
                                refresh();
                                checkFirstRun();
                            });
                        });
                    });
                });
            });
        }

        onError: {
            console.log('[ferry] python error: ' + traceback);
            page.loading = false;
            page.remoteLoading = false;
        }
    }
}
