"""Tests for Nominatim geocoding (geocode_address, geocode_pending, normalize_address_for_geocoding)."""

import logging
from collections import Counter
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy.exc import DBAPIError

from app.constants.core import TALLINN_TZ
from app.constants.events import EVENT_STATUS_CLASSIFIED, EVENT_STATUS_PUBLISHED
from app.constants.ingestion import TALLINN_REGION_BBOX
from app.job_health import FailureTally
from app.ingestion.geocode import (
    _self_heal_out_of_bbox_coords,
    address_names_locality,
    _sync_venue_linked_coords,
    is_suspect_venue_name,
    canonical_venue_name,
    copy_venue_from_siblings,
    extract_address_from_venue_name,
    geocode_address,
    geocode_pending,
    geocode_pending_venues,
    GeocodeHit,
    lookup_address,
    normalize_address_for_geocoding,
)
from tests.conftest import deadlock_error, degraded_records

_NOW = datetime.now(TALLINN_TZ)


def _mock_response(json_data):
    resp = MagicMock(spec=httpx.Response)
    resp.json.return_value = json_data
    return resp


class TestNormalizeAddressForGeocoding:
    def test_tanav_stripped(self):
        result = normalize_address_for_geocoding("Telliskivi tänav 60a, 10412 Tallinn")
        assert "tänav" not in result
        assert "tn" not in result
        assert "Telliskivi 60a" in result

    def test_maantee_stripped(self):
        result = normalize_address_for_geocoding("Narva maantee 63, Tallinn")
        assert "maantee" not in result
        assert "mnt" not in result
        assert "Narva 63" in result

    def test_puiestee_stripped(self):
        result = normalize_address_for_geocoding("Estonia puiestee 4, Tallinn")
        assert "puiestee" not in result
        assert "pst" not in result
        assert "Estonia 4" in result

    def test_tee_preserved_not_stripped(self):
        """'tee' is an inseparable part of many Tallinn street names (Mustamäe tee)
        — stripping it would collapse to a district-centroid match, so it stays."""
        result = normalize_address_for_geocoding("Mustamäe tee 25, 10621 Tallinn")
        assert "Mustamäe tee 25" in result

    def test_leading_initial_stripped(self):
        result = normalize_address_for_geocoding("A. Weizenbergi 26, 10127 Tallinn")
        assert "Weizenbergi 26" in result
        assert "A." not in result

    def test_leading_initial_no_space_stripped(self):
        result = normalize_address_for_geocoding("L.Koidula 12a, Tallinn")
        assert "Koidula 12a" in result
        assert "L." not in result

    def test_unit_suffix_stripped_slash_9(self):
        result = normalize_address_for_geocoding(
            "Telliskivi tänav 60a/9, 10412 Tallinn"
        )
        assert "/9" not in result
        assert "60a" in result

    def test_unit_suffix_stripped_space_slash_space(self):
        result = normalize_address_for_geocoding("Telliskivi tänav 60a / 9, Tallinn")
        assert "/ 9" not in result

    def test_unit_suffix_stripped_slash_space(self):
        result = normalize_address_for_geocoding("Telliskivi tänav 60a/ 9, Tallinn")
        assert "/ 9" not in result

    def test_all_three_unit_variants_normalize_to_same_string(self):
        base = "Telliskivi tänav 60a, 10412 Tallinn, Harju maakond"
        v1 = normalize_address_for_geocoding(
            "Telliskivi tänav 60a/9, 10412 Tallinn, Harju maakond"
        )
        v2 = normalize_address_for_geocoding(
            "Telliskivi tänav 60a/ 9, 10412 Tallinn, Harju maakond"
        )
        v3 = normalize_address_for_geocoding(
            "Telliskivi tänav 60a / 9, 10412 Tallinn, Harju maakond"
        )
        expected = normalize_address_for_geocoding(base)
        assert v1 == expected
        assert v2 == expected
        assert v3 == expected

    def test_county_harju_maakond_stripped(self):
        result = normalize_address_for_geocoding("Narva mnt 63, Tallinn, Harju maakond")
        assert "maakond" not in result
        assert "Harju" not in result

    def test_county_harjumaa_stripped(self):
        result = normalize_address_for_geocoding("Telliskivi 60a, Tallinn, Harjumaa")
        assert "Harjumaa" not in result

    def test_floor_stripped(self):
        result = normalize_address_for_geocoding("Pärnu mnt 10, Tallinn, II korrus")
        assert "korrus" not in result

    def test_english_secondary_unit_fragments_stripped(self):
        """English ", building X" / ", Nth floor" fragments break Nominatim — strip them."""
        result = normalize_address_for_geocoding(
            "Mäealuse street 2/4, building A, 3rd floor, 12618 Tallinn, Harju County"
        )
        assert result == "Mäealuse 2, 12618 Tallinn, Estonia"

    def test_secondary_unit_strip_is_comma_segment_bounded(self):
        """The building/floor strip is confined to one comma segment — it removes the
        annotation segment but never consumes the trailing city token across a comma."""
        result = normalize_address_for_geocoding("Narva mnt 5, Old Building, Tallinn")
        assert "Building" not in result
        assert result == "Narva 5, Tallinn, Estonia"

    def test_estonia_suffix_appended(self):
        result = normalize_address_for_geocoding("Narva mnt 63, Tallinn")
        assert result.endswith(", Estonia")

    def test_estonia_suffix_not_duplicated(self):
        result = normalize_address_for_geocoding("Narva mnt 63, Tallinn, Estonia")
        assert result.count("Estonia") == 1

    def test_case_insensitive_street_type(self):
        result = normalize_address_for_geocoding("Narva Maantee 63, Tallinn")
        assert "Maantee" not in result
        assert "Narva 63" in result


class TestAddressNamesLocality:
    """Whether an address corroborates an out-of-bbox Nominatim match (#721)."""

    def test_town_after_the_street_confirms(self):
        assert address_names_locality("Vanemuise 6, Tartu", ["Tartu"]) is True

    def test_postcode_before_the_town_still_confirms(self):
        assert address_names_locality("Vanemuise 6, 51003 Tartu", ["Tartu"]) is True

    def test_match_is_case_insensitive(self):
        assert address_names_locality("vanemuise 6, TARTU", ["Tartu"]) is True

    def test_bare_place_name_does_not_confirm(self):
        # Tallinn's Kopli district vs. Kopli village on Saaremaa: the address
        # names nothing beyond the ambiguous place itself.
        assert address_names_locality("Kopli", ["Kopli"]) is False

    def test_town_inside_a_street_name_does_not_confirm(self):
        # Pärnu maantee is a Tallinn street.
        assert address_names_locality("Pärnu mnt 10", ["Pärnu"]) is False

    def test_address_naming_tallinn_never_confirms(self):
        assert (
            address_names_locality("Pärnu mnt 10, Pärnu, Tallinn", ["Pärnu"]) is False
        )

    def test_other_town_does_not_confirm(self):
        assert address_names_locality("Rüütli 40, Pärnu", ["Tartu"]) is False

    def test_diacritics_are_ignored(self):
        assert address_names_locality("Brivibas 1, Riga", ["Rīga"]) is True

    def test_partial_word_does_not_confirm(self):
        assert address_names_locality("Kase 3, Tartumaa", ["Tartu"]) is False


class TestLookupAddress:
    @pytest.mark.asyncio
    async def test_out_of_bbox_match_is_returned_with_its_place_names(self):
        tartu = {
            "lat": "58.378",
            "lon": "26.729",
            "address": {
                "road": "Vanemuise",
                "city": "Tartu",
                "county": "Tartu maakond",
            },
        }
        with patch("app.ingestion.geocode.nominatim.http_get") as mock_get:
            mock_get.return_value = _mock_response([tartu])
            hit = await lookup_address(MagicMock(), "Vanemuise 6, Tartu, Estonia")
        assert hit == GeocodeHit(58.378, 26.729, ("Tartu",))
        assert mock_get.call_args.kwargs["params"]["addressdetails"] == 1

    @pytest.mark.asyncio
    async def test_match_without_address_details_has_no_place_names(self):
        with patch("app.ingestion.geocode.nominatim.http_get") as mock_get:
            mock_get.return_value = _mock_response([{"lat": "59.437", "lon": "24.745"}])
            hit = await lookup_address(MagicMock(), "Some Address, Tallinn")
        assert hit == GeocodeHit(59.437, 24.745, ())

    @pytest.mark.asyncio
    async def test_no_match_returns_none(self):
        with patch("app.ingestion.geocode.nominatim.http_get") as mock_get:
            mock_get.return_value = _mock_response([])
            assert await lookup_address(MagicMock(), "Nowhere 1, Estonia") is None


class TestGeocodeAddress:
    @pytest.mark.asyncio
    async def test_returns_lat_lng_from_first_result(self):
        with patch("app.ingestion.geocode.nominatim.http_get") as mock_get:
            mock_get.return_value = _mock_response([{"lat": "59.437", "lon": "24.745"}])
            result = await geocode_address(MagicMock(), "Some Address, Tallinn")
        assert result == (59.437, 24.745)

    @pytest.mark.asyncio
    async def test_empty_results_returns_none_and_logs_warning(self, caplog):
        with patch("app.ingestion.geocode.nominatim.http_get") as mock_get:
            mock_get.return_value = _mock_response([])
            with caplog.at_level(logging.WARNING, logger="app.ingestion.geocode"):
                result = await geocode_address(
                    MagicMock(), "Nowhere tn 1, Estonia", original="Nowhere tänav 1"
                )
        assert result is None
        assert "no match" in caplog.text

    @pytest.mark.asyncio
    async def test_non_json_response_returns_none(self):
        resp = MagicMock(spec=httpx.Response)
        resp.json.side_effect = ValueError("Expecting value: line 1 column 1")
        with patch("app.ingestion.geocode.nominatim.http_get") as mock_get:
            mock_get.return_value = resp
            result = await geocode_address(MagicMock(), "Some Address, Tallinn")
        assert result is None

    @pytest.mark.asyncio
    async def test_out_of_bbox_match_discarded_and_logged(self, caplog):
        """A match outside TALLINN_REGION_BBOX (e.g. Kopli village on Saaremaa
        instead of Tallinn's Kopli district) is treated as no match — Bug A."""
        with patch("app.ingestion.geocode.nominatim.http_get") as mock_get:
            mock_get.return_value = _mock_response([{"lat": "58.51", "lon": "22.71"}])
            with caplog.at_level(logging.WARNING, logger="app.ingestion.geocode"):
                result = await geocode_address(
                    MagicMock(), "Kopli, Estonia", original="Kopli"
                )
        assert result is None
        assert "out-of-bbox" in caplog.text

    @pytest.mark.asyncio
    async def test_in_bbox_match_still_stored(self):
        with patch("app.ingestion.geocode.nominatim.http_get") as mock_get:
            mock_get.return_value = _mock_response([{"lat": "59.45", "lon": "24.69"}])
            result = await geocode_address(MagicMock(), "Kopli, Tallinn, Estonia")
        assert result == (59.45, 24.69)


class TestGeocodePending:
    @pytest.mark.asyncio
    async def test_no_pending_events_returns_zero_summary(self, mock_db):
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[]))
        mock_db.execute.return_value = MagicMock(
            rowcount=0, all=MagicMock(return_value=[])
        )
        with patch(
            "app.ingestion.geocode.copy_venue_from_siblings",
            new=AsyncMock(return_value=0),
        ):
            summary = await geocode_pending(mock_db)
        assert summary == {
            "pending": 0,
            "geocoded": 0,
            "failed": 0,
            "copied": 0,
            "extracted": 0,
            "healed": 0,
            "out_of_area": 0,
            "venues_geocoded": 0,
            "venues_failed": 0,
            "synced": 0,
        }

    @pytest.mark.asyncio
    async def test_geocodes_events_and_reuses_cached_address(self, mock_db, make_event):
        event1 = make_event(event_id=1)
        event1.venue_address = "Address A"
        event1.lat = None
        event1.lng = None

        event2 = make_event(event_id=2)
        event2.venue_address = "Address B"
        event2.lat = None
        event2.lng = None

        mock_db.scalars.return_value = MagicMock(
            all=MagicMock(return_value=[event1, event2])
        )
        # "Address B" was already geocoded on a different event -> seeds the cache
        mock_db.execute.return_value = MagicMock(
            rowcount=0, all=MagicMock(return_value=[("Address B", 59.43, 24.75, 1)])
        )

        with (
            patch(
                "app.ingestion.geocode.copy_venue_from_siblings",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.geocode_pending_venues",
                new=AsyncMock(return_value=(0, 0)),
            ),
            patch(
                "app.ingestion.geocode._sync_venue_linked_coords",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.lookup_address",
                new=AsyncMock(return_value=GeocodeHit(59.5, 24.5)),
            ) as mock_geo,
            patch("app.ingestion.geocode.asyncio.sleep", new=AsyncMock()),
        ):
            summary = await geocode_pending(mock_db)

        assert summary == {
            "pending": 2,
            "geocoded": 2,
            "failed": 0,
            "copied": 0,
            "extracted": 0,
            "healed": 0,
            "out_of_area": 0,
            "venues_geocoded": 0,
            "venues_failed": 0,
            "synced": 0,
        }
        assert (event1.lat, event1.lng) == (59.5, 24.5)
        assert (event2.lat, event2.lng) == (59.43, 24.75)
        mock_geo.assert_called_once()  # only "Address A" needed a Nominatim call

    @pytest.mark.asyncio
    async def test_format_variants_of_one_venue_cost_single_nominatim_call(
        self, mock_db, make_event
    ):
        """Three address variants that normalize identically → one geocode call."""
        event1 = make_event(event_id=1)
        event1.venue_address = "Telliskivi tänav 60a/9, 10412 Tallinn, Harju maakond"
        event1.lat = None
        event1.lng = None

        event2 = make_event(event_id=2)
        event2.venue_address = "Telliskivi tänav 60a/ 9, 10412 Tallinn, Harju maakond"
        event2.lat = None
        event2.lng = None

        event3 = make_event(event_id=3)
        event3.venue_address = "Telliskivi tänav 60a / 9, 10412 Tallinn, Harju maakond"
        event3.lat = None
        event3.lng = None

        mock_db.scalars.return_value = MagicMock(
            all=MagicMock(return_value=[event1, event2, event3])
        )
        mock_db.execute.return_value = MagicMock(
            rowcount=0, all=MagicMock(return_value=[])
        )

        with (
            patch(
                "app.ingestion.geocode.copy_venue_from_siblings",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.geocode_pending_venues",
                new=AsyncMock(return_value=(0, 0)),
            ),
            patch(
                "app.ingestion.geocode._sync_venue_linked_coords",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.lookup_address",
                new=AsyncMock(return_value=GeocodeHit(59.44, 24.72)),
            ) as mock_geo,
            patch("app.ingestion.geocode.asyncio.sleep", new=AsyncMock()),
        ):
            summary = await geocode_pending(mock_db)

        assert summary == {
            "pending": 3,
            "geocoded": 3,
            "failed": 0,
            "copied": 0,
            "extracted": 0,
            "healed": 0,
            "out_of_area": 0,
            "venues_geocoded": 0,
            "venues_failed": 0,
            "synced": 0,
        }
        mock_geo.assert_called_once()  # normalized key collision → 1 call for 3 events

    @pytest.mark.asyncio
    async def test_donor_seeded_from_normalized_variant_not_raw_match(
        self, mock_db, make_event
    ):
        """A pending event's raw address differs from an already-geocoded event's
        raw address, but both normalize to the same query (spelling/unit variant)
        — the donor must seed the cache so zero Nominatim calls are made."""
        pending_event = make_event(event_id=1)
        pending_event.venue_address = "Telliskivi 60a/9, 10412 Tallinn, Harjumaa"
        pending_event.lat = None
        pending_event.lng = None

        mock_db.scalars.return_value = MagicMock(
            all=MagicMock(return_value=[pending_event])
        )
        # Donor is a different event (not in `pending`), with a raw address that
        # does NOT string-equal the pending event's raw address.
        mock_db.execute.return_value = MagicMock(
            rowcount=0,
            all=MagicMock(
                return_value=[
                    (
                        "Telliskivi tänav 60a/9, 10412 Tallinn, Harju maakond",
                        59.4381936,
                        24.7286398,
                        1,
                    )
                ]
            ),
        )

        with (
            patch(
                "app.ingestion.geocode.copy_venue_from_siblings",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.geocode_pending_venues",
                new=AsyncMock(return_value=(0, 0)),
            ),
            patch(
                "app.ingestion.geocode._sync_venue_linked_coords",
                new=AsyncMock(return_value=0),
            ),
            patch("app.ingestion.geocode.lookup_address", new=AsyncMock()) as mock_geo,
            patch("app.ingestion.geocode.asyncio.sleep", new=AsyncMock()),
        ):
            summary = await geocode_pending(mock_db)

        assert summary == {
            "pending": 1,
            "geocoded": 1,
            "failed": 0,
            "copied": 0,
            "extracted": 0,
            "healed": 0,
            "out_of_area": 0,
            "venues_geocoded": 0,
            "venues_failed": 0,
            "synced": 0,
        }
        assert (pending_event.lat, pending_event.lng) == (59.4381936, 24.7286398)
        mock_geo.assert_not_called()

    @pytest.mark.asyncio
    async def test_failed_geocode_counts_as_failed_and_leaves_coords_unset(
        self, mock_db, make_event
    ):
        event1 = make_event(event_id=1)
        event1.venue_address = "Unknown Place"
        event1.lat = None
        event1.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event1]))
        mock_db.execute.return_value = MagicMock(
            rowcount=0, all=MagicMock(return_value=[])
        )

        with (
            patch(
                "app.ingestion.geocode.copy_venue_from_siblings",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.geocode_pending_venues",
                new=AsyncMock(return_value=(0, 0)),
            ),
            patch(
                "app.ingestion.geocode._sync_venue_linked_coords",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.lookup_address", new=AsyncMock(return_value=None)
            ),
            patch("app.ingestion.geocode.asyncio.sleep", new=AsyncMock()),
        ):
            summary = await geocode_pending(mock_db)

        assert summary == {
            "pending": 1,
            "geocoded": 0,
            "failed": 1,
            "copied": 0,
            "extracted": 0,
            "healed": 0,
            "out_of_area": 0,
            "venues_geocoded": 0,
            "venues_failed": 0,
            "synced": 0,
        }
        assert event1.lat is None
        assert event1.lng is None
        assert (
            event1.geocode_attempted_at is not None
        )  # stamped on a definitive no-match


_TARTU = (58.378, 26.729)
_SAAREMAA_KOPLI = (58.51, 22.71)


async def _run_pending_with_lookup(mock_db, events, lookup):
    """Run geocode_pending over ``events`` with the other passes stubbed out and
    ``lookup`` standing in for Nominatim (a GeocodeHit, None, or an exception)."""
    mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=events))
    mock_db.execute.return_value = MagicMock(rowcount=0, all=MagicMock(return_value=[]))
    mock_lookup = (
        AsyncMock(side_effect=lookup)
        if isinstance(lookup, BaseException)
        else AsyncMock(return_value=lookup)
    )
    with (
        patch(
            "app.ingestion.geocode.copy_venue_from_siblings",
            new=AsyncMock(return_value=0),
        ),
        patch(
            "app.ingestion.geocode.geocode_pending_venues",
            new=AsyncMock(return_value=(0, 0)),
        ),
        patch(
            "app.ingestion.geocode._sync_venue_linked_coords",
            new=AsyncMock(return_value=0),
        ),
        patch("app.ingestion.geocode.lookup_address", new=mock_lookup),
        patch("app.ingestion.geocode.asyncio.sleep", new=AsyncMock()),
    ):
        return await geocode_pending(mock_db)


class TestGeocodePendingOutOfArea:
    """#721: an out-of-bbox place the address itself names marks the event out
    of area; a same-named place the address doesn't name is still healed."""

    @pytest.mark.asyncio
    async def test_tartu_event_with_tartu_coords_is_marked_out_of_area(
        self, mock_db, make_event
    ):
        event = make_event(
            event_id=7626,
            venue_name=None,
            venue_address="Vanemuise 6, Tartu",
            lat=_TARTU[0],
            lng=_TARTU[1],
            status=EVENT_STATUS_PUBLISHED,
            geocode_attempted_at=None,
        )
        summary = await _run_pending_with_lookup(
            mock_db, [event], GeocodeHit(*_TARTU, ("Tartu",))
        )
        assert event.is_out_of_area is True
        assert event.status == EVENT_STATUS_CLASSIFIED
        assert (event.lat, event.lng) == _TARTU  # the evidence is kept
        assert event.geocode_attempted_at is not None
        assert summary["out_of_area"] == 1
        assert summary["healed"] == 0

    @pytest.mark.asyncio
    async def test_coordless_tartu_event_is_marked_out_of_area(
        self, mock_db, make_event
    ):
        event = make_event(
            venue_name=None,
            venue_address="Vanemuise 6, 51003 Tartu",
            lat=None,
            lng=None,
        )
        await _run_pending_with_lookup(
            mock_db, [event], GeocodeHit(*_TARTU, ("Tartu",))
        )
        assert event.is_out_of_area is True
        assert event.lat is None

    @pytest.mark.asyncio
    async def test_same_named_place_match_is_healed_not_flagged(
        self, mock_db, make_event
    ):
        event = make_event(
            venue_address="Kopli",
            lat=_SAAREMAA_KOPLI[0],
            lng=_SAAREMAA_KOPLI[1],
            status=EVENT_STATUS_PUBLISHED,
            geocode_attempted_at=None,
        )
        summary = await _run_pending_with_lookup(
            mock_db, [event], GeocodeHit(*_SAAREMAA_KOPLI, ("Kopli",))
        )
        assert event.is_out_of_area is False
        assert event.status == EVENT_STATUS_PUBLISHED
        assert (event.lat, event.lng) == (None, None)
        assert event.geocode_attempted_at is not None
        assert summary["healed"] == 1
        assert summary["out_of_area"] == 0

    @pytest.mark.asyncio
    async def test_wrong_coord_on_tallinn_address_is_replaced(
        self, mock_db, make_event
    ):
        event = make_event(
            venue_address="Kopli 93, Tallinn",
            lat=_SAAREMAA_KOPLI[0],
            lng=_SAAREMAA_KOPLI[1],
        )
        summary = await _run_pending_with_lookup(
            mock_db, [event], GeocodeHit(59.45, 24.69, ("Tallinn",))
        )
        assert (event.lat, event.lng) == (59.45, 24.69)
        assert event.is_out_of_area is False
        assert summary["geocoded"] == 1

    @pytest.mark.asyncio
    async def test_tallinn_address_without_coords_is_geocoded(
        self, mock_db, make_event
    ):
        event = make_event(venue_address="Narva mnt 7, Tallinn", lat=None, lng=None)
        await _run_pending_with_lookup(
            mock_db, [event], GeocodeHit(59.437, 24.76, ("Tallinn",))
        )
        assert (event.lat, event.lng) == (59.437, 24.76)
        assert event.is_out_of_area is False

    @pytest.mark.asyncio
    async def test_no_match_keeps_a_source_coord_the_address_does_not_contradict(
        self, mock_db, make_event
    ):
        # Nominatim can't place the address, so nothing says the source's
        # Tartu coord is wrong; NULLed, it would let the event publish.
        event = make_event(
            venue_address="Vanemuise 6, Tartu",
            lat=_TARTU[0],
            lng=_TARTU[1],
            geocode_attempted_at=None,
        )
        summary = await _run_pending_with_lookup(mock_db, [event], None)
        assert (event.lat, event.lng) == _TARTU
        assert event.geocode_attempted_at is not None  # cooldown, not a retry every run
        assert summary["healed"] == 0

    @pytest.mark.asyncio
    async def test_no_match_heals_an_out_of_bbox_coord_on_a_tallinn_address(
        self, mock_db, make_event
    ):
        event = make_event(
            venue_address="Kopli 93, Tallinn",
            lat=_SAAREMAA_KOPLI[0],
            lng=_SAAREMAA_KOPLI[1],
        )
        summary = await _run_pending_with_lookup(mock_db, [event], None)
        assert (event.lat, event.lng) == (None, None)
        assert summary["healed"] == 1

    @pytest.mark.asyncio
    async def test_transient_failure_keeps_out_of_bbox_coord(self, mock_db, make_event):
        # Kept, the coord keeps failing the publish gate's bbox check until a
        # later run can judge it; NULLed, the event would publish meanwhile.
        event = make_event(
            venue_address="Vanemuise 6, Tartu",
            lat=_TARTU[0],
            lng=_TARTU[1],
            geocode_attempted_at=None,
        )
        await _run_pending_with_lookup(mock_db, [event], httpx.RequestError("boom"))
        assert (event.lat, event.lng) == _TARTU
        assert event.geocode_attempted_at is None


class TestCopyVenueFromSiblings:
    @pytest.mark.asyncio
    async def test_copies_from_single_distinct_sibling(self, mock_db, make_event):
        """An address-less event inherits address+coords from its same-name sibling."""
        target = make_event(event_id=1)
        target.venue_name = "Kai Art Center"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[("Kai Art Center", "Peetri 12, Tallinn", 59.44, 24.78)]
            )
        )

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 1
        assert target.venue_address == "Peetri 12, Tallinn"
        assert (target.lat, target.lng) == (59.44, 24.78)

    @pytest.mark.asyncio
    async def test_skips_venue_with_conflicting_sibling_addresses(
        self, mock_db, make_event, caplog
    ):
        """A venue_name mapping to >1 distinct address is ambiguous → skipped + logged."""
        target = make_event(event_id=1)
        target.venue_name = "Club"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[
                    ("Club", "Street A 1, Tallinn", 59.1, 24.1),
                    ("Club", "Street B 2, Tallinn", 59.2, 24.2),
                ]
            )
        )

        with caplog.at_level(logging.WARNING, logger="app.ingestion.geocode"):
            copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 0
        assert target.venue_address is None
        assert "venue copy skipped" in caplog.text

    @pytest.mark.asyncio
    async def test_no_targets_returns_zero_without_donor_query(self, mock_db):
        """No address-less events → returns 0 and never runs the donor query."""
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[]))

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 0
        mock_db.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_donor_query_excludes_out_of_area_events(self, mock_db, make_event):
        """A legitimately out-of-area donor (is_out_of_area=True) is never
        self-healed, so the donor query itself must exclude it directly — otherwise
        its coord could propagate onto a fuzzy-matched in-area sibling target."""
        target = make_event(event_id=1)
        target.venue_name = "Some Venue"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        await copy_venue_from_siblings(mock_db, _NOW)

        compiled = str(mock_db.execute.call_args.args[0])
        assert "is_out_of_area" in compiled

    @pytest.mark.asyncio
    async def test_donor_query_takes_only_in_bbox_coords(self, mock_db, make_event):
        """An out-of-bbox coord on an in-area row waits for the Nominatim pass
        to judge it (#721), so it must not donate to a sibling meanwhile."""
        target = make_event(
            event_id=1, venue_name="Some Venue", venue_address=None, lat=None, lng=None
        )
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        await copy_venue_from_siblings(mock_db, _NOW)

        params = set(mock_db.execute.call_args.args[0].compile().params.values())
        assert set(TALLINN_REGION_BBOX) <= params

    @pytest.mark.asyncio
    async def test_target_without_matching_sibling_is_untouched(
        self, mock_db, make_event
    ):
        """An address-less event whose venue has no address-bearing sibling stays null."""
        target = make_event(event_id=1)
        target.venue_name = "Orphan Venue"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 0
        assert target.venue_address is None
        assert target.lat is None

    @pytest.mark.asyncio
    async def test_copies_from_parens_suffix_donor(self, mock_db, make_event):
        """Donor "… (STL)" with 3 address spellings at one coord copies onto the
        bare-name target; the representative address is deterministic (lex tie-break)."""
        target = make_event(event_id=1)
        target.venue_name = "Sõltumatu Tantsu Lava"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[
                    (
                        "Sõltumatu Tantsu Lava (STL)",
                        "Telliskivi tänav 60a/9, Tallinn",
                        59.4381936,
                        24.7286398,
                    ),
                    (
                        "Sõltumatu Tantsu Lava (STL)",
                        "Telliskivi tänav 60a, Tallinn",
                        59.4381936,
                        24.7286398,
                    ),
                    (
                        "Sõltumatu Tantsu Lava (STL)",
                        "Telliskivi 60a/9, Harjumaa",
                        59.4381936,
                        24.7286398,
                    ),
                ]
            )
        )

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 1
        assert (target.lat, target.lng) == (59.4381936, 24.7286398)
        # All three addresses are distinct → tie on count → smallest lexicographically.
        assert target.venue_address == "Telliskivi 60a/9, Harjumaa"

    @pytest.mark.asyncio
    async def test_copies_from_bare_donor_for_address_tail_target(
        self, mock_db, make_event
    ):
        """A target whose venue_name has a glued-on address tail still matches the
        bare donor once both are canonicalized."""
        target = make_event(event_id=1)
        target.venue_name = "Kalamaja muuseum, Kotzebue tänav, Tallinn, Eesti"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[
                    ("Kalamaja muuseum", "Kotzebue 16, Tallinn", 59.45, 24.74)
                ]
            )
        )

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 1
        assert target.venue_address == "Kotzebue 16, Tallinn"
        assert (target.lat, target.lng) == (59.45, 24.74)

    @pytest.mark.asyncio
    async def test_copies_when_multiple_spellings_share_one_coord(
        self, mock_db, make_event
    ):
        """Regression guard for the coord-vs-tuple fix: several distinct address
        strings at a single coord are NOT treated as ambiguous."""
        target = make_event(event_id=1)
        target.venue_name = "Paavli Kultuurivabrik, Paavli tänav, Tallinn, Eesti"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[
                    (
                        "Paavli Kultuurivabrik",
                        "Paavli tänav 4, Tallinn",
                        59.4476026,
                        24.7049754,
                    ),
                    (
                        "Paavli Kultuurivabrik",
                        "Paavli 4, Tallinn",
                        59.4476026,
                        24.7049754,
                    ),
                ]
            )
        )

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 1
        assert (target.lat, target.lng) == (59.4476026, 24.7049754)

    @pytest.mark.asyncio
    async def test_float_split_coords_treated_as_one_venue(self, mock_db, make_event):
        """Fix 1: one physical coord stored as two sub-meter-apart doubles
        (59.43793509999999 vs 59.4379351) must round to a single distinct coord →
        copy succeeds, and a real unrounded donor coord is written (not the key)."""
        target = make_event(event_id=1)
        target.venue_name = "Sõltumatu Tantsu Lava"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[
                    (
                        "Sõltumatu Tantsu Lava (STL)",
                        "Telliskivi 60a, Tallinn",
                        59.43793509999999,
                        24.7286398,
                    ),
                    (
                        "Sõltumatu Tantsu Lava (STL)",
                        "Telliskivi 60a, Tallinn",
                        59.4379351,
                        24.7286398,
                    ),
                ]
            )
        )

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 1
        assert target.venue_address == "Telliskivi 60a, Tallinn"
        # An actual (unrounded) donor coord is written, not the rounded distinct key.
        assert target.lat in (59.43793509999999, 59.4379351)
        assert target.lng == 24.7286398

    @pytest.mark.asyncio
    async def test_event_with_coords_only_gains_address(self, mock_db, make_event):
        """Fix 2: a target that already has coords (set at ingest) but no address
        keeps its coords and only backfills venue_address from a sibling."""
        target = make_event(event_id=1)
        target.venue_name = "Sõltumatu Tantsu Lava"
        target.venue_address = None
        target.lat = 59.4380000
        target.lng = 24.7290000

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[
                    (
                        "Sõltumatu Tantsu Lava (STL)",
                        "Telliskivi 60a, Tallinn",
                        59.4381936,
                        24.7286398,
                    ),
                ]
            )
        )

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 1
        assert target.venue_address == "Telliskivi 60a, Tallinn"
        # Ingest coords preserved — not overwritten by the donor's.
        assert (target.lat, target.lng) == (59.4380000, 24.7290000)

    @pytest.mark.asyncio
    async def test_junk_address_no_coords_inherits_sibling_address(
        self, mock_db, make_event
    ):
        """Fix 2: a target with a street-only junk address but no coords inherits the
        house-numbered sibling address (overwriting the junk) plus its coords."""
        target = make_event(event_id=1)
        target.venue_name = "Kalamaja muuseum"
        target.venue_address = (
            "Kotzebue tänav, Tallinn, Eesti"  # street-only, never geocoded
        )
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[
                    (
                        "Kalamaja muuseum",
                        "Kotzebue tänav 16, 10411 Tallinn, Harju maakond",
                        59.4485,
                        24.7400,
                    ),
                ]
            )
        )

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 1
        assert target.venue_address == "Kotzebue tänav 16, 10411 Tallinn, Harju maakond"
        assert (target.lat, target.lng) == (59.4485, 24.7400)

    @pytest.mark.asyncio
    async def test_skips_when_matched_donors_span_distinct_coords(
        self, mock_db, make_event, caplog
    ):
        """Two donors that both fuzzy-match the target but sit at different coords →
        ambiguous → skipped + logged (distinct-coordinate guard)."""
        target = make_event(event_id=1)
        target.venue_name = "Sõltumatu Tantsu Lava"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[
                    (
                        "Sõltumatu Tantsu Lava (STL)",
                        "Telliskivi 60a, Tallinn",
                        59.4381936,
                        24.7286398,
                    ),
                    ("Sõltumatu Tantsu Lava", "Other 1, Tallinn", 59.5, 24.8),
                ]
            )
        )

        with caplog.at_level(logging.WARNING, logger="app.ingestion.geocode"):
            copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 0
        assert target.venue_address is None
        assert "venue copy skipped" in caplog.text
        assert "distinct locations" in caplog.text

    @pytest.mark.asyncio
    async def test_dissimilar_names_below_threshold_no_copy(self, mock_db, make_event):
        """A donor whose canonical name is below VENUE_RATIO_THRESHOLD never copies."""
        target = make_event(event_id=1)
        target.venue_name = "Comedy Estonia"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(return_value=[("Jazz Club", "Vana 2, Tallinn", 59.43, 24.75)])
        )

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 0
        assert target.venue_address is None

    @pytest.mark.asyncio
    async def test_virtual_venue_skipped_via_skip_set(
        self, mock_db, make_event, caplog
    ):
        """A virtual target ("MamaOnline") gets no copy because its only fuzzy donor
        ("online") is dropped by NON_GEOCODABLE_VENUE_NAMES — and no warning fires."""
        target = make_event(event_id=1)
        target.venue_name = "MamaOnline"
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(return_value=[("online", "10614 Tallinn", 59.43, 24.75)])
        )

        with caplog.at_level(logging.WARNING, logger="app.ingestion.geocode"):
            copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 0
        assert target.venue_address is None
        assert "venue copy skipped" not in caplog.text

    @pytest.mark.asyncio
    async def test_copies_from_genuinely_fuzzy_non_exact_donor(
        self, mock_db, make_event
    ):
        """P2-1 regression: the score_cutoff optimization passed to fuzz_ratio must not
        change the match outcome for a pair whose true ratio clears
        VENUE_SIBLING_RATIO_THRESHOLD but isn't a 100 (exact-canon) match — this is
        the case the exact-fast-path idea (rejected — see rules.py's own docstring on
        why an exact-shortcut is unsound) would have needed to fall through to anyway,
        and score_cutoff must still find it."""
        from rapidfuzz.fuzz import ratio as fuzz_ratio

        from app.constants.ingestion import VENUE_SIBLING_RATIO_THRESHOLD
        from app.ingestion.geocode import canonical_venue_name

        target_name = "Kanuti Gildi Saali"  # one extra trailing char vs the donor
        donor_name = "Kanuti Gildi Saal"
        target_canon = canonical_venue_name(target_name)
        donor_canon = canonical_venue_name(donor_name)
        true_ratio = fuzz_ratio(target_canon, donor_canon)
        assert target_canon != donor_canon  # not an exact-canon match
        assert VENUE_SIBLING_RATIO_THRESHOLD <= true_ratio < 100

        target = make_event(event_id=1)
        target.venue_name = target_name
        target.venue_address = None
        target.lat = None
        target.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[target]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(
                return_value=[(donor_name, "Pikk 20, Tallinn", 59.437, 24.745)]
            )
        )

        copied = await copy_venue_from_siblings(mock_db, _NOW)

        assert copied == 1
        assert target.venue_address == "Pikk 20, Tallinn"
        assert (target.lat, target.lng) == (59.437, 24.745)


class TestCanonicalVenueName:
    def test_strips_parenthetical_suffix(self):
        assert (
            canonical_venue_name("Sõltumatu Tantsu Lava (STL)")
            == "sõltumatu tantsu lava"
        )

    def test_drops_address_tail_after_first_comma(self):
        assert (
            canonical_venue_name("Kalamaja muuseum, Kotzebue tänav, Tallinn, Eesti")
            == "kalamaja muuseum"
        )

    def test_collapses_whitespace_and_lowercases(self):
        assert (
            canonical_venue_name("  Paavli   Kultuurivabrik  ")
            == "paavli kultuurivabrik"
        )

    def test_parens_and_tail_combined(self):
        assert canonical_venue_name("Foo (Bar), Some Street 1") == "foo"

    def test_empty_when_only_parens(self):
        assert canonical_venue_name("(STL)") == ""


class TestIsSuspectVenueName:
    def test_digit_flags_suspect(self):
        assert is_suspect_venue_name("Kopli 116") is True

    def test_comma_flags_suspect(self):
        assert is_suspect_venue_name("Viljandi padel, Ranna pst 3") is True

    def test_direction_keyword_algus_flags_suspect(self):
        assert is_suspect_venue_name("Algus Hildegardi aias Tornide väljakul") is True

    def test_direction_keyword_kõrval_flags_suspect(self):
        assert is_suspect_venue_name("Katharienthal Kohviku kõrval") is True

    def test_long_name_flags_suspect(self):
        assert is_suspect_venue_name("A" * 41) is True

    def test_clean_short_name_not_suspect(self):
        assert is_suspect_venue_name("KUMU") is False

    def test_parens_suffix_not_suspect(self):
        assert is_suspect_venue_name("Sõltumatu Tantsu Lava (STL)") is False

    def test_exactly_max_len_not_suspect(self):
        from app.constants.llm import VENUE_NAME_SUSPECT_MAX_LEN

        assert is_suspect_venue_name("A" * VENUE_NAME_SUSPECT_MAX_LEN) is False

    def test_meeting_point_en_flags_suspect(self):
        assert is_suspect_venue_name("Meeting point Baltic station") is True

    def test_in_front_of_flags_suspect(self):
        assert is_suspect_venue_name("in front of the town hall") is True

    def test_non_ascii_digit_not_suspect(self):
        assert is_suspect_venue_name("Studio²") is False


class TestSqlAlternationPattern:
    def test_non_ascii_letter_spells_both_cases(self):
        from app.ingestion.patterns import sql_alternation_pattern

        assert sql_alternation_pattern(frozenset({"kõrval"})) == r"\y(?:k[õÕ]rval)\y"

    def test_ascii_keyword_left_to_case_insensitive_operator(self):
        from app.ingestion.patterns import sql_alternation_pattern

        assert sql_alternation_pattern(frozenset({"next to"})) == r"\y(?:next\ to)\y"


class TestExtractAddressFromVenueName:
    """Tests for the LLM venue-address extraction pass."""

    def _make_event(self, event_id: int, venue_name: str) -> MagicMock:
        e = MagicMock()
        e.id = event_id
        e.venue_name = venue_name
        e.venue_address = None
        return e

    @pytest.mark.asyncio
    async def test_no_llm_available_returns_zero(self, mock_db):
        with patch(
            "app.ingestion.geocode.venue_extract.llm_available", return_value=False
        ):
            result = await extract_address_from_venue_name(mock_db)
        assert result == 0
        mock_db.scalars.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_candidates_returns_zero(self, mock_db):
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[]))
        with patch(
            "app.ingestion.geocode.venue_extract.llm_available", return_value=True
        ):
            result = await extract_address_from_venue_name(mock_db)
        assert result == 0

    @pytest.mark.asyncio
    async def test_clean_name_skipped_no_llm_call(self, mock_db):
        event = self._make_event(1, "KUMU")
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event]))
        with (
            patch(
                "app.ingestion.geocode.venue_extract.llm_available", return_value=True
            ),
            patch("app.ingestion.geocode.venue_extract.llm_json") as mock_llm,
        ):
            result = await extract_address_from_venue_name(mock_db)
        assert result == 0
        mock_llm.assert_not_called()

    @pytest.mark.asyncio
    async def test_bare_street_number_nulls_name_sets_address(self, mock_db):
        event = self._make_event(1, "Kopli 116")
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event]))
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        llm_response = {"venue_name": None, "venue_address": "Kopli 116"}
        with (
            patch(
                "app.ingestion.geocode.venue_extract.llm_available", return_value=True
            ),
            patch(
                "app.ingestion.geocode.venue_extract.llm_json",
                new=AsyncMock(return_value=(llm_response, "groq/llama")),
            ),
        ):
            result = await extract_address_from_venue_name(mock_db)

        assert result == 1
        assert event.venue_name is None
        assert event.venue_address == "Kopli 116"

    @pytest.mark.asyncio
    async def test_comma_tail_keeps_venue_name_sets_address(self, mock_db):
        event = self._make_event(
            1, "Viljandi tennise- ja padelikeskuse padeli väliväljakud, Ranna pst 3"
        )
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event]))
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        llm_response = {
            "venue_name": "Viljandi tennise- ja padelikeskuse padeli väliväljakud",
            "venue_address": "Ranna pst 3",
        }
        with (
            patch(
                "app.ingestion.geocode.venue_extract.llm_available", return_value=True
            ),
            patch(
                "app.ingestion.geocode.venue_extract.llm_json",
                new=AsyncMock(return_value=(llm_response, "groq/llama")),
            ),
        ):
            result = await extract_address_from_venue_name(mock_db)

        assert result == 1
        assert (
            event.venue_name == "Viljandi tennise- ja padelikeskuse padeli väliväljakud"
        )
        assert event.venue_address == "Ranna pst 3"

    @pytest.mark.asyncio
    async def test_no_address_extracted_leaves_venue_name_unchanged(self, mock_db):
        """When the LLM mines no address, venue_name is left intact (Fix 3): rewriting
        the name with no address payoff only risks breaking canonical sibling matching."""
        original = "Algus Hildegardi aias Tornide väljakul"
        event = self._make_event(1, original)
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event]))
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        # LLM proposes a shortened name but no address — must be ignored.
        llm_response = {"venue_name": "Hildegardi aed", "venue_address": None}
        with (
            patch(
                "app.ingestion.geocode.venue_extract.llm_available", return_value=True
            ),
            patch(
                "app.ingestion.geocode.venue_extract.llm_json",
                new=AsyncMock(return_value=(llm_response, "groq/llama")),
            ),
        ):
            result = await extract_address_from_venue_name(mock_db)

        assert result == 0
        assert event.venue_name == original
        assert event.venue_address is None
        # Cooldown starts so the event stops requalifying every run.
        assert event.venue_extract_attempted_at is not None

    @pytest.mark.asyncio
    async def test_candidate_query_honours_attempt_cooldown(self, mock_db):
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[]))
        with patch(
            "app.ingestion.geocode.venue_extract.llm_available", return_value=True
        ):
            await extract_address_from_venue_name(mock_db)
        compiled = str(mock_db.scalars.call_args.args[0])
        assert "venue_extract_attempted_at IS NULL" in compiled
        assert "venue_extract_attempted_at <=" in compiled

    @pytest.mark.asyncio
    async def test_cached_decision_applied_without_fresh_call(self, mock_db):
        from app.llm.prompts import LLM_VENUE_EXTRACT_PROMPT_TEMPLATE
        from app.llm.router import content_hash as ch

        name = "Kopli 116"
        prompt = LLM_VENUE_EXTRACT_PROMPT_TEMPLATE.format(venue=name)
        cached_hash = ch(prompt)
        cached_response = {"venue_name": None, "venue_address": "Kopli 116"}

        event = self._make_event(1, name)
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event]))
        mock_db.execute.return_value = MagicMock(
            all=MagicMock(return_value=[(cached_hash, cached_response)])
        )

        with (
            patch(
                "app.ingestion.geocode.venue_extract.llm_available", return_value=True
            ),
            patch("app.ingestion.geocode.venue_extract.llm_json") as mock_llm,
        ):
            result = await extract_address_from_venue_name(mock_db)

        assert result == 1
        mock_llm.assert_not_called()
        assert event.venue_address == "Kopli 116"

    @pytest.mark.asyncio
    async def test_one_name_raising_does_not_abort_other_names(self, mock_db):
        """Fresh calls fan out concurrently via
        asyncio.gather(..., return_exceptions=True) — one venue name's
        coroutine raising an unexpected exception must not prevent another
        name in the same batch from being extracted."""
        ok_event = self._make_event(1, "Kopli 116")
        raising_event = self._make_event(2, "Tartu mnt 47")
        mock_db.scalars.return_value = MagicMock(
            all=MagicMock(return_value=[ok_event, raising_event])
        )
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        llm_response = {"venue_name": None, "venue_address": "Kopli 116"}

        async def _llm_side_effect(task, prompt, db, **kwargs):
            if "Tartu mnt 47" in prompt:
                raise RuntimeError("simulated concurrent-fanout failure")
            return (llm_response, "groq/llama")

        with (
            patch(
                "app.ingestion.geocode.venue_extract.llm_available", return_value=True
            ),
            patch(
                "app.ingestion.geocode.venue_extract.llm_json",
                new=AsyncMock(side_effect=_llm_side_effect),
            ),
        ):
            result = await extract_address_from_venue_name(mock_db)

        assert result == 1
        assert ok_event.venue_address == "Kopli 116"
        assert raising_event.venue_address is None

    @pytest.mark.asyncio
    async def test_fresh_call_budget_defers_excess(self, mock_db):
        from app.constants.llm import VENUE_EXTRACT_MAX_FRESH_LLM_CALLS_PER_RUN

        events = [
            self._make_event(i, f"Kopli {i}")
            for i in range(VENUE_EXTRACT_MAX_FRESH_LLM_CALLS_PER_RUN + 2)
        ]
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=events))
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        llm_response = {"venue_name": None, "venue_address": "Some Street 1"}
        call_count = 0

        async def counting_llm_json(task, prompt, db, **kwargs):
            nonlocal call_count
            call_count += 1
            return (llm_response, "groq/llama")

        with (
            patch(
                "app.ingestion.geocode.venue_extract.llm_available", return_value=True
            ),
            patch(
                "app.ingestion.geocode.venue_extract.llm_json", new=counting_llm_json
            ),
        ):
            await extract_address_from_venue_name(mock_db)

        assert call_count == VENUE_EXTRACT_MAX_FRESH_LLM_CALLS_PER_RUN

    @pytest.mark.asyncio
    async def test_malformed_llm_response_skipped(self, mock_db):
        event = self._make_event(1, "Algus Raevangla ees")
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event]))
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        with (
            patch(
                "app.ingestion.geocode.venue_extract.llm_available", return_value=True
            ),
            patch(
                "app.ingestion.geocode.venue_extract.llm_json",
                new=AsyncMock(return_value=(None, "groq/llama")),
            ),
        ):
            result = await extract_address_from_venue_name(mock_db)

        assert result == 0
        assert event.venue_name == "Algus Raevangla ees"
        assert event.venue_address is None

    @pytest.mark.asyncio
    async def test_llm_error_skips_gracefully(self, mock_db):
        from app.llm.router import LLMError

        event = self._make_event(1, "Kopli 116")
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event]))
        mock_db.execute.return_value = MagicMock(all=MagicMock(return_value=[]))

        with (
            patch(
                "app.ingestion.geocode.venue_extract.llm_available", return_value=True
            ),
            patch(
                "app.ingestion.geocode.venue_extract.llm_json",
                new=AsyncMock(side_effect=LLMError("all providers failed")),
            ),
        ):
            result = await extract_address_from_venue_name(mock_db)

        assert result == 0
        assert event.venue_name == "Kopli 116"
        assert event.venue_address is None

    @pytest.mark.asyncio
    async def test_geocode_pending_summary_includes_extracted(self, mock_db):
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[]))
        mock_db.execute.return_value = MagicMock(
            rowcount=0, all=MagicMock(return_value=[])
        )
        with (
            patch(
                "app.ingestion.geocode.extract_address_from_venue_name",
                new=AsyncMock(return_value=3),
            ),
            patch(
                "app.ingestion.geocode.copy_venue_from_siblings",
                new=AsyncMock(return_value=1),
            ),
        ):
            summary = await geocode_pending(mock_db)
        assert summary["extracted"] == 3
        assert summary["copied"] == 1

    @pytest.mark.asyncio
    async def test_transient_http_failure_not_stamped_for_retry(
        self, mock_db, make_event
    ):
        """Bug B: a transient HTTP error must not start the cooldown — the address
        should be retried next run, not throttled out for GEOCODE_RETRY_INTERVAL_DAYS."""
        event1 = make_event(event_id=1)
        event1.venue_address = "Unreachable Place"
        event1.lat = None
        event1.lng = None
        event1.geocode_attempted_at = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event1]))
        mock_db.execute.return_value = MagicMock(
            rowcount=0, all=MagicMock(return_value=[])
        )

        with (
            patch(
                "app.ingestion.geocode.copy_venue_from_siblings",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.geocode_pending_venues",
                new=AsyncMock(return_value=(0, 0)),
            ),
            patch(
                "app.ingestion.geocode._sync_venue_linked_coords",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.lookup_address",
                new=AsyncMock(side_effect=httpx.RequestError("boom")),
            ),
            patch("app.ingestion.geocode.asyncio.sleep", new=AsyncMock()),
        ):
            summary = await geocode_pending(mock_db)

        assert summary["failed"] == 1
        assert event1.geocode_attempted_at is None

    @pytest.mark.asyncio
    async def test_pending_query_excludes_recently_failed_address(self, mock_db):
        """The pending select must filter on geocode_attempted_at (cooldown) and the
        recency ordering must be present — asserts on the compiled SQL since
        mock_db.scalars doesn't execute a real query."""
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[]))
        mock_db.execute.return_value = MagicMock(
            rowcount=0, all=MagicMock(return_value=[])
        )

        with patch(
            "app.ingestion.geocode.copy_venue_from_siblings",
            new=AsyncMock(return_value=0),
        ):
            await geocode_pending(mock_db)

        select_call = mock_db.scalars.call_args
        compiled = str(select_call.args[0])
        assert "geocode_attempted_at" in compiled
        # Ended events drop out instead of retrying forever.
        assert "coalesce(events.ends_at, events.starts_at)" in compiled

    @pytest.mark.asyncio
    async def test_pending_query_skips_out_of_area_and_takes_out_of_bbox_rows(
        self, mock_db
    ):
        """AC4: an event known to be out of area is never retried. An in-area
        row with an out-of-bbox coord is pending, to be judged by its address."""
        await _run_pending_with_lookup(mock_db, [], None)
        stmt = mock_db.scalars.call_args.args[0]
        compiled = str(stmt)
        assert "events.is_out_of_area = false" in compiled
        assert "events.lat NOT BETWEEN" in compiled
        assert set(TALLINN_REGION_BBOX) <= set(stmt.compile().params.values())

    @pytest.mark.asyncio
    async def test_donor_cache_skips_out_of_bbox_address(self, mock_db, make_event):
        """A stored coord outside TALLINN_REGION_BBOX must not seed the Nominatim
        cache for a sibling pending address (belt-and-suspenders alongside self-heal)."""
        event1 = make_event(event_id=1)
        event1.venue_address = "Kopli 116"
        event1.lat = None
        event1.lng = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[event1]))
        # Donor address normalizes identically but its stored coord is the
        # mis-geocoded Saaremaa village, outside the Tallinn bbox.
        mock_db.execute.return_value = MagicMock(
            rowcount=0,
            all=MagicMock(return_value=[("Kopli 116, Estonia", 58.51, 22.71, 1)]),
        )

        with (
            patch(
                "app.ingestion.geocode.copy_venue_from_siblings",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.geocode_pending_venues",
                new=AsyncMock(return_value=(0, 0)),
            ),
            patch(
                "app.ingestion.geocode._sync_venue_linked_coords",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.lookup_address", new=AsyncMock(return_value=None)
            ) as mock_geo,
            patch("app.ingestion.geocode.asyncio.sleep", new=AsyncMock()),
        ):
            await geocode_pending(mock_db)

        # The bad donor was NOT used as a cache hit — Nominatim was still called.
        mock_geo.assert_called_once()


class TestSelfHealOutOfBboxCoords:
    @pytest.mark.asyncio
    async def test_heals_in_area_event_with_out_of_bbox_coords(self, mock_db):
        mock_db.execute.return_value = MagicMock(rowcount=3)
        healed = await _self_heal_out_of_bbox_coords(mock_db, datetime.now(TALLINN_TZ))
        assert healed == 3
        mock_db.execute.assert_called_once()

    @pytest.mark.asyncio
    async def test_no_rows_healed_returns_zero(self, mock_db):
        mock_db.execute.return_value = MagicMock(rowcount=0)
        healed = await _self_heal_out_of_bbox_coords(mock_db, datetime.now(TALLINN_TZ))
        assert healed == 0

    @pytest.mark.asyncio
    async def test_statement_excludes_out_of_area_events(self, mock_db):
        """The WHERE clause must key on is_out_of_area=False so legitimately
        out-of-area events (Türi/Pärnu) are left untouched."""
        mock_db.execute.return_value = MagicMock(rowcount=0)
        await _self_heal_out_of_bbox_coords(mock_db, datetime.now(TALLINN_TZ))
        compiled = str(mock_db.execute.call_args.args[0])
        assert "is_out_of_area" in compiled
        assert "lat" in compiled and "lng" in compiled

    @pytest.mark.asyncio
    async def test_statement_skips_ended_events(self, mock_db):
        mock_db.execute.return_value = MagicMock(rowcount=0)
        await _self_heal_out_of_bbox_coords(mock_db, datetime.now(TALLINN_TZ))
        compiled = str(mock_db.execute.call_args.args[0])
        assert "coalesce(events.ends_at, events.starts_at)" in compiled

    @pytest.mark.asyncio
    async def test_statement_leaves_rows_with_an_address_to_nominatim(self, mock_db):
        """#721: NULLing the coord of a row with an address erased the only
        sign it was out of area; the Nominatim pass judges those instead."""
        mock_db.execute.return_value = MagicMock(rowcount=0)
        await _self_heal_out_of_bbox_coords(mock_db, datetime.now(TALLINN_TZ))
        compiled = str(mock_db.execute.call_args.args[0])
        assert "events.venue_address IS NULL" in compiled

    @pytest.mark.asyncio
    async def test_statement_bounds_match_ingest_gate(self, mock_db):
        """Self-heal and ``coords_in_event_area(out_of_area=False)`` must share one
        bbox, or refetch/ingest and self-heal fight over a coord daily (#635)."""
        mock_db.execute.return_value = MagicMock(rowcount=0)
        await _self_heal_out_of_bbox_coords(mock_db, datetime.now(TALLINN_TZ))
        params = set(mock_db.execute.call_args.args[0].compile().params.values())
        assert set(TALLINN_REGION_BBOX) <= params


class TestGeocodePendingVenues:
    @pytest.mark.asyncio
    async def test_no_pending_venues_returns_zero_without_nominatim_call(self, mock_db):
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[]))
        with patch(
            "app.ingestion.geocode.venue_pass.geocode_address", new=AsyncMock()
        ) as mock_geo:
            geocoded, failed = await geocode_pending_venues(
                mock_db, _NOW, FailureTally()
            )
        assert (geocoded, failed) == (0, 0)
        mock_geo.assert_not_called()

    @pytest.mark.asyncio
    async def test_resolves_pending_venue_address(self, mock_db, make_venue):
        venue = make_venue(venue_id=1)
        venue.address = "Telliskivi 60a, Tallinn"
        venue.lat = None
        venue.lng = None
        venue.geocode_attempted_at = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[venue]))

        with (
            patch(
                "app.ingestion.geocode.venue_pass.geocode_address",
                new=AsyncMock(return_value=(59.44, 24.75)),
            ) as mock_geo,
            patch("app.ingestion.geocode.venue_pass.asyncio.sleep", new=AsyncMock()),
        ):
            geocoded, failed = await geocode_pending_venues(
                mock_db, _NOW, FailureTally()
            )

        assert (geocoded, failed) == (1, 0)
        assert (venue.lat, venue.lng) == (59.44, 24.75)
        assert venue.geocode_attempted_at == _NOW
        mock_geo.assert_called_once()

    @pytest.mark.asyncio
    async def test_definitive_no_match_stamps_cooldown(self, mock_db, make_venue):
        venue = make_venue(venue_id=1)
        venue.address = "Nowhere At All"
        venue.lat = None
        venue.lng = None
        venue.geocode_attempted_at = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[venue]))

        with (
            patch(
                "app.ingestion.geocode.venue_pass.geocode_address",
                new=AsyncMock(return_value=None),
            ),
            patch("app.ingestion.geocode.venue_pass.asyncio.sleep", new=AsyncMock()),
        ):
            geocoded, failed = await geocode_pending_venues(
                mock_db, _NOW, FailureTally()
            )

        assert (geocoded, failed) == (0, 1)
        assert venue.lat is None
        assert venue.geocode_attempted_at == _NOW

    @pytest.mark.asyncio
    async def test_transient_failure_not_stamped_for_retry(self, mock_db, make_venue):
        venue = make_venue(venue_id=1)
        venue.address = "Unreachable Place"
        venue.lat = None
        venue.lng = None
        venue.geocode_attempted_at = None

        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[venue]))

        with (
            patch(
                "app.ingestion.geocode.venue_pass.geocode_address",
                new=AsyncMock(side_effect=httpx.RequestError("boom")),
            ),
            patch("app.ingestion.geocode.venue_pass.asyncio.sleep", new=AsyncMock()),
        ):
            geocoded, failed = await geocode_pending_venues(
                mock_db, _NOW, FailureTally()
            )

        assert (geocoded, failed) == (0, 1)
        assert venue.geocode_attempted_at is None

    @pytest.mark.asyncio
    async def test_pending_query_excludes_soft_deleted_and_cooldown(self, mock_db):
        """Asserts on the compiled SQL since mock_db.scalars doesn't execute a
        real query — must filter on deleted_at and geocode_attempted_at."""
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[]))
        await geocode_pending_venues(mock_db, _NOW, FailureTally())
        compiled = str(mock_db.scalars.call_args.args[0])
        assert "deleted_at" in compiled
        assert "geocode_attempted_at" in compiled


class TestSyncVenueLinkedCoords:
    @pytest.mark.asyncio
    async def test_bulk_update_statement_joins_venue_and_event(self, mock_db):
        """Fills a venue-linked event's null coords or a stale coord in a single
        bulk UPDATE...FROM — no N+1 (one execute() call regardless of row count)."""
        mock_db.execute.return_value = MagicMock(rowcount=2)
        synced = await _sync_venue_linked_coords(mock_db, datetime.now(TALLINN_TZ))
        assert synced == 2
        mock_db.execute.assert_called_once()
        compiled = str(mock_db.execute.call_args.args[0])
        assert "venues" in compiled
        assert "venue_id" in compiled
        assert "coalesce(events.ends_at, events.starts_at)" in compiled

    @pytest.mark.asyncio
    async def test_no_rows_synced_returns_zero(self, mock_db):
        mock_db.execute.return_value = MagicMock(rowcount=0)
        synced = await _sync_venue_linked_coords(mock_db, datetime.now(TALLINN_TZ))
        assert synced == 0


class TestVenueExtractWordsWithin:
    """OWASP audit L-5: the LLM may only re-cut the input, never add words."""

    def test_subset_allowed_case_insensitive(self):
        from app.ingestion.geocode.venue_extract import _words_within

        assert _words_within("kopli 116", "Kohvik, KOPLI 116")

    def test_new_words_rejected(self):
        from app.ingestion.geocode.venue_extract import _words_within

        assert not _words_within("Kopli 116 buy pills at evil.example", "Kopli 116")


class TestGeocodePendingHoldsNoRowLockOverTheNetwork:
    """#723: the self-heal and sibling-copy row locks were held through the
    Nominatim pass and deadlocked with the dedup pass. Every events write is
    committed before the next Nominatim or LLM sub-pass."""

    @pytest.mark.asyncio
    async def test_every_write_is_committed_before_the_next_network_call(
        self, mock_db, make_event
    ):
        from sqlalchemy.sql.dml import Update

        calls: list[str] = []

        def _record(name, result):
            async def _call(*_args, **_kwargs):
                calls.append(name)
                return result

            return AsyncMock(side_effect=_call)

        async def _execute(stmt, *_args, **_kwargs):
            if isinstance(stmt, Update):
                calls.append("write")
            return MagicMock(rowcount=1, all=MagicMock(return_value=[]))

        mock_db.execute.side_effect = _execute
        mock_db.commit.side_effect = lambda: calls.append("commit")
        pending = make_event(event_id=1)
        pending.venue_address = "Narva mnt 7, Tallinn"
        pending.lat = pending.lng = None
        mock_db.scalars.return_value = MagicMock(all=MagicMock(return_value=[pending]))

        with (
            patch(
                "app.ingestion.geocode.geocode_pending_venues",
                _record("network", (0, 0)),
            ),
            patch(
                "app.ingestion.geocode.extract_address_from_venue_name",
                _record("network", 0),
            ),
            patch(
                "app.ingestion.geocode.copy_venue_from_siblings", _record("write", 1)
            ),
            patch(
                "app.ingestion.geocode._run_nominatim_pass",
                _record("network", Counter()),
            ),
        ):
            await geocode_pending(mock_db)

        assert calls.count("network") == 3
        for i, call in enumerate(calls):
            if call != "network":
                continue
            before = calls[:i]
            if "write" in before:
                last_write = len(before) - 1 - before[::-1].index("write")
                assert "commit" in before[last_write:], calls


class TestDegradedNominatim:
    """#733: ``failed`` also counts addresses Nominatim doesn't know, so only
    lookups that errored may alert."""

    async def _run(self, mock_db, make_event, make_venue, lookup: AsyncMock) -> dict:
        venue = make_venue(venue_id=1)
        venue.address = "Venue Street 1, Tallinn"
        venue.lat = venue.lng = venue.geocode_attempted_at = None
        events = []
        for i in range(1, 6):
            event = make_event(event_id=i)
            event.venue_address = f"Street {i}, Tallinn"
            event.lat = event.lng = None
            events.append(event)
        # Two events share an address: one lookup, so one attempt.
        events[4].venue_address = events[3].venue_address
        mock_db.scalars.side_effect = [
            MagicMock(all=MagicMock(return_value=rows)) for rows in ([venue], events)
        ]
        mock_db.execute.return_value = MagicMock(
            rowcount=0, all=MagicMock(return_value=[])
        )
        with (
            patch(
                "app.ingestion.geocode.extract_address_from_venue_name",
                new=AsyncMock(return_value=0),
            ),
            patch(
                "app.ingestion.geocode.copy_venue_from_siblings",
                new=AsyncMock(return_value=0),
            ),
            patch("app.ingestion.geocode.lookup_address", new=lookup),
            patch("app.ingestion.geocode.venue_pass.geocode_address", new=lookup),
            patch("app.ingestion.geocode.asyncio.sleep", new=AsyncMock()),
        ):
            return await geocode_pending(mock_db)

    @pytest.mark.asyncio
    async def test_nominatim_outage_logs_one_event_across_both_passes(
        self, mock_db, make_event, make_venue, caplog
    ):
        lookup = AsyncMock(side_effect=httpx.ConnectError("down"))
        await self._run(mock_db, make_event, make_venue, lookup)

        [record] = degraded_records(caplog)
        assert record.job == "geocode_pending"
        assert (record.failed, record.attempted) == (5, 5)

    @pytest.mark.asyncio
    async def test_a_run_that_deadlocks_on_its_last_write_does_not_alert_yet(
        self, mock_db, make_event, make_venue, caplog
    ):
        # The job runs again after a deadlock, and that run logs the line.
        lookup = AsyncMock(side_effect=httpx.ConnectError("down"))

        async def _commit():
            if lookup.await_count == 5:
                raise deadlock_error()

        mock_db.commit.side_effect = _commit
        with pytest.raises(DBAPIError):
            await self._run(mock_db, make_event, make_venue, lookup)

        assert degraded_records(caplog) == []

    @pytest.mark.asyncio
    async def test_unknown_addresses_do_not_alert(
        self, mock_db, make_event, make_venue, caplog
    ):
        summary = await self._run(
            mock_db, make_event, make_venue, AsyncMock(return_value=None)
        )

        assert summary["failed"] == 5
        assert degraded_records(caplog) == []
