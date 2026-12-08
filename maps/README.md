# Cully industrial maps

Self-contained Leaflet pages for the CullySmells "The Data" page. Each file
carries its own data (GeoJSON exported from the project geodatabase,
reprojected to WGS84), so there is nothing else to load.

| Page | What it shows |
|---|---|
| `neighbors.html` | Meet your industrial neighbors: DEQ-permitted facilities in and around Cully, by permit type (Basic, General incl. General Attachment, Standard, Title V) |
| `buffers-basic.html`, `buffers-general.html`, `buffers-standard.html` | 1,500 / 2,500 / 5,000 ft rings around each facility of that permit type |
| `concern.html` | Neighbors of Concern (facilities we are advocating for stricter permits): Porter W. Yett, Myers Container, Rolling Coal Diesel, Industrial Tire Service, with rings |

| `wind.html` | (Not) Gone with the Wind: seasonal downwind wedges from facilities within a mile of Cully, with the PDX wind rose; plays through the seasons |

Basemap: OpenStreetMap (shown in grayscale). Facility data: Oregon DEQ air permit records.
