#!/usr/bin/env python3
"""100 % crops for the mandatory pixel-level checks.

Usage:  python3 crops.py IN.tif --at x,y[,size] [--at ...] --out DIR [--before OTHER.tif]

- Each crop is centred on x,y. The default size is 600 px. Crops are clamped to the frame and written as
  8-bit JPG.
- With --before, the same region from OTHER.tif is placed on the left, giving before|after pairs.
- Images of different height (for example after legs.py) are compared at the same coordinates.
"""
import argparse, os
import cv2, numpy as np


def to8(im):
    if im.dtype == np.uint16:
        return (im.astype(np.float32) / 257.0 + 0.5).astype(np.uint8)
    return im


def crop(im, x, y, s):
    H, W = im.shape[:2]
    x0 = int(min(max(x - s // 2, 0), max(W - s, 0))); y0 = int(min(max(y - s // 2, 0), max(H - s, 0)))
    return im[y0:y0 + s, x0:x0 + s]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--at", action="append", required=True, help="x,y[,size]")
    ap.add_argument("--out", required=True)
    ap.add_argument("--before")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    im = to8(cv2.imread(a.src, cv2.IMREAD_UNCHANGED))
    bf = to8(cv2.imread(a.before, cv2.IMREAD_UNCHANGED)) if a.before else None
    for spec in a.at:
        p = [int(v) for v in spec.split(",")]
        x, y = p[0], p[1]; s = p[2] if len(p) > 2 else 600
        c = crop(im, x, y, s)
        cv2.imwrite(os.path.join(a.out, "crop_%d_%d.jpg" % (x, y)), c, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if bf is not None:
            b = crop(bf, x, y, s)
            hh = min(b.shape[0], c.shape[0]); ww = min(b.shape[1], c.shape[1])
            pair = cv2.hconcat([b[:hh, :ww], c[:hh, :ww]])
            cv2.imwrite(os.path.join(a.out, "pair_%d_%d.jpg" % (x, y)), pair, [cv2.IMWRITE_JPEG_QUALITY, 95])
        print("wrote", x, y, s)


if __name__ == "__main__":
    main()
