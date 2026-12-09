from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.test import RequestFactory, SimpleTestCase, TestCase

from core.pagination import PAGE_SIZE, paginate_queryset
from core.templatetags.record_identifiers import row_serial


class PaginationTests(TestCase):
    def test_pages_are_limited_to_50_and_keep_active_filters(self):
        request = RequestFactory().get('/records/?search=Sam&page=2&status=active')

        page_obj, filter_query = paginate_queryset(request, list(range(120)))

        self.assertEqual(PAGE_SIZE, 50)
        self.assertEqual(len(page_obj), 50)
        self.assertEqual(page_obj.object_list[0], 50)
        self.assertEqual(filter_query, 'search=Sam&status=active')

    def test_custom_page_parameter_preserves_other_table_page(self):
        request = RequestFactory().get(
            '/records/?payments_page=2&contributions_page=4&status=paid'
        )

        page_obj, filter_query = paginate_queryset(
            request,
            list(range(120)),
            page_parameter='payments_page',
        )

        self.assertEqual(page_obj.object_list[0], 50)
        self.assertEqual(filter_query, 'contributions_page=4&status=paid')

    def test_unordered_queryset_fetches_newest_50_records(self):
        user_model = get_user_model()
        user_model.objects.bulk_create([
            user_model(username=f'pagination-user-{index}')
            for index in range(75)
        ])

        page_obj, _ = paginate_queryset(
            RequestFactory().get('/records/'),
            user_model.objects.all(),
        )

        expected_ids = list(
            user_model.objects.order_by('-pk').values_list('pk', flat=True)[:PAGE_SIZE]
        )
        self.assertEqual(len(page_obj), PAGE_SIZE)
        self.assertEqual(
            list(page_obj.object_list.values_list('pk', flat=True)),
            expected_ids,
        )
        self.assertEqual(page_obj.object_list.query.high_mark, PAGE_SIZE)


class RowSerialTests(SimpleTestCase):
    def test_serial_respects_pagination_offset(self):
        page = Paginator(range(45), 20).page(2)
        self.assertEqual(row_serial({"page_obj": page}, 2), 22)
        self.assertEqual(row_serial({}, 2, page), 22)
        self.assertEqual(row_serial({}, 2), 2)
