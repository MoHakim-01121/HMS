"""Fase 4 — hw/finance/queries.py derivasi dari JournalLine."""
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase

from hw.finance import accounts as coa
from hw.finance import posting
from hw.finance import queries as q
from hw.finance_helpers import create_payment_record
from hw.models import Client
from hw.models.period import FinancialPeriod
from hw.tests.factories import fund_ledger_for, make_hotel_line, make_invoice, make_remittance


class QueriesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("fin", password="x")
        FinancialPeriod.objects.create(
            name="2046",            date_from=date(2046, 1, 1), date_to=date(2046, 12, 31),
        )
        self.client_obj = Client.objects.create( name="PT Uji")
        self.invoice = make_invoice(
 invoice_type="hotel", invoice_number="INV-Q1",
            customer_name="PT Uji", client=self.client_obj, issued_date=date(2046, 1, 5),
        )
        self.res = make_hotel_line(
            invoice=self.invoice, reservation_number="R-Q1", total_sar=100000,
        )
        posting.post_invoice_charge(self.invoice, created_by=self.user)

    def _pay(self, amount, received_in="sby"):
        p = create_payment_record(
            invoice=self.invoice, client=self.client_obj, payment_date=date(2046, 2, 1),
            amount=amount, method="transfer", created_by=self.user, received_in=received_in,
            reservation=self.res,
        )
        posting.post_payment(p, created_by=self.user)
        return p

    def _loose_charge(self, amount):
        """A receivable on the client with no reservation behind it."""
        posting.post_adjustment(
            lines=[{"account": coa.AR, "debit": amount, "client": self.client_obj.pk, "branch": "sby"},
                   {"account": coa.OPENING_EQUITY, "credit": amount, "branch": "sby"}],
            description="piutang tanpa reservasi", entry_date=date(2046, 1, 6), created_by=self.user,
        )

    def test_invoice_charged_and_paid(self):
        self.assertEqual(q.invoice_charged_sar(self.invoice.id), 100000)
        self.assertEqual(q.invoice_paid_sar(self.invoice.id), 0)
        self._pay(60000)
        self.assertEqual(q.invoice_paid_sar(self.invoice.id), 60000)
        self.assertEqual(q.invoice_outstanding_sar(self.invoice.id), 40000)

    def test_invoice_paid_map(self):
        self._pay(30000)
        self.assertEqual(q.invoice_paid_map([self.invoice.id]), {self.invoice.id: 30000})

    def test_client_receivable_and_credit(self):
        self.assertEqual(q.client_receivable(self.client_obj.id), 100000)
        self._pay(100000)
        self.assertEqual(q.client_receivable(self.client_obj.id), 0)
        self.assertEqual(q.client_credit_balance(self.client_obj.id), 0)

    def test_kas_and_mengendap(self):
        self._pay(70000, received_in="sby")
        self.assertEqual(q.kas_surabaya(), 70000)
        self.assertEqual(q.mengendap_per_reservation(self.res.id), 70000)
        self.assertEqual(q.kewajiban_kirim_sby(), 70000)

    def test_client_statement_running_balance(self):
        self._pay(40000)
        st = q.client_statement(self.client_obj.id)
        self.assertEqual(st["closing_balance"], 60000)  # 100k charge - 40k paid
        self.assertEqual(st["rows"][0]["balance"], 100000)

    def test_client_statement_carries_invoice_number(self):
        st = q.client_statement(self.client_obj.id)
        charge_row = st["rows"][0]
        self.assertEqual(charge_row["invoice_number"], "INV-Q1")
        self.assertEqual(charge_row["debit"], 100000)
        self.assertEqual(charge_row["credit"], 0)

    def test_client_statement_with_opening(self):
        self._pay(20000)
        st = q.client_statement_with_opening(
            self.client_obj.id, date_from=date(2046, 1, 6),
        )
        # Charge 01/05 falls before date_from → opening. Payment 02/01 after.
        self.assertEqual(st["opening_balance"], 100000)
        self.assertEqual(st["closing_balance"], 80000)
        self.assertEqual(st["rows"][0]["balance"], 80000)

    def test_client_aging_buckets(self):
        from datetime import datetime

        from django.utils import timezone as dj_tz
        as_of = dj_tz.make_aware(datetime(2046, 6, 1))
        st = q.client_aging(self.client_obj.id, as_of=as_of)
        # Charge 100k on 01/05, due-date fallback issued (01/05) → ~150 days old
        self.assertEqual(st["total"], 100000)
        self.assertEqual(st["buckets"]["90_plus"], 100000)
        self.assertEqual(len(st["invoices"]), 1)
        self.assertEqual(st["invoices"][0]["invoice_number"], "INV-Q1")

    def test_client_aging_after_full_payment(self):
        self._pay(100000)
        st = q.client_aging(self.client_obj.id)
        self.assertEqual(st["total"], 0)
        self.assertEqual(st["invoices"], [])

    def test_open_items_partial(self):
        self._pay(40000)
        oi = q.open_items(self.client_obj.id)
        self.assertEqual(oi["total_remaining"], 60000)
        self.assertEqual(len(oi["rows"]), 1)
        row = oi["rows"][0]
        self.assertEqual(row["invoice_number"], "INV-Q1")
        self.assertEqual(row["billed"], 100000)
        self.assertEqual(row["paid"], 40000)
        self.assertEqual(row["remaining"], 60000)

    def test_open_items_full_payment_omitted(self):
        self._pay(100000)
        oi = q.open_items(self.client_obj.id)
        self.assertEqual(oi["total_remaining"], 0)
        self.assertEqual(oi["rows"], [])

    def test_open_items_overdue_flag(self):
        # due_date in the (real) past → flag overdue.
        self.invoice.issued_date = date(2020, 1, 5)
        self.invoice.due_date = date(2020, 2, 1)
        self.invoice.save()
        oi = q.open_items(self.client_obj.id)
        self.assertEqual(len(oi["rows"]), 1)
        self.assertTrue(oi["rows"][0]["overdue"])

    def test_open_items_reconciles_with_statement(self):
        self._pay(75000)
        oi = q.open_items(self.client_obj.id)
        st = q.client_statement(self.client_obj.id)
        self.assertEqual(oi["total_remaining"], 25000)
        self.assertEqual(st["closing_balance"], 25000)

    def test_statement_by_reservation_groups_and_reconciles(self):
        self._pay(40000)
        st = q.client_statement_by_reservation(self.client_obj.id)
        self.assertEqual(len(st["reservations"]), 1)
        g = st["reservations"][0]
        self.assertEqual(g["reservation_number"], "R-Q1")
        self.assertEqual(g["billed"], 100000)
        self.assertEqual(g["paid"], 40000)
        self.assertEqual(g["balance"], 60000)
        self.assertFalse(g["settled"])
        self.assertEqual(st["unallocated"], 0)
        self.assertEqual(st["closing_balance"], 60000)

    def test_statement_by_reservation_settled_flag(self):
        self._pay(100000)
        st = q.client_statement_by_reservation(self.client_obj.id)
        g = st["reservations"][0]
        self.assertEqual(g["balance"], 0)
        self.assertTrue(g["settled"])

    def test_statement_by_reservation_multi(self):
        inv2 = make_invoice(
 invoice_type="hotel", invoice_number="INV-Q2",
            customer_name="PT Uji", client=self.client_obj, issued_date=date(2046, 1, 8),
        )
        make_hotel_line(
            invoice=inv2, reservation_number="R-Q2", total_sar=30000,
            check_in=date(2026, 2, 1),
        )
        posting.post_invoice_charge(inv2, created_by=self.user)
        self._pay(100000)  # fully settles R-Q1

        st = q.client_statement_by_reservation(self.client_obj.id)
        self.assertEqual(len(st["reservations"]), 2)
        # By check-in only: settled R-Q1 (10 Jan) stays above outstanding R-Q2 (1 Feb).
        self.assertEqual(st["reservations"][0]["reservation_number"], "R-Q1")
        self.assertTrue(st["reservations"][0]["settled"])
        self.assertEqual(st["reservations"][1]["reservation_number"], "R-Q2")
        self.assertEqual(st["reservations"][1]["balance"], 30000)
        self.assertEqual(
            st["opening_balance"]
            + sum(g["balance"] for g in st["reservations"])
            + st["unallocated"],
            st["closing_balance"],
        )

    def test_statement_by_reservation_with_opening(self):
        self._pay(20000)
        st = q.client_statement_by_reservation(
            self.client_obj.id, date_from=date(2046, 1, 6),
        )
        # Charge 01/05 sebelum periode, payment 02/01 di periode: baris
        # reservasi tetap memuat tagihannya, bukan Debit 0 / saldo minus.
        g = st["reservations"][0]
        self.assertEqual((g["billed"], g["paid"], g["balance"]), (100000, 20000, 80000))
        self.assertEqual(st["opening_balance"], 0)
        self.assertEqual(st["closing_balance"], 80000)
        self._assert_byres_reconciles(st)

    def test_byres_settled_before_period_is_left_out(self):
        """Reservasi yang lunas sebelum periode tidak dicetak; yang dibayar
        sebelum periode tapi masih bergerak di periode tercetak lunas."""
        self._pay(100000)  # 02/01, lunas
        st = q.client_statement_by_reservation(
            self.client_obj.id, date_from=date(2046, 3, 1),
        )
        self.assertEqual(st["reservations"], [])
        self.assertEqual(st["closing_balance"], 0)
        self._assert_byres_reconciles(st)

        st = q.client_statement_by_reservation(
            self.client_obj.id, date_from=date(2046, 1, 6),
        )
        g = st["reservations"][0]
        self.assertEqual((g["billed"], g["paid"], g["balance"]), (100000, 100000, 0))
        self.assertTrue(g["settled"])

    def test_byres_summary_figures_walk_down_to_closing_balance(self):
        """Angka-angka yang dicetak PDF (baris tabel + Account Summary) harus
        bisa dijumlah ulang persis ke `closing_balance` versi balance-forward."""
        self._loose_charge(16250)
        self._pay(40000)
        dep = create_payment_record(
            None, self.client_obj, date(2046, 2, 1), 100000,
            method="transfer", created_by=self.user, received_in="sby",
        )
        posting.post_payment(dep, created_by=self.user)

        st = q.client_statement_by_reservation(self.client_obj.id)
        sub_debit = sum(g["billed"] for g in st["reservations"])
        sub_credit = sum(g["paid"] for g in st["reservations"])
        self.assertEqual(
            st["opening_balance"] + sub_debit - sub_credit
            + st["adjustments"] - st["unapplied_payments"] - st["deposit_on_account"],
            st["closing_balance"],
        )
        # Total baris tabel = kolom summary, bukan total_debit mentah yang
        # ikut menyapu baris unallocated.
        self.assertNotEqual(sub_debit, st["total_debit"])

    def test_unallocated_splits_credits_from_debits(self):
        """Deposit 100rb tak teralokasi harus TIDAK dijumlah diam-diam dengan
        piutang 16.250 yang juga tanpa reservasi (regresi: bucket `unallocated`
        dulu melaporkan -83.750, bukan -100.000)."""
        self._loose_charge(16250)
        # Deposit 100rb, tanpa invoice/reservasi.
        dep = create_payment_record(
            None, self.client_obj, date(2046, 2, 1), 100000,
            method="transfer", created_by=self.user, received_in="sby",
        )
        posting.post_payment(dep, created_by=self.user)

        st = q.client_statement_by_reservation(self.client_obj.id)
        self.assertEqual(st["unapplied_payments"], 100000)
        self.assertEqual(st["adjustments"], 16250)
        self.assertEqual(st["unallocated"], 16250 - 100000)
        # Rekonsiliasi tetap utuh dan reservasi tidak tersentuh.
        self.assertEqual(
            st["opening_balance"]
            + sum(g["balance"] for g in st["reservations"])
            + st["unallocated"],
            st["closing_balance"],
        )

    def test_unallocated_ignores_reversed_payment_pairs(self):
        """Payment yang dibatalkan (entry + reversal-nya) tidak boleh menambah
        deposit yg fiktif; pair-nya net nol dan harus hilang dari kedua sisi."""
        def deposit(amount):
            p = create_payment_record(
                None, self.client_obj, date(2046, 2, 1), amount,
                method="transfer", created_by=self.user, received_in="sby",
            )
            return posting.post_payment(p, created_by=self.user)

        voided = deposit(50000)
        deposit(100000)
        posting.reverse_entry(voided, reversal_date=date(2046, 2, 2), created_by=self.user)

        st = q.client_statement_by_reservation(self.client_obj.id)
        self.assertEqual(st["unapplied_payments"], 100000)
        self.assertEqual(st["adjustments"], 0)
        self.assertEqual(st["unallocated"], -100000)
        self.assertEqual(
            st["opening_balance"]
            + sum(g["balance"] for g in st["reservations"])
            + st["unallocated"],
            st["closing_balance"],
        )

    def _deposit(self, amount):
        """Titipan client tanpa reservasi, langsung ke akun Titipan."""
        posting.post_adjustment(
            lines=[{"account": coa.CASH_PUSAT, "debit": amount},
                   {"account": coa.CUST_CREDIT, "credit": amount, "client": self.client_obj.pk}],
            description="setoran titipan", entry_date=date(2046, 1, 20), created_by=self.user,
        )

    def _assert_byres_reconciles(self, st):
        self.assertEqual(
            st["opening_balance"]
            + sum(g["balance"] for g in st["reservations"])
            + st["unallocated"],
            st["closing_balance"],
        )

    def test_byres_payment_excess_moved_to_deposit_leaves_unapplied(self):
        """Kelebihan pembayaran yang dipindah ke titipan pindah dari Unapplied
        payments ke Deposit on account -- bukan jadi Adjustments (debit)."""
        p = create_payment_record(
            None, self.client_obj, date(2046, 2, 1), 30000,
            method="transfer", created_by=self.user, received_in="sby",
        )
        from hw.finance_helpers import confirm_payment
        confirm_payment(p, confirmed_by=User.objects.create_user("fin-checker", password="x"))
        p.refresh_from_db()
        posting.move_payment_excess_to_deposit(p, created_by=self.user, entry_date=date(2046, 2, 3))

        st = q.client_statement_by_reservation(self.client_obj.id)
        self.assertEqual(st["unapplied_payments"], 0)
        self.assertEqual(st["adjustments"], 0)
        self.assertEqual(st["deposit_on_account"], 30000)
        self.assertEqual(st["reservations"][0]["billed"], 100000)
        self.assertEqual(st["closing_balance"], 70000)
        self._assert_byres_reconciles(st)

    def test_byres_paying_a_reservation_from_deposit(self):
        """Bayar dari titipan menambah Credit reservasinya, tidak menambah
        Debit-nya, dan mengurangi Deposit on account."""
        self._deposit(40000)
        p = create_payment_record(
            invoice=self.invoice, client=self.client_obj, payment_date=date(2046, 2, 1),
            amount=40000, method="transfer", created_by=self.user, reservation=self.res,
        )
        posting.post_payment_from_credit(p, created_by=self.user)

        st = q.client_statement_by_reservation(self.client_obj.id)
        g = st["reservations"][0]
        self.assertEqual((g["billed"], g["paid"], g["balance"]), (100000, 40000, 60000))
        self.assertEqual(st["deposit_on_account"], 0)
        self.assertEqual((st["adjustments"], st["unapplied_payments"]), (0, 0))
        self.assertEqual(st["closing_balance"], 60000)
        self._assert_byres_reconciles(st)

    def test_byres_refunded_deposit_is_not_an_adjustment(self):
        """Refund titipan hanya menurunkan Deposit on account (regresi: dulu
        terbaca sebagai debit tanpa reservasi)."""
        from hw.models import CashAccount
        from hw.tests.factories import fund_cash, refund_now
        self._deposit(20000)
        pusat = CashAccount.objects.get(branch_id="pusat", currency="SAR")
        fund_cash(pusat, 20000)
        refund_now(
            self.client_obj, account=pusat, amount_sar=5000, amount_paid=5000,
            created_by=self.user, refund_date=date(2046, 2, 5),
        )

        st = q.client_statement_by_reservation(self.client_obj.id)
        self.assertEqual(st["deposit_on_account"], 15000)
        self.assertEqual(st["adjustments"], 0)
        self.assertEqual(st["closing_balance"], 100000 - 15000)
        self._assert_byres_reconciles(st)

    def test_trial_balance_zero(self):
        self._pay(55000)
        tb = q.trial_balance()
        self.assertTrue(tb["balanced"])
        self.assertEqual(tb["total_debit"], tb["total_credit"])

    def test_client_billed_and_paid_reflects_journal(self):
        self.assertEqual(q.client_billed_sar(self.client_obj.id), 100000)
        self.assertEqual(q.client_paid_sar(self.client_obj.id), 0)
        self._pay(60000)
        self.assertEqual(q.client_paid_sar(self.client_obj.id), 60000)
        # properti model ter-flip ikut queries
        self.assertEqual(self.client_obj.total_billed, 100000)
        self.assertEqual(self.client_obj.total_paid, 60000)
        self.assertEqual(self.client_obj.outstanding, 40000)

    def test_remittance_sent_sar(self):
        rmt = make_remittance(
 date=date(2046, 3, 1), remittance_number="RMT-Q1",
            received_amount_sar=50000,
        )
        self.assertEqual(q.remittance_sent_sar(rmt.id), 0)
        fund_ledger_for(rmt, 50000)
        posting.post_remittance_send(
            rmt, amount_sar=50000, created_by=self.user,
        )
        self.assertEqual(q.remittance_sent_sar(rmt.id), 50000)
        self.assertEqual(rmt.total_sar, 50000)
