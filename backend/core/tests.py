from django.core.paginator import Paginator
from django.test import SimpleTestCase

from core.templatetags.record_identifiers import row_serial


class RowSerialTests(SimpleTestCase):
    def test_serial_respects_pagination_offset(self):
        page = Paginator(range(45), 20).page(2)
        self.assertEqual(row_serial({"page_obj": page}, 2), 22)
        self.assertEqual(row_serial({}, 2, page), 22)
        self.assertEqual(row_serial({}, 2), 2)
