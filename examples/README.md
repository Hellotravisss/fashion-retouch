# Example config

`full-length-wall.json` is the exact config used on a 3093 × 4599 full-length swimwear shot against a white wall
(Nikon D4, 100 mm, hard light). It reproduces the published result bit-for-bit, so it doubles as a regression test.
The photo itself is not included (no model release).

What to change for your own image (all pixel coordinates of *your* file):

| key | what it is |
| --- | --- |
| `subject_ignore_left_px` | columns on the left where the subject mask must be ignored (e.g. junk from an earlier fill) |
| `clean_plate_left.x0` / `clean_plate_right.x0` | width of the frame edge to rebuild from plain wall; omit to skip |
| `wall_specks.manual` | `[cx, cy, rx, ry]` ellipses for marks the detector cannot take (inside shadows) - found at 100 % |
| `skin.face_box` | protected from speck removal (moles are identity) |
| `skin.chest_box` | the only place where *bright* specks (glitter) are removed |
| `floor.search_y` | rows that contain the wall/floor line; omit `floor` for no floor |
| `grade.suit` | `{}` = enrich the garment colour with the default teal/emerald range; set `hue` for other colours |
| `grade.lips.box` | lips area; omit `lips` to leave lip colour alone |
| `grade.floor_y` | floor strip to desaturate |

Everything else (frequency-separation radius, evening strengths, curve, grain...) has tested defaults; see the
`DEF_*` blocks at the top of `scripts/retouch.py`.
