#!/usr/bin/env python3
"""Render README figures from the committed district results (outputs/challenge4).

Usage: python3 scripts/make_readme_figures.py
Needs: matplotlib, numpy, Pillow. Writes PNGs to docs/media/.
These are renderings of the result files, not screenshots of the web app.
"""
import json
import math
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from PIL import Image  # noqa: E402
from scipy import ndimage  # noqa: E402

Image.MAX_IMAGE_PIXELS = None

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "media"
BG = "#14161c"
PANEL = "#1b1e26"
TEXT = "#e8eaed"
MUTED = "#9aa0aa"
COLORS = {"fire": "#ff6b6b", "logging": "#ffb020", "degradation": "#4dabf7"}
LABELS = {"fire": "Fire", "logging": "Logging", "degradation": "Degradation"}
R = 6378137.0


def merc(lon, lat):
    x = math.radians(lon) * R
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R
    return x, y


def load(district):
    base = ROOT / "outputs" / "challenge4" / district
    gj = json.loads((base / f"loss_{district}.geojson").read_text())
    res = json.loads((base / "result.json").read_text())
    return base, gj["features"], res


def ring_merc(coords):
    return [merc(lon, lat) for lon, lat in coords]


def style_axes(ax):
    ax.set_facecolor(BG)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])



def fill_backdrop(arr, close_px=14, blur_px=6, color_sigma=12):
    """Make the forest-mask backdrop continuous: close the holes (fields, built-up land) and
    fill their colour from neighbouring pixels, then soften the outline. Cosmetic only."""
    a = arr[..., 3] > 0.05
    st = ndimage.generate_binary_structure(2, 2)
    closed = ndimage.binary_closing(np.pad(a, close_px * 2), structure=st, iterations=close_px)
    closed = ndimage.binary_fill_holes(closed)[close_px * 2:-close_px * 2, close_px * 2:-close_px * 2]
    w = a.astype(float)
    out = np.zeros_like(arr)
    for c in range(3):
        num = ndimage.gaussian_filter(arr[..., c] * w, color_sigma)
        den = ndimage.gaussian_filter(w, color_sigma)
        smooth = num / np.maximum(den, 1e-6)
        out[..., c] = np.where(a, arr[..., c], smooth * 0.45)
    out[..., 3] = ndimage.gaussian_filter(closed.astype(float), blur_px)
    return out

def map_figure(district, title, out_name, halo_size, close_px=14, color_sigma=12):
    base, feats, res = load(district)
    (lat0, lon0), (lat1, lon1) = res["layers"]["bounds"]
    x0, y0 = merc(lon0, lat0)
    x1, y1 = merc(lon1, lat1)

    img = Image.open(base / "layers" / "rgb_2025.png").convert("RGBA")
    img.thumbnail((1500, 1500))
    arr = np.asarray(img).astype(float) / 255.0
    arr[..., :3] = np.clip(arr[..., :3] * 1.25, 0, 1)
    arr = fill_backdrop(arr, close_px=close_px, color_sigma=color_sigma)

    fig, ax = plt.subplots(figsize=(8, 6.2), dpi=150)
    fig.patch.set_facecolor(BG)
    style_axes(ax)
    ax.imshow(arr, extent=(x0, x1, y0, y1), origin="upper", interpolation="bilinear", zorder=1)

    total = defaultdict(float)
    for cause in ("degradation", "logging", "fire"):
        polys, cx, cy = [], [], []
        for f in feats:
            p = f["properties"]
            if p["presumed_cause"] != cause:
                continue
            total[cause] += p["area_ha"]
            geom = f["geometry"]
            rings = [geom["coordinates"][0]] if geom["type"] == "Polygon" else [
                poly[0] for poly in geom["coordinates"]
            ]
            for ring in rings:
                pts = ring_merc(ring)
                polys.append(pts)
                arr_pts = np.array(pts)
                cx.append(arr_pts[:, 0].mean())
                cy.append(arr_pts[:, 1].mean())
        ax.add_collection(PolyCollection(polys, facecolors=COLORS[cause], edgecolors=COLORS[cause],
                                         linewidths=1.2, zorder=3))
        ax.scatter(cx, cy, s=halo_size, facecolors="none", edgecolors=COLORS[cause],
                   linewidths=0.9, alpha=0.85, zorder=4)

    # crop the view to where the forest-mask image has pixels, plus a margin
    ys, xs = np.where(arr[..., 3] > 0.05)
    h, w = arr.shape[:2]
    bx0 = x0 + xs.min() / w * (x1 - x0)
    bx1 = x0 + xs.max() / w * (x1 - x0)
    by1 = y1 - ys.min() / h * (y1 - y0)
    by0 = y1 - ys.max() / h * (y1 - y0)
    mx, my = (bx1 - bx0) * 0.05, (by1 - by0) * 0.05
    ax.set_xlim(bx0 - mx, bx1 + mx)
    ax.set_ylim(by0 - my, by1 + my)
    ax.set_aspect("equal")

    n = len(feats)
    ha = sum(total.values())
    fig.text(0.04, 0.955, title, color=TEXT, fontsize=15, fontweight="bold", va="top")
    fig.text(0.04, 0.905, f"{ha:.2f} ha of loss in {n} polygons, 2018-2025 (rule-based causes)",
             color=MUTED, fontsize=10, va="top")
    handles = [Line2D([0], [0], marker="o", color="none", markerfacecolor=COLORS[c],
                      markeredgecolor=COLORS[c], markersize=8,
                      label=f"{LABELS[c]}  {total[c]:.1f} ha") for c in ("fire", "logging", "degradation")]
    leg = ax.legend(handles=handles, loc="lower left", frameon=True, facecolor=PANEL,
                    edgecolor="#2c303b", labelcolor=TEXT, fontsize=9)
    leg.get_frame().set_alpha(0.92)
    fig.text(0.96, 0.02, "Sentinel-2 L2A summer composite 2025; gaps in the forest mask are filled for display",
             color=MUTED, fontsize=7.5, ha="right")
    fig.subplots_adjust(left=0.02, right=0.98, bottom=0.04, top=0.86)
    fig.savefig(OUT / out_name, facecolor=BG)
    plt.close(fig)
    return total


def year_figure(out_name):
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), dpi=150, gridspec_kw={"wspace": 0.28})
    fig.patch.set_facecolor(BG)
    for ax, (district, name) in zip(axes, (("zaamin", "Zaamin"), ("bostanlyk", "Bostanlyk"))):
        _, feats, _ = load(district)
        agg = defaultdict(lambda: defaultdict(float))
        for f in feats:
            p = f["properties"]
            key = p["year"] if p["year"] is not None else "undated"
            agg[key][p["presumed_cause"]] += p["area_ha"]
        keys = sorted([k for k in agg if k != "undated"]) + (["undated"] if "undated" in agg else [])
        ax.set_facecolor(PANEL)
        bottom = np.zeros(len(keys))
        for cause in ("fire", "logging", "degradation"):
            vals = np.array([agg[k].get(cause, 0.0) for k in keys])
            ax.bar([str(k) for k in keys], vals, bottom=bottom, color=COLORS[cause],
                   label=LABELS[cause], width=0.7)
            bottom += vals
        ax.set_ylim(0, bottom.max() * 1.15)
        ax.set_title(f"{name}: loss by year (ha)", color=TEXT, fontsize=11, loc="left", pad=10)
        ax.tick_params(colors=MUTED, labelsize=8)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        for s in ("left", "bottom"):
            ax.spines[s].set_color("#2c303b")
        ax.yaxis.grid(True, color="#2c303b", linewidth=0.6)
        ax.set_axisbelow(True)
    axes[0].legend(frameon=False, labelcolor=TEXT, fontsize=8, loc="upper left")
    fig.text(0.5, 0.01, "Year = after-year of the first July-August pair with loss; undated = found only in the 2018→2025 pair.",
             color=MUTED, fontsize=7.5, ha="center")
    fig.subplots_adjust(left=0.06, right=0.98, bottom=0.14, top=0.88)
    fig.savefig(OUT / out_name, facecolor=BG)
    plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    print("bostanlyk", map_figure("bostanlyk", "Bostanlyk", "map-bostanlyk.png", 70))
    print("zaamin", map_figure("zaamin", "Zaamin", "map-zaamin.png", 160, close_px=38, color_sigma=30))
    year_figure("loss-by-year.png")
    print("written to", OUT)
