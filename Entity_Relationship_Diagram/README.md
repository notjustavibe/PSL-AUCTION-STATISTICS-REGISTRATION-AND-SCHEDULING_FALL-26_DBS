# PSL 2027 Entity-Relationship Diagram

The diagram is available in several formats. Choose the one that suits what you need:

| Format | Best for | Open it |
|---|---|---|
| PDF | Quick viewing, sharing, or printing | [Open the ERD PDF](./PSL-2027-ERD-CROWFOOT-NOTATION.drawio.pdf) |
| HTML | Viewing the interactive diagram in a browser | [Open the HTML version](./PSL-2027-ERD-CROWFOOT-NOTATION.drawio.html). If GitHub does not display it, download the file and open it in a browser. |
| SVG | A scalable image for documents or slides | [View the SVG](./PSL-2027-ERD-CROWFOOT-NOTATION.drawio.svg) |
| Draw.io | Editing the diagram | [Get the editable source](./PSL-2027-ERD-CROWFOOT-NOTATION.drawio), then open it in [diagrams.net](https://app.diagrams.net/). Choose **Open Existing Diagram** or **Device** and select the downloaded file. |

## Reading the notation

The ERD uses Crow's Foot notation:

- A circle means a relationship is optional (zero).
- A short bar means one.
- A crow's foot means many.

For example, a bar at one end and a crow's foot at the other represents a one-to-many relationship. A junction table is used when records in two tables can relate to many records on both sides.

## Which file should I use?

For most readers, the [PDF](./PSL-2027-ERD-CROWFOOT-NOTATION.drawio.pdf) is the simplest option. Use the [Draw.io source](./PSL-2027-ERD-CROWFOOT-NOTATION.drawio) if you want to inspect or edit the diagram. The [SVG](./PSL-2027-ERD-CROWFOOT-NOTATION.drawio.svg) is useful when you need a sharp image that can be resized.

The ERD illustrates the database relationships; for the full definitions of tables, views, indexes, and triggers, see the project's [`schema.sql`](../schema.sql).