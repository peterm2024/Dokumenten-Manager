import os
import datetime
import tempfile
import unittest

import scan_date


class TestParsePdfDate(unittest.TestCase):
    def test_full_precision_with_timezone(self):
        # Echtes Beispiel aus der Sammlung: "D:20220505185907+01'00'"
        self.assertEqual(scan_date.parse_pdf_date("D:20220505185907+01'00'"),
                          datetime.datetime(2022, 5, 5, 18, 59, 7))

    def test_date_only(self):
        self.assertEqual(scan_date.parse_pdf_date("D:20260413"), datetime.datetime(2026, 4, 13, 0, 0, 0))

    def test_missing_d_prefix_returns_none(self):
        self.assertIsNone(scan_date.parse_pdf_date("20260413185907"))

    def test_empty_returns_none(self):
        self.assertIsNone(scan_date.parse_pdf_date(""))

    def test_invalid_calendar_date_returns_none(self):
        self.assertIsNone(scan_date.parse_pdf_date("D:20261301000000"))


class TestResolveScanTimestamp(unittest.TestCase):
    def test_prefers_pdf_creation_date_over_ctime(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test.pdf")
            with open(path, "w") as f:
                f.write("x")
            dt = scan_date.resolve_scan_timestamp("D:20220505185907+01'00'", path)
            self.assertEqual(dt, datetime.datetime(2022, 5, 5, 18, 59, 7))

    def test_falls_back_to_ctime_without_creation_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test.pdf")
            with open(path, "w") as f:
                f.write("x")
            dt = scan_date.resolve_scan_timestamp("", path)
            self.assertEqual(dt, datetime.datetime.fromtimestamp(os.path.getctime(path)))

    def test_missing_file_and_no_creation_date_returns_none(self):
        self.assertIsNone(scan_date.resolve_scan_timestamp("", r"C:\does\not\exist.pdf"))


class TestStorageRoundtrip(unittest.TestCase):
    def test_to_storage(self):
        dt = datetime.datetime(2026, 4, 13, 14, 32)
        self.assertEqual(scan_date.to_storage(dt), "2026-04-13 14:32")

    def test_format_storage_value(self):
        self.assertEqual(scan_date.format_storage_value("2026-04-13 14:32"), "13.04.2026 14:32")

    def test_format_storage_value_reads_legacy_date_only_format(self):
        # Werte, die vor der Vereinfachung ohne Uhrzeit gespeichert wurden, bleiben lesbar
        self.assertEqual(scan_date.format_storage_value("2026-04-13"), "13.04.2026")

    def test_format_storage_value_unparseable_shown_raw(self):
        self.assertEqual(scan_date.format_storage_value("kaputt"), "kaputt")

    def test_format_storage_value_empty(self):
        self.assertEqual(scan_date.format_storage_value(""), "")


class TestFormatScanTimestamp(unittest.TestCase):
    def test_embedded_value_takes_precedence(self):
        result = scan_date.format_scan_timestamp(r"C:\does\not\exist.pdf",
                                                  creation_date_raw="D:20220505185907+01'00'",
                                                  embedded="2019-12-31 08:15")
        self.assertEqual(result, "31.12.2019 08:15")

    def test_falls_back_to_pdf_creation_date_without_embedded(self):
        result = scan_date.format_scan_timestamp(r"C:\does\not\exist.pdf",
                                                  creation_date_raw="D:20220505185907+01'00'")
        self.assertEqual(result, "05.05.2022 18:59")

    def test_falls_back_to_creation_time_without_anything_else(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test.pdf")
            with open(path, "w") as f:
                f.write("x")
            expected = datetime.datetime.fromtimestamp(os.path.getctime(path)).strftime("%d.%m.%Y %H:%M")
            self.assertEqual(scan_date.format_scan_timestamp(path), expected)

    def test_empty_string_when_unresolvable(self):
        self.assertEqual(scan_date.format_scan_timestamp(r"C:\does\not\exist.pdf"), "")


class TestScanZeitpunktInDerZukunft(unittest.TestCase):
    """FALLSTRICKE #165 (Peter 07.12.2026 beim Betatest): Ein per Mail gekommener Scan trug als creationDate ein
    Datum gut zwei Monate nach dem Import - die Uhr am Scanner des Absenders ging falsch."""

    def setUp(self):
        self.morgen = datetime.datetime.now() + datetime.timedelta(days=90)
        self.zukunft_roh = self.morgen.strftime("D:%Y%m%d%H%M%S+01'00'")

    def test_creation_date_in_der_zukunft_gilt_nicht_dann_moddate(self):
        dt = scan_date.resolve_scan_timestamp(self.zukunft_roh, "gibt-es-nicht.pdf", "D:20261128131126+01'00'")
        self.assertEqual(dt, datetime.datetime(2026, 11, 28, 13, 11, 26))

    def test_beide_in_der_zukunft_dann_dateizeit(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            pfad = f.name
        try:
            dt = scan_date.resolve_scan_timestamp(self.zukunft_roh, pfad, self.zukunft_roh)
            self.assertLess(abs((dt - datetime.datetime.now()).total_seconds()), 300)
        finally:
            os.remove(pfad)

    def test_moddate_ohne_creationdate_wie_bisher_nicht_benutzt(self):
        self.assertIsNone(scan_date.resolve_scan_timestamp("", "gibt-es-nicht.pdf", "D:20261128131126+01'00'"))

    def test_heutiges_creation_date_bleibt(self):
        heute = datetime.datetime.now().replace(microsecond=0)
        self.assertEqual(scan_date.resolve_scan_timestamp(heute.strftime("D:%Y%m%d%H%M%S"), "x.pdf"), heute)

    def test_gespeicherter_wert_nach_der_erfassung_zeigt_die_erfassung(self):
        gespeichert = self.morgen.strftime(scan_date.STORAGE_FORMAT)
        self.assertEqual(scan_date.format_scan_timestamp("x.pdf", embedded=gespeichert, erfasst="2026-11-29 16:41"),
                         "29.11.2026 16:41")
        # ohne Erfassung zählt „jetzt“; ein plausibler Wert bleibt unverändert
        self.assertNotEqual(scan_date.format_scan_timestamp("x.pdf", embedded=gespeichert),
                            self.morgen.strftime(scan_date.DISPLAY_FORMAT))
        self.assertEqual(scan_date.format_scan_timestamp("x.pdf", embedded="2026-11-28 13:11",
                                                         erfasst="2026-11-29 16:41"), "28.11.2026 13:11")


if __name__ == "__main__":
    unittest.main()
