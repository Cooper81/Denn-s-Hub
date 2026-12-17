#!/bin/bash -e
# Copyright (c) 2026 Cooper81 - MIT License
# Inside the image: run the normal installer in image mode (no services are started, the token is created on first boot).
cd /tmp/dennshub-src
bash ./install.sh --image
rm -rf /tmp/dennshub-src
