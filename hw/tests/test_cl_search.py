import csv
import io
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase

from hw.tests.factories import make_cl, make_room
from hw.views.cl_views import _parse_search_tokens


class ParseSearchTokensTests(TestCase):
    def test_single_token_no_comma(self):
        self.assertEqual(_parse_search_tokens("241"), ["241"])

    def test_multi_token_splits_by_comma(self):
        self.assertEqual(_parse_search_tokens("241,142,555"), ["241", "142", "555"])

    def test_strips_whitespace_around_commas(self):
        self.assertEqual(_parse_search_tokens("241 , 142"), ["241", "142"])

    def test_empty_tokens_are_dropped(self):
        self.assertEqual(_parse_search_tokens("241,,555"), ["241", "555"])

    def test_all_empty_tokens_returns_empty_list(self):
        self.assertEqual(_parse_search_tokens(" , , "), [])

    def test_token_truncated_at_100_chars(self):
        long = "x" * 150
        result = _parse_search_tokens(long)
        self.assertEqual(len(result[0]), 100)

    def test_token_over_100_in_multi(self):
        long = "x" * 150
        result = _parse_search_tokens(f"abc,{long}")
        self.assertEqual(result[0], "abc")
        self.assertEqual(len(result[1]), 100)


class ClListMultiSearchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("tester", password="pw12345")
        self.client.force_login(self.user)
        s = self.client.session
        s["active_company"] = "konoz"
        s.save()
        make_cl(
 confirmation_number="HMS/241", guest_name="Ahmad", hotel_name="Hotel A"
        )
        make_cl(
 confirmation_number="HMS/142", guest_name="Budi", hotel_name="Hotel B"
        )
        make_cl(
 confirmation_number="HMS/999", guest_name="Citra", hotel_name="Hotel C"
        )

    def _get_letters(self, q):
        resp = self.client.get("/cl/", {"q": q}, HTTP_X_INERTIA="true")
        self.assertEqual(resp.status_code, 200)
        return resp.json()["props"]["letters"]

    def test_single_query_matches_confirmation_number(self):
        letters = self._get_letters("HMS/241")
        self.assertEqual(len(letters), 1)
        self.assertEqual(letters[0]["confirmation_number"], "HMS/241")

    def test_single_query_matches_guest_name(self):
        letters = self._get_letters("Ahmad")
        self.assertEqual(len(letters), 1)
        self.assertEqual(letters[0]["confirmation_number"], "HMS/241")

    def test_multi_query_returns_matching_cls(self):
        letters = self._get_letters("HMS/241,HMS/142")
        numbers = {l["confirmation_number"] for l in letters}
        self.assertEqual(numbers, {"HMS/241", "HMS/142"})

    def test_multi_query_does_not_return_unmatched_cl(self):
        letters = self._get_letters("HMS/241,HMS/142")
        numbers = {l["confirmation_number"] for l in letters}
        self.assertNotIn("HMS/999", numbers)

    def test_multi_query_matches_guest_name(self):
        letters = self._get_letters("Ahmad,Budi")
        numbers = {l["confirmation_number"] for l in letters}
        self.assertEqual(numbers, {"HMS/241", "HMS/142"})

    def test_multi_query_matches_hotel_name(self):
        letters = self._get_letters("Hotel A,Hotel B")
        numbers = {l["confirmation_number"] for l in letters}
        self.assertEqual(numbers, {"HMS/241", "HMS/142"})

    def test_empty_comma_query_returns_all(self):
        letters = self._get_letters(" , , ")
        self.assertEqual(len(letters), 3)

    def test_multi_query_export_csv_filters_correctly(self):
        resp = self.client.get("/cl/export/csv/", {"q": "HMS/241,HMS/142"})
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode("utf-8-sig")
        self.assertIn("HMS/241", content)
        self.assertIn("HMS/142", content)
        self.assertNotIn("HMS/999", content)

    def test_multi_query_export_pdf_returns_200(self):
        resp = self.client.get("/cl/export/pdf/", {"q": "HMS/241,HMS/142"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/pdf", resp.get("Content-Type", ""))


class ClExportCsvTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("csvtester", password="pw12345")
        self.client.force_login(self.user)
        s = self.client.session
        s["active_company"] = "konoz"
        s.save()

    def _rows(self, params):
        resp = self.client.get("/cl/export/csv/", params)
        self.assertEqual(resp.status_code, 200)
        return list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))

    def test_room_night_column_and_total_footer(self):
        cl = make_cl(confirmation_number="RN/1", check_in=date(2026, 1, 1), check_out=date(2026, 1, 4))
        make_room(cl=cl, room_type="Double", quantity=2)
        make_room(cl=cl, room_type="Quad", quantity=1)
        header, row, footer = self._rows({"q": "RN/1"})
        self.assertEqual(header[:2], ["SN", "RSV NO"])
        self.assertEqual(row[:2], ["1", "RN/1"])
        self.assertEqual(header[4], "Status")
        self.assertEqual(header[7:10], ["Total Room", "Night", "Room Night"])
        self.assertEqual(row[7:10], ["3", "3", "9"])
        self.assertEqual(header[6], "Check-out")
        self.assertEqual(footer[6], "TOTAL")
        self.assertEqual(footer[7:10], ["3", "3", "9"])

    def test_total_footer_present_when_empty(self):
        rows = self._rows({"q": "NO-SUCH-CL"})
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][6], "TOTAL")
        self.assertEqual(rows[1][7:10], ["0", "0", "0"])
