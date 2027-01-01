"""Wallpaper color extraction for the built-in palette fallback."""

from __future__ import annotations

import math
import random
from typing import Any

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib  # noqa: E402

from . import colors

__all__ = ["ExtractionError", "extract_clusters", "extract_source_colors"]


class ExtractionError(RuntimeError):
    """The wallpaper could not be read or contained no usable pixels."""


def _load_pixels(path: str, max_dimension: int = 80) -> list[tuple[float, float, float]]:
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
            str(path), max_dimension, max_dimension, True
        )
    except GLib.Error as error:
        raise ExtractionError(f"Could not read wallpaper: {error.message}") from error

    width = pixbuf.get_width()
    height = pixbuf.get_height()
    channels = pixbuf.get_n_channels()
    stride = pixbuf.get_rowstride()
    data = pixbuf.get_pixels()
    pixels: list[tuple[float, float, float]] = []

    for y in range(height):
        row = y * stride
        for x in range(width):
            index = row + x * channels
            if channels == 4 and data[index + 3] < 128:
                continue

            red = data[index] / 255.0
            green = data[index + 1] / 255.0
            blue = data[index + 2] / 255.0
            lightness, a, b = colors.rgb_to_oklab(red, green, blue)

            # Skip almost pure black and pure white; they rarely make useful
            # accents and produce muddy clusters.
            if lightness < 0.08 or lightness > 0.97:
                continue
            pixels.append((lightness, a, b))

    if not pixels:
        raise ExtractionError("The wallpaper has no opaque, usable pixels")
    return pixels


def _distance_squared(first: tuple[float, float, float], second: tuple[float, float, float]) -> float:
    return (
        (first[0] - second[0]) ** 2
        + (first[1] - second[1]) ** 2
        + (first[2] - second[2]) ** 2
    )


def _kmeans(
    points: list[tuple[float, float, float]], clusters: int = 8, iterations: int = 12
) -> list[list[float]]:
    rng = random.Random(0x4D4F4E45)
    centers: list[tuple[float, float, float]] = [points[rng.randrange(len(points))]]

    while len(centers) < clusters:
        distances = [min(_distance_squared(point, center) for center in centers) for point in points]
        total = sum(distances)
        if total <= 0.0:
            break
        target = rng.random() * total
        accumulated = 0.0
        for point, distance in zip(points, distances):
            accumulated += distance
            if accumulated >= target:
                centers.append(point)
                break

    for _ in range(iterations):
        sums = [[0.0, 0.0, 0.0, 0] for _ in centers]
        for point in points:
            nearest = 0
            nearest_distance = math.inf
            for index, center in enumerate(centers):
                distance = _distance_squared(point, center)
                if distance < nearest_distance:
                    nearest_distance = distance
                    nearest = index
            bucket = sums[nearest]
            bucket[0] += point[0]
            bucket[1] += point[1]
            bucket[2] += point[2]
            bucket[3] += 1

        new_centers: list[tuple[float, float, float]] = []
        moved = 0.0
        for index, (sum_l, sum_a, sum_b, count) in enumerate(sums):
            if count == 0:
                new_centers.append(centers[index])
                continue
            center = (sum_l / count, sum_a / count, sum_b / count)
            moved += _distance_squared(center, centers[index])
            new_centers.append(center)
        centers = new_centers
        if moved < 1e-8:
            break

    # Final assignment count.
    counts = [0 for _ in centers]
    for point in points:
        nearest = 0
        nearest_distance = math.inf
        for index, center in enumerate(centers):
            distance = _distance_squared(point, center)
            if distance < nearest_distance:
                nearest_distance = distance
                nearest = index
        counts[nearest] += 1

    return [
        [center[0], center[1], center[2], float(count)]
        for center, count in zip(centers, counts)
        if count > 0
    ]


# Oklab chroma below this reads as grey on screen.  A large near-grey area
# (sky, concrete, a solid background) would otherwise outrank small vivid
# patches and wash out the whole palette, so grey clusters only seed the
# palette when the wallpaper has nothing more colourful to offer.
MIN_SEED_CHROMA = 0.03

# Small vivid details (a flower, a bird, a few petals) disappear when k-means
# spends most of its clusters on the large near-grey background.  When enough
# pixels are clearly colourful, cluster those vivid pixels separately so the
# small patches survive, then keep only well-separated hues.
MIN_CLUSTER_CHROMA = 0.05
MIN_COLOURFUL_SHARE = 0.05
MIN_COLOURFUL_PIXELS = 32
MIN_HUE_SEPARATION = 30.0


def _clusters_from_raw(
    raw_clusters: list[list[float]], total: float
) -> list[dict[str, Any]]:
    clusters: list[dict[str, Any]] = []
    for lightness, a, b, count in raw_clusters:
        chroma = math.hypot(a, b)
        hue = math.degrees(math.atan2(b, a)) % 360.0
        hex_value = colors.oklab_to_hex(lightness, a, b)
        share = count / total
        # Balance area, vividness and a preference for mid-light colors.
        score = (share ** 0.55) * (chroma ** 0.8 + 0.03) * (
            0.75 + 0.25 * (1.0 - abs(lightness - 0.62))
        )
        clusters.append(
            {
                "hex": hex_value,
                "lightness": lightness,
                "chroma": chroma,
                "hue": hue,
                "share": share,
                "score": score,
            }
        )
    clusters.sort(key=lambda item: item["score"], reverse=True)
    return clusters


def _dedupe_hues(clusters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for cluster in clusters:
        if any(
            abs((cluster["hue"] - other["hue"] + 180.0) % 360.0 - 180.0)
            < MIN_HUE_SEPARATION
            for other in kept
        ):
            continue
        kept.append(cluster)
    return kept


def extract_clusters(path: str) -> list[dict[str, Any]]:
    """Return wallpaper clusters sorted from most to least useful as a seed."""
    points = _load_pixels(path)
    total = float(len(points))
    colourful_points = [
        point
        for point in points
        if math.hypot(point[1], point[2]) >= MIN_CLUSTER_CHROMA
    ]

    # Start from all pixels so muted main colours survive, then add vivid
    # hues that are clearly distinct from the base palette.
    every = _clusters_from_raw(_kmeans(points), total)
    base = [cluster for cluster in every if cluster["chroma"] >= MIN_SEED_CHROMA] or every
    extras: list[dict[str, Any]] = []
    if (
        len(colourful_points) >= MIN_COLOURFUL_PIXELS
        and len(colourful_points) / total >= MIN_COLOURFUL_SHARE
    ):
        vivid = _clusters_from_raw(_kmeans(colourful_points), total)
        extras = [
            cluster
            for cluster in _dedupe_hues(vivid)
            if cluster["chroma"] >= MIN_SEED_CHROMA
            and all(
                colors.circular_hue_distance(cluster["hue"], other["hue"])
                >= MIN_HUE_SEPARATION
                for other in base
            )
        ]
    # Only the first 5 reach the picker, so keep a slot for an added hue.
    head = base[:4] if extras else base
    return head + extras + base[len(head):]


def extract_source_colors(path: str, limit: int = 5) -> list[str]:
    clusters = extract_clusters(path)
    result: list[str] = []
    for cluster in clusters:
        if cluster["share"] < 0.005 and len(result) >= 2:
            continue
        value = cluster["hex"]
        if value not in result:
            result.append(value)
        if len(result) >= limit:
            break
    return result or ["#6750a4"]
