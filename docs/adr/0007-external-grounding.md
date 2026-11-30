# ADR-0007: Erdung gegen die Außenwelt statt innerer Stimmigkeit

Status: vorgeschlagen

## Kontext
Auch ein geschlossenes, falsches Weltbild ist in sich stimmig. Ein System, das
neue Aussagen nur gegen eigene Aussagen prüft, kann sich in eine Echokammer
lernen, wie Menschen in Verschwörungstheorien.

## Entscheidung
- Eine Aussage zählt nur so viel, wie sie auf Beobachtungen (L0) zurückführbar
  ist. Aussagen, die nur auf anderen Aussagen ohne L0-Wurzel beruhen, werden
  als `ungrounded` markiert (Gärtner).
- Unabhängigkeit wird gezählt: Belege mit derselben `lineage_key` zählen als
  einer. Eine Aussage aus zehn Zitaten derselben Studie hat einen Beleg.
- Wo Belege dünn oder widersprüchlich sind, schlägt das System vor, welche
  neue Beobachtung die Frage entscheidet (`evidence_needed`). Mit
  automatisierten Laboren schließt sich hier der Kreis.

## Folgen
+ Das System lernt an der Wirklichkeit, nicht an sich selbst.
− Wo es keine Beobachtungen gibt (Recht, Ethik, Geschichte), trägt das
  Modell nur als Quellenspeicher, nicht als Wahrheitsquelle.
