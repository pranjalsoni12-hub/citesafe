import type { Metadata } from "next";
import Link from "next/link";
import { Clause, LEGAL_UPDATED, LegalPage } from "@/components/LegalPage";
import { ENTITY } from "@/lib/content";

export const metadata: Metadata = { title: "Privacy Policy & Data Protection | CiteSafe" };

export default function PrivacyPage() {
  return (
    <LegalPage
      title="Privacy Policy & Data Protection"
      updated={LEGAL_UPDATED}
      intro="This policy explains what personal data CiteSafe handles, why, how long it is kept and the rights you have under the Digital Personal Data Protection Act, 2023 (DPDP Act)."
    >
      <Clause title="1. Who is responsible">
        <p>
          {ENTITY.name}, {ENTITY.location}, determines why and how your personal data is processed (the &quot;Data Fiduciary&quot; under the DPDP
          Act).
        </p>
      </Clause>

      <Clause title="2. What we collect, and why">
        <ul className="list-disc space-y-1.5 pl-5">
          <li>Your name and email address from Google sign-in, to create and secure your account.</li>
          <li>The briefs you upload and the results of checking them, to run the verification and show you your reports.</li>
          <li>Usage counters (drafts used, runs), to meter the Service and prevent abuse.</li>
          <li>Messages you send through the contact form, to reply to you.</li>
        </ul>
        <p>We process this data on the basis of your consent and to provide the Service you requested. We do not sell your data.</p>
      </Clause>

      <Clause title="3. How your briefs are handled">
        <ul className="list-disc space-y-1.5 pl-5">
          <li>Briefs and results are stored encrypted, and are visible only to your account.</li>
          <li>
            They stay in your &quot;Past briefs&quot; so you can reopen a report, until you delete them. Deleting a brief removes it from your
            account.
          </li>
          <li>CiteSafe does not use your briefs to train any model of its own.</li>
          <li>
            To check a citation, relevant text from your brief (the case names, citations and the proposition) is sent to
            third-party services acting for us: a language-model provider that analyses the text, public legal databases and a web search
            service used to confirm that a citation exists, and, where you use it, a memory service that stores your account
            preferences. Their handling of data is governed by their own terms.
          </li>
          <li>Hosting and sign-in are provided by cloud and identity providers, who process data only to deliver those functions.</li>
          <li>
            We use PostHog for product analytics: page views, anonymous session recordings of our public pages (form fields are masked), and
            the size of each language-model request. We also use Langfuse to trace how each check ran (which steps, how long, which model, how many tokens, and whether it succeeded). The verification workspace, your briefs and the text of any request are never recorded or sent to either service.
          </li>
        </ul>
        <p>Please avoid uploading personal or privileged information that is not needed to check citations.</p>
      </Clause>

      <Clause title="4. Your rights under the DPDP Act">
        <p>
          You may ask us to give you a summary of the personal data we hold and how it is processed, to correct or complete it, to
          erase it, to withdraw consent, and to nominate someone to exercise these rights on your behalf. You can also raise a
          grievance with us, and, if it is not resolved, with the Data Protection Board of India.
        </p>
        <p>The service is intended for legal professionals and is not directed at children.</p>
      </Clause>

      <Clause title="5. Security and breaches">
        <p>
          Data is encrypted at rest and in transit, access is limited to the account owner and the administrators who run the Service, and
          we will notify you and the authorities of a personal data breach as the law requires.
        </p>
      </Clause>

      <Clause title="6. Grievance Officer">
        <address className="not-italic rounded-xl border border-stone-200 bg-white p-4 text-stone-800">
          <p>
            <b>Grievance Officer:</b> {ENTITY.grievanceOfficer}
          </p>
          <p>
            <b>Entity / Platform:</b> {ENTITY.name}
          </p>
          <p>
            <b>Location:</b> {ENTITY.location}
          </p>
          <p>
            <b>Email:</b> <a className="underline" href={`mailto:${ENTITY.grievance}`}>{ENTITY.grievance}</a> /{" "}
            <a className="underline" href={`mailto:${ENTITY.support}`}>{ENTITY.support}</a>
          </p>
        </address>
        <p>We acknowledge a grievance within 48 hours and aim to resolve it within 30 days.</p>
      </Clause>

      <Clause title="7. Changes">
        <p>
          We will post changes here and update the date above. See also the <Link href="/terms" className="underline">Terms of Service</Link>.
        </p>
      </Clause>
    </LegalPage>
  );
}
