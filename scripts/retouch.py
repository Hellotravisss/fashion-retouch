#!/usr/bin/env python3
"""High-end fashion retouch pipeline driven by a JSON config.

Usage:  python3 retouch.py config.json
All paths in the config are relative to the folder that contains the config file.

The stages run in this order. Each one exists for a reason a retoucher would recognise:

0. Subject mask. White means subject. The mask decides what counts as "the model" and what counts as
   "background". `subject_ignore_left_px` clears a strip on the left. Use it when something that is not
   the model, such as an earlier fill artefact, ended up in the mask.

1. Clean plates (left/right). Studio walls are rarely clean near the frame edge (stands, flags, earlier fills).
   For every row we take the average wall colour just inside the clean area and repeat it outward.
   We then add noise with the same strength as the real wall grain, so the patch does not look plastic.
   A short linear ramp hides the seam.

2. Wall specks. Dust and tiny marks on the backdrop are found as small dark dots: pixels darker than their
   local surroundings. Edges and soft shadow transitions are excluded, so penumbras are not "repaired".
   Blob size and side length are limited. Hand-picked scuffs can be added as ellipses. Everything found
   is inpainted.

3. Skin mask. Subject pixels that fall inside a skin hue/saturation/value range. The mask is cleaned
   morphologically and feathered, so all later skin edits fade in smoothly.

4. Frequency separation. The image is split into
   - a low band (tone and colour blotches), and
   - a high band (pores and texture).
   The low band is evened out inside the skin only. Colour is evened strongly; lightness only lightly,
   so form and bone structure survive. Face and legs are nudged toward one common skin colour.
   Small outliers in the high band (flakes, glitter, spots) are removed. The face box is protected,
   because moles are identity. White glitter is removed only inside the chest box.
   Shine is reduced by soft-kneeing high luminance on skin.
   The texture band is then added back unchanged, so the skin never looks airbrushed.

5. Floor and baseboard. The wall/floor line is measured column by column (it is usually slightly tilted).
   The floor is rebuilt from a per-distance-from-line median of clean floor pixels. Real contact shadows
   near the shoes are kept. Small chips in the baseboard are removed with a wide horizontal median, which
   leaves broad shadows alone.

6. Editorial grade:
   - tone curve on luminance (no hue shifts),
   - saturation (optionally less on skin),
   - richer/greener suit,
   - split toning,
   - neutral background (removes colour casts but keeps luminance),
   - calmer lips,
   - de-saturated floor strip,
   - fine luminance grain so the 16-bit gradients survive print and compression.

Outputs are 16-bit TIFFs. If `exiftool` is available, the ICC profile of the input is copied to each output.
A WARNING is printed if that fails, because OpenCV does not write ICC profiles.
"""
import json, os, sys, shutil, subprocess
import cv2, numpy as np
from scipy.ndimage import median_filter, distance_transform_edt

LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)

DEF_PLATE = {"x0": 388, "ramp": 20, "search": 500, "take": 40, "dilate": 41}
DEF_SPECKS = {"thresh": 0.03, "edge_grad": 0.003, "edge_dilate": 25, "max_area": 1200, "max_side": 120,
              "min_area": 2, "dilate": 5, "inpaint_radius": 4, "manual": []}
DEF_SKIN = {"hue": [5, 45], "sat": [0.12, 0.78], "val_min": 0.25,
            "fs_radius": 6, "even_sigma": 18, "even_lightness": 0.30, "even_colour": 0.85, "unify": 0.15,
            "shine_knee": 0.80, "shine_slope": 0.45,
            "speck_thresh": 0.05, "speck_max_area": 80,
            "face_box": None, "chest_box": None}
DEF_FLOOR = {"auto": True, "x_start": 400, "search_y": [4300, 4520], "shoe_check_y": None, "step": 30,
             "depth": 220, "keep_contact": [10, 45], "noise": 0.004,
             "baseboard_band": 22, "baseboard_median": 61}
DEF_SUIT = {"hue": [160, 230], "sat_min": 0.15, "hue_shift": -12, "sat_boost": 0.18}
DEF_LIPS = {"box": None, "hue": [300, 352], "sat_min": 0.22, "magenta_cut": 0.28, "warm": 5.0, "darken": 3.0}
DEF_GRADE = {"curve_in": [0.0, 0.10, 0.35, 0.70, 0.875, 1.0],
             "curve_out": [0.045, 0.12, 0.33, 0.73, 0.935, 0.985],
             "saturation": 0.92, "skin_saturation_delta": 0.0,
             "background_neutralise": 0.80, "floor_desat": 0.55, "floor_y": None,
             "split_shadow": [-0.012, 0.0, 0.010], "split_high": [0.010, 0.004, -0.008],
             "grain": 0.006}


def section(cfg, key, defaults, absent_is_none=False):
    """Missing key -> defaults (or None); explicit null -> None (stage skipped); dict -> merged with defaults."""
    if key not in cfg:
        return None if absent_is_none else dict(defaults)
    v = cfg[key]
    if v is None:
        return None
    d = dict(defaults)
    d.update(v)
    return d


def box_mask(H, Wd, box):
    m = np.zeros((H, Wd), np.uint8)
    if box is not None:
        x0, y0, x1, y1 = box
        m[y0:y1, x0:x1] = 1
    return m


def copy_icc(src, dst, warnings):
    if shutil.which("exiftool") is None:
        msg = "WARNING: exiftool not found - %s has NO ICC profile (colour space will be misread)" % dst
        print(msg); warnings.append(msg); return
    subprocess.run(["exiftool", "-overwrite_original", "-tagsfromfile", src, "-icc_profile", dst],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    r = subprocess.run(["exiftool", "-s3", "-ProfileDescription", dst], capture_output=True, text=True)
    if not r.stdout.strip():
        msg = "WARNING: ICC profile could not be copied to %s (input may have none)" % dst
        print(msg); warnings.append(msg)


def clean_plate(img, subj, p, rng, side):
    """Rebuild the frame edge from per-row wall colour (side 'left' or 'right')."""
    H, Wd = img.shape[:2]
    X0 = p["x0"]
    sd = cv2.dilate((subj > 0.05).astype(np.uint8), np.ones((p["dilate"], p["dilate"]), np.uint8))
    rowc = np.zeros((H, 3), np.float32); resid = []
    for y in range(H):
        if side == "left":
            xs = np.nonzero(sd[y, X0:X0 + p["search"]] == 0)[0][:p["take"]] + X0
        else:
            s0 = max(Wd - X0 - p["search"], 0)
            xs = np.nonzero(sd[y, s0:Wd - X0] == 0)[0] + s0
            xs = xs[::-1][:p["take"]]
        px = img[y, xs]; rowc[y] = px.mean(0); resid.append(px - rowc[y])
    rowc = cv2.GaussianBlur(rowc[:, None, :], (1, 9), 0)[:, 0, :]
    grain = float(np.concatenate(resid).std())
    plate = np.repeat(rowc[:, None, :], X0, 1) + rng.normal(0, grain, (H, X0, 1)).astype(np.float32)
    ramp = np.clip((np.arange(X0) - (X0 - p["ramp"])) / p["ramp"], 0, 1)[None, :, None]
    if side == "left":
        img[:, :X0] = plate * (1 - ramp) + img[:, :X0] * ramp
    else:
        ramp = ramp[:, ::-1]
        img[:, Wd - X0:] = plate * (1 - ramp) + img[:, Wd - X0:] * ramp


def main():
    cfg_path = sys.argv[1]
    base = os.path.dirname(os.path.abspath(cfg_path))
    with open(cfg_path) as f:
        cfg = json.load(f)
    P = lambda k: os.path.join(base, cfg[k])
    summary = {"warnings": []}

    img = cv2.imread(P("input"), cv2.IMREAD_UNCHANGED)[:, :, ::-1].astype(np.float32) / 65535
    H, Wd = img.shape[:2]
    subj = cv2.imread(P("subject_mask"), cv2.IMREAD_UNCHANGED)
    subj = (subj[:, :, 0] if subj.ndim == 3 else subj).astype(np.float32) / (65535 if subj.dtype == np.uint16 else 255)
    ign = int(cfg.get("subject_ignore_left_px", 0))
    if ign > 0:
        subj[:, :ign] = 0
    rng = np.random.default_rng(cfg.get("seed", 7))

    # 1. clean plates
    pl = section(cfg, "clean_plate_left", DEF_PLATE, absent_is_none=True)
    if pl is not None:
        clean_plate(img, subj, pl, rng, "left")
    pr = section(cfg, "clean_plate_right", DEF_PLATE, absent_is_none=True)
    if pr is not None:
        clean_plate(img, subj, pr, rng, "right")

    # 2. wall specks
    ws = section(cfg, "wall_specks", DEF_SPECKS)
    if ws is not None:
        gray = img.mean(2)
        g4 = cv2.GaussianBlur(gray, (0, 0), 4)
        gx = cv2.Sobel(g4, cv2.CV_32F, 1, 0, ksize=3) / 8; gy = cv2.Sobel(g4, cv2.CV_32F, 0, 1, ksize=3) / 8
        ed = ws["edge_dilate"]
        edge = cv2.dilate((np.hypot(gx, gy) > ws["edge_grad"]).astype(np.uint8), np.ones((ed, ed), np.uint8)) > 0
        dk = cv2.GaussianBlur(gray, (0, 0), 6) - gray
        speck = (dk > ws["thresh"]) & (subj < 0.05) & ~edge
        n, lab, st, _ = cv2.connectedComponentsWithStats(speck.astype(np.uint8), 8)
        spots = np.zeros_like(speck)
        for i in range(1, n):
            if ws["min_area"] <= st[i, cv2.CC_STAT_AREA] <= ws["max_area"] and \
                    max(st[i, cv2.CC_STAT_WIDTH], st[i, cv2.CC_STAT_HEIGHT]) <= ws["max_side"]:
                spots[lab == i] = 1
        spots = cv2.dilate(spots.astype(np.uint8), np.ones((ws["dilate"], ws["dilate"]), np.uint8))
        for (cx, cy, rx, ry) in ws["manual"]:
            cv2.ellipse(spots, (int(cx), int(cy)), (int(rx), int(ry)), 0, 0, 360, 1, -1)
        for c in range(3):
            ch = (img[:, :, c] * 65535).astype(np.uint16)
            img[:, :, c] = cv2.inpaint(ch, spots, ws["inpaint_radius"], cv2.INPAINT_TELEA).astype(np.float32) / 65535
        summary["wall_speck_pixels_inpainted"] = int(spots.sum())
        summary["wall_speck_candidates"] = int(n - 1)

    # 3. skin mask
    sk_cfg = section(cfg, "skin", DEF_SKIN)
    hsv = cv2.cvtColor(np.clip(img, 0, 1), cv2.COLOR_RGB2HSV)
    h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    skin = (subj > 0.5) & (h >= sk_cfg["hue"][0]) & (h <= sk_cfg["hue"][1]) & \
           (s >= sk_cfg["sat"][0]) & (s <= sk_cfg["sat"][1]) & (v > sk_cfg["val_min"])
    skin = cv2.morphologyEx(skin.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    skin = cv2.morphologyEx(skin, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8)).astype(np.float32)
    skin = cv2.GaussianBlur(skin, (0, 0), 4) * cv2.GaussianBlur(subj, (0, 0), 2)
    if cfg.get("out_skin_mask"):
        cv2.imwrite(P("out_skin_mask"), (skin * 255).astype(np.uint8))

    # 4. frequency separation
    R = sk_cfg["fs_radius"]
    hard = (skin > 0.5).astype(np.float32)
    m3 = (skin * hard)[:, :, None]
    low = np.where(hard[:, :, None] > 0,
                   cv2.GaussianBlur(img * hard[:, :, None], (0, 0), R) /
                   np.maximum(cv2.GaussianBlur(hard, (0, 0), R), 1e-4)[:, :, None],
                   cv2.GaussianBlur(img, (0, 0), R))
    high = img - low

    def nconv(x, sig):
        return cv2.GaussianBlur(x * m3, (0, 0), sig) / np.maximum(cv2.GaussianBlur(skin, (0, 0), sig), 1e-4)[:, :, None]

    even = nconv(low, sk_cfg["even_sigma"])
    labL = cv2.cvtColor(np.clip(low, 0, 1), cv2.COLOR_RGB2LAB); labE = cv2.cvtColor(np.clip(even, 0, 1), cv2.COLOR_RGB2LAB)
    wL, wC = sk_cfg["even_lightness"], sk_cfg["even_colour"]
    labL[:, :, 0] += (labE[:, :, 0] - labL[:, :, 0]) * wL * skin
    for c in (1, 2):
        labL[:, :, c] += (labE[:, :, c] - labL[:, :, c]) * wC * skin
    sk = skin > 0.6
    for c in (1, 2):
        med = float(np.median(labL[:, :, c][sk])); labL[:, :, c] += (med - labL[:, :, c]) * sk_cfg["unify"] * skin
    low2 = cv2.cvtColor(labL, cv2.COLOR_LAB2RGB)
    hY = high @ LUMA
    chest = box_mask(H, Wd, sk_cfg["chest_box"])
    face = box_mask(H, Wd, sk_cfg["face_box"])
    th = sk_cfg["speck_thresh"]
    cand = (((hY < -th) | ((hY > th) & (chest == 1))) & (skin > 0.7) & (face == 0)).astype(np.uint8)
    n2, lab2, st2, _ = cv2.connectedComponentsWithStats(cand, 8)
    keep = np.zeros(n2, bool); keep[1:] = (st2[1:, cv2.CC_STAT_AREA] <= sk_cfg["speck_max_area"])
    sp = cv2.dilate(keep[lab2].astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
    sp = cv2.GaussianBlur(sp, (0, 0), 1.5)[:, :, None]
    high = high * (1 - sp)
    summary["skin_speck_pixels_cleaned"] = int((sp[:, :, 0] > 0.5).sum())
    Y = low2 @ LUMA
    knee = sk_cfg["shine_knee"]
    Yc = np.where(Y > knee, knee + (Y - knee) * sk_cfg["shine_slope"], Y)
    low2 = low2 * (1 + (Yc / np.maximum(Y, 1e-4) - 1)[:, :, None] * m3)
    ret = np.clip(low2 + high, 0, 1)

    # 5. floor + baseboard
    fc = section(cfg, "floor", DEF_FLOOR, absent_is_none=True)
    yy = None
    if fc is not None:
        g0 = img.mean(2); shoe = cv2.dilate((subj > 0.05).astype(np.uint8), np.ones((31, 31), np.uint8))
        sy0, sy1 = fc["search_y"]
        chk = fc["shoe_check_y"] if fc["shoe_check_y"] is not None else sy0 - 100
        lx, ly = [], []
        for xx in range(fc["x_start"], Wd, fc["step"]):
            if shoe[chk:, xx].max(): continue
            col = cv2.GaussianBlur(g0[sy0:sy1, xx].reshape(-1, 1), (1, 7), 0).ravel()
            lx.append(xx); ly.append(int(np.argmin(np.diff(col))) + sy0)
        if len(lx) < 6:
            raise SystemExit("floor: fewer than 6 shoe-free columns to measure the wall/floor line")
        ly = median_filter(np.array(ly, float), 5, mode="nearest")
        line = np.interp(np.arange(Wd), lx, ly, left=None, right=None)
        k1 = np.polyfit(lx[:6], ly[:6], 1); line[:lx[0]] = np.polyval(k1, np.arange(lx[0]))
        yy = np.arange(H)[:, None] - line[None, :]
        D = fc["depth"]; plate = np.zeros((D, 3), np.float32)
        for d in range(D):
            ys = np.clip(np.round(line + 4 + d).astype(int), 0, H - 1)
            ok = (shoe[ys, np.arange(Wd)] == 0)
            plate[d] = np.median(ret[ys[ok], np.arange(Wd)[ok]], 0)
        plate = cv2.GaussianBlur(plate[:, None, :], (1, 9), 0)[:, 0, :]
        fl = (yy >= 4)
        idx = np.clip(np.round(yy - 4).astype(int), 0, D - 1)
        fplate = plate[idx] + rng.normal(0, fc["noise"], (H, Wd, 1)).astype(np.float32)
        dist = distance_transform_edt(1 - shoe)
        c0, c1 = fc["keep_contact"]
        wf = (fl * np.clip((dist - c0) / c1, 0, 1)).astype(np.float32)
        wf = cv2.GaussianBlur(wf, (0, 0), 2)[:, :, None]
        ret = ret * (1 - wf) + fplate * wf
        band = ((yy > -fc["baseboard_band"]) & (yy < 4)).astype(np.float32) * (1 - shoe)
        bm = np.stack([median_filter(ret[:, :, c], size=(1, fc["baseboard_median"])) for c in range(3)], 2)
        bw = cv2.GaussianBlur(band, (0, 0), 2)[:, :, None]
        ret = ret * (1 - bw) + bm * bw
        summary["floor_line_samples"] = len(lx)
    cv2.imwrite(P("out_retouched"), (ret[:, :, ::-1] * 65535).astype(np.uint16))
    copy_icc(P("input"), P("out_retouched"), summary["warnings"])

    # 6. grade
    gc = section(cfg, "grade", DEF_GRADE)
    if gc is None:
        x = np.clip(ret.copy(), 0, 1)
    else:
        x = ret.copy()
        lum = x @ LUMA
        lum2 = np.interp(lum, np.array(gc["curve_in"]), np.array(gc["curve_out"])).astype(np.float32)
        x = x * (lum2 / np.maximum(lum, 1e-4))[:, :, None]
        lum = x @ LUMA
        sat = gc["saturation"] + gc["skin_saturation_delta"] * skin
        x = lum[:, :, None] + (x - lum[:, :, None]) * sat[:, :, None]
        suit_c = section(gc, "suit", DEF_SUIT, absent_is_none=True)
        if suit_c is not None:
            hsv = cv2.cvtColor(np.clip(x, 0, 1), cv2.COLOR_RGB2HSV)
            suit = ((hsv[:, :, 0] > suit_c["hue"][0]) & (hsv[:, :, 0] < suit_c["hue"][1]) &
                    (hsv[:, :, 1] > suit_c["sat_min"]) & (subj > 0.5)).astype(np.float32)
            suit = cv2.GaussianBlur(suit, (0, 0), 2)
            hsv[:, :, 0] = hsv[:, :, 0] + suit_c["hue_shift"] * suit
            hsv[:, :, 1] = np.clip(hsv[:, :, 1] * (1 + suit_c["sat_boost"] * suit), 0, 1)
            x = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
        lum = x @ LUMA
        sh = np.clip((0.45 - lum) / 0.45, 0, 1)[:, :, None]; hi = np.clip((lum - 0.6) / 0.4, 0, 1)[:, :, None]
        x = x + sh * (1 - 0.8 * skin[:, :, None]) * np.array(gc["split_shadow"], np.float32) + \
            hi * np.array(gc["split_high"], np.float32)
        hsv0 = cv2.cvtColor(np.clip(x, 0, 1), cv2.COLOR_RGB2HSV)
        notfloor = (yy < -5) if yy is not None else True
        skinlike = ((hsv0[:, :, 0] >= sk_cfg["hue"][0]) & (hsv0[:, :, 0] <= sk_cfg["hue"][1]) &
                    (hsv0[:, :, 1] > 0.25) & notfloor).astype(np.float32)
        bgm = (1 - cv2.GaussianBlur(subj, (0, 0), 2.5)) * (1 - cv2.GaussianBlur(skinlike, (0, 0), 2))
        lum = x @ LUMA
        x = x + (lum[:, :, None] - x) * (gc["background_neutralise"] * bgm)[:, :, None]
        lc = section(gc, "lips", DEF_LIPS, absent_is_none=True)
        if lc is not None:
            hsv = cv2.cvtColor(np.clip(x, 0, 1), cv2.COLOR_RGB2HSV)
            lip = ((hsv[:, :, 0] > lc["hue"][0]) & (hsv[:, :, 0] < lc["hue"][1]) &
                   (hsv[:, :, 1] > lc["sat_min"]) & (subj > 0.5)).astype(np.float32)
            if lc["box"] is not None:
                fb = box_mask(H, Wd, lc["box"]).astype(np.float32)
            else:
                fb = np.ones((H, Wd), np.float32)
            lip = cv2.GaussianBlur(cv2.morphologyEx((lip * fb).astype(np.uint8), cv2.MORPH_CLOSE,
                                                    np.ones((7, 7), np.uint8)).astype(np.float32), (0, 0), 1.5)
            lab = cv2.cvtColor(np.clip(x, 0, 1), cv2.COLOR_RGB2LAB)
            lab[:, :, 1] -= lab[:, :, 1] * lc["magenta_cut"] * lip
            lab[:, :, 2] += lc["warm"] * lip
            lab[:, :, 0] -= lc["darken"] * lip
            x = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
        if gc["floor_y"] is not None:
            fl = np.zeros((H, Wd), np.float32); fl[int(gc["floor_y"]):] = 1
            fl = cv2.GaussianBlur(fl, (0, 0), 6) * (1 - cv2.GaussianBlur(subj, (0, 0), 3))
            lum = x @ LUMA
            x = x + (lum[:, :, None] - x) * (gc["floor_desat"] * fl)[:, :, None]
        x = x + rng.normal(0, gc["grain"], (H, Wd, 1)).astype(np.float32)
        x = np.clip(x, 0, 1)
    cv2.imwrite(P("out_graded"), (x[:, :, ::-1] * 65535).astype(np.uint16))
    copy_icc(P("input"), P("out_graded"), summary["warnings"])
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
