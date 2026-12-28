import Image from "next/image";
import { getGameTheme } from "@/lib/format";

export function GameBadge({
  name,
  size = "md",
}: {
  name?: string | null;
  size?: "sm" | "md" | "lg";
}) {
  const theme = getGameTheme(name);
  const px = size === "sm" ? 36 : size === "lg" ? 56 : 44;
  const dim =
    size === "sm" ? "h-9 w-9" : size === "lg" ? "h-14 w-14" : "h-11 w-11";

  return (
    <div
      title={name || "BattleHub"}
      className={`game-badge-shell flex shrink-0 items-center justify-center overflow-hidden rounded-lg border backdrop-blur-md ${dim} ${theme.borderClass} ${theme.bgTintClass}`}
    >
      {theme.logoSrc ? (
        <Image
          src={theme.logoSrc}
          alt={name || theme.monogram}
          width={px}
          height={px}
          sizes={`${px}px`}
          quality={80}
          unoptimized={theme.logoSrc.endsWith(".svg")}
          className={`h-full w-full ${
            theme.fullBleedLogo
              ? "rounded-[6px] object-cover p-0.5"
              : "object-contain p-1.5"
          } ${theme.invertLogo ? "game-logo-invert" : ""}`}
        />
      ) : (
        <span className={`font-mono text-[10px] font-semibold tracking-wider ${theme.textClass}`}>
          {theme.monogram}
        </span>
      )}
    </div>
  );
}
