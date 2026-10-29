"""The login-event prune never deletes history the detector still reads: both of its floors, the procedure's and
the worker setting's, cover the detector's longest look-back over login events."""

import re

from annotated_types import Ge

from rada.core.settings import Settings
from rada.security.detect import NEW_COUNTRY_DAYS

PRUNE = Settings.model_fields["db_dir"].default / "procs" / "identity" / "255_job_prune_login_events.sql"


def test_the_login_event_keep_floors_cover_the_detectors_look_back():
    sql = re.search(r"p_keep not between interval '(\d+) days'", PRUNE.read_text(encoding="utf-8"))
    field = Settings.model_fields["worker_login_events_keep_days"]
    (setting,) = [m.ge for m in field.metadata if isinstance(m, Ge)]
    assert min(int(sql.group(1)), setting) >= NEW_COUNTRY_DAYS
