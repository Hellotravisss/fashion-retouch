---
name: fashion-retouch
description: High-end fashion / editorial retouching of a single photo, done the way a professional retoucher works - neutral RAW base, clean plate background, mask-aware frequency separation (texture kept, blotches evened), background and shadow neutralisation, editorial grade, subtle leg lengthening - with mandatory 100 % checks and an external critique loop. Use when someone asks to "retouch / 精修 / 修成大片 / make it look high-end / magazine quality / editorial / fashion retouch" a photo of a person, especially full-length studio, swimwear, beauty or behind-the-scenes shots, even if they only say "it doesn't look premium". Works with Capture One or any RAW converter, Photoshop (optional) and Python (numpy, opencv, scipy).
---

# Fashion retouch

A pipeline and a set of rules learned the hard way. The goal is a picture that reads as a published editorial,
not a "smoothed" snapshot. Every step is measurable and every edit is checked at 100 %.

## 0. Diagnose before touching anything

Look at the photo the way an editor does and name what makes it look cheap. In practice it is almost always:

1. **Colour cast** - white walls that measure yellow (e.g. RGB 255/245/221), orange skin. Measure a patch of the
   background; do not trust your eye on a warm monitor.
2. **Snapshot composition** - stands, clamps, hands of assistants, board edges, dirty floor, feet touching the frame.
3. **Blur "retouching"** - plastic skin, no dodge & burn, blotches still there, hot shine on forehead/knees.

Also check the ceiling: crop the face and a shin at 100 %. If the file is sharp (good body + lens), the ceiling is
high and the problems are all post-production. Say this honestly to the user.

Score the current state x/10 against a published fashion-magazine standard before and after.

## 1. Neutral, flat RAW base (Capture One / Lightroom / RawTherapee)

- White balance on the background, not on the skin: iterate temperature/tint, process, **measure** a wall patch
  until R≈G≈B (within ~2). Studio modelling lights can need ~2900 K.
- Flat: contrast 0, highlights recovered (-50 to -60), shadows +15, clarity 0 (clarity makes skin gritty),
  saturation slightly down. The look is added later, on purpose.
- Export 16-bit TIFF/PSD in a wide space (Adobe RGB). Keep track of the ICC profile through every tool
  (see pitfalls).

Capture One can be scripted (AppleScript): `import doc source "/abs/path.NEF"`, then
`set temperature of adjustments of variant to N` etc., then `process variant recipe "PSD - Adobe RGB (1998) (16bit)"`.
Output lands in the session's `Output/`, renamed `name 1.psd`, `name 2.psd`... always take the newest file.

## 2. Composition and clean plate

- Decide the final frame first (2:3 or 4:5 vertical for full length), with air around the feet and head.
- Remove assistants, stands, clamps, board edges. Large plain wall areas: **do not clone a neighbouring strip**
  (it copies body parts along) - rebuild the wall per row from the nearest clean pixels plus matched grain
  (`clean_plate_left/right` in `scripts/retouch.py`). Photoshop content-aware fill is fine for narrow strips only;
  it copies the source when the strip is wide.
- Wall marks: remove small dark specks, but **protect shadow penumbras** (gradient mask) - an unprotected speck
  detector eats soft shadow edges and turns them jagged.
- Floor: measure the real wall/floor line (it is usually tilted), rebuild the floor per row-offset from that line,
  keep the real contact shadow right under the shoes, and clean the baseboard with a wide horizontal median
  (removes chips, keeps wide shadows).

## 3. Skin - mask-aware frequency separation

Rules (each one is a mistake that was made and caught at 100 %):

- **Never blur.** Split into low (Gaussian, r≈6 px at 24 MP full-length) and high (texture). Only the low band
  changes; texture, pores and sheen stay.
- **Compute the low band inside the skin mask only** (normalised convolution). If the low pass sees lips, swimsuit or
  hair, the evening step leaves inverted colour fringes (yellow-green rim around pink lips).
- **Even colour strongly, lightness lightly**: in Lab, chroma toward the local skin average ~85 %, L ~30 %.
  Evening lightness hard (80 %) flattens knees and bones into a muddy grey sheet.
- Unify face vs body colour gently (~15 % toward the skin median).
- Shine: soft-knee the low-band luminance above ~0.8; do not clip.
- Specks: remove dark spots anywhere on the body, white glitter only where it is glitter (chest box). **Do not remove
  bright high-frequency on the legs** - that is the sheen. Leave facial moles (identity).
- Skin mask = subject mask ∩ skin hue/saturation. The subject mask misses shaded skin (forearm undersides):
  protect skin-coloured pixels from the background desaturation, otherwise they turn grey.

## 4. Editorial grade

- Tone curve on luminance (no hue shifts): lifted matte blacks (~0.045), wall to ~0.93-0.94.
- Background (and shadows) neutralised ~80 % - blue shadows and warm skin bounce on a white wall read cheap.
  Exclude skin-like pixels and anything below the floor line from the "skin protection".
- Restrained saturation (~0.92 global), garment colour enriched slightly (it anchors the palette).
- Lips: calm neon pink in Lab (less a*, slightly warmer b*, slightly darker), mask = clearly pink pixels only.
  **Never rotate hue on a soft mask** - edge pixels with skin hue swing to yellow-green.
- Split tone very lightly (cool shadows, cream highlights), not on skin shadows (makes skin ashy).
- Fine luminance grain last.

## 5. Body proportion (optional, subtle)

Lengthening legs 5-10 % is standard fashion practice: stretch only the shin zone (knee → just above the shoe) with a
smooth sin² ramp so there is no kink, keep feet and shoes undistorted, crop the extra height from the empty top
(`scripts/legs.py`). Compare side by side; if anyone can see it, it is too much.

## 6. Verification (mandatory)

- 100 % crops of: face/lips, a knee and shin, every shadow edge near the body, the floor/baseboard, every seam of
  the clean plate (`scripts/crops.py --before`). Compare before|after. Measure column steps across plate seams.
- Measure: wall RGB neutral, shadow RGB neutral, skin not oversaturated.
- External critique: send the full image and the 100 % crops to one or two other vision models, prompt them as a
  senior Vogue/Bazaar retoucher, ask for score x/10, top problems with location and fix, and NEW artefacts. Treat
  their answers as leads: verify each claim on the pixels before acting (they invent problems too).
- Iterate at most ~3 rounds; report what is still not done honestly.

## Ethics and limits

- Retouching (skin, colour, background, 5-10 % leg length) is normal practice. **Changing a real, identifiable
  person's face direction or pose with generative AI** fabricates a photo they never posed for - do not do it
  without their consent, and never make it more sexualised. Suggest a different frame from the same shoot instead.
- No model release → portfolio use only, not stock / commercial.
- Disclose AI generation if any generative fill is used.

## Pitfalls (tooling)

- Photoshop ExtendScript: no `Array.map`; making a layer mask fails ("Make is not currently available") when an
  alpha channel is the active channel - reset `doc.activeChannels` to the composite RGB channels first.
  `colorRange` with `skinTones` is not scriptable in some versions.
- Filters run with an active selection only affect the selection - deselect before full-layer filters.
- High Pass on a layer with transparency + Linear Light washes the whole image out.
- OpenCV writes TIFFs **without the ICC profile**; Photoshop then assumes the working space. Copy the profile back
  (`exiftool -tagsfromfile IN -icc_profile OUT`, the scripts do this) and check it with `-ProfileDescription`.
  `-ICCProfileName` is a Photoshop/XMP tag and reads empty on a correctly tagged OpenCV TIFF - do not use it as the
  check (it produced a false alarm while building this skill).
- `sips`/RAW previews carry an EXIF orientation; when compositing previews use `magick -auto-orient`.

## Files

- `scripts/retouch.py config.json` - clean plate, wall specks, skin FS, floor, grade. All image-specific values in
  the config; `examples/full-length-wall.json` shows a full-length studio wall shot.
- `scripts/legs.py IN OUT --zone Y0 Y1 --amount 0.10`
- `scripts/crops.py IN --at x,y[,size] --before OTHER --out DIR`
