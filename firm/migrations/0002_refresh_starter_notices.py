"""Refresh only verbatim, unapproved starter drafts. Preserve the entire consent archive."""
import hashlib

from django.db import migrations
from django.utils import timezone

from firm.notice_drafts_v2 import NOTICES, VERSION


# Digests of the original seed's (title, introduction, body). Never replace staff edits.
ORIGINAL = {
    "accessibility": "12a268077e036328e5e37a153b07e8b0f02b431bad33959ae5ba98a5e25d7c0b",
    "cookies": "9c781aff083ab7607cac956f2a71861a49082d042c195483fc5981219f022463",
    "disclaimer": "d56649552ac9e7e50ef3d7897ec287dae4a8f390a75b9e005e2e8c9c3b370ca8",
    "privacy": "39b971d53aafdf3a008199665212e07ea09e7e02557a99d38ca65b91e86df27f",
    "terms": "4b961a7a446c543fa89f38f70658a03f7e787839df90561e75e2c665e6e9e1c9",
}


def refresh_drafts(apps, schema_editor):
    alias = schema_editor.connection.alias
    documents = apps.get_model("firm", "LegalDocument").objects.using(alias)
    revisions = apps.get_model("firm", "LegalRevision").objects.using(alias)
    for doc in documents.select_for_update().filter(version="1.0", reviewed=False):
        current = (doc.title, doc.introduction, doc.body)
        if hashlib.sha256(repr(current).encode()).hexdigest() != ORIGINAL.get(doc.kind):
            continue
        history = revisions.filter(kind=doc.kind)
        if history.exclude(version="1.0").exists() or not history.filter(
            version="1.0", effective_date=doc.effective_date, title=doc.title,
            introduction=doc.introduction, body=doc.body,
        ).exists():
            continue
        doc.title, doc.introduction, doc.body = NOTICES[doc.kind]
        doc.version = VERSION
        doc.effective_date = timezone.localdate()
        doc.save(using=alias)
        revisions.create(kind=doc.kind, version=VERSION, title=doc.title,
                         introduction=doc.introduction, body=doc.body,
                         effective_date=doc.effective_date)


class Migration(migrations.Migration):
    dependencies = [("firm", "0001_initial")]
    # Rolling back code cannot undo notices already accepted by visitors.
    operations = [migrations.RunPython(refresh_drafts, migrations.RunPython.noop)]
