"""City-specific boundary fixes (equivalent of clearsea() in R).

To add a city:

    @register("My City")
    def _my_city(city):
        return city.difference(...)

Deliberate differences with the R code:
- San Francisco and Miami: the manual rebuild of the coastline (hard-coded coordinates) is not
  ported; a warning is logged and the raw boundary is used.
- San Jose: the R code used the relation id of Liverpool (bug), not ported.
- Shanghai was defined twice with the same code; only one version here.
"""

from __future__ import annotations

import logging
from typing import Callable

from shapely.geometry import box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .overpass import relation_geometry

log = logging.getLogger(__name__)

CityFix = Callable[[BaseGeometry], BaseGeometry]
_REGISTRY: dict[str, CityFix] = {}


def register(*names: str):
    def deco(fn: CityFix) -> CityFix:
        for n in names:
            _REGISTRY[n.lower()] = fn
        return fn
    return deco


def apply_city_fix(city_name: str, city: BaseGeometry) -> BaseGeometry:
    fn = _REGISTRY.get(city_name.lower())
    if fn is None:
        return city
    log.info("[%s] city-specific boundary fix applied", city_name)
    return fn(city)


def _box(lats, lons):
    return box(min(lons), min(lats), max(lons), max(lats))


@register("San Francisco", "Miami")
def _not_ported(city):
    log.warning("Coastline fix not ported (hard-coded coordinates in R): raw boundary used")
    return city


@register("Brooklyn")
def _brooklyn(city):
    return city.difference(relation_geometry(4480174))  # Gateway National Recreation Area


@register("Queens")
def _queens(city):
    return city.intersection(relation_geometry(3955977))


@register("The Bronx")
def _bronx(city):
    return city.difference(relation_geometry(1845135))


@register("Liverpool")
def _liverpool(city):
    return city.intersection(relation_geometry(3945021))


@register("London")
def _london(city):
    return city.union(relation_geometry(51800))


@register("Shanghai")
def _shanghai(city):
    return unary_union([relation_geometry(i) for i in (371650, 398351, 4779391)])


@register("Belfast")
def _belfast(city):
    return unary_union([relation_geometry(i) for i in (6412774, 4778108)])  # R also downloads 12867312, unused


@register("Beijing")
def _beijing(city):
    x, y, d = 116.4273 - 0.077, 39.90803 + 0.038, 0.082
    return city.intersection(box(x, y - d, x + d, y))


@register("Los Angeles")
def _los_angeles(city):
    boxes = [
        _box((33.996338009335204, 33.88135732692705), (-118.48426111386671, -118.54890725358352)),
        _box((34.02900590546446, 33.972013894175694), (-118.57741608128972, -118.5176510742412)),
        _box((33.7055160066121, 33.65543427784051), (-118.3687195218095, -118.11321222781372)),
        _box((33.95026737751854, 33.91142519298542), (-118.50135130723773, -118.44302690010753)),
        _box((34.03522795607696, 34.02943879861795), (-118.58642847353605, -118.54121399443929)),
        _box((33.97849511831989, 33.9491841280284), (-118.48565407509561, -118.44935852350733)),
    ]
    return city.difference(unary_union(boxes))
