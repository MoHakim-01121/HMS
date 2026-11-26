import { useEffect, useState } from "react";
import { router } from "@inertiajs/react";
import { ListPage, Kpis, Kpi, Delta, Toolbar, MonthNav, SearchTool, FilterMenu, FilterSection, Check, ExportMenu, Primary, TableCard, PRow, RowMenu, Pill, Amt, Pager, Empty, LIcon, MONTHS, fmtN, dShort, useListNav, rowNav, Tr, Th, Td, FlipKpi, KpiRow, KpiValue, KpiFoot } from "../../components/shadcn/list-a.jsx";
import FormField from "../../components/shadcn/form-field.jsx";
import {
  Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle,
} from "../../components/shadcn/ui/dialog.jsx";
import { Textarea } from "../../components/shadcn/ui/textarea.jsx";
import { Button } from "../../components/shadcn/ui/button.jsx";
import { useI18n } from "../../utils/i18n.jsx";
import { usePerms } from "../../utils/perms.js";
import RecordPayment from "./RecordPayment.jsx";

const GROUP = {
  pending: ["outline", "Waiting confirmation"], unallocated: ["amber", "Unapplied"],
  partial: ["amber-o", "Partially applied"], allocated: ["green", "Applied"], cancelled: ["gray", ""],
};
const monthName = (ym, t) => (ym ? t(MONTHS[+ym.slice(5, 7) - 1]) : "");

// Payments list, as on the Record View HMS canvas: cash received in the
// month (turn the card for each currency), payments waiting confirmation and
// unapplied cash (both filter the table), the toolbar and the table. The
// Record opens the approved form (RecordPayment.jsx).
export default function List({ payments = [], invoice_choices = [], client_choices = [], account_choices = [], kpis = null,
  filters: f, years = [], counts = {}, currency_counts = {}, method_counts = [], export_qs = "", pagination = null }) {
  const { t } = useI18n();
  const perms = usePerms();
  const canCreate = perms.can("payments", "create");
  const canEdit = perms.can("payments", "edit");
  // Pencatat tidak mengonfirmasi pembayarannya sendiri (kecuali admin).
  const canConfirm = (p) => canEdit && (perms.isAdmin || p.created_by !== perms.user?.username);
  const canExport = perms.can("payments", "export");
  const [go, loading] = useListNav("/finance/payments/", f);
  const [draft, setDraft] = useState(f);
  const [flip, setFlip] = useState(false);
  const [confirmDialog, setConfirmDialog] = useState(null);
  const [rejectDialog, setRejectDialog] = useState(null);
  // "Record payment" on an invoice lands here as ?record=<invoice id>: the
  // form opens on that invoice. The parameter is dropped at once, so a reload
  // or Back does not open the form again.
  const [recordFor] = useState(() => {
    const id = new URLSearchParams(window.location.search).get("record");
    return id && invoice_choices.some((i) => String(i.id) === id) ? id : "";
  });
  const [recordDialog, setRecordDialog] = useState(canCreate && !!recordFor);
  useEffect(() => {
    const url = new URL(window.location.href);
    if (!url.searchParams.has("record")) return;
    url.searchParams.delete("record");
    // Through Inertia, or it writes its own URL back. `only` keeps the
    // invoice list the form was opened with.
    router.visit(url.pathname + url.search, { replace: true, preserveState: true, preserveScroll: true, only: ["filters"] });
  }, []);
  const confirmPayment = (payment) => {
    router.post(`/finance/payments/${payment.id}/confirm/`);
    setConfirmDialog(null);
  };

  const rejectPayment = () => {
    router.post(`/finance/payments/${rejectDialog.id}/reject/`, { reason: rejectDialog.reason });
    setRejectDialog(null);
  };

  const only = (k) => f.status.length === 1 && f.status[0] === k;
  const tog = (key, v) => setDraft((d) => ({ ...d, [key]: d[key].includes(v) ? d[key].filter((x) => x !== v) : [...d[key], v] }));
  const filterCount = (f.status.length ? 1 : 0) + (f.cur.length ? 1 : 0) + (f.method.length ? 1 : 0);
  const prevName = kpis ? monthName(kpis.prev_month, t) : "";

  // The row's actions: the desktop row menu, and the same menu on a phone row.
  const menuFor = (p) => [
    canConfirm(p) && p.status === "pending" && { label: t("Confirm"), onClick: () => setConfirmDialog(p) },
    canEdit && ["unallocated", "partial"].includes(p.group) && { label: t("Apply"), onClick: () => router.visit(`/finance/payments/${p.id}/`) },
    p.has_proof && { label: t("View proof"), href: p.proof_url, external: true },
    canEdit && p.status === "pending" && { label: t("Reject…"), danger: true, onClick: () => setRejectDialog({ ...p, reason: "" }) },
  ];
  return (
    <ListPage title={t("Payments")} loading={loading}>
      {kpis && (
        <Kpis>
          <FlipKpi label={t("Cash received")} flipped={flip} onToggle={() => setFlip((v) => !v)}
            ariaLabel={t("Cash received, {v} SAR. Show amounts by currency", { v: fmtN(kpis.received) })}
            delta={kpis.delta && <Delta text={kpis.delta} good={!kpis.delta.startsWith("-")} title={t("{d} vs {m}", { d: kpis.delta, m: prevName })} />}
            front={<>
              <KpiRow><KpiValue unit="SAR">{fmtN(kpis.received)}</KpiValue></KpiRow>
              <KpiFoot>{kpis.by_currency.length ? t("{list} received", { list: kpis.by_currency.map((c) => c.code).join(", ") }) : t("Nothing received yet")}</KpiFoot>
            </>}
            rows={kpis.by_currency} />
          <Kpi label={t("Waiting confirmation")} value={fmtN(kpis.pending_count)} unit={t("payments")}
            foot={t("{v} SAR not yet posted", { v: fmtN(kpis.pending_sar) })}
            on={only("pending")} onClick={() => go({ status: only("pending") ? [] : ["pending"] })} />
          <Kpi label={t("Unapplied cash")} value={fmtN(kpis.unapplied_sar)} unit="SAR" tone={kpis.unapplied_sar ? "warn" : undefined}
            foot={kpis.unapplied_count ? t("{n} receipts not yet applied to reservations", { n: kpis.unapplied_count }) : t("Everything is applied")}
            on={only("open")} onClick={() => go({ status: only("open") ? [] : ["open"] })} />
        </Kpis>
      )}

      <Toolbar spaced={!!kpis} left={<MonthNav month={f.month} year={f.year} years={years} onChange={(p) => go(p)} />}>
        <SearchTool value={f.q} onSearch={(q) => go({ q })} placeholder={t("Search payment, client, invoice, reference")} />
        <FilterMenu count={filterCount} onOpen={() => setDraft(f)}
          onReset={() => setDraft({ ...draft, status: [], cur: [], method: [] })}
          onApply={() => go({ status: draft.status, cur: draft.cur, method: draft.method })}>
          <FilterSection label={t("Status")}>
            <Check on={draft.status.includes("pending")} onClick={() => tog("status", "pending")} label={t("Waiting confirmation")} count={counts.pending} />
            <Check on={draft.status.includes("open")} onClick={() => tog("status", "open")} label={t("Not fully applied")} count={counts.open} />
            <Check on={draft.status.includes("allocated")} onClick={() => tog("status", "allocated")} label={t("Applied")} count={counts.allocated} />
            <Check on={draft.status.includes("cancelled")} onClick={() => tog("status", "cancelled")} label={t("Rejected, reversed or voided")} count={counts.cancelled} />
          </FilterSection>
          <FilterSection label={t("Currency received")}>
            {["IDR", "USD", "SAR"].map((c) => <Check key={c} on={draft.cur.includes(c)} onClick={() => tog("cur", c)} label={c} count={currency_counts[c] || 0} />)}
          </FilterSection>
          {method_counts.length > 0 && (
            <FilterSection label={t("Method")}>
              {method_counts.map((m) => <Check key={m.method} on={draft.method.includes(m.method)} onClick={() => tog("method", m.method)} label={t(m.method)} count={m.count} />)}
            </FilterSection>
          )}
        </FilterMenu>
        {canExport && <ExportMenu items={[{ label: "CSV", href: `/finance/payments/export/csv/${export_qs}` }]} />}
        {canCreate && <Primary label={t("Record payment")} onClick={() => setRecordDialog(true)} />}
      </Toolbar>

      <TableCard cols={[96, 70, null, 84, 150, 150, 88, 140, 48]}
        phone={payments.map((p) => {
          const [tone, label] = GROUP[p.group] || GROUP.cancelled;
          return (
            <PRow key={p.id} menu={<RowMenu label={t("Actions for {n}", { n: p.payment_number })} items={menuFor(p)} />} href={`/finance/payments/${p.id}/`} mono no={p.payment_number} dim={p.group === "cancelled"}
              tag={<Pill tone={tone} sm>{label ? t(label) : t(p.status_display)}</Pill>}
              title={p.client_name} amount={fmtN(p.amount)} unit={p.currency}
              meta={[dShort(p.payment_date), p.invoice_number || t("Not assigned"), p.account].filter(Boolean).join(" · ")}
              note={p.currency !== "SAR" ? `${fmtN(p.amount_sar)} SAR` : null} />
          );
        })}
        empty={!payments.length && <Empty title={t("No payments")} sub={t("Nothing matches this period and these filters.")} />}>
        <thead><Tr>
          <Th>{t("Payment")}</Th>
          <Th><button type="button" className="inline-flex items-center gap-1 font-semibold text-foreground" style={{ border: 0, background: "none", padding: 0, font: "inherit", cursor: "pointer" }}
            onClick={() => go({ sort: f.sort === "date" ? "-date" : "date" })}>{t("Date")}{f.sort === "date" ? LIcon.sortUp : LIcon.sortDown}</button></Th>
          <Th>{t("Client")}</Th><Th>{t("For")}</Th><Th>{t("Received into")}</Th>
          <Th className="text-right">{t("Amount received")}</Th><Th className="text-right">{t("SAR value")}</Th><Th>{t("Status")}</Th><Th className="text-center">{t("Action")}</Th>
        </Tr></thead>
        <tbody>
          {payments.map((p) => {
            const [tone, label] = GROUP[p.group] || GROUP.cancelled;
            return (
              <Tr key={p.id} row={p.group === "cancelled" ? "dim" : undefined} {...rowNav(`/finance/payments/${p.id}/`)}>
                <Td><span className="font-mono text-[13px] font-semibold">{p.payment_number}</span></Td>
                <Td>{dShort(p.payment_date)}</Td>
                <Td className="truncate font-medium">{p.client_name}</Td>
                <Td>{p.invoice_number ? <span className="font-mono text-[13px] font-semibold">{p.invoice_number}</span> : <span className="text-muted-foreground">{t("Not assigned")}</span>}</Td>
                <Td className="truncate">{p.account}<span className="mt-0.5 block overflow-hidden text-ellipsis text-[12px] font-normal text-muted-foreground">{t(p.method)}</span></Td>
                <Td className="text-right"><Amt code={p.currency} value={p.amount} /></Td>
                <Td className="text-right text-muted-foreground">{fmtN(p.amount_sar)}</Td>
                <Td><Pill tone={tone}>{label ? t(label) : t(p.status_display)}</Pill>
                  {p.group === "partial" && p.unallocated_sar > 0 && <span className="mt-0.5 block overflow-hidden text-ellipsis text-[12px] font-normal text-muted-foreground">{t("{v} SAR left", { v: fmtN(p.unallocated_sar) })}</span>}</Td>
                <Td className="text-center">
                  <RowMenu label={t("Actions for {n}", { n: p.payment_number })} items={menuFor(p)} />
                </Td>
              </Tr>
            );
          })}
        </tbody>
      </TableCard>

      <Pager p={pagination} perPage={f.per} onPage={(page) => go({ page })} onPerPage={(per) => go({ per })} />

      {recordDialog && (
        <RecordPayment onClose={() => setRecordDialog(false)} invoice={recordFor} client_choices={client_choices}
          invoice_choices={invoice_choices} account_choices={account_choices} />
      )}

      {confirmDialog && (
        <Dialog open onOpenChange={(v) => { if (!v) setConfirmDialog(null); }}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("Confirm Payment")}</DialogTitle>
            </DialogHeader>
            <p className="text-sm text-muted-foreground">
              {t("Confirm payment {number} for {amount} SAR?", {
                number: confirmDialog.payment_number,
                amount: confirmDialog.amount_sar?.toLocaleString("en-US"),
              })}
            </p>
            <DialogFooter>
              <Button variant="outline" onClick={() => setConfirmDialog(null)}>{t("Cancel")}</Button>
              <Button onClick={() => confirmPayment(confirmDialog)}>{t("Confirm")}</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}

      {/* Reject Dialog */}
      {rejectDialog && (
        <Dialog open onOpenChange={(v) => { if (!v) setRejectDialog(null); }}>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>{t("Reject Payment")}</DialogTitle>
            </DialogHeader>
            <FormField label={t("Reason")} name="reject_reason">
              <Textarea
                rows={3}
                placeholder={t("Reason for rejection...")}
                value={rejectDialog.reason}
                onChange={(e) => setRejectDialog({ ...rejectDialog, reason: e.target.value })}
              />
            </FormField>
            <DialogFooter>
              <Button variant="outline" onClick={() => setRejectDialog(null)}>{t("Cancel")}</Button>
              <Button variant="destructive" onClick={rejectPayment}>{t("Reject")}</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </ListPage>
  );
}
