export const TOURNAMENT_FORMATS = [
  { value: "single_elimination", label: "Knockout Bracket", hint: "Lose once, you're out" },
  { value: "double_elimination", label: "Double-Elimination Bracket", hint: "Lose twice before you're eliminated" },
  { value: "round_robin", label: "Round-robin League", hint: "Everyone plays everyone" },
  { value: "swiss_system", label: "Swiss System", hint: "Dynamic pairings based on standings" },
  { value: "multistage", label: "Multistage", hint: "Round-Robin Groups → Knockout Bracket" },
];

export function formatTournamentFormat(format: string): string {
  const known = TOURNAMENT_FORMATS.find((f) => f.value === format);
  if (known) return known.label;
  if (format === "battle_royale_points") return "Battle Royale";
  return format
    .split("_")
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}

export function formatStatusLabel(status: string): string {
  switch (status) {
    case "draft":
      return "Draft";
    case "open":
      return "Open";
    case "ongoing":
      return "Live";
    case "finished":
      return "Finished";
    case "cancelled":
      return "Cancelled";
    case "pending":
      return "Pending";
    case "reported":
      return "Reported";
    case "disputed":
      return "Disputed";
    case "verified":
      return "Verified";
    case "approved":
      return "Approved";
    case "waitlisted":
      return "Waitlisted";
    case "rejected":
      return "Rejected";
    default:
      return status
        .split("_")
        .filter(Boolean)
        .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
        .join(" ");
  }
}

export function getGameMonogram(name?: string | null): string {
  if (!name) return "BH";
  const lower = name.toLowerCase();
  if (lower.includes("mobile legends") || lower.includes("mlbb")) return "MLBB";
  if (lower.includes("valorant")) return "VAL";
  if (lower.includes("pubg")) return "PUBG";
  if (lower.includes("tekken")) return "T8";
  if (lower.includes("ea fc") || lower.includes("fc 26") || lower.includes("fifa")) return "FC26";
  if (lower.includes("dota")) return "D2";
  if (lower.includes("counter") || lower.includes("cs2")) return "CS2";
  if (lower.includes("free fire")) return "FF";

  const words = name
    .replace(/[^a-zA-Z0-9\s]/g, "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (words.length === 1) return words[0].slice(0, 4).toUpperCase();
  return words
    .slice(0, 4)
    .map((w) => w[0])
    .join("")
    .toUpperCase();
}

export interface GameTheme {
  monogram: string;
  accentHex: string;
  borderClass: string;
  textClass: string;
  bgTintClass: string;
  category: "moba" | "fps" | "br" | "fighter" | "sports" | "default";
  logoSrc: string | null;
  bannerSrc: string | null;
  invertLogo?: boolean;
  fullBleedLogo?: boolean;
}

export function getGameTheme(name?: string | null): GameTheme {
  const monogram = getGameMonogram(name);
  const lower = (name || "").toLowerCase();

  if (lower.includes("mobile legends") || lower.includes("mlbb")) {
    return {
      monogram,
      accentHex: "#A855F7",
      borderClass: "border-[#A855F7]/30",
      textClass: "text-[#D8B4FE]",
      bgTintClass: "bg-[#A855F7]/[0.1]",
      category: "moba",
      logoSrc: "/images/games/mlbb.webp",
      bannerSrc: "/images/banners/mlbb.jpg",
    };
  }
  if (lower.includes("dota")) {
    return {
      monogram,
      accentHex: "#EF4444",
      borderClass: "border-[#EF4444]/30",
      textClass: "text-[#FCA5A5]",
      bgTintClass: "bg-[#EF4444]/[0.1]",
      category: "moba",
      logoSrc: "/images/games/dota2.svg",
      bannerSrc: "/images/banners/dota2.jpg",
    };
  }
  if (lower.includes("league of legends") || lower === "lol") {
    return {
      monogram,
      accentHex: "#0EA5E9",
      borderClass: "border-[#0EA5E9]/30",
      textClass: "text-[#7DD3FC]",
      bgTintClass: "bg-[#0EA5E9]/[0.1]",
      category: "moba",
      logoSrc: "/images/games/lol.svg",
      bannerSrc: "/images/banners/lol.jpg",
    };
  }
  if (lower.includes("honor of kings")) {
    return {
      monogram,
      accentHex: "#F59E0B",
      borderClass: "border-[#F59E0B]/30",
      textClass: "text-[#FCD34D]",
      bgTintClass: "bg-[#F59E0B]/[0.1]",
      category: "moba",
      logoSrc: "/images/games/hok.jpg",
      bannerSrc: "/images/banners/hok.jpg",
      fullBleedLogo: true,
    };
  }
  if (lower.includes("pokémon") || lower.includes("pokemon")) {
    return {
      monogram,
      accentHex: "#8B5CF6",
      borderClass: "border-[#8B5CF6]/30",
      textClass: "text-[#C4B5FD]",
      bgTintClass: "bg-[#8B5CF6]/[0.1]",
      category: "moba",
      logoSrc: "/images/games/pokemonunite.jpg",
      bannerSrc: "/images/banners/pokemonunite.jpg",
      fullBleedLogo: true,
    };
  }
  if (lower.includes("valorant")) {
    return {
      monogram,
      accentHex: "#FF4655",
      borderClass: "border-[#FF4655]/35",
      textClass: "text-[#FF858F]",
      bgTintClass: "bg-[#FF4655]/[0.1]",
      category: "fps",
      logoSrc: "/images/games/valorant.svg",
      bannerSrc: "/images/banners/valorant.jpg",
    };
  }
  if (lower.includes("counter") || lower.includes("cs2")) {
    return {
      monogram,
      accentHex: "#F59E0B",
      borderClass: "border-[#F59E0B]/30",
      textClass: "text-[#FCD34D]",
      bgTintClass: "bg-[#F59E0B]/[0.1]",
      category: "fps",
      logoSrc: "/images/games/cs2.svg",
      bannerSrc: "/images/banners/cs2.jpg",
    };
  }
  if (lower.includes("overwatch")) {
    return {
      monogram,
      accentHex: "#F97316",
      borderClass: "border-[#F97316]/30",
      textClass: "text-[#FDBA74]",
      bgTintClass: "bg-[#F97316]/[0.1]",
      category: "fps",
      logoSrc: "/images/games/overwatch2.svg",
      bannerSrc: "/images/banners/overwatch2.jpg",
    };
  }
  if (lower.includes("rainbow six") || lower.includes("r6")) {
    return {
      monogram,
      accentHex: "#64748B",
      borderClass: "border-white/[0.16]",
      textClass: "text-[#CBD5E1]",
      bgTintClass: "bg-white/[0.06]",
      category: "fps",
      logoSrc: "/images/games/r6siege.svg",
      bannerSrc: "/images/banners/r6siege.jpg",
      invertLogo: true,
    };
  }
  if (lower.includes("warzone")) {
    return {
      monogram,
      accentHex: "#10B981",
      borderClass: "border-[#10B981]/30",
      textClass: "text-[#6EE7B7]",
      bgTintClass: "bg-[#10B981]/[0.1]",
      category: "br",
      logoSrc: "/images/games/warzone.png",
      bannerSrc: "/images/banners/warzone.jpg",
      invertLogo: true,
    };
  }
  if (lower.includes("call of duty") || lower.includes("codm")) {
    return {
      monogram,
      accentHex: "#F59E0B",
      borderClass: "border-[#F59E0B]/30",
      textClass: "text-[#FCD34D]",
      bgTintClass: "bg-[#F59E0B]/[0.1]",
      category: "fps",
      logoSrc: "/images/games/codm.jpg",
      bannerSrc: "/images/banners/codm.jpg",
      fullBleedLogo: true,
    };
  }
  if (lower.includes("pubg")) {
    return {
      monogram,
      accentHex: "#F59E0B",
      borderClass: "border-[#F59E0B]/30",
      textClass: "text-[#FCD34D]",
      bgTintClass: "bg-[#F59E0B]/[0.1]",
      category: "br",
      logoSrc: "/images/games/pubg.svg",
      bannerSrc: "/images/banners/pubg.jpg",
      invertLogo: true,
    };
  }
  if (lower.includes("free fire")) {
    return {
      monogram,
      accentHex: "#F97316",
      borderClass: "border-[#F97316]/30",
      textClass: "text-[#FDBA74]",
      bgTintClass: "bg-[#F97316]/[0.1]",
      category: "br",
      logoSrc: "/images/games/freefire.jpg",
      bannerSrc: "/images/banners/freefire.jpg",
      fullBleedLogo: true,
    };
  }
  if (lower.includes("apex")) {
    return {
      monogram,
      accentHex: "#EF4444",
      borderClass: "border-[#EF4444]/30",
      textClass: "text-[#FCA5A5]",
      bgTintClass: "bg-[#EF4444]/[0.1]",
      category: "br",
      logoSrc: "/images/games/apex.svg",
      bannerSrc: "/images/banners/apex.jpg",
      invertLogo: true,
    };
  }
  if (lower.includes("fortnite")) {
    return {
      monogram,
      accentHex: "#38BDF8",
      borderClass: "border-[#38BDF8]/30",
      textClass: "text-[#7DD3FC]",
      bgTintClass: "bg-[#38BDF8]/[0.1]",
      category: "br",
      logoSrc: "/images/games/fortnite.svg",
      bannerSrc: "/images/banners/fortnite.jpg",
      invertLogo: true,
    };
  }
  if (lower.includes("tekken")) {
    return {
      monogram,
      accentHex: "#06B6D4",
      borderClass: "border-[#06B6D4]/30",
      textClass: "text-[#67E8F9]",
      bgTintClass: "bg-[#06B6D4]/[0.1]",
      category: "fighter",
      logoSrc: "/images/games/tekken8.svg",
      bannerSrc: "/images/banners/tekken8.jpg",
      invertLogo: true,
    };
  }
  if (lower.includes("street fighter")) {
    return {
      monogram,
      accentHex: "#06B6D4",
      borderClass: "border-[#06B6D4]/30",
      textClass: "text-[#67E8F9]",
      bgTintClass: "bg-[#06B6D4]/[0.1]",
      category: "fighter",
      logoSrc: "/images/games/streetfighter.png",
      bannerSrc: "/images/banners/streetfighter.jpg",
    };
  }
  if (lower.includes("mortal kombat")) {
    return {
      monogram,
      accentHex: "#F59E0B",
      borderClass: "border-[#F59E0B]/30",
      textClass: "text-[#FCD34D]",
      bgTintClass: "bg-[#F59E0B]/[0.1]",
      category: "fighter",
      logoSrc: "/images/games/mk1.svg",
      bannerSrc: "/images/banners/mk1.jpg",
    };
  }
  if (lower.includes("smash")) {
    return {
      monogram,
      accentHex: "#EF4444",
      borderClass: "border-[#EF4444]/30",
      textClass: "text-[#FCA5A5]",
      bgTintClass: "bg-[#EF4444]/[0.1]",
      category: "fighter",
      logoSrc: "/images/games/smash.svg",
      bannerSrc: "/images/banners/smash.png",
    };
  }
  if (lower.includes("brawlhalla")) {
    return {
      monogram,
      accentHex: "#38BDF8",
      borderClass: "border-[#38BDF8]/30",
      textClass: "text-[#7DD3FC]",
      bgTintClass: "bg-[#38BDF8]/[0.1]",
      category: "fighter",
      logoSrc: "/images/games/brawlhalla.jpg",
      bannerSrc: "/images/banners/brawlhalla.jpg",
      fullBleedLogo: true,
    };
  }
  if (lower.includes("ea sports") || lower.includes("ea fc") || lower.includes("fifa")) {
    return {
      monogram,
      accentHex: "#10B981",
      borderClass: "border-[#10B981]/30",
      textClass: "text-[#6EE7B7]",
      bgTintClass: "bg-[#10B981]/[0.1]",
      category: "sports",
      logoSrc: "/images/games/eafc.svg",
      bannerSrc: "/images/banners/eafc.jpg",
      invertLogo: false,
    };
  }
  if (lower.includes("efootball")) {
    return {
      monogram,
      accentHex: "#3B82F6",
      borderClass: "border-[#3B82F6]/30",
      textClass: "text-[#93C5FD]",
      bgTintClass: "bg-[#3B82F6]/[0.1]",
      category: "sports",
      logoSrc: "/images/games/efootball.jpg",
      bannerSrc: "/images/banners/efootball.jpg",
      fullBleedLogo: true,
    };
  }
  if (lower.includes("rocket league")) {
    return {
      monogram,
      accentHex: "#3B82F6",
      borderClass: "border-[#3B82F6]/30",
      textClass: "text-[#93C5FD]",
      bgTintClass: "bg-[#3B82F6]/[0.1]",
      category: "sports",
      logoSrc: "/images/games/rocketleague.jpg",
      bannerSrc: "/images/banners/rocketleague.jpg",
      fullBleedLogo: true,
    };
  }
  if (lower.includes("nba")) {
    return {
      monogram,
      accentHex: "#F97316",
      borderClass: "border-[#F97316]/30",
      textClass: "text-[#FDBA74]",
      bgTintClass: "bg-[#F97316]/[0.1]",
      category: "sports",
      logoSrc: "/images/games/nba2k.jpg",
      bannerSrc: "/images/banners/nba2k.jpg",
      fullBleedLogo: true,
    };
  }
  if (lower.includes("clash royale")) {
    return {
      monogram,
      accentHex: "#3B82F6",
      borderClass: "border-[#3B82F6]/30",
      textClass: "text-[#93C5FD]",
      bgTintClass: "bg-[#3B82F6]/[0.1]",
      category: "default",
      logoSrc: "/images/games/clashroyale.jpg",
      bannerSrc: "/images/banners/clashroyale.jpg",
      fullBleedLogo: true,
    };
  }
  if (lower.includes("chess")) {
    return {
      monogram,
      accentHex: "#10B981",
      borderClass: "border-[#10B981]/30",
      textClass: "text-[#6EE7B7]",
      bgTintClass: "bg-[#10B981]/[0.1]",
      category: "default",
      logoSrc: "/images/games/chess.jpg",
      bannerSrc: "/images/banners/chess.jpg",
      fullBleedLogo: true,
    };
  }
  return {
    monogram,
    accentHex: "#9A9FA8",
    borderClass: "border-white/[0.14]",
    textClass: "text-[#D4D8DF]",
    bgTintClass: "bg-white/[0.05]",
    category: "default",
    logoSrc: null,
    bannerSrc: null,
  };
}

export function formatShortDate(iso?: string | null): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "-";
  try {
    return (
      new Intl.DateTimeFormat("id-ID", {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        timeZone: "Asia/Jakarta",
      }).format(date) + " WIB"
    );
  } catch {
    return date.toISOString().slice(0, 16).replace("T", " ");
  }
}

export function formatDateOnly(iso?: string | null): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "-";
  try {
    return new Intl.DateTimeFormat("id-ID", {
      day: "2-digit",
      month: "short",
      year: "numeric",
      timeZone: "Asia/Jakarta",
    }).format(date);
  } catch {
    return date.toISOString().slice(0, 10);
  }
}
