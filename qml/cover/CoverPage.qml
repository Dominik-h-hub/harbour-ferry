/*
 * Ferry - cover: sync status + "sync now" action.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

import QtQuick 2.0
import Sailfish.Silica 1.0
import io.thp.pyotherside 1.5

CoverBackground {
    id: cover

    property int pairCount: 0
    property int failCount: 0
    property string lastRun: ""
    property bool syncing: false
    // Progress of a "Sync all" run: pairs in the run, pairs finished, and
    // the name of the pair being synced. total stays 0 for a single pair.
    property int runTotal: 0
    property int runDone: 0
    property string currentName: ""
    // A run of the timer helper - no events from there, so the cover asks.
    property bool externalRun: false

    onStatusChanged: {
        if (status === Cover.Active) {
            python.refresh();
        }
    }

    // Round launcher icon (installed under /usr/share/icons/hicolor) displayed at the top of the cover.
    Image {
        id: appIcon
        source: "image://theme/harbour-ferry"
        anchors {
            top: parent.top
            topMargin: Theme.paddingLarge
            horizontalCenter: parent.horizontalCenter
        }
        width: Math.round(parent.width * 0.5)
        height: width
        sourceSize.width: width
        sourceSize.height: width
        fillMode: Image.PreserveAspectFit
        smooth: true
    }

    Column {
        anchors {
            left: parent.left; right: parent.right
            verticalCenter: parent.verticalCenter
            verticalCenterOffset: Theme.paddingLarge
            margins: Theme.paddingMedium
        }
        spacing: Theme.paddingSmall

        Label {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "FerrySync"
            font.pixelSize: Theme.fontSizeMedium
            color: Theme.primaryColor
        }

        Label {
            anchors.horizontalCenter: parent.horizontalCenter
            text: cover.syncing ? qsTr("Syncing ...")
                : (cover.pairCount === 0 ? qsTr("No sync pairs")
                : (cover.failCount > 0 ? qsTr("%1 failed").arg(cover.failCount)
                                       : qsTr("%1 pairs OK").arg(cover.pairCount)))
            color: cover.failCount > 0 && !cover.syncing ? "#ff6666"
                                                         : Theme.secondaryHighlightColor
            font.pixelSize: Theme.fontSizeSmall
        }

        Label {
            // Which pair is running, and how far the run has got.
            x: Theme.paddingSmall
            width: parent.width - 2 * Theme.paddingSmall
            horizontalAlignment: Text.AlignHCenter
            truncationMode: TruncationMode.Fade
            visible: cover.syncing && text.length > 0
            text: (cover.runTotal > 0
                   ? (Math.min(cover.runDone + 1, cover.runTotal) + " / " + cover.runTotal
                      + (cover.currentName.length > 0 ? "  " : ""))
                   : "") + cover.currentName
            color: Theme.secondaryColor
            font.pixelSize: Theme.fontSizeExtraSmall
        }

        Label {
            anchors.horizontalCenter: parent.horizontalCenter
            visible: cover.lastRun.length > 0 && !cover.syncing
            text: cover.lastRun
            color: Theme.secondaryColor
            font.pixelSize: Theme.fontSizeExtraSmall
        }
    }

    CoverActionList {
        enabled: cover.pairCount > 0 && !cover.syncing

        CoverAction {
            iconSource: "image://theme/icon-cover-sync"
            onTriggered: {
                cover.syncing = true;
                python.call('sync_engine.run_all_async', [], function() {});
            }
        }
    }

    // Polls while the cover is visible: quickly during a run of another
    // process, slowly otherwise - a timer helper run that starts while the
    // cover is already active sends no event, only a poll can notice it.
    Timer {
        interval: cover.externalRun ? 5000 : 30000
        repeat: true
        running: cover.status === Cover.Active
        onTriggered: python.refresh()
    }

    Python {
        id: python

        // See MainPage: the cover can turn active before the imports are done.
        property bool ready: false

        function refresh() {
            if (!ready) {
                return;
            }
            call('sync_engine.run_state', [], function(state) {
                state = state || {running: "", queued: [], external: false};
                cover.externalRun = !!state.external;
                if (state.external) {
                    cover.syncing = state.running.length > 0
                                    || state.queued.length > 0;
                } else if (state.running.length === 0
                           && state.queued.length === 0
                           && cover.runTotal === 0) {
                    // Nothing runs in this process either.
                    cover.syncing = false;
                }
            });
            call('sync_pairs.get_store', [], function(store) {
                cover.pairCount = store.pairs.length;
                cover.lastRun = store.last_global_run || "";
                var fails = 0;
                for (var i = 0; i < store.pairs.length; i++) {
                    if (store.pairs[i].last_ok === false) {
                        fails++;
                    }
                }
                cover.failCount = fails;
            });
        }

        Component.onCompleted: {
            addImportPath(Qt.resolvedUrl('../utilities'));

            setHandler('sync-queued', function(info) {
                cover.syncing = true;
                cover.runTotal = (info.pairs || []).length;
                cover.runDone = 0;
                cover.currentName = "";
            });

            setHandler('sync-status', function(info) {
                if (info.running) {
                    cover.syncing = true;
                    cover.currentName = info.name || "";
                } else if (cover.runTotal > 0) {
                    cover.runDone++;
                    cover.currentName = "";
                } else {
                    // A single pair, started from its context menu.
                    cover.syncing = false;
                    cover.currentName = "";
                    refresh();
                }
            });

            setHandler('sync-all-finished', function(info) {
                cover.syncing = false;
                cover.runTotal = 0;
                cover.runDone = 0;
                cover.currentName = "";
                refresh();
            });

            importModule('sync_pairs', function() {
                importModule('sync_engine', function() {
                    ready = true;
                    refresh();
                });
            });
        }

        onError: console.log('[ferry] cover python error: ' + traceback)
    }
}
