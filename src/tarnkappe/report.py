"""Bericht (HTML + CSV) und Vorschlagsliste im Arbeitsordner, bewusst nicht im Ausgang."""
from __future__ import annotations

import csv
import html
from datetime import datetime
from pathlib import Path

from .config import Settings

CSS = """
:root{--bg:#f6f6f4;--fg:#16181a;--muted:#6b6f73;--line:#d9dad6;--warn:#9a5b00;--err:#a4262c;--ok:#2f6b4f}
@media (prefers-color-scheme:dark){:root{--bg:#141516;--fg:#e8e8e6;--muted:#9a9ea2;--line:#2c2e30;
--warn:#e0a54a;--err:#ff7b7b;--ok:#7cc39c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}main{max-width:1100px;margin:0 auto;padding:40px 24px}
h1{font-size:22px;font-weight:600;margin:0 0 4px}p.sub{color:var(--muted);margin:0 0 28px}
.kpis{display:flex;gap:40px;border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:16px 0;
margin-bottom:32px}.kpis b{display:block;font-size:26px;font-weight:600;font-variant-numeric:tabular-nums}
.kpis span{color:var(--muted);font-size:13px}h2{font-size:15px;font-weight:600;margin:32px 0 8px}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px 10px 8px 0;border-bottom:1px solid var(--line);
vertical-align:top}th{font-weight:500;color:var(--muted);font-size:13px}td.s{white-space:nowrap;font-weight:600}
.PRÜFEN{color:var(--warn)}.FEHLER{color:var(--err)}.OK{color:var(--ok)}a{color:inherit}
ul{margin:0;padding-left:18px}.muted{color:var(--muted)}
"""


def _link(path: Path, base: Path, text: str) -> str:
    return f'<a href="{html.escape(path.relative_to(base).as_posix())}">{html.escape(text)}</a>'


def write_report(s: Settings, docs, skipped: list[str]):
    ws = s.workspace
    with (ws / "bericht.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["datei", "ausgabe", "status", "gruende", "hinweise", "seiten", "ocr_seiten", "funde",
                    "nachgeschwaerzt"])
        for d in docs:
            w.writerow([d.relpath, d.out_relpath, d.status, " | ".join(d.reasons), " | ".join(d.hints), d.pages,
                        d.ocr_pages, d.findings, d.healed])
        for rel in skipped:
            w.writerow([rel, "", "ÜBERSPRUNGEN", "Dateityp nicht unterstützt", "", 0, 0, 0, 0])

    count = {k: sum(d.status == k for d in docs) for k in ("OK", "PRÜFEN", "FEHLER")}
    rows = []
    for d in sorted(docs, key=lambda d: ({"FEHLER": 0, "PRÜFEN": 1, "OK": 2}[d.status], d.relpath)):
        out = _link(s.ausgang / f"{d.out_relpath}.pdf", ws, "PDF") + " · " + \
            _link(s.ausgang / f"{d.out_relpath}.txt", ws, "Text") if d.out_relpath else ""
        notes = "".join(f"<li>{html.escape(r)}</li>" for r in d.reasons) + \
            "".join(f'<li class="muted">{html.escape(h)}</li>' for h in d.hints)
        rows.append(f'<tr><td class="s {d.status}">{d.status}</td><td>{_link(s.eingang / d.relpath, ws, d.relpath)}'
                    f'</td><td>{out}</td><td><ul>{notes}</ul></td><td>{d.findings}</td></tr>')
    skipped_html = "".join(f"<li>{html.escape(r)}</li>" for r in skipped)
    page = f"""<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Tarnkappe – Bericht</title>
<style>{CSS}</style></head><body><main>
<h1>Schwärzungsbericht</h1><p class="sub">Stand {datetime.now():%d.%m.%Y %H:%M} · Dieser Bericht enthält
Originaldateinamen und bleibt auf diesem Rechner.</p>
<div class="kpis"><div><b>{len(docs)}</b><span>Dokumente</span></div><div><b class="OK">{count['OK']}</b>
<span>automatisch fertig</span></div><div><b class="PRÜFEN">{count['PRÜFEN']}</b><span>bitte ansehen</span></div>
<div><b class="FEHLER">{count['FEHLER']}</b><span>Fehler</span></div></div>
<h2>Dokumente</h2><table><thead><tr><th>Status</th><th>Original</th><th>Ergebnis</th><th>Gründe und Hinweise</th>
<th>Funde</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
{f'<h2>Übersprungen</h2><ul>{skipped_html}</ul>' if skipped else ''}
</main></body></html>"""
    (ws / "bericht.html").write_text(page, encoding="utf-8")


def write_suggestions(s: Settings, suggestions):
    with (s.workspace / "vorschlaege.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["nr", "status", "kategorie", "text", "dokumente", "quelle", "sicherheit", "dokument", "kontext"])
        for g in suggestions:
            w.writerow([g.nr, g.status, g.category, g.text, g.docs, g.sources, g.confidence, g.doc, g.context])


def read_suggestions(ws: Path) -> list[dict]:
    path = ws / "vorschlaege.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))
