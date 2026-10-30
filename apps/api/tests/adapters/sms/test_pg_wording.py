import logging

from rada.adapters.sms.wording import CATALOGUE, SmsWordings


async def test_on_postgres_every_catalogue_key_has_a_row_holding_its_seed_and_no_row_lacks_a_key(admin):
    rows = await admin.fetch("select key, body, guarded, version from core.sms_wordings")
    assert {r["key"]: r["body"] for r in rows} == {key: w.seed for key, w in CATALOGUE.items()}
    assert {r["key"] for r in rows if r["guarded"]} == {key for key, w in CATALOGUE.items() if w.guarded}
    assert {r["version"] for r in rows} == {1}


async def test_on_postgres_each_seed_is_version_one_of_its_history_with_no_author(admin):
    rows = await admin.fetch("select key, body, updated_by from core.sms_wording_versions where version = 1")
    assert {r["key"]: r["body"] for r in rows} == {key: w.seed for key, w in CATALOGUE.items()}
    assert {r["updated_by"] for r in rows} == {None}


async def test_on_postgres_both_senders_read_every_seeded_wording_without_falling_back(api_db, worker_db, caplog):
    caplog.set_level(logging.WARNING, logger="rada.adapters.sms.wording")
    for db in (api_db, worker_db):
        wordings = SmsWordings(db)
        for key, wording in CATALOGUE.items():
            assert await wordings.template(key) == wording.seeded
    assert not caplog.records
