#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Andrea Mattera
# Runs in the postmarketOS initramfs, after the root file system has been found and before it is checked and mounted
# (/hooks-extra: image/fetch-parts-mirror.sh gives it to mkinitfs).
# A damage that e2fsck -p does not dare to repair by itself stops that initramfs for ever, waiting for a key, with
# nothing on the screen. Nobody is there to answer e2fsck either: it is told to repair whatever it finds. In any other
# case (a healthy or repaired file system, no such device, no e2fsck) nothing changes, and the boot goes on as without
# this file.
root=${PMOS_ROOT:-$(blkid --uuid "$root_uuid" 2>/dev/null)}
if [ -e "$root" ] && command -v e2fsck >/dev/null; then
    e2fsck -p "$root"; r=$?
    # 4: errors left as they are. 8 and more: e2fsck could not do its work, which says nothing of the files: hands off
    if [ $((r & 4)) -ne 0 ] && [ $r -lt 8 ]; then
        e2fsck -fy "$root"; r=$?
        # in Debian: journalctl -t thinksmart
        echo "thinksmart: the root file system was damaged, e2fsck -fy: $r. Files without a name are in /lost+found" \
            > /dev/kmsg
    fi
fi
exit 0
