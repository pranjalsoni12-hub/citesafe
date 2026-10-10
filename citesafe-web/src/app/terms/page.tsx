import type { Metadata } from "next";
import Link from "next/link";
import { Clause, LEGAL_UPDATED, LegalPage } from "@/components/LegalPage";
import { ADDONS, DRAFT_COUNT_ROWS, ENTITY, PRICING_RULES, TIERS, UPLOAD_LIMITS } from "@/lib/content";

export const metadata: Metadata = { title: "Terms of Service | CiteSafe" };

export default function TermsPage() {
  return (
    <LegalPage
      title="Terms of Service"
      updated={LEGAL_UPDATED}
      intro={`These terms govern your use of ${ENTITY.name} (the "Service"), operated from ${ENTITY.location}. By using the Service you accept them.`}
    >
      <Clause title="1. What the Service is, and is not">
        <p>
          CiteSafe is an automated research verification software utility. It compares the case citations and propositions in a brief
          with public judicial records and reports what it could and could not confirm.
        </p>
        <p>
          <b>CiteSafe does not provide legal advice and does not practise law.</b> A verdict is a research aid, not an opinion on the
          law or on your matter. You remain fully responsible for independently reading and verifying every authority, and for
          everything you file or submit, before you rely on it.
        </p>
      </Clause>

      <Clause title="2. Pricing (Indian Rupees)">
        <ul className="list-disc space-y-1.5 pl-5">
          {TIERS.map((t) => (
            <li key={t.name}>
              <b>{t.name}:</b> {t.price}. {t.period}.
            </li>
          ))}
        </ul>
        <p className="font-medium text-stone-900">Drafts consumed</p>
        <ul className="list-disc space-y-1.5 pl-5">
          {DRAFT_COUNT_ROWS.map((r) => (
            <li key={r.range}>
              {r.range}: {r.drafts} draft{r.drafts === 1 ? "" : "s"}
            </li>
          ))}
        </ul>
        <p className="font-medium text-stone-900">Extra citations: pause &amp; unlock (blocks of 5)</p>
        <ul className="list-disc space-y-1.5 pl-5">
          {ADDONS.map((a) => (
            <li key={a.range}>
              {a.range}: {a.price}
            </li>
          ))}
        </ul>
        <ul className="list-disc space-y-1.5 pl-5">
          {PRICING_RULES.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
        <p>
          Prices are in INR and shown at checkout. Payments are processed by a third-party payment gateway; CiteSafe does not store card
          details. While payments are not live, no charge is made. See the <Link href="/refund" className="underline">Refund and Cancellation Policy</Link>.
        </p>
      </Clause>

      <Clause title="3. Purchases are final">
        <p>
          Draft passes, bundles and extra-citation packs are digital compute allocations. Once allocated they are non-cancellable and
          non-refundable, unused drafts do not expire, and they cannot be converted to cash. The only exception is an unrecoverable
          technical processing failure, handled as set out in the <Link href="/refund" className="underline">Refund and Cancellation Policy</Link>.
        </p>
      </Clause>

      <Clause title="4. Your confidentiality warranty">
        <p>
          You warrant that you are entitled to upload the material you submit, that you will not upload anything you are not
          permitted to share with a service provider, and that you will remove or avoid personal or privileged information that is not
          needed to check a citation.
        </p>
        <p>
          CiteSafe keeps your uploaded material confidential and uses it only to run the verification you asked for. How it is stored
          and who processes it is described in the <Link href="/privacy" className="underline">Privacy Policy</Link>.
        </p>
      </Clause>

      <Clause title="5. Files and fair use">
        <p>
          Each draft may be at most {UPLOAD_LIMITS.mb} MB and {UPLOAD_LIMITS.pages} pages (PDF, DOCX or TXT). Scanned images are not
          read. You agree not to misuse the Service, probe or overload it, or resell its output as an independent legal opinion.
        </p>
      </Clause>

      <Clause title="6. Sources and accuracy">
        <p>
          Results rely on public judicial records and reputable legal sources and on automated analysis. Records can be incomplete, a
          judgment can be reported differently, and automated analysis can be wrong. A status such as Semi-Verified Record or Ratio
          Unconfirmed means more checking by you is required.
        </p>
      </Clause>

      <Clause title="7. Limitation of liability">
        <p>
          The Service is provided on an &quot;as is&quot; and &quot;as available&quot; basis. To the extent permitted by law, CiteSafe is not liable for any loss
          arising from reliance on a result, from a missed or mistaken verdict, from court orders or costs, or from interruptions of
          the Service. Our total liability for any claim is limited to the amount you paid for the draft or pass to which the claim
          relates.
        </p>
      </Clause>

      <Clause title="8. Governing law and changes">
        <p>
          These terms are governed by the laws of India, and the courts at Jhansi, Uttar Pradesh have jurisdiction. We may update the
          terms; the date above shows the latest version, and continued use means you accept it.
        </p>
      </Clause>

      <Clause title="9. Contact">
        <p>
          {ENTITY.name}, {ENTITY.location}. Support: {ENTITY.support}. Grievances: {ENTITY.grievance}. Or use the{" "}
          <Link href="/contact" className="underline">contact page</Link>.
        </p>
      </Clause>
    </LegalPage>
  );
}
