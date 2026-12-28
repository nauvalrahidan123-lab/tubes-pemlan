import Image from "next/image";

interface BattleHubLogoProps {
  size?: "sm" | "md" | "lg";
  showWordmark?: boolean;
  className?: string;
}

export function BattleHubLogo({
  size = "sm",
  showWordmark = true,
  className = "",
}: BattleHubLogoProps) {
  const px = size === "lg" ? 44 : size === "md" ? 36 : 28;
  const dim = size === "lg" ? "h-11 w-11" : size === "md" ? "h-9 w-9" : "h-7 w-7";
  const textClass =
    size === "lg" ? "text-xl" : size === "md" ? "text-base" : "text-[14px]";

  return (
    <span className={`inline-flex shrink-0 items-center gap-2.5 whitespace-nowrap ${className}`}>
      <span
        data-theme-keep-dark="true"
        className={`relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-lg border border-white/[0.22] bg-[#07080A] ${dim}`}
        style={{
          boxShadow:
            "inset 0 1px 0 rgba(255,255,255,0.3), 0 4px 16px -4px rgba(255,70,85,0.35)",
        }}
      >
        <Image
          src="/images/battlehub-logo.png"
          alt="BattleHub Logo"
          width={px}
          height={px}
          sizes={`${px}px`}
          quality={80}
          className="h-full w-full scale-110 object-cover"
        />
      </span>
      {showWordmark ? (
        <span className={`font-semibold tracking-tight text-white ${textClass}`}>
          Battle<span className="text-[#CBD2DC]">Hub</span>
        </span>
      ) : null}
    </span>
  );
}
