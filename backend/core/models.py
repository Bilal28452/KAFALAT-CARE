from django.core.exceptions import ValidationError
from django.db import models


class KCIdentifierQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError('KC identifiers cannot be changed.')

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError('KC identifiers cannot be changed.')

    def delete(self):
        raise ValidationError('KC identifiers cannot be deleted.')


class KCIdentifier(models.Model):
    objects = KCIdentifierQuerySet.as_manager()

    @property
    def code(self):
        return f'KC_{self.pk:02d}'

    def save(self, *args, **kwargs):
        if self.pk and type(self)._base_manager.filter(pk=self.pk).exists():
            raise ValidationError('KC identifiers cannot be changed.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('KC identifiers cannot be deleted.')


class KCIdentifierField(models.OneToOneField):
    def pre_save(self, model_instance, add):
        if add:
            if getattr(model_instance, self.attname) is not None:
                raise ValidationError('KC IDs are generated automatically.')
            identifier = KCIdentifier.objects.create()
            setattr(model_instance, self.attname, identifier.pk)
        return super().pre_save(model_instance, add)


class KCIdentifiedQuerySet(models.QuerySet):
    def update(self, **kwargs):
        if 'kc_identifier' in kwargs or 'kc_identifier_id' in kwargs:
            raise ValidationError('A record KC ID cannot be changed.')
        return super().update(**kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        if 'kc_identifier' in fields or 'kc_identifier_id' in fields:
            raise ValidationError('A record KC ID cannot be changed.')
        return super().bulk_update(objs, fields, batch_size=batch_size)


class KCIdentifiedModel(models.Model):
    kc_identifier = KCIdentifierField(
        'core.KCIdentifier',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name='+',
    )
    objects = KCIdentifiedQuerySet.as_manager()

    class Meta:
        abstract = True

    @property
    def kc_id(self):
        if self.kc_identifier_id is None:
            return ''
        return f'KC_{self.kc_identifier_id:02d}'

    def save(self, *args, **kwargs):
        if self._state.adding and self.kc_identifier_id is not None:
            raise ValidationError('KC IDs are generated automatically.')
        if not self._state.adding and self.pk is not None:
            existing_identifier = type(self)._base_manager.filter(
                pk=self.pk,
            ).values_list('kc_identifier_id', flat=True).first()
            if existing_identifier != self.kc_identifier_id:
                raise ValidationError('A record KC ID cannot be changed.')
        super().save(*args, **kwargs)
