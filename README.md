# Adaptive DHW Circulation

Warmwasserzirkulation in Home Assistant beobachten und bei Bedarf einen zusätzlichen Pumpenlauf starten. Die Integration lernt aus Entnahmen und Pumpenläufen.

[![Im Home Assistant Marketplace installieren](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=BlueIceWolf&repository=Adaptive_DHW_Circulation&category=integration)

## Installation

Falls der Link nicht klappt, füge `https://github.com/BlueIceWolf/Adaptive_DHW_Circulation` im Marketplace über **Aus Link hinzufügen** oder in HACS unter **Benutzerdefinierte Repositories** als **Integration** hinzu.

Nach der Installation unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** nach **Adaptive DHW Circulation** suchen. Wähle den Speicherfühler, den Zirkulationsrücklauf und das Signal, das den Pumpenlauf anzeigt. Falls das Pumpensignal ein Skript ist, wähle zusätzlich einen Schalter oder Binärsensor als Rückmeldung. Die Integration startet in **Beobachtung**.

## Pumpe ansteuern

Unter **Konfigurieren** den Fühler am Warmwasseraustritt und zwei Skripte auswählen.

- **Zusatzlauf starten** setzt eine separate Pumpenanforderung. Das Skript bekommt die maximale Laufzeit als `duration_seconds`.
- **Zusatzlauf beenden** nimmt diese Anforderung zurück.

Die vorhandene Regelung läuft weiter. Der Pumpenregler muss die Zusatzanforderung auch bei einem Ausfall von Home Assistant selbstständig beenden können. Prüfe das vor der Freigabe.

Wähle **Manuell** und drücke **Jetzt zirkulieren**. Der Lauf endet am Rücklaufziel, bei fehlender Rückmeldung oder ungültigen Messwerten und spätestens nach 600 Sekunden. Die Software setzt mindestens 60 °C am Austritt und 55 °C als Rücklaufziel an. Höhere eingestellte Grenzen gelten weiter.

Im Modus **Automatik** kann die Integration nach der Beobachtungszeit, standardmäßig 14 Tage, bei gemessenem Durchfluss oder vor einem gelernten Bedarf einen Lauf starten. Verwende dafür einen Durchflusssensor, der Entnahmen erfasst. Nach einem Neustart oder Neuladen wechselt die Integration zurück in **Beobachtung**.

## Dashboard

Lade die Diagnose des Integrationseintrags und das Repository als ZIP herunter. Führe im entpackten Ordner diesen Befehl aus.

```bash
python dashboards/build_dashboard.py pfad-zur-diagnose.json
```

Kopiere `warmwasser-dashboard.yaml` in den Raw-Editor eines Dashboards mit Mushroom Cards. Mit `--apexcharts` kommen Verlaufsdiagramme hinzu. Die Wochenübersicht steht separat in `warmwasser-nutzungsprofil.html`.
