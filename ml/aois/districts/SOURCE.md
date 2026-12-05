# District boundaries (Challenge 4)

| Item | Value |
|---|---|
| Source | geoBoundaries, gbOpen, Uzbekistan ADM2 (`UZB-ADM2-79887680`), https://www.geoboundaries.org/api/current/gbOpen/UZB/ADM2/ |
| Upstream source | OCHA ROCCA (https://data.humdata.org/dataset/ubbekistan-update) |
| Licence | Creative Commons Attribution 3.0 Intergovernmental Organisations (CC BY 3.0 IGO) |
| Year represented | 2020 |
| geoBoundaries build date | Nov 02, 2026 |
| Downloaded | 2026-12-05 by `python ml/tools/fetch_districts.py` |
| CRS | EPSG:4326 (as published) |

| File | shapeName | shapeID | Area, km2 (geodesic) | Check point inside |
|---|---|---|---|---|
| `zaamin.geojson` | Zaаmin | 79887680B19323950575966 | 2627 | uz_test_zaamin AOI (Zaamin National Park area) |
| `bostanlyk.geojson` | Bostanlik | 79887680B98166747305726 | 5221 | Charvak reservoir shore |

Names: the brief's "Zaamin" is geoBoundaries' `Zaаmin` (Zomin; its third letter is the Cyrillic а, U+0430, in the published file), "Bostanlyk" is `Bostanlik`
(Bo'stonliq). Attribution required by the licence: "geoBoundaries (Runfola et al. 2020,
PLoS ONE 15(4): e0231866), data from OCHA ROCCA". Administrative
boundaries are for analysis only and imply no position on any border.
