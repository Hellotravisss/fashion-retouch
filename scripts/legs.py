#!/usr/bin/env python3
"""Leg lengthening, the standard fashion retouch.

Usage:  python3 legs.py IN.tif OUT.tif --zone Y0 Y1 --amount 0.10

What it does:
- Only the shin zone is stretched, from the knee line (Y0) to just above the shoes (Y1).
  Thighs, feet and shoes keep their exact shape. Stretching the feet is what makes a lengthening edit obvious.
- The local vertical scale is 1 + amount * 2*sin^2(pi*t) inside the zone. The scale therefore rises and falls
  smoothly, so there is no visible kink at the knee or ankle. Because the mean of 2*sin^2 is 1, the shins
  become exactly `amount` longer.
- The added height is cropped from the top of the frame (normally empty wall). The output keeps the input size.
- Typical amounts are 5-10 %. Beyond that, proportions start to read as fake.
"""
import argparse, shutil, subprocess
import cv2, numpy as np


def copy_icc(src, dst):
    if shutil.which("exiftool") is None:
        print("WARNING: exiftool not found - %s has NO ICC profile" % dst); return
    subprocess.run(["exiftool", "-overwrite_original", "-tagsfromfile", src, "-icc_profile", dst],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    r = subprocess.run(["exiftool", "-s3", "-ProfileDescription", dst], capture_output=True, text=True)
    if not r.stdout.strip():
        print("WARNING: ICC profile could not be copied to %s" % dst)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("dst")
    ap.add_argument("--zone", nargs=2, type=int, required=True, metavar=("Y0", "Y1"))
    ap.add_argument("--amount", type=float, default=0.10)
    a = ap.parse_args()
    im = cv2.imread(a.src, cv2.IMREAD_UNCHANGED)
    H, Wd = im.shape[:2]
    Y0, Y1 = a.zone
    AMT = a.amount
    y = np.arange(H, dtype=np.float64)
    t = np.clip((y - Y0) / (Y1 - Y0), 0, 1)
    bump = np.where((y > Y0) & (y < Y1), np.sin(np.pi * t) ** 2, 0) * 2
    scale = 1 + AMT * bump
    fwd = np.concatenate([[0], np.cumsum(scale[:-1])])
    extra = int(round(fwd[-1] - (H - 1)))
    out_rows = np.arange(H + extra, dtype=np.float64)
    srcy = np.interp(out_rows, fwd, y).astype(np.float32)
    mapx = np.tile(np.arange(Wd, dtype=np.float32), (H + extra, 1))
    mapy = np.repeat(srcy[:, None], Wd, 1)
    out = cv2.remap(im, mapx, mapy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    out = out[extra:]
    cv2.imwrite(a.dst, out)
    copy_icc(a.src, a.dst)
    print("shin zone", Y0, Y1, "added rows", extra, "->", out.shape)


if __name__ == "__main__":
    main()
