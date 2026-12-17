#!/bin/bash -e
# Copyright (c) 2026 Cooper81 - MIT License
# Host side: the workflow put the project into files/src; copy it into the image for the installer.
install -d "${ROOTFS_DIR}/tmp/dennshub-src"
cp -a files/src/. "${ROOTFS_DIR}/tmp/dennshub-src/"
