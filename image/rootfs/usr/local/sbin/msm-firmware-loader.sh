#!/bin/sh
# SPDX-License-Identifier: MIT
#
# Based on /usr/sbin/msm-firmware-loader.sh of the postmarketOS package msm-firmware-loader 1.5.0 (project
# linux-msm/msm-firmware-loader, MIT). Same result, link for link, with far fewer processes: the original starts
# about 500 (grep, sed, basename and one ln per blob), which on this device takes 2.4 s at every boot while udev,
# and with it every hardware probe, waits. This one reads sysfs with the shell's own `read`, keeps the names it has
# already linked in a variable and creates the links of a directory with a single ln: about 60 processes, 0.3 s.
# On Debian it is run by msm-firmware-loader.service before udev.
#
# What it does: mounts the firmware partitions of the device read-only under $BASEDIR/mnt, links their blobs into
# $BASEDIR/target (blobs already installed in the kernel's extra firmware path win) and gives that directory to
# the kernel as its extra firmware path.

# Slot suffix of A/B devices (empty on the others), as in the original.
ab_get_slot() {
	if command -v qbootctl > /dev/null; then
		ab_slot_suffix=$(qbootctl -a | grep -o 'Active slot: ..' | cut -d ":" -f2 | xargs) || :
	else
		ab_slot_suffix=$(grep -o 'androidboot\.slot_suffix=..' /proc/cmdline | cut -d "=" -f2) || :
	fi
	echo "$ab_slot_suffix"
}

# Partitions to be mounted and inspected for blobs.
FW_PARTITIONS="
	apnhlos
	bluetooth
	modem$(ab_get_slot)
	persist
"

BASEDIR="/lib/firmware/msm-firmware-loader"
PATH_PARAM=/sys/module/firmware_class/parameters/path

# Runs before udev and before a writable file system: the links live in a tmpfs.
mount -o mode=755,nodev,noexec,nosuid -t tmpfs none "$BASEDIR"
mkdir "$BASEDIR/mnt" "$BASEDIR/target"
T="$BASEDIR/target"

# /dev/disk/by-partlabel does not exist yet: the names come from sysfs.
for part in /sys/block/mmcblk*/mmcblk*p*
do
	[ -r "$part/uevent" ] || continue
	DEVNAME=
	PARTNAME=
	while IFS='=' read -r key value
	do
		case "$key" in
			DEVNAME) DEVNAME=$value ;;
			PARTNAME) PARTNAME=$value ;;
		esac
	done < "$part/uevent"

	if [ -n "$PARTNAME" ] && [ -z "${FW_PARTITIONS##*"$PARTNAME"*}" ]
	then
		mkdir "$BASEDIR/mnt/$PARTNAME"
		mount -o ro,nodev,noexec,nosuid "/dev/$DEVNAME" "$BASEDIR/mnt/$PARTNAME"
	fi
done

# Names already in $T, each between two spaces (firmware names have none), instead of asking the file system.
names=" "
# Links everything given into $T under its own name, with one ln.
link_all() {
	[ $# -eq 0 ] || ln -s "$@" "$T/"
}

# Blobs already installed in the extra firmware path come first, so they override the partitions' ones.
EXTRA_PATH=
[ -r "$PATH_PARAM" ] && read -r EXTRA_PATH < "$PATH_PARAM"
set --
if [ -d "$EXTRA_PATH" ]
then
	for blob in "$EXTRA_PATH"/*
	do
		[ -e "$blob" ] || break
		names="$names${blob##*/} "
		set -- "$@" "$blob"
	done
fi
link_all "$@"

# Blobs of the mounted partitions. A blob whose base name (up to the last dot) is already there is skipped with
# all its parts; otherwise every file starting with that base name is linked, the first partition winning.
set --
for blob in "$BASEDIR"/mnt/*/image/*
do
	[ -e "$blob" ] || continue
	base="${blob##*/}"
	base="${base%.*}"
	case "$names" in *" $base."*) continue ;; esac

	for part in "$BASEDIR"/mnt/*/image/"$base"*
	do
		name="${part##*/}"
		case "$names" in *" $name "*) continue ;; esac
		names="$names$name "
		set -- "$@" "$part"
	done
done
link_all "$@"

# WCNSS_qcom_wlan_nv.bin lives in persist and is expected in wlan/prima too.
if [ -f "$BASEDIR/mnt/persist/WCNSS_qcom_wlan_nv.bin" ]
then
	case "$names" in
		*" WCNSS_qcom_wlan_nv.bin "*) ;;
		*)
			names="${names}WCNSS_qcom_wlan_nv.bin "
			ln -s "$BASEDIR/mnt/persist/WCNSS_qcom_wlan_nv.bin" "$T/WCNSS_qcom_wlan_nv.bin"
			;;
	esac
fi

# venus (video decoder) blobs are expected in a subdirectory whose name depends on the platform: one real
# directory and a link for every known name, unless the firmware was installed there already.
case "$names" in *" venus.mdt "*) have_venus=1 ;; *) have_venus= ;; esac
if [ -n "$have_venus" ] && ! [ -d "$T/qcom" ]
then
	mkdir -p "$T/qcom/venus-x"
	set --
	for part in "$T"/venus.*
	do
		set -- "$@" "$part"
	done
	[ $# -eq 0 ] || ln -s "$@" "$T/qcom/venus-x/"
fi
if [ -n "$have_venus" ]
then
	for vdir in venus-1.8 venus-3.0 venus-4.2 venus-4.4 venus-5.2 venus-5.4 vpu-1.0 vpu-2.0
	do
		[ -d "$T/qcom/$vdir" ] || ln -s "$T/qcom/venus-x" "$T/qcom/$vdir"
	done
fi

if [ -h "$T/WCNSS_qcom_wlan_nv.bin" ] && ! [ -f "$T/wlan/prima/WCNSS_qcom_wlan_nv.bin" ]
then
	mkdir -p "$T/wlan/prima"
	ln -s "$T/WCNSS_qcom_wlan_nv.bin" "$T/wlan/prima/"
fi

# Devices with ath10k wcn3990 keep the Bluetooth firmware on its own partition: it goes into qca/.
if [ -d "$BASEDIR/mnt/bluetooth" ]
then
	mkdir -p "$T/qca"
	set --
	for btblob in "$BASEDIR"/mnt/bluetooth/image/*
	do
		set -- "$@" "$btblob"
	done
	ln -s "$@" "$T/qca/"
fi

# Some kernel versions ask for .mbn instead of the legacy .mdt: a link next to each .mdt (the kernel detects the
# type). Real directories only, as find does: the venus-* links are not followed.
for dir in "$T" "$T/qcom" "$T/qcom/venus-x" "$T/wlan" "$T/wlan/prima" "$T/qca"
do
	[ -d "$dir" ] && ! [ -h "$dir" ] || continue
	for mdt in "$dir"/*.mdt
	do
		[ -e "$mdt" ] || [ -h "$mdt" ] || continue
		ln -s "$mdt" "${mdt%.mdt}.mbn"
	done
done

# The new extra firmware path.
printf "%s" "$T" > "$PATH_PARAM"
