# Adaptive DHW Circulation

Lokale Home-Assistant-Integration für die Beobachtungsphase einer Warmwasserzirkulation. Sie zeichnet Pumpenläufe, Temperaturen und erkannte Entnahmen auf und zeigt, wann eine adaptive Steuerung voraussichtlich starten oder stoppen würde. Einträge für mehrere Zirkulationskreise werden getrennt geführt.

## Installation über den Marketplace

[![Im Home Assistant Marketplace öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=BlueIceWolf&repository=Adaptive_DHW_Circulation&category=integration)

1. Öffne den Link oben oder gehe ab Home Assistant 2026.11 zu **Einstellungen → Marketplace → Aus Link hinzufügen**. Füge `https://github.com/BlueIceWolf/Adaptive_DHW_Circulation` hinzu und wähle bei Bedarf **Integration**. Verbinde GitHub, falls Home Assistant danach fragt.
2. Öffne **Adaptive DHW Circulation** und installiere die Integration. Starte Home Assistant Core neu, falls Home Assistant dazu auffordert.
3. Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen** und wähle **Adaptive DHW Circulation**.
4. Vergib einen Namen und wähle **Warmwasserspeicher**, **Zirkulationsrücklauf** und **Pumpensignal**. Bei einem Skript ist eine separate Entität für den tatsächlichen Pumpenstatus erforderlich.
5. Ergänze möglichst den Fühler am Warmwasseraustritt und das Signal für die Warmwasserbereitung. Verwende als Durchflusssensor nur ein Signal für tatsächliche Warmwasserentnahmen. Ein Sensor, der auch den reinen Zirkulationsvolumenstrom misst, verfälscht die Entnahmeerkennung.

Die Beobachtung beginnt sofort. Prüfe auf der Geräteseite die Messwerte und die simulierte Entscheidung. Passe bei Bedarf das maximale Messwertalter an die Meldeintervalle deiner Fühler an. Die Beobachtungsphase ist standardmäßig auf 14 Tage ausgelegt.

### Ältere Home-Assistant-Versionen

Falls du HACS verwendest, füge dieselbe URL unter **HACS → ⋮ → Benutzerdefinierte Repositories** als **Integration** hinzu. Lade sie herunter, starte Home Assistant Core neu und fahre mit Schritt 3 fort.

### Manuelle Installation

Kopiere `custom_components/adaptive_dhw_circulation` nach `/config/custom_components/`. Starte Home Assistant Core neu und fahre mit Schritt 3 fort.

## Pumpenansteuerung ab 0.2.0

Die Integration kann einen zusätzlichen Pumpenlauf anfordern. Dazu braucht die Anlage einen getrennten Eingang oder eine getrennte Anforderung neben der vorhandenen Regelung. Der Pumpenregler muss beide Anforderungen unabhängig auswerten und die Zusatzanforderung auch bei Ausfall von Home Assistant selbstständig beenden.

1. Lege zwei kurze Skripte in Home Assistant an. **Zusatzlauf starten** setzt ausschließlich die separate Anforderung und gibt `duration_seconds` an den Pumpenregler weiter. **Zusatzlauf beenden** löscht ausschließlich diese Anforderung. Beide Skripte kehren direkt nach dem jeweiligen Befehl zurück. Welche Aktion sie aufrufen, hängt von deinem Regler ab.
2. Wähle in **Einstellungen → Geräte & Dienste → Adaptive DHW Circulation → Konfigurieren** den **Warmwasseraustritt** und beide Skripte aus. Kontrolliere auch das Pumpensignal oder die separate Rückmeldung. Setze die Freigabe erst nach Prüfung der Anlage, des unabhängigen Zeitlimits und der bestehenden Regelung.
3. Wähle am Gerät den Modus **Manuell** und nutze **Jetzt zirkulieren**. Unter **Pumpenansteuerung** siehst du den Status. Mit **Zusatzlauf beenden** kannst du die Anforderung zurücknehmen.
4. **Automatik** fordert nach Ablauf der Beobachtungszeit Zusatzläufe bei einer per Durchfluss erkannten Entnahme oder kurz vor einem gelernten Bedarf an. Nach Neustart oder Neuladen kehren aktive Modi in **Beobachtung** zurück.

Die Zusatzanforderung setzt einen gültigen Speicher-, Austritts- und Rücklaufwert sowie eine Pumpenrückmeldung voraus. Die Software setzt für aktive Zusatzläufe mindestens 60 °C am Austritt und mindestens 55 °C als Rücklaufziel an. Höher gewählte Prüfgrenzen haben Vorrang. Die Anforderung endet bei erreichtem Rücklaufziel nach der Mindestlaufzeit, bei ungültigen Messwerten, ausbleibender Pumpenrückmeldung oder nach der eingestellten Laufzeit, spätestens nach 600 Sekunden. Der Regler muss das übergebene Zeitlimit eigenständig umsetzen. Die vorhandene Regelung behält die Verantwortung für den regulären Betrieb und die Trinkwasserhygiene.

## Dashboard

Lade im Menü des Integrationseintrags die **Diagnose** herunter. Lade zusätzlich das Repository als ZIP herunter, um auf das Skript unter `dashboards/` zuzugreifen. Das Dashboard-Skript übernimmt daraus die auf der Anlage vergebenen Entitäts-IDs. Installiere Mushroom über HACS, sofern es noch fehlt.

```bash
python dashboards/build_dashboard.py pfad-zur-diagnose.json
```

Übernimm den Inhalt von **warmwasser-dashboard.yaml** in den Raw-Konfigurationseditor eines separaten Dashboards. Mit dem Zusatz **--apexcharts** kommen Diagramme für Temperaturen, Pumpenlaufzeiten und Entnahmen hinzu. Dafür muss ApexCharts bereits als Frontend-Karte vorhanden sein. Der Laufzeitvergleich zeigt die bei Pumpenstart erwartete Aufwärmzeit neben der tatsächlichen Laufzeit des bestehenden Programms. Die **warmwasser-nutzungsprofil.html** zeigt die Wochenmatrix als lokal aufrufbare Heatmap. Bei mehreren Wohnparteien sollte das Dashboard nur für den vorgesehenen Nutzerkreis freigegeben werden.

## Was die Beobachtung erfasst

- Die Wochenmatrix hat 672 Viertelstundenfelder. Sie gewichtet jüngere Daten stärker. Signalstörungen, unvollständig beobachtete Felder und erkannte Abwesenheit zählen nicht als ruhige Zeitfenster. Bei reiner Temperaturerkennung bleibt die Prognose wegen der schwächeren und lückenhaften Beobachtung entsprechend vorsichtiger.
- Pumpenläufe werden mit Start- und Endwerten sowie Rücklaufanstieg erfasst. Ohne Entnahme-Durchfluss kann eine reine Temperaturprognose aus mindestens drei vergleichbaren Läufen entstehen. Der Diagnoseexport kennzeichnet diese Fälle. Während eines Pumpenlaufs bleibt die Entnahme ohne separates Durchflusssignal unbekannt.
- Das Auskühlmodell setzt einen Fühler für den Entnahme-Durchfluss und ein Signal für die Warmwasserbereitung voraus. Es lernt die Rücklaufverluste nach 5, 15, 30 und 60 Minuten. Die Projektion bleibt innerhalb der erfassten Zeitspanne.
- Die Home-Assistant-Storage-API sichert die Wochenmatrix, Messläufe und Entnahmen lokal. Historien werden in dieser Version ab Einrichtungszeitpunkt gesammelt. Die Diagnose enthält den Export und die Gerätezuordnung. Sie enthält außerdem Zeitstempel von Nutzungsmustern. Auf der Geräteseite kann das Lernmodell bewusst zurückgesetzt werden.

## Prüfgrenzen und Testumfang

Der Startmodus ist **Beobachtung**. **Aus** pausiert das Mitprotokollieren. Die optionalen aktiven Modi steuern eine getrennte Zusatzanforderung. Sie ändern keine Wärmeerzeugereinstellungen. Die Zielinstanz und der Anschluss der Zusatzanforderung sind vor Ort zu prüfen.

Die eingestellten Temperaturgrenzen dienen der Beobachtung am Fühlerstandort. Ein Speicherfühler ersetzt dabei nicht den Austrittsfühler. Für eine aktive Änderung wären unter anderem die versorgten Wohneinheiten, der Leitungsinhalt, die anwendbaren technischen Regeln und die vorhandene Rückfallebene an der Anlage zu klären. Die Untersuchungspflicht nach § 31 TrinkwV hat eigene Voraussetzungen. Das DVGW führt W 551 (2004-04) und W 551-1 (Entwurf 2026-05) gesondert auf.

- [DVGW-Regelwerk zur Trinkwasser-Installation](https://www.dvgw.de/themen/wasser/trinkwasser-installation)
- [§ 31 Trinkwasserverordnung](https://www.gesetze-im-internet.de/trinkwv_2023/__31.html)
- [Umweltbundesamt zu Trinkwassertemperaturen](https://www.umweltbundesamt.de/themen/faq-absenkung-der-raumtemperatur-in-herbst-und-winter)
- [Home Assistant Config Flow](https://github.com/home-assistant/developers.home-assistant/blob/master/docs/core/integration/config_flow.md)
- [Home Assistant Options Flow](https://contributors.home-assistant.io/core/integrations/options-flow/)

Die Modelltests laufen lokal mit Python 3.13 und benötigen Home Assistant nicht.

```bash
python -B -m unittest discover -s tests -v
```
