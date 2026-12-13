"""Local Windows desk for the daily check. Never sends messages or contacts a model."""
from __future__ import annotations

import csv
from datetime import date, timedelta
from decimal import Decimal
import io
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import importer, plan, pruefung

INK, GREEN, BG, PAPER = "#14362f", "#06604c", "#e7f0e7", "#ffffff"
MUTED, LIME, RED = "#476258", "#d4f596", "#892e22"
TYPE = ("Segoe UI", 10)
BOLD = ("Segoe UI", 10, "bold")
ACTIONS = {"nachfassen": "Nachfassen", "klaeren": "Klären", "warten": "Warten", "zusage": "Zusage"}
STATES = {"offen": "Offen", "geprueft": "Geprüft", "zurueck": "Zurückgestellt"}
COLUMNS = [("kunde", "Kunde"), ("beleg", "Belegnummer"), ("offen", "Offener Betrag"),
           ("faellig", "Fälligkeit"), ("strittig", "Strittig"), ("mahnstopp", "Mahnstopp"),
           ("zusage", "Zusage"), ("letzte_mahnung", "Letzte Mahnung"), ("waehrung", "Währung")]


def euro(amount):
    return f"{Decimal(amount):,.2f}".translate(str.maketrans(",.", ".,")) + " €"


def label(parent, text, font=TYPE, color=INK, **options):
    return tk.Label(parent, text=text, font=font, bg=parent["bg"], fg=color, anchor="w", justify="left", **options)


def button(parent, text, command, bg=GREEN, fg=PAPER):
    return tk.Button(parent, text=text, command=command, font=BOLD, bg=bg, fg=fg, bd=0, padx=13, pady=7,
                     cursor="hand2", relief="flat", activebackground=LIME, activeforeground=INK)


def explain(exc):
    if isinstance(exc, ValueError) and type(exc).__name__ not in {"JSONDecodeError", "UnicodeDecodeError"}:
        return str(exc)[:300]
    return "Datei, Berechtigungen und freien Speicher prüfen. Bei wiederholtem Fehler die Betreuung kontaktieren."


def beispiel(root):
    day = date.today()

    def tag(delta):
        return (day + timedelta(days=delta)).isoformat()

    source = root / "Beispiel.csv"
    source.write_text(
        "kunde;beleg;offen;faellig;zusage;strittig;mahnstopp;letzte_mahnung\n"
        f"Musterbau GmbH;AR-1042;1800,00;{tag(-20)};{tag(-6)};nein;nein;\n"
        f"Linde Technik GmbH;AR-1048;950,00;{tag(-15)};;nein;nein;\n"
        f"Studio Nord GmbH;AR-1051;640,00;{tag(-12)};;ja;nein;\n"
        f"Bergwerk GmbH;AR-1053;1200,00;{tag(-9)};{tag(4)};nein;nein;\n", encoding="utf-8")
    return source


class Desk:
    def __init__(self, window):
        self.window = window
        self.window.title("Forderungsagent   /   AI Studio Wien")
        self.window.configure(bg=BG)
        self.window.geometry(f"{min(1200, window.winfo_screenwidth()-24)}x{min(800, window.winfo_screenheight()-90)}")
        self.window.minsize(890, 570)
        self.demo = None
        self.screen = None
        self.timer = None
        self.root = None
        self.report = None
        self.home()

    def clear(self):
        if self.timer:
            self.window.after_cancel(self.timer)
            self.timer = None
        if self.screen:
            self.screen.destroy()
        self.screen = tk.Frame(self.window, bg=BG)
        self.screen.pack(fill="both", expand=True)
        nav = tk.Frame(self.screen, bg=INK, padx=22, pady=12)
        nav.pack(fill="x")
        label(nav, "AI  /  Forderungsagent", ("Segoe UI", 14, "bold"), PAPER).pack(side="left")
        if self.root:
            button(nav, "Schließen", self.home, INK).pack(side="right")
            label(nav, "MUSTERDATEN" if self.demo else self.root.name[:34], BOLD, LIME).pack(side="right", padx=12)
        self.nav = nav
        self.body = tk.Frame(self.screen, bg=BG)
        self.body.pack(fill="both", expand=True, padx=22, pady=15)

    def home(self):
        self.root = self.report = None
        if self.demo:
            self.demo.cleanup()
            self.demo = None
        self.clear()
        box = tk.Frame(self.body, bg=PAPER, padx=34, pady=26)
        box.place(relx=.5, rely=.5, anchor="center")
        label(box, "BUCHHALTUNG    /    LOKALER ARBEITSPLATZ", BOLD, GREEN).pack(anchor="w")
        label(box, "Welche Rechnungen sind heute dran?", ("Segoe UI", 22, "bold")).pack(pady=(8, 14))
        label(box, "Öffnen Sie den eingerichteten Betriebsordner oder testen Sie den Ablauf mit vier Musterfällen.",
              wraplength=600).pack(anchor="w")
        button(box, "Arbeitsplatz öffnen", self.choose).pack(fill="x", pady=(22, 8))
        button(box, "Mit Musterdaten testen", self.sample, LIME, INK).pack(fill="x")
        button(box, "Neuen CSV-Export einrichten", self.setup, BG, INK).pack(fill="x", pady=8)
        label(box, "Keine Cloud-Verbindung   ·   Kein automatischer Versand", TYPE, MUTED).pack(pady=(10, 0))

    def choose(self):
        directory = filedialog.askdirectory(title="Betriebsordner mit Arbeitsplatz.json öffnen", mustexist=True)
        if directory:
            self.open(Path(directory))

    def sample(self):
        try:
            self.demo = tempfile.TemporaryDirectory()
            path = beispiel(Path(self.demo.name).resolve())
            data = path.read_bytes()
            schema = importer.profil_vorschlag(data)
            _, digest = pruefung.vorschau(path.parent, path.name, schema)
            pruefung.einrichten(path.parent, path.name, schema, digest)
            self.open(path.parent)
        except Exception as exc:
            self.block(exc)

    def setup(self):
        filename = filedialog.askopenfilename(title="Heutige CSV in eigenem Betriebsordner auswählen",
                                               filetypes=[("Offene Posten", "*.csv")])
        if filename:
            self.configure(Path(filename))

    def configure(self, path):
        try:
            data = pruefung.export(path.parent, path.name)
            try:
                data.decode("utf-8-sig")
                encoding = "utf-8-sig"
            except UnicodeDecodeError:
                if not messagebox.askyesno("Zeichensatz bestätigen", "Keine UTF-8-Datei. Wurde dieser Export "
                                           "als Windows-1252 erstellt?", default="no"):
                    return
                encoding = "cp1252"
            schema = importer.profil_vorschlag(data, encoding=encoding)
            header = next(csv.reader(io.StringIO(data.decode(encoding)), delimiter=schema["trennzeichen"]))
        except Exception as exc:
            messagebox.showerror("Export prüfen", explain(exc))
            return
        self.root = path.parent
        self.clear()
        label(self.body, "Spalten einmalig zuordnen", ("Segoe UI", 17, "bold")).pack(anchor="w")
        label(self.body, f"{path.name[:64]}   ·   {encoding}   ·   Die ersten sechs Felder sind Pflicht.").pack(anchor="w")
        panel = tk.Frame(self.body, bg=PAPER, padx=16, pady=8)
        panel.pack(fill="x", pady=10)
        values = ["– nicht enthalten –"] + [f"{i+1}   {h[:36]}" for i, h in enumerate(header)]
        widgets = {}
        for i, (field, title) in enumerate(COLUMNS):
            col, row = divmod(i, 6)
            label(panel, title).grid(row=row, column=col*2, sticky="w", padx=8, pady=6)
            box = ttk.Combobox(panel, values=values, state="readonly", width=28)
            box.grid(row=row, column=col*2+1, sticky="ew", padx=(0, 14))
            auto = schema["zuordnung"].get(field)
            box.current(schema["spalten"].index(auto)+1 if auto in schema["spalten"] else 0)
            widgets[field] = box
        formats = {"standard": "Ohne Tausenderzeichen", ",": "1.234,56", ".": "1,234.56"}
        label(panel, "Zahlenformat").grid(row=4, column=2, sticky="w", padx=8)
        fmt = ttk.Combobox(panel, state="readonly", values=list(formats.values()), width=28)
        fmt.current(list(formats).index(schema["dezimalzeichen"]))
        fmt.grid(row=4, column=3, sticky="w")
        self.mapping = widgets

        def apply():
            layout = {**schema, "dezimalzeichen": list(formats)[fmt.current()],
                      "zuordnung": {key: schema["spalten"][box.current()-1]
                                    for key, box in widgets.items() if box.current() > 0}}
            try:
                report, digest = pruefung.vorschau(self.root, path.name, layout)
                question = (f"{report['anzahl']} offene Posten   ·   {euro(report['offen'])}\n"
                            f"Zum Nachfassen   {euro(report['nachfassen'])}\n\n"
                            "Stimmen Summe, Beleganzahl und Sperren mit dem heutigen vollständigen EUR-Export überein? "
                            "Nur bestätigen, wenn dieser Ordner ausschließlich für diesen Betrieb vorgesehen ist.")
                if self.preview(report, question):
                    pruefung.einrichten(self.root, path.name, layout, digest)
                    self.open(self.root)
            except Exception as exc:
                messagebox.showerror("Einrichtung gestoppt", explain(exc))

        label(self.body, "Nur EUR. Alle verfügbaren Zusagen, Mahnsperren und letzten Mahnungen zuordnen. "
              "Die Datei bleibt unverändert. Profil und Verlauf liegen im selben Ordner.", wraplength=830).pack(anchor="w")
        self.confirm = button(self.body, "Vorschau und Kontrollsummen prüfen", apply)
        self.confirm.pack(anchor="w", pady=10)

    def preview(self, report, question):
        dialog = tk.Toplevel(self.window, bg=BG, padx=20, pady=14)
        dialog.title("Kontrollsummen gegenprüfen")
        dialog.transient(self.window)
        label(dialog, question, wraplength=680).pack(anchor="w", pady=6)
        rows = sorted(report["posten"], key=lambda x: x["aktion"] != "klaeren")
        count = sum(x["aktion"] == "klaeren" for x in rows)
        label(dialog, f"{count} gesperrte oder strittige Belege zuerst", BOLD, GREEN).pack(anchor="w")
        panel = tk.Frame(dialog, bg=PAPER)
        panel.pack(fill="both", expand=True, pady=8)
        body = tk.Text(panel, width=80, height=11, wrap="word", font=TYPE, bg=PAPER, fg=INK)
        scroll = ttk.Scrollbar(panel, command=body.yview)
        scroll.pack(side="right", fill="y")
        body.configure(yscrollcommand=scroll.set)
        body.pack(fill="both", expand=True)
        for item in rows:
            body.insert("end", f"{item['kunde']}   /   {item['beleg']}   ·   {euro(item['offen'])}\n"
                        f"{ACTIONS[item['aktion']]}   ·   {item['grund']}\n\n")
        body.configure(state="disabled")
        approved = tk.BooleanVar(value=False)

        def accept():
            approved.set(True)
            dialog.destroy()

        button(dialog, "Zurück", dialog.destroy, PAPER, INK).pack(side="left")
        button(dialog, "Geprüft und einrichten", accept).pack(side="right")
        dialog.grab_set()
        self.window.wait_window(dialog)
        return approved.get()

    def block(self, exc):
        self.report = None
        self.clear()
        label(self.body, "Prüfung angehalten", ("Segoe UI", 21, "bold"), RED).pack(anchor="w", pady=15)
        label(self.body, explain(exc), wraplength=760).pack(anchor="w")
        label(self.body, "Bis zur Klärung keine früheren Entwürfe verwenden.").pack(anchor="w", pady=12)
        if self.root and (self.root / pruefung.PROFILE).is_file():
            button(self.body, "Erneut prüfen", lambda: self.open(self.root)).pack(anchor="w")
        button(self.body, "Zur Startseite", self.home, BG, INK).pack(anchor="w", pady=8)

    def open(self, root):
        self.root = root
        try:
            self.report = plan.tageslauf(root)
            self.dashboard()
        except Exception as exc:
            self.block(exc)

    def schedule(self):
        time = simpledialog.askstring("Tägliche Prüfung", "Startzeit nach dem täglichen Export (HH:MM)",
                                      initialvalue="08:15")
        if not time:
            return
        if not messagebox.askyesno("Windows-Aufgabe anlegen?", f"Täglich um {time} Uhr für {self.root.name} prüfen? "
                                   "Der Windows-Benutzer muss angemeldet sein. Bei Fehlern erscheint ein lokaler Hinweis. "
                                   "Zum Beenden die Aufgabe in der Windows-Aufgabenplanung löschen.", default="no"):
            return
        try:
            task = plan.einplanen(self.root, time)
            messagebox.showinfo("Aufgabe eingerichtet", f"{task}\nDen Programmordner und den Betriebsordner beibehalten.")
        except Exception as exc:
            messagebox.showerror("Aufgabenplanung", explain(exc))

    def monitor(self):
        self.timer = None
        try:
            current = pruefung.pruefstand(self.root, self.report)
            if current != self.report:
                self.report = current
                self.dashboard()
                return
        except Exception as exc:
            self.block(exc)
            return
        self.timer = self.window.after(60000, self.monitor)

    def dashboard(self):
        self.clear()
        report = self.report
        button(self.nav, "Neu prüfen", lambda: self.open(self.root), LIME, INK).pack(side="right", padx=8)
        if not self.demo:
            button(self.nav, "Täglich planen", self.schedule, INK).pack(side="right")
        metrics = tk.Frame(self.body, bg=BG)
        metrics.pack(fill="x")
        stats = [("Offener Betrag", euro(report["offen"])), ("Heute nachfassen", euro(report["nachfassen"])),
                 ("Offene Posten", str(report["anzahl"])), ("Fehlen im Export", str(len(report["entfallen"])))]
        for col, (name, value) in enumerate(stats):
            metrics.columnconfigure(col, weight=1)
            tile = tk.Frame(metrics, bg=LIME if col == 1 else PAPER, padx=14, pady=8)
            tile.grid(row=0, column=col, sticky="news", padx=(0, 6))
            label(tile, name, BOLD, GREEN).pack(anchor="w")
            label(tile, value, ("Segoe UI", 17 if len(value) < 15 else 11, "bold")).pack(anchor="w")
        tools = tk.Frame(self.body, bg=BG)
        tools.pack(fill="x", pady=12)
        label(tools, "Suchen").pack(side="left", padx=(0, 8))
        self.search = tk.StringVar()
        ttk.Entry(tools, textvariable=self.search, width=20).pack(side="left")
        self.pick = tk.StringVar(value="Alle")
        ttk.Combobox(tools, state="readonly", width=18, textvariable=self.pick,
                     values=["Alle", *ACTIONS.values(), "Fehlen im Export", *STATES.values()]).pack(side="left", padx=12)
        label(tools, "Stand   " + report["stichtag"] + "   ·   Kein Versand", BOLD, GREEN).pack(side="right")
        split = tk.PanedWindow(self.body, orient="horizontal", bg=BG, bd=0, sashwidth=9)
        split.pack(fill="both", expand=True)
        left = tk.Frame(split, bg=PAPER)
        self.right = tk.Frame(split, bg=PAPER, padx=15, pady=12)
        split.add(left, width=max(450, int(self.window.winfo_width() * .52)), minsize=375)
        split.add(self.right, minsize=365)
        style = ttk.Style(self.window)
        style.configure("OP.Treeview", rowheight=36, font=TYPE, fieldbackground=PAPER)
        style.map("OP.Treeview", background=[("selected", GREEN)], foreground=[("selected", PAPER)])
        self.table = ttk.Treeview(left, columns=("customer", "number", "amount", "action"), show="headings",
                                  selectmode="browse", style="OP.Treeview", height=5)
        for col, title, size in zip(self.table["columns"], ("Kunde", "Beleg", "EUR", "Stand"), (147, 87, 100, 120)):
            self.table.heading(col, text=title, anchor="w")
            self.table.column(col, width=size, minwidth=60, anchor="e" if col == "amount" else "w")
        scroll = ttk.Scrollbar(left, command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda _: self.details())
        self.search.trace_add("write", lambda *_: self.rows())
        self.pick.trace_add("write", lambda *_: self.rows())
        self.rows()
        self.timer = self.window.after(60000, self.monitor)

    def rows(self, keep=None):
        self.table.delete(*self.table.get_children())
        self.visible = []
        needle = self.search.get().strip().casefold()
        for missing, items in [(False, self.report["posten"]), (True, self.report["entfallen"])]:
            for x in items:
                action = "Fehlen im Export" if missing else ACTIONS[x["aktion"]]
                state = STATES[x["status"]]
                if (self.pick.get() not in ("Alle", action, state)
                        or needle not in (x["kunde"] + " " + x["beleg"]).casefold()):
                    continue
                self.table.insert("", "end", iid=str(len(self.visible)),
                                  values=(x["kunde"], x["beleg"], "–" if missing else euro(x["offen"])[:-2],
                                          action if x["status"] == "offen" else state))
                self.visible.append((x, missing))
        if self.visible:
            at = next((i for i, (x, missing) in enumerate(self.visible)
                       if not missing and x["beleg"] == keep), 0)
            self.table.selection_set(str(at))
            self.table.see(str(at))
        self.details()

    def details(self):
        for el in self.right.winfo_children():
            el.destroy()
        if not self.table.selection():
            label(self.right, "Keine passenden Posten.").pack(anchor="w")
            return
        x, missing = self.visible[int(self.table.selection()[0])]
        name = x["kunde"] if len(x["kunde"]) < 30 else x["kunde"][:28] + "…"
        label(self.right, name, ("Segoe UI", 14, "bold")).pack(anchor="w")
        amount = "Zuletzt " if missing else ""
        label(self.right, f"{amount}{euro(x['offen'])}    ·    {STATES[x['status']]}", BOLD, GREEN).pack(anchor="w")
        actions = tk.Frame(self.right, bg=PAPER)
        actions.pack(side="bottom", fill="x", pady=6)
        body = tk.Text(self.right, width=26, height=6, font=TYPE, fg=INK, bg=PAPER, wrap="word",
                       borderwidth=0, padx=1, pady=8, spacing3=4, highlightthickness=0)
        scroll = ttk.Scrollbar(self.right, command=body.yview)
        scroll.pack(side="right", fill="y")
        body.configure(yscrollcommand=scroll.set)
        body.pack(fill="both", expand=True)
        line = f"{x['kunde']}   /   " if x["kunde"] != name else ""
        text = f"{line}{x['beleg']}   ·   Fällig am {x['faellig']}\n{x['grund']}\n\n"
        if missing:
            text += "Zahlung, Gutschrift oder Storno gesondert klären.\n\n"
            button(actions, "Klärung dokumentieren", lambda: self.resolve(x)).pack(side="left")
        elif x["entwurf"]:
            if x["status"] == "geprueft":
                text += "Geprüfter Entwurf\n" + x["entwurf"] + "\n\n"
                button(actions, "Text kopieren", lambda: self.copy(x)).pack(side="left")
            else:
                text += "Entwurf gesperrt. Bitte Restbetrag und Zahlungseingang vor der Freigabe abgleichen.\n\n"
                button(actions, "Abgleich bestätigen", lambda: self.mark(x, "geprueft")).pack(side="left")
            state = "zurueck" if x["status"] == "offen" else "offen"
            button(actions, "Zurückstellen" if state == "zurueck" else "Wieder öffnen",
                   lambda: self.mark(x, state), BG, INK).pack(side="left", padx=5)
        else:
            text += "Für diesen Beleg wird kein Entwurf erstellt.\n\n"
        body.insert("1.0", text + "Verlauf\n" + x["verlauf"])
        body.configure(state="disabled")

    def mark(self, x, status):
        if status == "geprueft" and not messagebox.askyesno(
                "Aktuellen Zahlungseingang geprüft?",
                f"{x['kunde']}\n{x['beleg']}   ·   {euro(x['offen'])}\n\n"
                "Ist der Betrag weiterhin offen und eine Rückfrage zulässig? Es wird nichts verschickt.", default="no"):
            return
        try:
            self.report = pruefung.bearbeiten(self.root, self.report, x["beleg"], status)
            self.rows(x["beleg"])
        except Exception as exc:
            self.block(exc)

    def resolve(self, x):
        if not messagebox.askyesno("Beleg geklärt?", f"{x['kunde']}   ·   {x['beleg']}\n\n"
                                   "Ursache intern bestätigt? Der Eintrag verlässt die Klärliste. "
                                   "Es wird keine Zahlung gebucht.", default="no"):
            return
        try:
            self.report = pruefung.abschliessen(self.root, self.report, x["kunde"], x["beleg"])
            self.dashboard()
        except Exception as exc:
            self.block(exc)

    def copy(self, x):
        try:
            draft = pruefung.entwurf(self.root, self.report, x["beleg"])
            if messagebox.askokcancel("Text übernehmen?", "Die Zwischenablage kann synchronisiert werden. "
                                      "Bitte nur auf einem freigegebenen Gerät fortfahren.", default="cancel"):
                draft = pruefung.entwurf(self.root, self.report, x["beleg"])
                self.window.clipboard_clear()
                self.window.clipboard_append(draft)
        except Exception as exc:
            self.block(exc)
