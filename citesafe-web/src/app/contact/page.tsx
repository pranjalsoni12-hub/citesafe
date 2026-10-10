import type { Metadata } from "next";
import { Mail } from "lucide-react";
import { ContactForm } from "@/components/ContactForm";
import { ENTITY, REPORT_ERROR_MAILTO, UPLOAD_LIMITS } from "@/lib/content";

export const metadata: Metadata = { title: "Contact Us & Processing Support | CiteSafe" };

const STEPS = [
  {
    title: "Document clarity and scans",
    body: "Make sure the brief is not an illegible, skewed or blurred physical Xerox or photocopy. The text should be machine-readable, or a clean, high-contrast black-and-white scan. Scanned images are not read (there is no OCR), so paste the text instead if you only have a photograph.",
  },
  {
    title: "File ceiling and page limit",
    body: `Check that the file is under ${UPLOAD_LIMITS.mb} MB and within the ${UPLOAD_LIMITS.pages}-page single-brief limit. PDFs are counted by their real pages; Word and text files are measured at about ${UPLOAD_LIMITS.charsPerPage.toLocaleString("en-IN")} characters per page. A longer brief is rejected, so split it and verify the parts separately.`,
  },
  {
    title: "Unprotected PDFs",
    body: "Confirm that the PDF is not password-protected and is not restricted against content extraction. If it is, remove the password or restrictions (for example, print it to a new PDF) and upload it again.",
  },
];

export default function ContactPage() {
  return (
    <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
      <h1 className="text-4xl text-ink sm:text-5xl">Contact Us &amp; Processing Support</h1>
      <div className="mt-12 grid gap-12 md:grid-cols-2">
        <section className="h-fit">
          <h2 className="text-sm font-semibold uppercase tracking-[0.18em] text-stone-500">Details</h2>
          <dl className="mt-3 space-y-3 text-sm">
            <div>
              <dt className="font-medium">Entity</dt>
              <dd>{ENTITY.name}</dd>
            </div>
            <div>
              <dt className="font-medium">Location</dt>
              <dd>{ENTITY.location}</dd>
            </div>
            <div>
              <dt className="font-medium">Direct support</dt>
              <dd>
                <a className="underline" href={`mailto:${ENTITY.support}`}>{ENTITY.support}</a>
              </dd>
            </div>
            <div>
              <dt className="font-medium">Grievance</dt>
              <dd>
                <a className="underline" href={`mailto:${ENTITY.grievance}`}>{ENTITY.grievance}</a>
              </dd>
            </div>
          </dl>
        </section>
        <section>
          <ContactForm />
        </section>
      </div>

      <section className="mt-20" aria-labelledby="troubleshooting">
        <h2 id="troubleshooting" className="text-3xl text-ink">
          Document Upload &amp; Processing Troubleshooting
        </h2>
        <p className="mt-2 max-w-2xl text-stone-600">Most extraction errors come from the file itself. Work through these steps first.</p>
        <ol className="mt-8 grid gap-4 md:grid-cols-3">
          {STEPS.map((s, i) => (
            <li key={s.title} className="rounded-2xl border border-stone-200 bg-white p-5">
              <p className="text-xs font-semibold uppercase tracking-[0.18em] text-stone-500">Step {i + 1}</p>
              <h3 className="mt-1 text-lg font-semibold text-stone-900">{s.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-stone-700">{s.body}</p>
            </li>
          ))}
        </ol>
        <div className="mt-6 rounded-2xl border border-[#FCD34D] bg-[#FFFBEB] p-6" data-testid="support-fallback">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#92400E]">Step 4 · Direct support fallback</p>
          <p className="mt-2 text-lg font-semibold text-stone-900">
            Still facing an extraction error? Take a screenshot of the error and click below.
          </p>
          <a
            href={REPORT_ERROR_MAILTO}
            className="mt-4 inline-flex items-center gap-2 rounded-full bg-[#111] px-6 py-3 text-sm font-medium text-white hover:bg-stone-800"
          >
            <Mail size={16} aria-hidden /> Report Error via Email (support@citesafe.in)
          </a>
          <p className="mt-3 text-xs text-stone-600">
            This opens your email app with the address, subject and a template filled in. Attach your screenshot before sending.
          </p>
        </div>
      </section>
    </div>
  );
}
