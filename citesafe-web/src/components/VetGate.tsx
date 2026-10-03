import { JOURNEY } from "@/lib/content";
import { GoogleSignInButton } from "./GoogleSignInButton";
import { Showcase } from "./Showcase";

function SignInCard() {
  return (
    <div className="rounded-2xl border border-stone-200 bg-white p-6 sm:p-8">
      <h3 className="text-2xl text-ink">Sign in with Google to Verify Your Brief</h3>
      <p className="mt-2 max-w-xl text-stone-600">
        Vetting is for signed-in advocates, so your drafts stay private and your first one is free. You will get one
        free draft (up to 8 citations).
      </p>
      <div className="mt-5">
        <GoogleSignInButton size="large" />
      </div>
    </div>
  );
}

/** What guests see instead of the console: a real product tour and one clear call to action. No upload, no API use. */
export function VetGate({ compact = false }: { compact?: boolean }) {
  if (compact) return <SignInCard />;
  return (
    <div className="space-y-16">
      <Showcase cta={<SignInCard />} />
      <ol className="grid gap-px overflow-hidden rounded-2xl bg-stone-200 sm:grid-cols-2 lg:grid-cols-5">
        {JOURNEY.map((j) => (
          <li key={j.n} className="bg-stone-50 p-5">
            <p className="font-serif text-sm text-stone-500">{j.n}</p>
            <p className="mt-1 font-medium text-ink">{j.title}</p>
            <p className="mt-1 text-sm text-stone-600">{j.text}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}
