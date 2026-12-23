"""Vyrobí frontend/img/aviora.ico z rovnakých tvarov, aké má logo pri štarte."""
import os
import struct
import sys

import clr

clr.AddReference("System.Drawing")
from System import Array, Byte
from System.Drawing import Bitmap, Color, Graphics, PointF, Rectangle, SolidBrush
from System.Drawing.Drawing2D import GraphicsPath, LinearGradientBrush, SmoothingMode
from System.Drawing.Imaging import ImageFormat, PixelFormat
from System.IO import MemoryStream

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from desktop.splash import BLUE, CYAN, PLANE  # noqa: E402

color = lambda value: Color.FromArgb(255, value >> 16, value >> 8 & 255, value & 255)


def picture(size):
    image = Bitmap(size, size, PixelFormat.Format32bppArgb)
    g = Graphics.FromImage(image)
    g.SmoothingMode = SmoothingMode.AntiAlias
    tile, r = GraphicsPath(), max(4.0, size * .42)
    edge = size - .5
    for x, y, start in ((0, 0, 180), (edge - r, 0, 270), (edge - r, edge - r, 0), (0, edge - r, 90)):
        tile.AddArc(float(x), float(y), float(r), float(r), float(start), 90.0)
    tile.CloseFigure()
    g.FillPath(LinearGradientBrush(Rectangle(0, 0, size, size), color(0x1D3B6B), color(0x0B1220), 60.0), tile)
    zoom = size / 32 * (.86 if size > 32 else .94)  # malé ikony majú lietadlo o kúsok väčšie
    for *points, shade in PLANE:
        g.FillPolygon(SolidBrush(color(shade)), Array[PointF]([PointF(size / 2 + (x - 16) * zoom, size / 2 + (y - 14.6) * zoom) for x, y in points]))
    out = MemoryStream()
    image.Save(out, ImageFormat.Png)
    return bytes(out.ToArray())


sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
images, offset, head, data = [picture(s) for s in sizes], 6 + 16 * len(sizes), struct.pack("<HHH", 0, 1, len(sizes)), b""
for size, png in zip(sizes, images):
    head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset + len(data))
    data += png
with open(os.path.join(ROOT, "frontend", "img", "aviora.ico"), "wb") as f:
    f.write(head + data)
if len(sys.argv) > 1:  # ukážka na pozretie
    open(sys.argv[1], "wb").write(images[-1])
