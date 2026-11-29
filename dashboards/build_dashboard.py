"""Build a copyable dashboard from an exported integration diagnostics file."""

import argparse
import html
import json
from pathlib import Path


def dashboard(entities, apexcharts):
    def card(card_type, key, **config):
        return {"type": "custom:mushroom-" + card_type + "-card",
                "entity": entities[key], **config}

    groups = [
        ("Warmwasser", [card("entity", key) for key in
                       ("tank", "outlet", "return", "difference", "hygiene")]),
        ("Zirkulation", [card("select", "mode"),
                        *[card("entity", key) for key in
                          ("pump", "runtime", "learned_runtime", "next_demand", "reason")]]),
        ("Optimierung", [card("entity", key) for key in
                         ("learning_progress", "learning_samples", "today_draws",
                          "today_runtime", "week_runtime", "today_starts", "cooling_rate")]),
    ]
    for key in ("dhw_setpoint", "temperature_advice"):
        if key in entities:
            groups[0][1].append(card("entity", key))
    circulation = groups[1][1]
    if "control_status" in entities:
        circulation.append(card("entity", "control_status"))
    for key, icon in (("request_now", "mdi:play"), ("release_now", "mdi:stop")):
        if key in entities:
            circulation.append(card("entity", key, icon=icon, tap_action={
                "action": "perform-action", "perform_action": "button.press",
                "target": {"entity_id": entities[key]},
            }))
    view = {"title": "Warmwasser", "path": "warmwasser", "type": "sections",
            "max_columns": 3, "sections": []}
    for title, cards in groups:
        view["sections"].append({
            "type": "grid", "cards": [{"type": "custom:mushroom-title-card", "title": title},
                                      *cards],
        })

    if apexcharts:
        def series(key, name, **options):
            return {"entity": entities[key], "name": name, **options}

        analysis = [
            {"type": "custom:mushroom-title-card", "title": "Verlauf"},
            {"type": "custom:apexcharts-card", "graph_span": "24h", "section_mode": True,
             "header": {"show": True, "title": "Warmwassertemperaturen"},
             "series": [series("tank", "Speicher"), series("outlet", "Austritt"),
                        series("return", "Rücklauf")]},
            {"type": "custom:apexcharts-card", "graph_span": "24h", "section_mode": True,
             "header": {"show": True, "title": "Pumpenlaufzeiten in Sekunden"},
             "series": [series("last_runtime", "Tatsächliche Laufzeit"),
                        series("last_estimate", "Damals erwartete Laufzeit")]},
            {"type": "custom:apexcharts-card", "graph_span": "24h", "section_mode": True,
             "header": {"show": True, "title": "Pumpe und erkannte Entnahmen"},
             "series": [
                 series("pump", "Pumpe", transform="return x === 'on' ? 1 : x === 'off' ? 0 : null;"),
                 series("demand", "Entnahme", transform="return x === 'on' ? 1 : x === 'off' ? 0 : null;"),
             ]},
        ]
        view["sections"].append({"type": "grid", "column_span": 3, "cards": analysis})
    return {"views": [view]}


def heatmap(matrix):
    days = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    rows = []
    for day, label in enumerate(days):
        cells = []
        for quarter in range(96):
            value = matrix[day * 96 + quarter]
            desc = "Keine Beobachtung" if value is None else f"{int(value)} %"
            tip = html.escape(f"{label} {quarter // 4:02d}:{quarter % 4 * 15:02d} · {desc}")
            color = "#26313c" if value is None else f"hsl(177 70% {12 + value * 0.5:.1f}%)"
            cells.append(f'<td title="{tip}" style="background:{color}"></td>')
        rows.append(f'<tr><th scope="row">{label}</th>{"".join(cells)}</tr>')
    hours = "".join(f'<th colspan="4" scope="colgroup">{hour:02d}</th>' for hour in range(24))
    return ("<!doctype html><html lang='de'><meta charset='utf-8'>"
            "<title>Warmwasserbedarf nach Wochentag</title><style>"
            "body{font:16px system-ui;background:#131a21;color:#eef4f6;margin:32px}"
            "table{border-spacing:2px;min-width:840px}td{width:9px;height:28px;border-radius:2px}"
            "th{font-size:12px}p{color:#adbdc7}.scroll{overflow:auto}</style>"
            "<h1>Warmwasserbedarf nach Wochentag</h1>"
            "<p>Je heller, desto wahrscheinlicher. Grau steht für fehlende Lernwerte. "
            "Ein Feld entspricht 15 Minuten.</p><div class='scroll'><table>"
            f"<thead><tr><th></th>{hours}</tr></thead><tbody>{''.join(rows)}</tbody>"
            "</table></div></html>")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("diagnostics", type=Path)
    parser.add_argument("--apexcharts", action="store_true")
    args = parser.parse_args()
    payload = json.loads(args.diagnostics.read_text(encoding="utf-8"))
    data = payload.get("data", payload)
    try:
        config = dashboard(data["entities"], args.apexcharts)
        map_html = heatmap(data["matrix_percent"])
    except (KeyError, IndexError) as exc:
        parser.error(f"Diagnosedatei unvollständig ({exc}).")
    # JSON is compatible with the dashboard YAML editor.
    Path("warmwasser-dashboard.yaml").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    Path("warmwasser-nutzungsprofil.html").write_text(map_html, encoding="utf-8")


if __name__ == "__main__":
    main()
