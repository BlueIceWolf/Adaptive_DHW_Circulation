# Adaptive DHW Circulation

Warmwasserzirkulation in Home Assistant beobachten und bei Bedarf einen zusätzlichen Pumpenlauf starten. Die Integration lernt aus Entnahmen und Pumpenläufen.

[![Im Home Assistant Marketplace installieren](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=BlueIceWolf&repository=Adaptive_DHW_Circulation&category=integration)

## Installation

Falls der Link nicht klappt, füge `https://github.com/BlueIceWolf/Adaptive_DHW_Circulation` im Marketplace über **Aus Link hinzufügen** oder in HACS unter **Benutzerdefinierte Repositories** als **Integration** hinzu.

Nach der Installation unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** nach **Adaptive DHW Circulation** suchen. Wähle den Speicherfühler, den Zirkulationsrücklauf und das Signal, das den Pumpenlauf anzeigt. Falls das Pumpensignal ein Skript ist, wähle zusätzlich einen Schalter oder Binärsensor als Rückmeldung. Die Integration startet in **Beobachtung**.

## Pumpe ansteuern

Wähle unter **Konfigurieren** den Warmwasseraustrittsfühler. Ist dein Pumpensignal schon ein Schalter, verwendet die Integration diesen. Bei einer separaten Rückmeldung wählst du zusätzlich den **Pumpenschalter**. Die Integration schaltet ihn direkt.

Verwende einen eigenen Schalter für Zusatzläufe. Die vorhandene Regelung muss die Pumpe weiterhin unabhängig anfordern können. Prüfe vor der Freigabe, dass das Relais den Zusatzlauf auch bei einem Ausfall von Home Assistant nach höchstens 600 Sekunden beendet. Bei Shelly heißt die Einstellung am Gerät üblicherweise **Auto off**. Die Freigabe wird beim Wechsel von der früheren Skriptsteuerung neu gesetzt.

Unter **Manuell → Jetzt zirkulieren** kannst du einen Zusatzlauf starten. **Automatik** kann nach der Beobachtungszeit (standardmäßig 14 Tage) bei gemessener Entnahme oder vor einem gelernten Bedarf starten. Nach einem Neustart oder Neuladen kehrt die Integration in **Beobachtung** zurück.

## Temperaturen

Unter **Konfigurieren** kannst du den Warmwasser-Sollwert als Entität oder in °C hinterlegen. Der feste Wert dient als Ersatz, falls die Sollwert-Entität keinen gültigen Wert liefert. Der Sensor **Temperaturempfehlung** zeigt, wie der Sollwert zu den Grenzwerten passt. Ein zu niedriger Sollwert sperrt Zusatzstarts. Für die Zirkulation prüft die Integration weiterhin die gemessene Austrittstemperatur.

Für Zusatzläufe gelten mindestens 60 °C am Austritt und 55 °C als Rücklaufziel. Bei einer bekannten Fühlerabweichung kannst du Speicher, Austritt und Rücklauf jeweils um bis zu ±2 K korrigieren. Das Rücklaufziel muss vor der Abschaltung mindestens acht Sekunden anliegen. Der kleine Temperaturabstand vor einem erneuten Start reduziert Schalten knapp am Ziel.

## Dashboard

Lade die Diagnose des Integrationseintrags und das Repository als ZIP herunter. Führe im entpackten Ordner diesen Befehl aus.

```bash
python dashboards/build_dashboard.py pfad-zur-diagnose.json
```

Kopiere `warmwasser-dashboard.yaml` in den Raw-Editor eines Dashboards mit Mushroom Cards. Mit `--apexcharts` kommen Verlaufsdiagramme hinzu. Die Wochenübersicht steht separat in `warmwasser-nutzungsprofil.html`.
