"""Build docs/img/comparison.png: imagery | image-only | outline-assisted | reference.

Needs the model weights and dataset.npz, which are not part of this repository:

    python scripts/make_comparison.py --data <folder with dataset.npz and best_model*.pt>

Samples are Rotterdam validation-split buildings (not used for gradient updates)
with at least 200 m2 of reference roof (smaller ones are unreadable in a figure),
taken at the 25th, 50th and 75th percentile of the IoU gain (outline-assisted minus
image-only), so the figure shows a small, a typical and a large gap. Inference calls the ml_service functions.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from ml_service import main as ml  # noqa: E402

SIZE, GAP, HEAD, FOOT = 360, 8, 30, 26
TITLES = ["Aerial image", "Image only (ResNet-18)", "Outline-assisted (ResNet-34)",
          "Reference (rule-based)"]
CREDIT = ("Imagery: Beeldmateriaal Nederland via PDOK, CC BY 4.0 (cropped, overlays added). "
          "White line: building outline given to the model (BAG).")


def predict(model, x):
    pred = ml._tta_predict_karolu(model, x)[0, 0].cpu().numpy() > 0.5
    return ml._merkez_bilesen(pred) if pred.any() else pred


def iou(a, b):
    union = (a | b).sum()
    return float((a & b).sum() / union) if union else 1.0


def panel(rgb, mask=None, colour=None, outline=None):
    img = rgb.astype(np.float32)
    if mask is not None:
        img[mask] = img[mask] * 0.45 + np.array(colour) * 0.55
    img = np.array(Image.fromarray(img.astype(np.uint8)).resize((SIZE, SIZE), Image.LANCZOS))
    if outline is not None:
        big = np.array(Image.fromarray(outline).resize((SIZE, SIZE), Image.NEAREST))
        img[big & ~ndimage.binary_erosion(big, iterations=2)] = 255
    return Image.fromarray(img)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=REPO)
    ap.add_argument("--out", type=Path, default=REPO / "docs" / "img" / "comparison.png")
    args = ap.parse_args()

    ml.ROOT = str(args.data)  # weights are loaded from here
    ml._load_models()

    d = np.load(args.data / "dataset.npz", allow_pickle=True)
    ids = d["ids"]
    val = [int(i) for i in d["val_idx"] if str(ids[i]).startswith("rotterdam:")]
    assert val and not set(val) & set(d["train_idx"].tolist()), "need held-out samples"
    X, Y, FP = d["X"], d["Y"], d["FP"]

    val = [i for i in val if (Y[i] > 127).sum() * ml.GSD_M ** 2 >= 200]
    results = []
    for i in val:
        x = torch.from_numpy(X[i].astype(np.float32) / 255.0).permute(2, 0, 1)[None].to(ml._device)
        fp = FP[i] > 127
        x_fp = torch.cat([x, torch.from_numpy(fp.astype(np.float32))[None, None].to(ml._device)], 1)
        a, b, ref = predict(ml._model_rgb, x), predict(ml._model_fp, x_fp), Y[i] > 127
        results.append((iou(b, ref), iou(a, ref), i, a, b, ref, fp))

    results.sort(key=lambda r: (r[0] - r[1], r[2]))
    picks = [results[round(q * (len(results) - 1))] for q in (0.25, 0.5, 0.75)]

    width = 4 * SIZE + 3 * GAP
    sheet = Image.new("RGB", (width, HEAD + 3 * SIZE + 2 * GAP + FOOT), "white")
    draw = ImageDraw.Draw(sheet)
    font, small = ImageFont.load_default(18), ImageFont.load_default(14)
    for col, title in enumerate(TITLES):
        draw.text((col * (SIZE + GAP) + SIZE // 2, HEAD // 2), title, "black", font, anchor="mm")
    for row, (_, _, i, a, b, ref, fp) in enumerate(picks):
        cells = [panel(X[i]), panel(X[i], a, (255, 140, 0)),
                 panel(X[i], b, (0, 200, 255), fp), panel(X[i], ref, (80, 220, 80))]
        for col, cell in enumerate(cells):
            sheet.paste(cell, (col * (SIZE + GAP), HEAD + row * (SIZE + GAP)))
    draw.text((width // 2, sheet.height - FOOT // 2), CREDIT, (70, 70, 70), small, anchor="mm")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(args.out, optimize=True)

    for q, (b_iou, a_iou, i, *_) in zip((25, 50, 75), picks):
        print(f"p{q} {ids[i]}  image-only={a_iou:.3f}  outline={b_iou:.3f}")
    print(f"Rotterdam val n={len(results)}  mean image-only={np.mean([r[1] for r in results]):.3f}"
          f"  mean outline={np.mean([r[0] for r in results]):.3f}")
    print("wrote", args.out)


if __name__ == "__main__":
    main()
