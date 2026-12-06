# Orbital scene textures

All runtime textures are local WebP assets, imported by Vite (including the standalone build). No external texture service is contacted by the application.

## Sources and attribution

- **Earth model, `earth.glb`** (supplied by the project owner as `timeworx-world-4045.glb`, 4.8 MB): UV sphere, 8 737 vertices, radius 10 before scene scaling, one 8192 × 4096 equirectangular albedo (full-globe, longitude 0° at the centre, north up; visually a NASA Blue Marble-type composite). `scripts/optimize-earth-glb.py` resamples the embedded JPEG to 4096 × 2048 (1.35 MB total); geometry and material are unchanged. **Licence/origin of the model and texture are not verified** — see `docs/frontend-backend-handoff.md`, section 7.
- **Cloud optical thickness, 4096 × 2048**: NOAA Climate Prediction Center, via NASA SVS, frame 01000 (2 June 2014, 00:00 GMT). A historical visualization texture, not live weather. The original contains no polar coverage beyond approximately ±60°; those caps remain clear.
  - https://svs.gsfc.nasa.gov/vis/a000000/a004400/a004439/frames/4096x2048_1x1_30p/clouds_cpc/flat_cpc_clouds_4096x2048.01000.tif
- **Topography, 4096 × 2048**: NASA Earth Observatory Blue Marble / GEBCO, source 5400 × 2700, elevation range 0–6400 m. Physical displacement uses `Earth radius × 6.4 / 6371`; no exaggerated mountain silhouette.
  - https://science.nasa.gov/earth/earth-observatory/blue-marble-next-generation/topography-bathymetry-maps/
  - https://assets.science.nasa.gov/content/dam/science/esd/eo/images/bmng/topography/gebco_08_rev_elev_5400x2700.jpg
- **Spacecraft material maps, 4096 × 4096**: original deterministic procedural assets authored for this project. Folded MLI height/roughness and photovoltaic cell albedo. The foil maps represent subtle creasing/wear; lighting is evaluated at runtime rather than painted into the maps.

Run `python3 scripts/prepare-orbit-textures.py SOURCE_DIR` with Pillow and the downloaded files named `clouds.tif`, `height.jpg` to reproduce the cloud and topography assets (its Earth-albedo output is no longer used).

## Rendering and scale

Color maps use sRGB; height, roughness and cloud density use linear data. In the GLB, longitude 0° is on +X and 90°E on −Z; `Earth.tsx` rotates the baked geometry by −90° about Y so that longitude 0° is on +Z and east is +X, matching `llToVec`, the regional map and beacon coordinates. Packed surface textures store height in R and roughness in G (Earth land mask in B), eliminating duplicate GPU allocations. Textures use mipmaps and capped anisotropy. The Earth albedo is 4K (resampled to 2K in lite mode); clouds and topography are 2K and 1K spacecraft material maps. Lite mode resamples the albedo to 2K, lowers cloud integration samples, pixel ratio and disables spacecraft shadow casting / postprocessing.

Cloud depth is approximated by six density samples through a thin spherical layer (three in lite mode), with density-based self-shadowing and projected ground shadows. This is a realtime approximation, not a full meteorological volume. The atmospheric halo integrates eight optical-depth samples. The spacecraft is an illustrative Earth-observation bus, not a replica of a named flight vehicle. Its components have consistent proportions, but its display size relative to Earth is intentionally enlarged to keep the interactive satellite visible.
