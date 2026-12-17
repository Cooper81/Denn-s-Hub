#!/bin/bash -e
# Copyright (c) 2026 Cooper81 - MIT License
# pi-gen stage: continues from stage2 (Raspberry Pi OS Lite) and adds Denn's Hub with the touch kiosk.
if [ ! -d "${ROOTFS_DIR}" ]; then
	copy_previous
fi
