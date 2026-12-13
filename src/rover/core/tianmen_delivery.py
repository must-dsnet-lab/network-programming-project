"""Selectable mountain haul legs on the scaled Tianmen alignment."""

from dataclasses import dataclass, replace
from functools import partial
from math import floor

from rover.core.mountain_impacts import Difficulty
from rover.core.mountain_road import RoadPoint
from rover.core.mountain_traffic import MountainTrafficSimulation, TruckId
from rover.core.tianmen_scene import TianmenScene, TianmenTerrain, tianmen_scene


_STATION_HALF_LENGTH_M = 14.0
_STATION_TAPER_M = 16.0
_STATION_WIDTH_M = 18.0
_BAY_HALF_LENGTH_M = 17.0
_BAY_TAPER_M = 12.0
_BAY_WIDTH_M = 4.4
_VALLEY_GUARDRAIL_GAPS_M = ((5400.0, 5420.0),)


@dataclass(frozen=True)
class DeliveryRoute:
    key: str
    label: str
    start_label: str
    start_m: float
    bay_center_m: float
    end_m: float = 5950.0

    @property
    def length_m(self) -> float:
        return self.end_m - self.start_m

    def station_zone(self, *, worksite: bool) -> tuple[float, float]:
        station_m = self.end_m if worksite else self.start_m
        return station_m - _STATION_HALF_LENGTH_M, station_m + _STATION_HALF_LENGTH_M

    @property
    def bay_zone(self) -> tuple[float, float]:
        return self.bay_center_m - _BAY_HALF_LENGTH_M, self.bay_center_m + _BAY_HALF_LENGTH_M


DELIVERY_ROUTES = (
    DeliveryRoute("short", "短途", "上段补给站", 5175.0, 5645.0),
    DeliveryRoute("medium", "中途", "山腰转运站", 4075.0, 4800.0),
    DeliveryRoute("long", "长途", "山脚总站", 50.0, 3050.0),
)


def build_delivery(
    route: str, difficulty: str = "normal", ai_truck: TruckId | None = "B",
) -> tuple[TianmenScene, MountainTrafficSimulation]:
    """Open a mission while keeping the surveyed road and terrain in one coordinate system."""
    itinerary = next((option for option in DELIVERY_ROUTES if option.key == route), None)
    if itinerary is None:
        raise ValueError(f"unknown Tianmen delivery route: {route}")
    scene = tianmen_scene(scaled_truck=True)
    # All routes occupy the same paved surface. Only the assigned bay and
    # mission stations change with the itinerary.
    road = replace(
        scene.road,
        samples=tuple(_widen_station(point) for point in scene.road.samples),
        bay_start_m=itinerary.bay_zone[0],
        bay_end_m=itinerary.bay_zone[1],
        other_bays_m=tuple(route.bay_zone for route in DELIVERY_ROUTES if route != itinerary),
        _bay_taper_m=_BAY_TAPER_M,
        _bay_extra_width_m=_BAY_WIDTH_M,
        guardrail_gaps_m=_VALLEY_GUARDRAIL_GAPS_M,
    )
    return replace(scene, road=road), MountainTrafficSimulation(
        road, ai_truck=ai_truck, transport_demo=True, delivery=itinerary, difficulty=Difficulty(difficulty),
        fall_floor_at=partial(_terrain_height_at, scene.terrain),
    )


def _widen_station(point: RoadPoint) -> RoadPoint:
    distance = min(abs(point.s_m - route.start_m) for route in DELIVERY_ROUTES) - _STATION_HALF_LENGTH_M
    weight = max(0.0, min(1.0, 1.0 - distance / _STATION_TAPER_M))
    blend = weight * weight * (3.0 - 2.0 * weight)
    return replace(point, width_m=point.width_m + max(0.0, _STATION_WIDTH_M - point.width_m) * blend)


def _terrain_height_at(terrain: TianmenTerrain, x_m: float, y_m: float) -> float | None:
    col = (x_m - terrain.x0_m) / terrain.spacing_m
    row = (y_m - terrain.y0_m) / terrain.spacing_m
    i, j = floor(col), floor(row)
    grid = terrain.heights_m
    if not (0 <= i < len(grid[0]) - 1 and 0 <= j < len(grid) - 1):
        return None
    tx, ty = col - i, row - j
    south = grid[j][i] * (1.0 - tx) + grid[j][i + 1] * tx
    north = grid[j + 1][i] * (1.0 - tx) + grid[j + 1][i + 1] * tx
    return south * (1.0 - ty) + north * ty
