from fastapi.testclient import TestClient

from app.main import create_application


def _client() -> TestClient:
    return TestClient(create_application())


def test_countries_states_cities_cascade():
    with _client() as client:
        r_countries = client.get("/api/v1/locations/countries")
        assert r_countries.status_code == 200
        countries = r_countries.json()["items"]
        assert len(countries) >= 200
        assert any(c["name"] == "India" and c["iso2"] == "IN" for c in countries)

        r_states = client.get("/api/v1/locations/states", params={"country": "India"})
        assert r_states.status_code == 200
        states = r_states.json()["items"]
        assert any(s["name"] == "Maharashtra" for s in states)

        r_cities = client.get(
            "/api/v1/locations/cities",
            params={"country": "India", "state": "Maharashtra"},
        )
        assert r_cities.status_code == 200
        cities = r_cities.json()["items"]
        assert any(c["name"] == "Mumbai" for c in cities)
        assert any(c["name"] == "Pune" for c in cities)


def test_pincode_lookup_autofills_country_state_city():
    with _client() as client:
        # Offline US zipcodes package (without specifying country)
        r_us = client.get("/api/v1/locations/lookup-pincode", params={"pincode": "98101"})
        assert r_us.status_code == 200
        us_data = r_us.json()
        assert us_data["found"] is True
        assert us_data["country"] == "United States"
        assert us_data["state"] == "Washington"
        assert us_data["city"] == "Seattle"

        # Offline cached pgeocode IN pincode (without specifying country)
        r_in = client.get("/api/v1/locations/lookup-pincode", params={"pincode": "411001"})
        assert r_in.status_code == 200
        in_data = r_in.json()
        assert in_data["found"] is True
        assert in_data["country"] == "India"
        assert in_data["state"] == "Maharashtra"
        assert in_data["city"] == "Pune"

        # Unknown pincode returns found=False gracefully without 500
        r_none = client.get("/api/v1/locations/lookup-pincode", params={"pincode": "000000"})
        assert r_none.status_code == 200
        assert r_none.json()["found"] is False
