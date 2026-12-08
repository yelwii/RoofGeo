# RoofGeo

Rooftop solar potential from satellite imagery. Click a building on the map: the system segments the roof and estimates installable capacity, yearly production and a 25-year financial analysis (NPV, IRR, LCOE).

## Stack
- **Segmentation:** U-Net (PyTorch, segmentation-models-pytorch), ResNet-18 image-only and ResNet-34 outline-assisted
- **Services:** FastAPI backend (port 8000) and a separate inference service (port 8001)
- **Client:** Leaflet map and Three.js 3D preview
- **Data:** PDOK / 3D BAG (training, Rotterdam pilot), OpenStreetMap, PVGIS, TKGM cadastre, Esri World Imagery

## Accuracy
IoU is about 0.63 (image only) and 0.87 (with building outline) on **Dutch** validation data. Accuracy in Türkiye has not been measured yet.

## Run
```bash
pip install -r backend/requirements.txt -r ml_service/requirements.txt
uvicorn app.main:app --app-dir backend --port 8000
uvicorn ml_service.main:app --port 8001
python -m http.server 8080
```
Open http://localhost:8080/gunes_harita.html

Model weights are not included. Without them the inference service does not start; the map and the Rotterdam pilot still work.

## Credits
Third-party data and imagery remain under their providers' terms. Panel texture: Wikimedia Commons (CC0).
