"""À importer par tout test qui ouvre la fenêtre de Notes : « où on en était » (notes-positions.json) va dans un dossier
temporaire, jamais dans le vrai ~/.local/state."""
import os, tempfile

_dossier = tempfile.TemporaryDirectory()
os.environ["XDG_STATE_HOME"] = _dossier.name
