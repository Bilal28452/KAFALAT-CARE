"""Legacy field shim required by historical migrations.

KC identifier fields are removed from active models. This class remains only
so Django can import already-applied migration definitions.
"""
from django.db import models


class KCIdentifierField(models.OneToOneField):
    pass
