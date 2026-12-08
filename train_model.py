"""
Cati maskesi segmentasyon modeli egitimi. Girdi: SADECE RGB (3 kanal, 128x128 @
0.5 m/px). Cikti: cati maskesi (1 kanal, 0-1 olasilik).

TR'de DSM/CIR yok, footprint de her yerde guvenilir olmayabilir — model SADECE RGB
uydu goruntusunden calisacak sekilde tasarlandi. Footprint (FP) dataset.npz'de var
ama egitime hic girmiyor, sadece val_IoU_fp (footprint'e kirpilmis, gercekci
dagitim senaryosu) hesabinda kullaniliyor. NEDEN: ilk denemede footprint 4. kanal
olarak verilmisti; teshis modelin RGB'yi neredeyse hic kullanmadigini, footprint'i
kucultmeyi ogrendigini gosterdi (bkz. tr_demo/infer_tr_diagnostic.py). Footprint
etiketin ~%90'ini zaten verdigi icin RGB'den ogrenmekten cok daha ucuz bir kisayoldu.

Onkosul: export_dataset.py calistirilmis, dataset.npz bu klasorde olmali.
Kurulum   : pip install torch torchvision segmentation-models-pytorch --break-system-packages
Calistirma: python3 train_model.py
Cikti     : best_model.pt (en iyi val IoU'lu agirliklar)
"""
import os
# Mac'te numpy/scipy (OpenBLAS) ve torch (libomp) genelde farkli OpenMP runtime'lari
# getirir -> "OMP: Error #15" / "OMP: Error #179" (test sirasinda bu sandboxta ikisini
# de gordum). Zararsiz, egitim dogrulugunu etkilemez; tek thread + duplicate-lib-ok
# ile onceden onluyoruz ki kullanici env var hatirlamak zorunda kalmasin.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import sys
import numpy as np
import torch
torch.set_num_threads(1)
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
import segmentation_models_pytorch as smp

EPOCHS = 180  # Deney 13 (fpdrop3): 110->180 epoch +1.4 puan kazandirdi, ayni mantik burada da denendi
BATCH = 32  # 4070 Ti / 12GB VRAM -- eski Mac'te (8GB paylasimli bellek) 8'de kalinmisti
LR = 1e-3


def get_device():
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def renk_jitter(x):
    """Parlaklik/kontrast/doygunluk/hue rastgele degistir — TR'de FARKLI bir uydu
    kaynagindan (Esri) gelecek goruntunun renk isleme/pozlamasi PDOK'tan (NL, egitim
    kaynagi) farkli olacak; bu farka karsi tek gercek savunma budur (baska sehir
    verisi bulunana kadar en yuksek getirili, veri gerektirmeyen iyilestirme)."""
    x = x * np.random.uniform(0.75, 1.3)                      # parlaklik
    m = x.mean(axis=(0, 1), keepdims=True)
    x = (x - m) * np.random.uniform(0.75, 1.3) + m            # kontrast
    gri = x.mean(axis=2, keepdims=True)
    x = gri + (x - gri) * np.random.uniform(0.6, 1.4)         # doygunluk
    if np.random.rand() < 0.3:
        x = x + np.random.normal(0, 0.02, x.shape)            # hafif gurultu
    return np.clip(x, 0.0, 1.0).astype(np.float32)  # np.random.uniform float64'e yukseltiyor; MPS float64 desteklemiyor


class RoofDataset(Dataset):
    def __init__(self, X, Y, FP=None, augment=False):
        self.X = X  # (N,128,128,3) uint8 -- SADECE RGB
        self.Y = Y  # (N,128,128) uint8
        self.FP = FP  # (N,128,128) uint8 veya None -- egitimde KULLANILMAZ, sadece degerlendirme
        self.augment = augment

    def __len__(self):
        return len(self.X)

    def __getitem__(self, i):
        x = self.X[i].astype(np.float32) / 255.0   # (128,128,3)
        y = (self.Y[i] > 127).astype(np.float32)    # (128,128)
        fp = (self.FP[i] > 127).astype(np.float32) if self.FP is not None else np.zeros_like(y)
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
        x = torch.from_numpy(x.copy()).permute(2, 0, 1)  # (3,128,128)
        y = torch.from_numpy(y).unsqueeze(0)          # (1,128,128)
        fp = torch.from_numpy(fp).unsqueeze(0)        # (1,128,128)
        return x, y, fp


def iou_score(pred_logits, y, fp_mask=None, thresh=0.5, eps=1e-6):
    """fp_mask verilirse tahmin ONA kirpilir (gercekci dagitim: footprint varsa
    son adimda uygulanir) -- egitime degil, sadece bu olcume dahil edilir."""
    pred = (torch.sigmoid(pred_logits) > thresh).float()
    if fp_mask is not None:
        pred = pred * fp_mask
    inter = (pred * y).sum(dim=(1, 2, 3))
    union = ((pred + y) > 0).float().sum(dim=(1, 2, 3))
    return ((inter + eps) / (union + eps)).mean().item()


def main():
    dataset_path = sys.argv[1] if len(sys.argv) > 1 else "dataset.npz"
    model_out = sys.argv[2] if len(sys.argv) > 2 else "best_model.pt"
    from icloud_utils import guvenli_yol
    d = np.load(guvenli_yol(dataset_path))
    X, Y = d["X"], d["Y"]
    FP = d["FP"] if "FP" in d else None
    train_idx, val_idx = d["train_idx"], d["val_idx"]

    FP_tr = FP[train_idx] if FP is not None else None
    FP_va = FP[val_idx] if FP is not None else None
    train_ds = RoofDataset(X[train_idx], Y[train_idx], FP_tr, augment=True)
    val_ds = RoofDataset(X[val_idx], Y[val_idx], FP_va, augment=False)
    train_dl = DataLoader(train_ds, batch_size=BATCH, shuffle=True)
    val_dl = DataLoader(val_ds, batch_size=BATCH, shuffle=False)

    device = get_device()
    print(f"cihaz: {device}  train={len(train_ds)}  val={len(val_ds)}")

    # Deney 7 resnet18 ile resnet34 arasinda fark bulamadi (0.5943 vs 0.5944) --
    # darbogaz kapasite degildi, bu yuzden orijinal best_model.pt ile birebir
    # karsilastirma icin resnet18'e donuldu (tek degisken: epoch sayisi).
    model = smp.Unet(encoder_name="resnet18", encoder_weights="imagenet",
                      in_channels=3, classes=1).to(device)
    dice = smp.losses.DiceLoss(mode="binary")
    bce = nn.BCEWithLogitsLoss()
    opt = torch.optim.Adam(model.parameters(), lr=LR)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=EPOCHS)

    best_iou = -1.0
    for epoch in range(1, EPOCHS + 1):
        model.train()
        tr_loss = 0.0
        for x, y, _fp in train_dl:
            x, y = x.to(device), y.to(device)
            opt.zero_grad()
            out = model(x)
            loss = dice(out, y) + bce(out, y)
            loss.backward()
            opt.step()
            tr_loss += loss.item() * len(x)
        tr_loss /= len(train_ds)
        sched.step()

        model.eval()
        val_iou = val_iou_fp = 0.0
        with torch.no_grad():
            for x, y, fp in val_dl:
                x, y, fp = x.to(device), y.to(device), fp.to(device)
                out = model(x)
                val_iou += iou_score(out, y) * len(x)
                val_iou_fp += iou_score(out, y, fp_mask=fp) * len(x)
        val_iou /= len(val_ds)
        val_iou_fp /= len(val_ds)

        print(f"epoch {epoch:3d}/{EPOCHS}  egitim_kayip={tr_loss:.4f}  "
              f"val_IoU(sadece RGB)={val_iou:.4f}  val_IoU(footprint'e kirpilmis)={val_iou_fp:.4f}")
        if val_iou > best_iou:
            best_iou = val_iou
            torch.save(model.state_dict(), model_out)

    print(f"bitti. en iyi val IoU (sadece RGB, footprintsiz)={best_iou:.4f} -> {model_out}")


if __name__ == "__main__":
    main()
