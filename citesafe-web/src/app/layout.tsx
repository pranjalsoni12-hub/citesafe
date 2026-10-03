import type { Metadata } from "next";
import { Inter, Newsreader } from "next/font/google";
import "./globals.css";
import { Navbar } from "@/components/Navbar";
import { Footer } from "@/components/Footer";
import { Motion } from "@/components/Motion";
import { AuthProvider } from "@/lib/auth";

const inter = Inter({ variable: "--font-inter", subsets: ["latin"] });
const serif = Newsreader({ variable: "--font-serif-display", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "CiteSafe | Legal Citation Integrity Engine",
  description:
    "Vet every citation in your brief against IndianKanoon before the court does. Built by a litigator for courtroom practice.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${inter.variable} ${serif.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col">
        <Motion>
          <AuthProvider>
            <div className="bg-black px-4 py-2 text-center text-xs tracking-wide text-white/80">
              CiteSafe Legal Intelligence • Verified against authentic judicial records
            </div>
            <Navbar />
            <main className="flex-1">{children}</main>
            <Footer />
          </AuthProvider>
        </Motion>
      </body>
    </html>
  );
}
