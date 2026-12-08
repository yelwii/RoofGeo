"""
Deney 12: Deney 6/11'in (fpdrop) DUZELTILMIS hali. test_footprint_inflate.py
KANITLADI ki fpdrop modeli kendisine verilen footprint'i (TKGM parseli gibi
GENIS/gevsek olabilen bir sinir) neredeyse BIREBIR kopyaliyor -- 8m
genisletilince tahmin edilen alan gercek catinin 4.3 katina cikiyordu. Kok
sebep: egitimde footprint HER ZAMAN sikidir (BAG bina ayak izi, cati/footprint
orani=0.80) ya da TAMAMEN yok (%50 dropout) -- "GEVSEK/GENIS footprint" hic
gorulmedi.

Bu deney, %50 tam-dropout'a EK olarak, egitimin bir kismini footprint'i
RASTGELE GENISLETEREK (morfolojik dilation, 1-20px = 0.5-10m) yapiyor --
model boylece "footprint verilse de icindeki GERCEK catiyi bul, sinira
korukorune guvenme" ayrimini ogrenmeli. 3 durum (egitim orneklerinde):
  ~%35 footprint YOK (tamamen sifir)      -> footprint'siz TR senaryosu
  ~%35 footprint GENISLETILMIS (1-20px)   -> TKGM parseli gibi gevsek sinir
  ~%30 footprint GERCEK (oldugu gibi)     -> BAG gibi siki sinir

Egitim sonrasi test_footprint_inflate.py ile AYNI kontrolu (footprint
sisirilince model hala gercek catida mi kaliyor) tekrar calistirip
DOGRULANMADAN ml_service'e baglanmayacak.

Calistirma: python3 train_model_fpdrop2.py [dataset.npz] [best_model_fpdrop2.pt]
"""
import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import sys
import numpy as np
import torch
torch.set_num_threads(1)
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from scipy import ndimage
import segmentation_models_pytorch as smp

from train_model import renk_jitter, iou_score, get_device
from icloud_utils import guvenli_yol

EPOCHS = 180  # Deney 12: 110 epoch'ta hala (yavas da olsa) yukseliyordu, daha da uzatildi
BATCH = 32
LR = 1e-3
FP_DROP_ORANI = 0.35     # tamamen sifir (footprint'siz TR senaryosu)
FP_DILATE_ORANI = 0.35   # rastgele genisletilmis (TKGM parseli gibi gevsek)
FP_DILATE_MAX_PX = 20    # 0.5 m/px -> en fazla ~10m genisleme
# kalan ~%30: gercek footprint (oldugu gibi, BAG gibi siki)


class RoofDatasetFP2(Dataset):
    def __init__(self, X, Y, FP, augment=False):
        self.X = X; self.Y = Y; self.FP = FP
        self.augment = augment

    def __len__(self):
        return len(self.X)

    def __getitem__(self, i):
        x = self.X[i].astype(np.float32) / 255.0
        y = (self.Y[i] > 127).astype(np.float32)
        fp = (self.FP[i] > 127).astype(np.float32)
        if self.augment:
            if np.random.rand() < 0.5:
                x = x[:, ::-1, :].copy(); y = y[:, ::-1].copy(); fp = fp[:, ::-1].copy()
            if np.random.rand() < 0.5:
                x = x[::-1, :, :].copy(); y = y[::-1, :].copy(); fp = fp[::-1, :].copy()
            k = np.random.randint(4)
            if k:
                x = np.rot90(x, k, axes=(0, 1)).copy()
                y = np.rot90(y, k, axes=(0, 1)).copy()
                fp = np.rot90(fp, k, axes=(0, 1)).copy()
            x = renk_jitter(x)

        if self.augment:
            r = np.random.rand()
            if r < FP_DROP_ORANI:
                fp_var = np.zeros_like(fp)
            elif r < FP_DROP_ORANI + FP_DILATE_ORANI:
                px = np.random.randint(1, FP_DILATE_MAX_PX + 1)
                fp_var = ndimage.binary_dilation(fp > 0.5, iterations=px).astype(np.float32)
            else:
                fp_var = fp
        else:
            fp_var = fp  # dogrulamada GERCEK footprint (gercek NL dagilimi)

        x4 = np.dstack([x, fp_var[:, :, None]])
        x4 = torch.from_numpy(x4.copy()).permute(2, 0, 1)
        y_t = torch.from_numpy(y.copy()).unsqueeze(0)
        fp_t = torch.from_numpy(fp.copy()).unsqueeze(0)
        return x4, y_t, fp_t


def main():
    dataset_path = sys.argv[1] if len(sys.argv) > 1 else "dataset.npz"
    model_out = sys.argv[2] if len(sys.argv) > 2 else "best_model_fpdrop2.pt"
    d = np.load(guvenli_yol(dataset_path))
    X, Y, FP = d["X"], d["Y"], d["FP"]
    train_idx, val_idx = d["train_idx"], d["val_idx"]

    train_ds = RoofDatasetFP2(X[train_idx], Y[train_idx], FP[train_idx], augment=True)
    val_ds = RoofDatasetFP2(X[val_idx], Y[val_idx], FP[val_idx], augment=False)
    train_dl = DataLoader(train_ds, batch_size=BATCH, shuffle=True)
    val_dl = DataLoader(val_ds, batch_size=BATCH, shuffle=False)

    device = get_device()
    print(f"cihaz: {device}  train={len(train_ds)}  val={len(val_ds)}  "
          f"fp_drop={FP_DROP_ORANI}  fp_dilate={FP_DILATE_ORANI}(max{FP_DILATE_MAX_PX}px)")

    model = smp.Unet(encoder_name="resnet34", encoder_weights="imagenet", in_channels=4, classes=1).to(device)
    dice = smp.losses.DiceLoss(mode="binary")
    bce = nn.BCEWithLogitsLoss()
    opt = torch.optim.Adam(model.parameters(), lr=LR)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=EPOCHS)

    best_noFP = -1.0
    for epoch in range(1, EPOCHS + 1):
        model.train()
        tr_loss = 0.0
        for x, y, _fp in train_dl:
            x, y = x.to(device), y.to(device)
            opt.zero_grad()
            out = model(x)
            loss = dice(out, y) + bce(out, y)
            loss.backward(); opt.step()
            tr_loss += loss.item() * len(x)
        tr_loss /= len(train_ds)
        sched.step()

        model.eval()
        iou_noFP = iou_withFP = 0.0
        with torch.no_grad():
            for x, y, fp in val_dl:
                x, y, fp = x.to(device), y.to(device), fp.to(device)
                x_noFP = x.clone(); x_noFP[:, 3, :, :] = 0
                iou_noFP += iou_score(model(x_noFP), y) * len(x)
                iou_withFP += iou_score(model(x), y) * len(x)
        iou_noFP /= len(val_ds); iou_withFP /= len(val_ds)

        print(f"epoch {epoch:3d}/{EPOCHS}  kayip={tr_loss:.4f}  "
              f"val_IoU(footprint YOK)={iou_noFP:.4f}  val_IoU(footprint VAR)={iou_withFP:.4f}")
        if iou_noFP > best_noFP:
            best_noFP = iou_noFP
            torch.save(model.state_dict(), model_out)

    print(f"bitti. en iyi val_IoU(footprintsiz)={best_noFP:.4f} -> {model_out}")


if __name__ == "__main__":
    main()
