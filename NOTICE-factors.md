Hinweise zu den mitgelieferten Emissionsfaktoren
================================================

Diese Datei gehört zu `co2platform/factors/seed/factors.csv`. Die Spalte `licence` jeder Zeile trägt den Kurzvermerk (Quelle, Eigner, Lizenz, Abrufdatum) und verweist auf diese Datei. Hier steht der volle Wortlaut je Quelle. Abrufdatum aller Fundstellen: 2026-12-21. Dies ist keine Rechtsberatung, sondern eine Lesung der veröffentlichten Nutzungsangaben (Projektnotiz R07).

Die Werte werden unverändert übernommen. Das Projekt rechnet nur die Einheit um (zum Beispiel kg je t in kg je kg, `normalize_factor`); die Originalwerte und Originaleinheiten stehen in den Spalten `original_value` und `original_unit`.

ProBas, Umweltbundesamt
-----------------------

Faktoren: F-STEEL-DE (Metall\Stahl-Blech-DE-2020), F-ALU-DE (Metall\Aluminium-DE-2020), F-CU-DE (Metall\Kupfer-DE-primär-2020), jeweils Revision 2020-09-15; die UUID steht in `source_dataset_id`.

Vermerk: Quelle: ProBas, Umweltbundesamt, Datensatz <Name>, UUID <UUID>, Datensatzversion <Version>, Bezugsjahr <Jahr>, Eigner <Eigner laut Datensatz>, https://probas.umweltbundesamt.de, Abruf 2026-12-21. Nutzung gemäß ProBas-Nutzungsbedingungen, Wert unverändert in Originaleinheit.

Bedingungen (Nutzungsbedingungen ProBas, https://data.probas.umweltbundesamt.de/static/Nutzungsbedingungen_ProBas.pdf): Herunterladen und Nutzung der frei zugänglichen Inhalte sind erlaubt, wenn auf ProBas als Quelle hingewiesen wird und die Inhalte weder verändert noch verfälscht noch missbräuchlich genutzt werden. Bei Daten Dritter liegen die Rechte bei den im Datensatz genannten Verfassern. Die Wortmarke und das Logo „ProBas" dürfen nur mit schriftlicher Zustimmung verwendet werden. Die Datensatzseiten nennen „License type: Free of charge for all users and uses".

Offen: Eigner und Datensatzversion der drei Datensätze sind in den Recherchenotizen (R03) nicht festgehalten und stehen deshalb nicht in der Datei; die Quellenliste der drei Datensätze ist nicht gelesen. Ob sie ecoinvent als Quelle nennen, ist damit nicht belegt (bei Elektrostahl und Konverterstahl nennt ProBas ecoinvent 2.0; diese beiden Datensätze liegen nicht im Repo). Vor einer Veröffentlichung des Repos Eigner, Datensatzversion und Quellenliste je Datensatz auf der Datensatzseite lesen und hier und in `source_version` nachtragen.

DESNZ/DEFRA, UK Government GHG Conversion Factors for Company Reporting
-----------------------------------------------------------------------

Faktoren: F-PP-GB (Kunststoff PP, Kennung 19_505_5144_15_1) und F-DIESEL-GB (Diesel, durchschnittliche Biokraftstoff-Beimischung) aus der Ausgabe 2026 (Flat File, korrigierte Fassung).

Vermerk: Quelle: DESNZ/DEFRA, UK Government GHG Conversion Factors for Company Reporting 2026, Blatt <Blatt>, ID <flat-file-ID>, Abruf 2026-12-21. Contains public sector information licensed under the Open Government Licence v3.0. © Crown copyright. https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/

Lizenz: „All content is available under the Open Government Licence v3.0, except where otherwise stated." Der Lizenztext verlangt, die Quelle der Information anzugeben (Open Government Licence v3.0, https://spdx.org/licenses/OGL-UK-3.0.html). Ausgenommen sind personenbezogene Daten, Logos und Wappen, Rechte Dritter und andere Schutzrechte; die Lizenz begründet keine Empfehlung durch den Herausgeber. Fundstelle: https://www.gov.uk/government/publications/greenhouse-gas-reporting-conversion-factors-2026

Umweltbundesamt, Emissionsfaktoren zur Treibhausgasbilanzierung
---------------------------------------------------------------

Faktoren: F-EL-DE, F-UP-EL-DE, F-GAS-DE, F-OIL-DE aus der Liste Version 2.1 (28.02.2026).

Vermerk: Quelle: Umweltbundesamt, Emissionsfaktoren zur Treibhausgasbilanzierung, Liste Version 2.1 (28.02.2026), Blatt <Blatt>, ID <ID>, Abruf 2026-12-21. Lizenzangabe der Quelle: „Nutzungslizenz CC01.0". Bei Umrechnung zusätzlich: Wert vom Projekt umgerechnet.

Lizenz: „Die (Emissions-)Daten in der bereitgestellten Liste stehen unter einer Nutzungslizenz CC01.0." Die Liste kann kostenfrei und zur freien Nutzung heruntergeladen werden. Nach den allgemeinen Hinweisen des Umweltbundesamtes ist bei der Nutzung sicherzustellen, dass das Umweltbundesamt im Quellenvermerk enthalten ist. Fundstelle: https://www.umweltbundesamt.de/themen/wirtschaft-konsum/wirtschaft-umwelt/umwelt-energiemanagement/emissionsfaktoren-zur-treibhausgasbilanzierung-von

Offen: „CC01.0" ist keine Standardkennung (vermutlich CC0 1.0 gemeint, nicht belegt). Vor einer Veröffentlichung des Repos die Kennung beim Umweltbundesamt bestätigen lassen; bis dahin bleibt das Repo privat.
