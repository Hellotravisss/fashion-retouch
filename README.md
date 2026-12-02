# fashion-retouch

An agent skill (Claude Code `SKILL.md`) and three small Python scripts for **high-end fashion / editorial
retouching** of a single photo: neutral RAW base, clean-plate background, mask-aware frequency separation,
background and shadow neutralisation, editorial grade, subtle leg lengthening, and mandatory 100 % checks.

It encodes the decisions a professional retoucher makes, plus every mistake that was made and caught while building
it (jagged shadow edges from speck removal, colour fringes around lips, grey shaded skin, flattened knees...).

## Install (Claude Code)

```bash
git clone https://github.com/Hellotravisss/fashion-retouch ~/.claude/skills/fashion-retouch
pip install numpy opencv-python scipy
```

Then ask your agent to retouch a photo "to magazine standard"; the skill triggers on retouch / 精修 / editorial.

## Use the scripts directly

```bash
python3 scripts/retouch.py examples/full-length-wall.json     # clean plate, skin, floor, grade
python3 scripts/legs.py graded.tif graded_legs.tif --zone 3150 3950 --amount 0.10
python3 scripts/crops.py graded_legs.tif --before input.tif --at 1800,1160 --at 1900,3300 --out checks/
```

Inputs: a 16-bit RGB TIFF exported flat from your RAW converter, and a subject mask PNG (e.g. Photoshop
Select Subject). All image-specific coordinates live in the JSON config.

## 中文说明

给智能体用的时尚精修技能：中性白平衡底片 → 干净背景（逐行重建墙面、地面沿真实墙脚线重建）→
限定在皮肤内的频率分离（颜色斑块大力匀、明暗轻匀，保留质感和光泽）→ 背景与影子去色 → 杂志调色 →
小腿拉长 5–10% → 100% 逐处核对 + 外部模型评审。踩过的坑都写进了 `SKILL.md`。

不包含示例人像（没有模特授权）。请用你自己有权使用的照片。

## License

MIT
