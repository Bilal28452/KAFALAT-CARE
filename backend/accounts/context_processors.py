from .views import get_dashboard_nav_items, get_dashboard_management_sections, determine_active_section
from .models import AccountProfile
from sponsorships.communication_context import communication_badges


def dashboard_nav(request):
    nav_items = get_dashboard_nav_items(request)
    active_section = determine_active_section(request)
    active_nav_item = next((item for item in nav_items if item['id'] == active_section), nav_items[0])
    # Pass request to get_dashboard_management_sections
    active_management_section = next((section for section in get_dashboard_management_sections(request) if section['id'] == active_section), None)
    
    if request.user.is_authenticated:
        admin_name = request.user.get_full_name() or request.user.username or 'Admin'
        initials = ''.join(part[0] for part in admin_name.split()[:2]).upper() or 'AD'
        profile = getattr(request.user, 'account_profile', None)
        account_role = profile.role if profile else (
            AccountProfile.ROLE_ADMIN if request.user.is_superuser else ''
        )
    else:
        admin_name = 'Guest'
        initials = 'GU'
        account_role = ''

    role_labels = {
        AccountProfile.ROLE_ADMIN: 'Administrator',
        AccountProfile.ROLE_STAFF: 'Staff Member',
        AccountProfile.ROLE_SPONSOR: 'Sponsor',
        AccountProfile.ROLE_DONOR: 'Donor',
        AccountProfile.ROLE_CHILD: 'Child',
    }
    
    path = request.path
    show_dashboard_nav = any(
        path.startswith(prefix) for prefix in (
            '/children/', '/donations/', '/sponsorships/', '/staff_management/', '/dashboard',
        )
    ) and request.user.is_authenticated

    return {
        **communication_badges(request.user),
        'show_dashboard_nav': show_dashboard_nav,
        'nav_items': nav_items,
        'active_section': active_section,
        'active_nav_item': active_nav_item,
        'active_management_section': active_management_section,
        'page_title': active_nav_item['label'],
        'admin_name': admin_name,
        'admin_role': role_labels.get(account_role, 'Administrator'),
        'account_role': account_role,
        'user_initials': initials[:2],
    }