"""Le programme des lanceurs (smokyd/src/bin/smoky-lanceur) : celui du dépôt s'il est compilé (le plus récent), sinon celui de
l'image. Il choisit le lanceur d'après son nom d'appel : subprocess.run(["smoky-epic", …], executable=LANCEUR)."""
import os
from pathlib import Path

_SMOKYD = Path(__file__).resolve().parents[2] / "smokyd"
_DEPOT = [p for p in (_SMOKYD / f"target/{g}/smoky-lanceur" for g in ("debug", "release")) if p.is_file()]
if os.environ.get("SMOKY_LANCEUR"):
    LANCEUR = os.environ["SMOKY_LANCEUR"]
elif _SMOKYD.is_dir():
    if not _DEPOT:
        raise RuntimeError("smoky-lanceur n'est pas compilé : cd smokyd && cargo build")
    LANCEUR = str(max(_DEPOT, key=lambda p: p.stat().st_mtime))
else:
    LANCEUR = "/usr/bin/smoky-lanceur"
