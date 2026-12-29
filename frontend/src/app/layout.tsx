import type { Metadata, Viewport } from "next";
import { JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import { getPublicApiUrl } from "@/lib/api";
import { ThemeProvider } from "@/lib/theme";
import { BattleHubLogo } from "@/components/BattleHubLogo";
import { GameBackdropLayer } from "@/components/GameBackdropLayer";
import { Navbar } from "@/components/Navbar";

const plusJakartaSans = Plus_Jakarta_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-sans",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-mono",
  display: "swap",
});

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export const metadata: Metadata = {
  title: "BattleHub — Competitive Esports Tournament Platform",
  description:
    "Platform kompetisi esports minimalis dan presisi: bracket turnamen, verifikasi skor real-time, tim, dan komunitas.",
};

const THEME_INIT_SCRIPT = `(function(){try{var t=localStorage.getItem('battlehub_theme');var r=document.documentElement;if(t==='light'){r.classList.remove('dark');r.classList.add('light');r.dataset.theme='light';r.style.colorScheme='light';}else{r.classList.remove('light');r.classList.add('dark');r.dataset.theme='dark';r.style.colorScheme='dark';}}catch(e){}})();`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  let apiOrigin = "";
  try {
    apiOrigin = new URL(getPublicApiUrl()).origin;
  } catch {
    apiOrigin = "";
  }
  return (
    <html
      lang="id"
      className={`dark ${plusJakartaSans.variable} ${jetbrainsMono.variable}`}
      suppressHydrationWarning
    >
      <head>
        {apiOrigin ? (
          <>
            <link rel="preconnect" href={apiOrigin} crossOrigin="anonymous" />
            <link rel="dns-prefetch" href={apiOrigin} />
          </>
        ) : null}
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="flex min-h-screen flex-col overflow-x-clip bg-[#050608] font-sans text-[#F4F6F8] antialiased selection:bg-[#FF4655]/30 selection:text-white">
        <ThemeProvider>
          {/* Ambient tournament game logo backdrop & subtle grid */}
          <GameBackdropLayer />
          <AuthProvider>
            <Navbar />
            <main className="relative z-10 mx-auto w-full min-w-0 max-w-[1360px] flex-1 overflow-x-clip px-4 pb-8 pt-6 sm:px-6 lg:px-8">
              {children}
            </main>
            <footer className="relative z-10 mt-12 border-t border-white/[0.08] bg-white/[0.015]">
              <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-4 px-4 py-5 text-xs text-[#8C94A2] sm:px-6 lg:px-8">
                <div className="flex flex-wrap items-center gap-3">
                  <BattleHubLogo size="sm" />
                  <span className="text-white/20">·</span>
                  <span>Platform Turnamen &amp; Komunitas Esports</span>
                </div>
                <span className="text-[#636A75]">© 2026 BattleHub</span>
              </div>
            </footer>
          </AuthProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
