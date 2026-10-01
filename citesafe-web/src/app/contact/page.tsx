import type { Metadata } from "next";
import { ContactForm } from "@/components/ContactForm";

export const metadata: Metadata = { title: "Contact | CiteSafe" };

const DETAILS = [
  { label: "Email", value: process.env.NEXT_PUBLIC_SUPPORT_EMAIL },
  { label: "Phone", value: process.env.NEXT_PUBLIC_SUPPORT_PHONE },
  { label: "Chamber address", value: process.env.NEXT_PUBLIC_SUPPORT_ADDRESS },
];

export default function ContactPage() {
  return (
    <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
      <h1 className="text-5xl text-ink">Contact</h1>
      <div className="mt-12 grid gap-12 md:grid-cols-2">
        <section className="h-fit">
          <h2 className="text-sm font-semibold uppercase tracking-[0.18em] text-stone-500">Chamber support</h2>
          <dl className="mt-3 space-y-3 text-sm">
            {DETAILS.map((d) => (
              <div key={d.label}>
                <dt className="font-medium">{d.label}</dt>
                <dd className={d.value ? "" : "italic text-stone-500"}>{d.value || "not configured yet"}</dd>
              </div>
            ))}
          </dl>
        </section>
        <section>
          <ContactForm />
        </section>
      </div>
    </div>
  );
}
