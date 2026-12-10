"""Le moteur de texte Qt de l'image dessine-t-il le chrome (COLRv1) de la police SMOKY ?
On écrit « o » en ROUGE pur : une police couleur ignore la couleur du stylo (pixels gris/argent),
une police dessinée sans couleur reste rouge. Imprime « couleur », « mono » ou « absente »."""
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter

app = QGuiApplication([])
fam = sys.argv[1] if len(sys.argv) > 1 else "Smoky Liquide Texte"
if fam not in QFontDatabase.families():
    print("absente"); sys.exit(0)
img = QImage(200, 200, QImage.Format_ARGB32); img.fill(QColor("black"))
p = QPainter(img); f = QFont(fam); f.setPixelSize(140); p.setFont(f); p.setPen(QColor(255, 0, 0))
p.drawText(20, 150, "o"); p.end()
gris = rouge = 0
for y in range(0, 200, 2):
    for x in range(0, 200, 2):
        c = img.pixelColor(x, y)
        if c.red() > 60:
            if abs(c.red() - c.green()) < 40 and abs(c.red() - c.blue()) < 40:
                gris += 1
            elif c.green() < 30 and c.blue() < 30:
                rouge += 1
print("couleur" if gris > rouge else "mono")
