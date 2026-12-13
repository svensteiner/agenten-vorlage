"""Launch the desktop, or run one scheduled check with no persistent service."""
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

from betrieb import plan, pruefung
from betrieb.fenster import Desk, explain


def selbsttest(window):
    desk = Desk(window)
    desk.sample()
    window.update()
    assert desk.report and desk.report["offen"] == "4590.00"
    assert desk.report["nachfassen"] == "2750.00" and len(desk.visible) == 4
    desk.pick.set("Klären")
    assert len(desk.visible) == 1 and not desk.visible[0][0]["entwurf"]
    desk.pick.set("Alle")
    original = desk.report
    current = pruefung.bearbeiten(desk.root, original, "AR-1042", "geprueft")
    assert "1800,00 EUR" in pruefung.entwurf(desk.root, current, "AR-1042")
    path = desk.root / "Beispiel.csv"
    path.write_bytes(path.read_bytes().replace(b"1800,00", b"1000,00"))
    try:
        pruefung.entwurf(desk.root, current, "AR-1042")
    except ValueError:
        pass
    else:
        raise RuntimeError("Veralteter Entwurf")
    desk.open(desk.root)
    assert desk.report["offen"] == "3790.00"
    assert desk.report["posten"][0]["status"] == "offen"
    desk.home()
    return 0


def main(args):
    if len(args) == 2 and args[0] == "--tageslauf":
        try:
            plan.tageslauf(Path(args[1]))
        except Exception as exc:
            messagebox.showerror("Forderungsagent · Tageslauf gesperrt",
                                 explain(exc) + "\nKeine alten Entwürfe verwenden. Arbeitsplatz öffnen.")
            return 2
        return 0
    window = tk.Tk()
    if args == ["--selbsttest"]:
        window.withdraw()
        try:
            return selbsttest(window)
        finally:
            window.destroy()
    if args:
        window.destroy()
        return 2
    desk = Desk(window)
    window.protocol("WM_DELETE_WINDOW", window.destroy)
    window.mainloop()
    if desk.demo:
        desk.demo.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
