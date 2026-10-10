import type { Metadata } from "next";
import Link from "next/link";
import { Clause, LEGAL_UPDATED, LegalPage } from "@/components/LegalPage";
import { ENTITY, REFUND, UPLOAD_LIMITS } from "@/lib/content";

export const metadata: Metadata = { title: "Refund and Cancellation Policy | CiteSafe" };

export default function RefundPage() {
  return (
    <LegalPage
      title="Refund and Cancellation Policy"
      updated={LEGAL_UPDATED}
      intro="CiteSafe sells digital verification allocations. This policy sets out exactly when a charge is re-credited or refunded."
    >
      <Clause title="1. Nature of digital compute deliverables">
        <p>
          All purchases (draft passes, bundles and extra-citation packs) are digital compute allocations: verification runs instantly and
          uses computing and third-party database capacity.
        </p>
        <p>
          Purchased passes and credits are <b>strictly non-cancellable and non-refundable once allocated</b>. Unused passes do not expire,
          but they cannot be converted to cash.
        </p>
      </Clause>

      <Clause title="2. Eligibility for technical processing failures">
        <p>
          A monetary refund or re-credit is issued <b>solely</b> where an unrecoverable technical processing failure means the engine fails
          to deliver the audit report. Both pre-conditions must be met:
        </p>
        <ul className="list-disc space-y-1.5 pl-5">
          <li>
            The document meets the formatting standards: it is not password-protected or restricted, it is no more than {UPLOAD_LIMITS.mb} MB and
            it is within the {UPLOAD_LIMITS.pages}-page limit (see the troubleshooting guide on the{" "}
            <Link href="/contact" className="underline">contact page</Link>).
          </li>
          <li>The run faced a fatal extraction error or a system timeout.</li>
        </ul>
      </Clause>

      <Clause title="3. Claim procedure and proof requirements">
        <p>
          Notify {REFUND.claimEmail} <b>within {REFUND.claimWindowHours} hours of the transaction</b>, from your registered account email address,
          with all of the following:
        </p>
        <ol className="list-[lower-alpha] space-y-1.5 pl-5">
          {REFUND.claimItems.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ol>
        <p>A claim that is late or missing any of these details cannot be processed.</p>
      </Clause>

      <Clause title="4. Resolution and settlement timelines">
        <ol className="space-y-2 pl-0">
          <li>
            <b>Step 1: automatic Scan Retry Credit.</b> A credit is issued immediately so that the draft can be verified without delay.
          </li>
          <li>
            <b>Step 2: refund.</b> If the technical failure cannot be resolved and the system remains unable to process the valid document, a
            full monetary refund of the amount charged for that draft audit is approved.
          </li>
        </ol>
        <p>
          <b>Settlement window:</b> approved refunds are credited directly back to the original source account ({REFUND.destinations}) within{" "}
          {REFUND.settlement}.
        </p>
      </Clause>

      <Clause title="5. Payment errors (separate from refunds)">
        <p>
          If you are charged more than once for the same order, the duplicate is reversed automatically to the source account within{" "}
          {REFUND.settlement}. Every purchase is a single charge: there is no subscription and no recurring auto-debit.
        </p>
        <p>
          Questions: {ENTITY.support}. Unresolved matters can be taken to the Grievance Officer at {ENTITY.grievance}.
        </p>
      </Clause>
    </LegalPage>
  );
}
