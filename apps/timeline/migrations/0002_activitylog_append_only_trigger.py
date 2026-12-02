"""Migration PostgreSQL : verrouille timeline_activitylog en ajout seul (append-only) via trigger."""

from django.db import migrations


FORWARD_SQL = """
CREATE OR REPLACE FUNCTION prevent_activitylog_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'timeline_activitylog est strictement append-only : % interdit.', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_activitylog_immutable ON timeline_activitylog;
CREATE TRIGGER trg_activitylog_immutable
BEFORE UPDATE OR DELETE ON timeline_activitylog
FOR EACH ROW
EXECUTE FUNCTION prevent_activitylog_mutation();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS trg_activitylog_immutable ON timeline_activitylog;
DROP FUNCTION IF EXISTS prevent_activitylog_mutation();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("timeline", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
