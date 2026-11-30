# ADR-0004: Abonnements über Ontologie, Gärtner und Stichproben

Status: vorgeschlagen

## Kontext
Korrekturen bestehender Daten laufen über vorhandene Kanten. Neue Daten haben
noch keine Kante. Beim Wetter ist das trivial (Gitterzelle), beim Wissen nicht:
Eine Beobachtung kann mehrere Fachgebiete berühren.

## Entscheidung
Drei Mechanismen mit abnehmender Präzision:
1. **Abonnements:** Ableiter abonnieren Begriffe der Ontologie
   (inkl. Unterbegriffe). Beobachtungen und Aussagen werden beim Schreiben
   verschlagwortet. Der Router stellt zu wie PubSub-Topics.
2. **Gärtner:** sucht per Ähnlichkeit nach Aussagen, die betroffen sein
   könnten, aber kein passendes Abonnement haben. Treffer → Prüfeintrag,
   bestätigte Treffer → neue Kante bzw. neues Abonnement. Der Graph wird
   mit der Zeit dichter.
3. **Stichproben:** zufällige Aussagen komplett neu ableiten. Abweichung =
   Alarm, dass eine Kante fehlt.

## Folgen
− Die Ontologie ist eine inhaltliche Festlegung und muss gepflegt werden.
  Sie ist der kritischste Teil des Systems (siehe open-questions.md).
