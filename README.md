# Adaptive DHW Circulation

Warmwasserzirkulation in Home Assistant beobachten und bei Bedarf einen zusätzlichen Pumpenlauf starten. Die Integration lernt aus Entnahmen und Pumpenläufen.

[![Im Home Assistant Marketplace installieren](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=BlueIceWolf&repository=Adaptive_DHW_Circulation&category=integration)

## Installation

Falls der Link nicht klappt, füge `https://github.com/BlueIceWolf/Adaptive_DHW_Circulation` im Marketplace über **Aus Link hinzufügen** oder in HACS unter **Benutzerdefinierte Repositories** als **Integration** hinzu.

Nach der Installation unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** nach **Adaptive DHW Circulation** suchen. Wähle den Speicherfühler, den Zirkulationsrücklauf und das Signal, das den Pumpenlauf anzeigt. Falls das Pumpensignal ein Skript ist, wähle zusätzlich einen Schalter oder Binärsensor als Rückmeldung. Die Integration startet in **Beobachtung**.

## Pumpe ansteuern

Wähle unter **Konfigurieren** den Warmwasseraustrittsfühler. Ist dein Pumpensignal schon ein Schalter, verwendet die Integration diesen. Bei einer separaten Rückmeldung wählst du zusätzlich den **Pumpenschalter**. Die Integration schaltet ihn direkt.

Verwende einen eigenen Schalter für Zusatzläufe. Die vorhandene Regelung muss die Pumpe weiterhin unabhängig anfordern können. Prüfe vor der Freigabe, dass das Relais den Zusatzlauf auch bei einem Ausfall von Home Assistant nach höchstens 600 Sekunden beendet. Bei Shelly heißt die Einstellung am Gerät üblicherweise **Auto off**. Die Freigabe wird beim Wechsel von der früheren Skriptsteuerung neu gesetzt.

Unter **Manuell → Jetzt zirkulieren** kannst du einen Zusatzlauf starten. **Automatik** kann nach der Beobachtungszeit (standardmäßig 14 Tage) bei gemessener Entnahme oder vor einem gelernten Bedarf starten. Entnahmen lernt die Integration aus Warmwasserdurchfluss oder typischen Temperaturänderungen bei stehender Pumpe. Wiederkehrende Zeiten werden getrennt nach Wochentag sowie für Werktage und Wochenende ausgewertet. Der gewählte Betriebsmodus bleibt nach einem Neustart oder Neuladen aktiv, sofern die Pumpenansteuerung freigegeben ist. Bei fehlender Freigabe ist Beobachtung verfügbar. Ein unterbrochener Zusatzlauf wird nach einem Neustart nicht fortgesetzt.

## Temperaturen

Unter **Konfigurieren → Prüfprofil für Warmwasser** gibt es zwei Einstellungen.

- **DVGW-Prüfwerte (60/55 °C)** setzt mindestens 60 °C am Austritt und 55 °C am Rücklauf für die Überwachung und Zusatzläufe an. Höhere eingestellte Prüfwerte gelten weiter. Neue Einträge starten mit diesem Profil.
- **Eigene Prüfwerte (z. B. EFH/ZFH)** überwacht die eingetragenen Temperaturen. Optional richten sich Zusatzläufe am Warmwasser-Sollwert aus. Für bestehende Einträge ohne Profil bleibt die bisherige Einstellung wirksam.

Die Auswahl stellt das Verhalten der Integration ein. Die Voraussetzungen der Untersuchungspflicht und die anwendbaren technischen Regeln richten sich nach der Anlage. [§ 31 TrinkwV](https://www.gesetze-im-internet.de/trinkwv_2023/__31.html) · [Hinweise des Umweltbundesamts](https://www.umweltbundesamt.de/themen/faq-absenkung-der-raumtemperatur-in-herbst-winter)

Unter **Konfigurieren** kannst du den Warmwasser-Sollwert als Entität oder in °C hinterlegen. Der feste Wert dient als Ersatz, falls die Sollwert-Entität keinen gültigen Wert liefert. Der Sensor **Temperaturempfehlung** zeigt, wie der Sollwert zu den Grenzwerten passt. Aktiviere bei **Eigene Prüfwerte** die Option **Zusatzläufe am Warmwasser-Sollwert ausrichten**, wenn die Anlage beispielsweise mit 52 °C Soll läuft. Mit dem voreingestellten Abstand von 5,5 K ist bei 52 °C Soll ein Zusatzstart ab 46,5 °C gemessenem Austritt möglich. Den Abstand kannst du unter **Konfigurieren** einstellen. Das Rücklaufziel liegt höchstens bei Sollwert minus 5 K und mindestens 3 K unter dem Austritt beim Start. Ist das Rohr am Austritt ausgekühlt, darf der Zusatzlauf bei ausreichend warmem Speicher anlaufen. Wird der Austritt binnen 60 Sekunden nicht warm genug, beendet die Integration den Lauf. Die Temperaturüberwachung verwendet weiter ihre eigenen Prüfgrenzen.

Ohne diese Option gelten für Zusatzläufe die festen Grenzen von mindestens 60 °C am Austritt und 55 °C als Rücklaufziel. Bei einer bekannten Fühlerabweichung kannst du Speicher, Austritt und Rücklauf jeweils um bis zu ±2 K korrigieren. Das Rücklaufziel muss vor der Abschaltung mindestens acht Sekunden anliegen. Der kleine Temperaturabstand vor einem erneuten Start reduziert Schalten knapp am Ziel.

## Dashboard

Lade die Diagnose des Integrationseintrags und das Repository als ZIP herunter. Führe im entpackten Ordner diesen Befehl aus.

```bash
python dashboards/build_dashboard.py pfad-zur-diagnose.json
```

Kopiere `warmwasser-dashboard.yaml` in den Raw-Editor eines Dashboards mit Mushroom Cards. Mit `--apexcharts` kommen Verlaufsdiagramme hinzu. Das berechnete Rücklaufziel steht in einem eigenen Temperatursensor. Der Hinweistext ändert sich bei Schwankungen am Fühler nicht. Die Wochenübersicht steht separat in `warmwasser-nutzungsprofil.html`.
