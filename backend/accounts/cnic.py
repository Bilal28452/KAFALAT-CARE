import re

from django.core.exceptions import ValidationError


CNIC_REQUIRED_ROLES = frozenset({'staff', 'sponsor'})
CNIC_PATTERN = re.compile(r'(\d{5})-?(\d{7})-?(\d)')


def normalize_cnic(value, *, required=False):
    value = str(value or '').strip()
    if not value:
        if required:
            raise ValidationError('CNIC is required for staff and sponsor accounts.')
        return ''

    match = CNIC_PATTERN.fullmatch(value)
    if not match:
        raise ValidationError('Enter a valid 13-digit CNIC, for example 12345-1234567-1.')
    return f'{match.group(1)}-{match.group(2)}-{match.group(3)}'
