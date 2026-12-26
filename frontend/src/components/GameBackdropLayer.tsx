export function GameBackdropLayer() {
  return (
    <div aria-hidden="true" className="pointer-events-none fixed inset-0 z-0 overflow-hidden">
      {/* Crisp diagonal geometric shard backdrop (resolution-independent, theme-aware) */}
      <div
        className="absolute inset-0"
        style={{
          maskImage:
            "linear-gradient(to bottom, rgba(0,0,0,1) 0%, rgba(0,0,0,0.82) 26%, rgba(0,0,0,0.28) 54%, transparent 80%)",
          WebkitMaskImage:
            "linear-gradient(to bottom, rgba(0,0,0,1) 0%, rgba(0,0,0,0.82) 26%, rgba(0,0,0,0.28) 54%, transparent 80%)",
        }}
      >
        <svg
          viewBox="0 0 1600 900"
          preserveAspectRatio="xMidYMin slice"
          className="h-full w-full"
          fill="none"
        >
          <defs>
            <linearGradient id="bh-shard-a" x1="1" y1="0" x2="0.2" y2="1">
              <stop offset="0%" stopColor="var(--shard-a-start)" />
              <stop offset="100%" stopColor="var(--shard-a-end)" />
            </linearGradient>
            <linearGradient id="bh-shard-b" x1="1" y1="0" x2="0.1" y2="1">
              <stop offset="0%" stopColor="var(--shard-b-start)" />
              <stop offset="100%" stopColor="var(--shard-b-end)" />
            </linearGradient>
            <linearGradient id="bh-shard-c" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="var(--shard-c-start)" />
              <stop offset="100%" stopColor="var(--shard-c-end)" />
            </linearGradient>
          </defs>

          {/* Deep background planes for layered depth */}
          <g opacity="0.45">
            <polygon points="1040,0 1320,0 910,660 630,660" fill="url(#bh-shard-b)" />
            <polygon points="1310,0 1580,0 1120,740 850,740" fill="url(#bh-shard-a)" />
            <polygon points="-80,0 240,0 -110,560 -430,560" fill="url(#bh-shard-b)" />
          </g>

          {/* Primary sharp diagonal cluster (upper-right & center-right, behind Navbar) */}
          <polygon points="1180,0 1295,0 1005,465 890,465" fill="url(#bh-shard-a)" />
          <polygon points="1305,0 1365,0 1130,375 1070,375" fill="url(#bh-shard-b)" />
          <polygon points="1225,0 1445,0 1175,432 955,432" fill="url(#bh-shard-a)" opacity="0.55" />
          <polygon points="1450,0 1545,0 1295,400 1200,400" fill="url(#bh-shard-b)" />
          <polygon points="1385,115 1470,115 1235,490 1150,490" fill="url(#bh-shard-a)" opacity="0.7" />
          <polygon points="1540,45 1620,45 1375,440 1295,440" fill="url(#bh-shard-c)" opacity="0.65" />

          {/* Subtle specular leading-edge highlights */}
          <line x1="1180" y1="0" x2="890" y2="465" stroke="var(--shard-edge)" strokeWidth="1" />
          <line x1="1450" y1="0" x2="1200" y2="400" stroke="var(--shard-edge)" strokeWidth="0.9" opacity="0.65" />

          {/* Secondary subtle cluster (far-left flank for balance) */}
          <polygon points="65,0 175,0 -55,368 -165,368" fill="url(#bh-shard-c)" />
          <polygon points="195,0 265,0 45,352 -25,352" fill="url(#bh-shard-b)" opacity="0.7" />
          <polygon points="10,120 85,120 -120,448 -195,448" fill="url(#bh-shard-a)" opacity="0.4" />
        </svg>
      </div>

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
    </div>
  );
}
