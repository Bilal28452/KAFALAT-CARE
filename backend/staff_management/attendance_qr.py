from django.core import signing


STAFF_ATTENDANCE_QR_SALT = 'staff-management.attendance-qr.v1'


def staff_qr_name(staff_member):
    if staff_member.user_id is None:
        return staff_member.staff_id
    return staff_member.user.get_full_name().strip() or staff_member.user.username


def create_staff_qr_token(staff_member):
    return signing.dumps(
        {
            'version': 1,
            'staff_pk': staff_member.pk,
            'staff_id': staff_member.staff_id,
            'name': staff_qr_name(staff_member),
        },
        salt=STAFF_ATTENDANCE_QR_SALT,
        compress=True,
    )


def load_staff_qr_token(token):
    return signing.loads(token, salt=STAFF_ATTENDANCE_QR_SALT)
