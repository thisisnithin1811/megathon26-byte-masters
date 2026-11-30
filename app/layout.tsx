import { ClerkProvider } from "@clerk/nextjs";
import { shadcn } from "@clerk/ui/themes";
import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, Inter } from "next/font/google";
import Link from "next/link";
import { Suspense, type ReactNode } from "react";
import { AuthControls } from "@/components/app/auth-controls";
import { ChatGate } from "@/components/app/chat-gate";
import { NavLinks } from "@/components/app/nav-links";
import { clerkEnabled } from "@/lib/auth-config";
import "./globals.css";

const display = Bricolage_Grotesque({
  variable: "--font-bricolage",
  subsets: ["latin"],
  weight: ["400", "600", "700", "800"],
});

const body = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Green Home Score",
  description:
    "How green is your home today, what should you improve, how much energy and carbon could you save, and could it add value? Models calculate; AI explains.",
};

// viewport-fit=cover lets the page draw under a notch / status bar; without it env(safe-area-inset-*) is
// always 0. The header, footer and chat then pad themselves by those insets (design-system.css).
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

function Shell({ children }: { children: ReactNode }) {
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="topbar">
        <Link href="/" className="brand">
          <svg className="brand-mark" viewBox="0 0 30 30" aria-hidden="true">
            <rect width="30" height="30" rx="8" fill="currentColor" />
            <path d="M7.5 14.5 15 8.5l7.5 6V22a1 1 0 0 1-1 1h-4.2v-5h-4.6v5H8.5a1 1 0 0 1-1-1z" fill="var(--paper)" />
            <path d="M18.6 6.2c2.6.2 4.3 1.9 4.4 4.5-2.7-.1-4.3-1.8-4.4-4.5z" fill="var(--moss)" />
          </svg>
          Green Home Score
        </Link>
        <Suspense fallback={<nav className="nav" aria-label="Main" />}>
          <NavLinks />
        </Suspense>
        <div className="topbar-right">
          <Suspense fallback={<span className="skeleton" style={{ width: 120, height: 32 }} />}>
            <AuthControls enabled={clerkEnabled} />
          </Suspense>
        </div>
      </header>
      {children}
      <Suspense fallback={null}>
        <ChatGate clerkEnabled={clerkEnabled} />
      </Suspense>
      <footer className="foot">
        Model estimates, not guarantees or valuations. UK open data (EPC, NEED, HM Land Registry, DESNZ), Open Government Licence v3.0.
      </footer>
    </>
  );
}

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en-GB" className={`${display.variable} ${body.variable}`}>
      <body className="min-h-full flex flex-col">
        {clerkEnabled ? (
          <ClerkProvider
            appearance={{
              theme: shadcn,
              // The shadcn theme reads --muted as a background and --input as the field fill, but in our
              // design system --muted is grey TEXT and --input is a border colour. Point Clerk at surfaces.
              variables: {
                colorPrimary: "var(--spruce)",
                colorMuted: "var(--muted-surface)",
                colorInput: "var(--surface)",
                colorInputForeground: "var(--ink)",
                fontFamily: "var(--body)",
              },
            }}
          >
            <Shell>{children}</Shell>
          </ClerkProvider>
        ) : (
          <Shell>{children}</Shell>
        )}
      </body>
    </html>
  );
}
