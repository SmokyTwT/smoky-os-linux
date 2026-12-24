"""« smoky-nas sync » de la v1.27, sans la fenêtre (texte inchangé) : sert à comparer le programme en Rust."""
import sys

from smoky_nas import core


def cli(args) -> int:
    if args[0] == "sync":
        c = core.load_config()
        if not c["paires"] or not c["adresse"]:
            return 0                                  # rien à faire : le minuteur reste silencieux
        if core.attendre_sur_batterie(core.load_state()):
            print("SMOKY NAS : sur batterie, prochaine synchro dans moins de 2 h", file=sys.stderr)
            return 0
        try:
            state = core.sync_all(c)
        except core.NasError as e:
            print(f"SMOKY NAS : {e}", file=sys.stderr)
            return 1
        if core.prevenir(c, state):
            core.save_state(state)
        bad = [p for p in c["paires"] if not state.get(p["id"], {}).get("ok")]
        for p in bad:
            print(f"SMOKY NAS : échec {p['local']} → {p['partage']}/{p['dossier']} : "
                  f"{state[p['id']].get('message')}", file=sys.stderr)
        return 1 if bad else 0
    print("usage : smoky-nas [sync]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
