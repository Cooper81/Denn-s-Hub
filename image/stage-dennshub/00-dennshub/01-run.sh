#!/bin/bash -e
# Copyright (c) 2026 Cooper81 - MIT License
# Host side: the workflow put the project into files/src; copy it into the image for the installer.
install -d "${ROOTFS_DIR}/tmp/dennshub-src"
cp -a files/src/. "${ROOTFS_DIR}/tmp/dennshub-src/"
# the setup file the user fills in on a PC (user, password, Wi-Fi, SSH); applied on the first boot
install -d "${ROOTFS_DIR}/boot/firmware"
install -m 644 files/src/scripts/dennshub-setup.template.txt "${ROOTFS_DIR}/boot/firmware/dennshub-setup.txt"
