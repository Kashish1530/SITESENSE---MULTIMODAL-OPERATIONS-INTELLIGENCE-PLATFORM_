from typing import Any, Dict, Optional

from fastapi import APIRouter, Query

from app.services.location_service import LocationService

router = APIRouter()


@router.get(
    "/countries",
    summary="List Supported Countries",
    description="Returns canonical countries from countrystatecity-countries for cascading location dropdowns.",
)
def list_countries() -> Dict[str, Any]:
    return {"items": LocationService.list_countries()}


@router.get(
    "/states",
    summary="List States / Provinces for Country",
    description="Returns states/provinces/regions for the selected country name or ISO code.",
)
def list_states(
    country: str = Query(..., min_length=1, description="Country name or ISO code"),
) -> Dict[str, Any]:
    return LocationService.list_states(country)


@router.get(
    "/cities",
    summary="List Cities for Country and State",
    description="Returns cities for the selected country and optional state/province.",
)
def list_cities(
    country: str = Query(..., min_length=1, description="Country name or ISO code"),
    state: Optional[str] = Query(None, description="State/province name or code"),
) -> Dict[str, Any]:
    return LocationService.list_cities(country, state)


@router.get(
    "/lookup-pincode",
    summary="Lookup Country, State, and City by Pincode / ZIP",
    description="Auto-resolves canonical country, state, and city from a postal/PIN/ZIP code via pgeocode, zipcodes, and countrystatecity-countries.",
)
def lookup_pincode(
    pincode: str = Query(..., min_length=2, max_length=20, description="Postal, PIN, or ZIP code"),
    country: Optional[str] = Query(None, description="Optional country name or ISO code hint"),
) -> Dict[str, Any]:
    return LocationService.lookup_pincode(pincode, country)
