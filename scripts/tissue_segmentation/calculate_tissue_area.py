#!/usr/bin/env python3
"""Summarize TRIDENT tissue contours and physical areas for SVS slides."""

from __future__ import annotations

import argparse
import json
import logging
import math
import statistics
import sys
from pathlib import Path
from typing import Any

import openslide
import pandas as pd
from shapely.geometry import shape

LOGGER = logging.getLogger("tissue_segmentation.area")
SLIDE_COLUMNS = [
    "svs_file",
    "total_tissue_area_px2",
    "total_tissue_area_um2",
    "tissue_biopsy_count",
    "tissue_areas_um2_by_biopsy",
]
MPP_X_KEY = openslide.PROPERTY_NAME_MPP_X
MPP_Y_KEY = openslide.PROPERTY_NAME_MPP_Y


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Calculate per-slide tissue area from TRIDENT contours_geojson. "
            "Small contour outliers are filtered using the pooled log-area distribution."
        )
    )
    parser.add_argument("wsi_dir", type=Path, help="Directory containing SVS slides; searched recursively.")
    parser.add_argument("job_dir", type=Path, help="TRIDENT job directory containing contours_geojson/.")
    parser.add_argument(
        "--output",
        type=Path,
        help="Output workbook (default: <job_dir>/tissue_area_summary.xlsx).",
    )
    parser.add_argument(
        "--mpp",
        type=float,
        help="Fallback microns-per-pixel for slides without MPP metadata (applies to X and Y).",
    )
    parser.add_argument(
        "--min-contour-area-px2",
        type=float,
        help=(
            "Optional fixed minimum contour area in level-zero pixels squared. "
            "If omitted, the lower Tukey fence of log10(contour area) is used."
        ),
    )
    parser.add_argument("--overwrite", action="store_true", help="Replace the output workbook if it already exists.")
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO")
    args = parser.parse_args()
    if args.mpp is not None and (not math.isfinite(args.mpp) or args.mpp <= 0):
        parser.error("--mpp must be a finite positive number")
    if args.min_contour_area_px2 is not None and (
        not math.isfinite(args.min_contour_area_px2) or args.min_contour_area_px2 < 0
    ):
        parser.error("--min-contour-area-px2 must be a finite non-negative number")
    return args


def read_geojson_areas(path: Path) -> list[float]:
    """Return positive polygon areas; GeoJSON coordinates are level-zero pixels in TRIDENT."""
    with path.open("r", encoding="utf-8") as source:
        document = json.load(source)

    features = document.get("features", [])
    areas: list[float] = []
    for feature_index, feature in enumerate(features):
        geometry_data = feature.get("geometry")
        if not geometry_data:
            LOGGER.debug("Skipping feature without geometry in %s at index %d", path.name, feature_index)
            continue
        try:
            geometry = shape(geometry_data)
        except (TypeError, ValueError) as exc:
            LOGGER.warning("Skipping invalid geometry in %s at feature %d: %s", path.name, feature_index, exc)
            continue
        if geometry.is_empty or not geometry.is_valid:
            LOGGER.debug("Skipping empty or invalid geometry in %s at feature %d", path.name, feature_index)
            continue
        area = float(geometry.area)
        if math.isfinite(area) and area > 0:
            areas.append(area)
    return areas


def read_slide_mpp(slide_path: Path, fallback_mpp: float | None) -> tuple[float | None, float | None]:
    """Read MPP from OpenSlide metadata, using the explicit fallback if supplied."""
    try:
        slide = openslide.OpenSlide(str(slide_path))
    except openslide.OpenSlideError as exc:
        LOGGER.warning("Could not read WSI metadata for %s: %s", slide_path.name, exc)
        return fallback_mpp, fallback_mpp

    try:
        properties = slide.properties
        mpp_x = _positive_float(properties.get(MPP_X_KEY))
        mpp_y = _positive_float(properties.get(MPP_Y_KEY))
        if mpp_x is None:
            mpp_x = fallback_mpp
        if mpp_y is None:
            mpp_y = mpp_x if mpp_x is not None else fallback_mpp
        return mpp_x, mpp_y
    finally:
        slide.close()


def _positive_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) and result > 0 else None


def calculate_area_threshold(areas: list[float], explicit_minimum: float | None) -> float:
    """Find a cohort-wide lower outlier fence in log10 area, or use an explicit floor."""
    if explicit_minimum is not None:
        return explicit_minimum
    if len(areas) < 4:
        return 0.0

    log_areas = sorted(math.log10(area) for area in areas if area > 0)
    if len(log_areas) < 4:
        return 0.0
    q1, _, q3 = statistics.quantiles(log_areas, n=4, method="inclusive")
    lower_fence = q1 - 1.5 * (q3 - q1)
    return 10**lower_fence if lower_fence > -300 else 0.0


def find_geojsons(geojson_dir: Path) -> dict[str, Path]:
    """Index contour files by slide stem and reject ambiguous duplicate names."""
    by_stem: dict[str, Path] = {}
    for path in sorted(geojson_dir.glob("*.geojson")):
        stem = path.stem.casefold()
        if stem in by_stem:
            raise ValueError(
                f"Multiple GeoJSON files share the slide stem {path.stem!r}: "
                f"{by_stem[stem]} and {path}"
            )
        by_stem[stem] = path
    return by_stem


def build_rows(
    slides: list[Path],
    areas_by_stem: dict[str, list[float]],
    threshold_px2: float,
    fallback_mpp: float | None,
) -> tuple[list[dict[str, Any]], int, int]:
    rows: list[dict[str, Any]] = []
    total_contours = removed_contours = 0
    for slide_path in slides:
        all_areas = areas_by_stem.get(slide_path.stem.casefold(), [])
        kept_areas = [area for area in all_areas if area >= threshold_px2]
        total_contours += len(all_areas)
        removed_contours += len(all_areas) - len(kept_areas)

        mpp_x, mpp_y = read_slide_mpp(slide_path, fallback_mpp)
        if mpp_x is not None and mpp_y is not None:
            areas_um2 = [area * mpp_x * mpp_y for area in kept_areas]
            total_um2: float | None = sum(areas_um2)
            area_list = json.dumps([round(area, 3) for area in areas_um2], separators=(",", ":"))
        else:
            LOGGER.warning(
                "MPP unavailable for %s; physical-area cells will be blank. Pass --mpp to supply a fallback.",
                slide_path.name,
            )
            total_um2 = None
            area_list = ""

        rows.append(
            {
                "svs_file": slide_path.name,
                "total_tissue_area_px2": round(sum(kept_areas), 3),
                "total_tissue_area_um2": round(total_um2, 3) if total_um2 is not None else None,
                "tissue_biopsy_count": len(kept_areas),
                "tissue_areas_um2_by_biopsy": area_list,
            }
        )
    return rows, total_contours, removed_contours


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=getattr(logging, args.log_level), format="%(levelname)s: %(message)s")

    wsi_dir = args.wsi_dir.expanduser().resolve()
    geojson_dir = (args.job_dir.expanduser().resolve() / "contours_geojson")
    output_path = args.output.expanduser().resolve() if args.output else args.job_dir.expanduser().resolve() / "tissue_area_summary.xlsx"

    if not wsi_dir.is_dir():
        LOGGER.error("WSI directory does not exist or is not a directory: %s", wsi_dir)
        return 2
    if not geojson_dir.is_dir():
        LOGGER.error("TRIDENT contour directory not found: %s (run segmentation first)", geojson_dir)
        return 2

    slides = sorted((path for path in wsi_dir.rglob("*") if path.is_file() and path.suffix.casefold() == ".svs"), key=lambda p: str(p).casefold())
    if not slides:
        LOGGER.error("No .svs files found under %s", wsi_dir)
        return 2

    try:
        geojson_by_stem = find_geojsons(geojson_dir)
        slide_stems = [slide.stem.casefold() for slide in slides]
        if len(slide_stems) != len(set(slide_stems)):
            raise ValueError("WSI directory contains multiple .svs files with the same filename stem")
        areas_by_stem = {
            stem: read_geojson_areas(geojson_by_stem[stem])
            for stem in slide_stems
            if stem in geojson_by_stem
        }
        pooled_areas = [area for areas in areas_by_stem.values() for area in areas]
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        LOGGER.error("Could not read contour GeoJSON: %s", exc)
        return 2

    threshold_px2 = calculate_area_threshold(pooled_areas, args.min_contour_area_px2)
    if output_path.exists() and not args.overwrite:
        LOGGER.error("Output already exists: %s (pass --overwrite to replace it)", output_path)
        return 2

    try:
        rows, contour_count, removed_count = build_rows(
            slides, areas_by_stem, threshold_px2, args.mpp
        )
        summary = pd.DataFrame(rows, columns=SLIDE_COLUMNS)
        filter_summary = pd.DataFrame(
            [
                {"metric": "filter_method", "value": "explicit minimum" if args.min_contour_area_px2 is not None else "log10 area lower Tukey fence (Q1 - 1.5 × IQR)"},
                {"metric": "minimum_contour_area_px2", "value": threshold_px2},
                {"metric": "contours_before_filter", "value": contour_count},
                {"metric": "contours_removed_as_small_outliers", "value": removed_count},
                {"metric": "slides_found", "value": len(slides)},
                {"metric": "slides_with_geojson", "value": sum(path.stem.casefold() in geojson_by_stem for path in slides)},
            ]
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            summary.to_excel(writer, sheet_name="slide_summary", index=False)
            filter_summary.to_excel(writer, sheet_name="filtering", index=False)
    except (OSError, ValueError, ImportError) as exc:
        LOGGER.error("Could not create workbook: %s", exc)
        return 2

    LOGGER.info("Wrote %d slide rows to %s", len(rows), output_path)
    LOGGER.info("Small-contour threshold: %.3f px^2; removed %d of %d contours", threshold_px2, removed_count, contour_count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
