# Adaptive DHW Circulation

Lokale Home-Assistant-Regelung für eine Warmwasserzirkulationspumpe. Installation über HACS als benutzerdefiniertes Integrationsrepository oder durch Kopieren von `custom_components/adaptive_dhw_circulation` nach `config/custom_components`. Home Assistant neu starten und die Integration unter Geräte & Dienste hinzufügen.

## Einrichtung

1. Speicher, Warmwasseraustritt, Zirkulationsrücklauf und Pumpensignal zuordnen. Eine separate Betriebsrückmeldung erfasst den Pumpenzustand genauer als der Relaiszustand.
2. Unter **Konfigurieren** die **Eigenständige Steuerung** wählen, wenn keine externe Grundsteuerung aktiv ist. **Ergänzende Steuerung** betätigt nur einen separaten Anforderungskontakt. Der externe Regler muss die Pumpe unabhängig anfordern können.
3. Das zur Anlage passende Temperaturprofil wählen, Grenzwerte sowie Lauf- und Pausenzeiten prüfen, dann die Pumpenansteuerung freigeben. Die erste Freigabe für eigenständigen Betrieb aktiviert Automatik. Spätere Änderungen am Betriebsmodus überleben Neustarts. Bestehende Einträge behalten beim Update den ergänzenden Betrieb.
4. Für individuellen Betrieb die Temperaturregelung nach Wunsch aktivieren. Gleiche Start- und Endzeit gilt für den ganzen Tag. Ein zweites Zeitfenster und Fenster über Mitternacht sind möglich. Außerhalb des Fensters bleiben manuelle Starts, erkannte Entnahmen und belastbare Prognosen verfügbar.

## Vom ersten Lauf zur Vorhersage

Bei warmem Speicher, kühlem Rücklauf, bestätigtem Pumpenstillstand und abgelaufener Mindestpause startet die Automatik einen Kalibrierungslauf. Eine erkannte Entnahme oder Warmwasserbereitung verschiebt ihn. Ein kalter Austritt darf sich bei laufender Pumpe erwärmen. Für feste Zielwerte muss der Speicher die konfigurierte Austrittsgrenze erreichen. Optional kann das individuelle Profil den WW-Sollwert mit einstellbarer Toleranz verwenden. Beispiel: 52 °C Soll und 5,5 K Toleranz erlauben den Anlauf ab 46,5 °C am Speicher. Der Rücklauf beendet den Lauf nach Erreichen des Ziels, acht Sekunden Haltezeit und Mindestlaufzeit. Die Zeitgrenze beendet auch erfolglose Läufe.

Grundläufe starten bei Unterschreitung des Rücklaufziels um die eingestellte Hysterese. Für reaktive Starts dienen gemessene Entnahmen oder übereinstimmende thermische Hinweise. Vorhersagen berücksichtigen wiederkehrende Nutzungszeiten und verfügbare Laufzeitmessungen. Vergleichbare Läufe begrenzen auch die Dauer neuer Komfortläufe. Ohne auswertbaren Lauf ist frühestens nach 24 Stunden ein weiterer gezielter Kalibrierversuch möglich. Reguläre Läufe verbessern die Modelle fortlaufend.

Die Diagnose speichert pro abgeschlossenem Lauf die Zeiten bis zum ersten Anstieg um 1 K an Austritt und Rücklauf, bis zum Rücklaufziel, die Schaltdauer nach Rückmeldung und den größten Rücklaufanstieg. Die 63-%-Zeit beschreibt das gemeinsame Ansprechverhalten von Rohrstrecke und Fühler. Die reine Fühlerzeitkonstante lässt sich im eingebauten Zustand aus diesen Signalen allein nicht bestimmen. Bei geeigneten Stillstandsphasen werden Temperaturverluste nach 5, 15, 30 und 60 Minuten erfasst. Ohne Durchflussmesser bleiben unerkannte Entnahmen eine Fehlerquelle. Fehlende Messpunkte bleiben offen.

## Hygiene und Ausfälle

Im eigenständigen DVGW-Profil fordert Automatik **durchgehenden Pumpenbetrieb** an. Sie überwacht die Temperaturen am Austritt und Rücklauf mit mindestens 60/55 °C. Grenzwertverletzungen werden angezeigt. Eine zu niedrige Speichertemperatur kann die Pumpe allein nicht beheben. Für Kalibrierung oder Komfort werden keine gezielten Unterbrechungen erzeugt. Beim Erreichen des Rücklaufziels wird die Anlaufmessung bereits während des Dauerbetriebs gespeichert. Eine Abkühlkurve ist nur nach einer tatsächlichen Unterbrechung messbar. Die Fühler am Speicher und Sammelrücklauf können die Temperaturen in den einzelnen Strängen nicht belegen. Die Einordnung der konkreten Anlage muss vor Ort erfolgen. [DVGW – Heizungsraum](https://www.dvgw.de/themen/wasser/verbraucherinformationen/trinkwasser-installation/heizungsraum)

| Ereignis | Verhalten |
|---|---|
| Optionaler Messwert fehlt | Die zugehörige Auswertung entfällt. Beim Sollwert kann ein fester Ersatzwert hinterlegt werden. Ein konfiguriertes Freigabesignal der Warmwasserbereitung muss für Komfortstarts gültig sein. |
| Pflichtfühler ungültig oder veraltet | Temperaturgeführte Läufe werden gesperrt bzw. beendet. Im hygienischen Dauerbetrieb bleibt die Pumpe angefordert und die Überwachung meldet die Abweichung. |
| Pumpe oder Schalter unerreichbar | Fehlende Rückmeldung oder Schaltfehler werden angezeigt. Begrenzte Schaltläufe fordern bei Abbruch Aus an. Nach Schaltsperre Hardware prüfen und Integration neu laden. Im Dauerbetrieb wird eine fehlgeschlagene Einschaltung mit Abstand erneut angefordert. |
| Lernwerte fehlerhaft | Ungültige Modellsätze werden neu aufgebaut. Die Grundregelung arbeitet mit Messwerten und eingestellten Grenzen weiter. |
| HA-Neustart | Modus und Lernwerte werden geladen. Im eigenständigen Automatikbetrieb wird der Schalter abgeglichen. Eine unterbrochene Komfortanforderung beginnt bei Bedarf neu. Im Dauerbetrieb bleibt eine bereits eingeschaltete Pumpe an. |
| HA vollständig ausgefallen | Software kann weder schalten noch alarmieren. Der Sensor **Betrieb bei HA-Ausfall** zeigt die Einschränkung vorab an. |

Im Repository ist kein konkreter Pumpenaktor mit geprüftem Verhalten bei Verbindungsverlust und Netzwiederkehr hinterlegt. Für erforderlichen Dauerbetrieb kommen beispielsweise ein geeigneter autonomer Pumpenregler oder eine fachgerecht ausgelegte Vorrangschaltung infrage. Ein vom HA unabhängiger Zeitplan eignet sich nur, wenn er das geforderte Betriebsprofil tatsächlich einhält. Eine zeitgesteuerte Abschaltung allein stellt keine Grundzirkulation sicher. Vor Ort prüfen: HA anhalten, Netzwerkverbindung trennen, Spannungsversorgung wiederherstellen und den tatsächlichen Pumpenlauf separat kontrollieren. Bei Stromausfall benötigt auch eine lokale Regelung eine verfügbare Energieversorgung.

## Dashboard

Lade die Diagnose des Integrationseintrags und das Repository als ZIP herunter. Führe im entpackten Ordner diesen Befehl aus.

```bash
python dashboards/build_dashboard.py pfad-zur-diagnose.json
```

Kopiere `warmwasser-dashboard.yaml` in den Raw-Editor eines Dashboards mit Mushroom Cards. Mit `--apexcharts` kommen Verlaufsdiagramme hinzu. Das berechnete Rücklaufziel steht in einem eigenen Temperatursensor. Der Hinweistext ändert sich bei Schwankungen am Fühler nicht. Die Wochenübersicht steht separat in `warmwasser-nutzungsprofil.html`.
