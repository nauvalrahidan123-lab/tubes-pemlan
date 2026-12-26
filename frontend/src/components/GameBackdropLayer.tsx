const FLOATING_GAMES = [
  {
    src: "/images/games/valorant.svg",
    alt: "Valorant",
    className: "top-20 left-[1%] h-28 w-28 -rotate-12 animate-float-slow hidden sm:flex",
    invert: false,
  },
  {
    src: "/images/games/mlbb.webp",
    alt: "Mobile Legends",
    className: "top-20 right-[1%] h-32 w-32 rotate-12 animate-float-reverse hidden sm:flex",
    invert: false,
  },
  {
    src: "/images/games/pubg.svg",
    alt: "PUBG Mobile",
    className: "top-[44%] left-[0.8%] h-28 w-28 rotate-6 animate-float-reverse hidden md:flex",
    invert: true,
  },
  {
    src: "/images/games/tekken8.svg",
    alt: "Tekken 8",
    className: "top-[44%] right-[0.8%] h-28 w-32 -rotate-6 animate-float-slow hidden md:flex",
    invert: true,
  },
  {
    src: "/images/games/eafc.svg",
    alt: "EA Sports FC",
    className: "bottom-16 left-[1.5%] h-28 w-28 -rotate-6 animate-float-slow hidden lg:flex",
    invert: false,
  },
  {
    src: "/images/games/dota2.svg",
    alt: "Dota 2",
    className: "bottom-20 right-[1.5%] h-28 w-28 rotate-8 animate-float-reverse hidden lg:flex",
    invert: false,
  },
];

export function GameBackdropLayer() {
  return (
    <div aria-hidden="true" className="pointer-events-none fixed inset-0 z-0 overflow-hidden">
      {/* Subtle architectural perspective grid */}
      <div
        className="absolute inset-0 opacity-[0.35]"
        style={{
          backgroundImage:
            "linear-gradient(to right, var(--backdrop-grid) 1px, transparent 1px), linear-gradient(to bottom, var(--backdrop-grid) 1px, transparent 1px)",
          backgroundSize: "52px 52px",
          maskImage:
            "radial-gradient(ellipse 90% 85% at 50% 45%, rgba(0,0,0,0.35) 0%, rgba(0,0,0,0.92) 80%)",
          WebkitMaskImage:
            "radial-gradient(ellipse 90% 85% at 50% 45%, rgba(0,0,0,0.35) 0%, rgba(0,0,0,0.92) 80%)",
        }}
      />

      {/* Ambient luminous atmospheric light fields (pure radial-gradient for 60fps) */}
      <div
        className="absolute inset-0"
        style={{
          background: "var(--backdrop-glow)",
        }}
      />

      {/* Subtle watermark-style floating game logos along outer flanks */}
      {FLOATING_GAMES.map((g) => (
        <div
          key={g.alt}
          className={`absolute items-center justify-center rounded-2xl border border-white/[0.08] bg-white/[0.02] p-3 opacity-[0.13] ${g.className}`}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={g.src}
            alt=""
            className={`h-full w-full object-contain ${g.invert ? "game-logo-invert" : ""}`}
          />
        </div>
      ))}
    </div>
  );
}
