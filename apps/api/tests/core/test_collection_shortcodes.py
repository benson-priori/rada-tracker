"""Rada's collection shortcodes against the published SQL surface, offline, once adapters' core batch lands."""

from uuid import uuid4

import pytest

from rada.core.collection_shortcodes import CollectionShortcode, CollectionShortcodes
from tests.contract import RecordingDb, assert_matches_type, grants, signatures

pytestmark = pytest.mark.skipif(
    "core.collection_shortcode_add" not in signatures(), reason="the collection shortcodes have not landed"
)

ACTOR = uuid4()


async def test_every_shortcode_call_is_on_the_contract_and_every_procedure_is_wrapped():
    db = RecordingDb("rada_api")
    s = CollectionShortcodes(db)
    await s.collection_shortcode_add(ACTOR, "5123456", "paybill", "Rada billing")
    await s.collection_shortcode_set_advertised(ACTOR, "5123456", True, 1)
    await s.collection_shortcode_advertise_approve(ACTOR, "5123456", True, "proven at the billing door", 2)
    await s.collection_shortcode_retire(ACTOR, "5123456", True, "moving to a new paybill", 3)
    await s.collection_shortcode_retire_approve(ACTOR, "5123456", True, "agreed", 4)
    granted = {fn for (fn, _), roles in grants().items() if fn.startswith("core.collection_shortcode_")}
    assert {fn for fn, _ in db.calls} == granted
    assert all(roles == {"rada_api"} for (fn, _), roles in grants().items() if fn in granted)


def test_the_model_matches_the_published_shape():
    assert_matches_type(CollectionShortcode, "core.collection_shortcode_t")
