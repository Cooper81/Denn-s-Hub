# Copyright (c) 2026 Cooper81 - MIT License
# Documentation only: how scripts/cursors/dennshub-blank was generated (one transparent 24x24 Xcursor image).
import struct
SIZE = 24
img = struct.pack('<IIIIIIIII', 36, 0xFFFD0002, SIZE, 1, SIZE, SIZE, 0, 0, 0) + bytes(SIZE * SIZE * 4)
toc = struct.pack('<III', 0xFFFD0002, SIZE, 28)
open('left_ptr', 'wb').write(b'Xcur' + struct.pack('<III', 16, 0x10000, 1) + toc + img)
