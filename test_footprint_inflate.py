"""
KRITIK SORU: TKGM parseli (arsa siniri, bahce dahil) modele footprint olarak
verildiginde, model GERCEK CATI boyutunda mi kaliyor, yoksa verilen (sismis)
footprint'i mi takip ediyor? NL'de gercek TR "bahceli ev" ornegi yok (test
edilen Kadikoy tamamen apartman), bu yuzden NL val setinde KONTROLLU bir
deney: gercek footprint'i morfolojik olarak SISIR (bahce eklermis gibi),
modelin tahmini GERCEK CATI ile mi (iyi, saglam) yoksa SISMIS footprint ile mi
(kotu, TR'de riskli) daha çok ortusuyor olcer.

SONUC (2026-09-14): footprint 8px (~4m) sisirilince tahmin edilen alan gercek
catinin 4.3 KATINA cikti -- model verilen sinira neredeyse birebir uyuyor.
Bu yuzden ml_service/main.py artik TKGM parselini hesapta (alan/kWp) KULLANMIYOR,
sadece bilgi/onizleme icin tutuyor. Duzgun cozum: fpdrop modelini footprint-
sisirme augmentasyonuyla yeniden egitmek (bkz. PROJE_DURUMU.md).

Calistirma: python3 test_footprint_inflate.py
"""
import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")
import numpy as np
import torch
torch.set_num_threads(1)
import segmentation_models_pytorch as smp
from scipy import ndimage

from train_model import get_device
from icloud_utils import guvenli_yol

d = np.load(guvenli_yol("dataset.npz"))
X, Y, FP = d["X"], d["Y"], d["FP"]
val_idx = d["val_idx"]

device = get_device()
import sys
model_path = sys.argv[1] if len(sys.argv) > 1 else "best_model_fpdrop_110ep.pt"
model = smp.Unet(encoder_name="resnet34", encoder_weights=None, in_channels=4, classes=1).to(device)
model.load_state_dict(torch.load(model_path, map_location=device))
model.eval()
print(f"model: {model_path}")

BATCH = 32
n = len(val_idx)

for dilate_px in [0, 4, 8, 16]:  # 0.5 m/px -> 4px=2m, 8px=4m, 16px=8m genisleme
    sum_iou_vs_roof = sum_iou_vs_fp = sum_pred_area = sum_roof_area = sum_fp_area = 0.0
    for i in range(0, n, BATCH):
        idx = val_idx[i:i + BATCH]
        b = len(idx)
        x_rgb = (X[idx].astype(np.float32) / 255.0)
        y = (Y[idx] > 127)
        fp = (FP[idx] > 127)
        if dilate_px > 0:
            fp = np.stack([ndimage.binary_dilation(fp[k], iterations=dilate_px) for k in range(b)])

        x_rgb_t = torch.from_numpy(x_rgb).permute(0, 3, 1, 2).to(device)
        fp_t = torch.from_numpy(fp.astype(np.float32)).unsqueeze(1).to(device)
        x_t = torch.cat([x_rgb_t, fp_t], dim=1)
        with torch.no_grad():
            prob = torch.sigmoid(model(x_t))
        pred = (prob[:, 0].cpu().numpy() > 0.5)

        inter_roof = (pred & y).sum(axis=(1, 2)); union_roof = (pred | y).sum(axis=(1, 2))
        inter_fp = (pred & fp).sum(axis=(1, 2)); union_fp = (pred | fp).sum(axis=(1, 2))
        sum_iou_vs_roof += ((inter_roof + 1e-6) / (union_roof + 1e-6)).sum()
        sum_iou_vs_fp += ((inter_fp + 1e-6) / (union_fp + 1e-6)).sum()
        sum_pred_area += pred.sum(axis=(1, 2)).sum()
        sum_roof_area += y.sum(axis=(1, 2)).sum()
        sum_fp_area += fp.sum(axis=(1, 2)).sum()

    print(f"footprint genisletme={dilate_px}px (~{dilate_px*0.5:.0f}m):  "
          f"IoU(gercek catiya)={sum_iou_vs_roof/n:.4f}  IoU(verilen footprint'e)={sum_iou_vs_fp/n:.4f}  "
          f"tahmin_alan/gercek_cati_alan={sum_pred_area/sum_roof_area:.3f}  "
          f"tahmin_alan/footprint_alan={sum_pred_area/sum_fp_area:.3f}")
