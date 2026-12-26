import type { MatchOut } from "@/lib/types";
import { formatTournamentFormat } from "@/lib/format";

const CARD_W = 240;
const CARD_H = 68;
const SCORE_W = 36;
const COL_GAP = 56;
const ROW_GAP = 20;
const PAD_X = 48;
const PAD_TOP = 96;
const PAD_BOTTOM = 48;
const STAGE_GAP = 56;

interface MatchSlot {
  p1: string;
  p2: string;
  s1: string;
  s2: string;
  p1Win: boolean;
  p2Win: boolean;
  label: string;
}

function getSlot(m: MatchOut, isTeam: boolean): MatchSlot {
  if (isTeam) {
    const hasBoth = m.team1_id != null && m.team2_id != null;
    const hasOne = (m.team1_id != null) !== (m.team2_id != null);
    const isBye = (m.status === "verified" && !hasBoth) || (m.round_number === 1 && hasOne);
    const hasWinner = m.winner_team_id != null;
    return {
      p1: m.team1_name || (m.team1_id != null ? `Team #${m.team1_id}` : isBye ? "BYE" : "TBD"),
      p2: m.team2_name || (m.team2_id != null ? `Team #${m.team2_id}` : isBye ? "BYE" : "TBD"),
      s1: m.score_p1 != null ? String(m.score_p1) : "-",
      s2: m.score_p2 != null ? String(m.score_p2) : "-",
      p1Win: hasWinner && m.winner_team_id === m.team1_id,
      p2Win: hasWinner && m.winner_team_id === m.team2_id,
      label: `R${m.round_number} · M${m.match_number}`,
    };
  }
  const hasBoth = m.player1_id != null && m.player2_id != null;
  const hasOne = (m.player1_id != null) !== (m.player2_id != null);
  const isBye = (m.status === "verified" && !hasBoth) || (m.round_number === 1 && hasOne);
  const hasWinner = m.winner_id != null;
  return {
    p1: m.player1_name || (m.player1_id != null ? `Player #${m.player1_id}` : isBye ? "BYE" : "TBD"),
    p2: m.player2_name || (m.player2_id != null ? `Player #${m.player2_id}` : isBye ? "BYE" : "TBD"),
    s1: m.score_p1 != null ? String(m.score_p1) : "-",
    s2: m.score_p2 != null ? String(m.score_p2) : "-",
    p1Win: hasWinner && m.winner_id === m.player1_id,
    p2Win: hasWinner && m.winner_id === m.player2_id,
    label: `R${m.round_number} · M${m.match_number}`,
  };
}

function roundRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number
) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function truncateText(ctx: CanvasRenderingContext2D, text: string, maxW: number): string {
  if (ctx.measureText(text).width <= maxW) return text;
  let out = text;
  while (out.length > 0 && ctx.measureText(`${out}…`).width > maxW) {
    out = out.slice(0, -1);
  }
  return `${out}…`;
}

function groupByRound(list: MatchOut[]): Array<{ round: number; matches: MatchOut[] }> {
  const map = new Map<number, MatchOut[]>();
  for (const m of list) {
    const arr = map.get(m.round_number) ?? [];
    arr.push(m);
    map.set(m.round_number, arr);
  }
  return Array.from(map.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([round, ms]) => ({
      round,
      matches: [...ms].sort((a, b) => a.match_number - b.match_number),
    }));
}

interface StageSection {
  title: string;
  rounds: Array<{ round: number; matches: MatchOut[] }>;
}

function buildStages(matches: MatchOut[], format: string): StageSection[] {
  if (format === "double_elimination") {
    const upper = matches.filter((m) => m.bracket === "upper");
    const lower = matches.filter((m) => m.bracket === "lower");
    const gf = matches.filter((m) => m.bracket === "grand_final" && m.round_number === 1);
    const stages: StageSection[] = [];
    if (upper.length) stages.push({ title: "Upper Bracket", rounds: groupByRound(upper) });
    if (lower.length) stages.push({ title: "Lower Bracket", rounds: groupByRound(lower) });
    if (gf.length) stages.push({ title: "Grand Final", rounds: groupByRound(gf) });
    return stages;
  }

  const stageNames = new Set(matches.map((m) => m.bracket || "main"));
  if (stageNames.size > 1) {
    const out: StageSection[] = [];
    for (const s of stageNames) {
      const title = s === "group" ? "Babak Grup" : s === "playoff" ? "Playoff" : s.toUpperCase();
      out.push({ title, rounds: groupByRound(matches.filter((m) => (m.bracket || "main") === s)) });
    }
    return out;
  }

  return [{ title: "", rounds: groupByRound(matches) }];
}

function slugify(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "") || "turnamen";
}

export function exportBracketToPng(params: {
  tournamentName: string;
  format: string;
  matches: MatchOut[];
  isTeamTournament: boolean;
}): void {
  const { tournamentName, format, matches, isTeamTournament } = params;
  if (!matches.length) return;

  const stages = buildStages(matches, format);
  let maxCols = 1;
  const stageHeights: number[] = [];

  for (const st of stages) {
    maxCols = Math.max(maxCols, st.rounds.length);
    const maxRows = Math.max(1, ...st.rounds.map((r) => r.matches.length));
    const titleH = st.title ? 34 : 0;
    const roundHeaderH = 26;
    stageHeights.push(titleH + roundHeaderH + maxRows * CARD_H + (maxRows - 1) * ROW_GAP);
  }

  const contentW = maxCols * CARD_W + (maxCols - 1) * COL_GAP;
  const totalW = Math.max(680, PAD_X * 2 + contentW);
  const totalH =
    PAD_TOP +
    stageHeights.reduce((a, b) => a + b, 0) +
    Math.max(0, stages.length - 1) * STAGE_GAP +
    PAD_BOTTOM;

  const scale = 2;
  const canvas = document.createElement("canvas");
  canvas.width = totalW * scale;
  canvas.height = totalH * scale;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  ctx.scale(scale, scale);

  const isLight =
    typeof document !== "undefined" && document.documentElement.classList.contains("light");
  const palette = isLight
    ? {
        bg: "#F8FAFC",
        gradMid: "rgba(15, 23, 42, 0.03)",
        title: "#0F172A",
        muted: "#475569",
        brand: "#334155",
        divider: "rgba(15, 23, 42, 0.09)",
        cardBg: "#FFFFFF",
        cardBorder: "rgba(15, 23, 42, 0.12)",
        winBg: "rgba(16, 185, 129, 0.08)",
        winBar: "#059669",
        scoreBg: "rgba(15, 23, 42, 0.05)",
        winScoreBg: "#F97316",
        winName: "#0F172A",
        loseName: "#64748B",
        defaultName: "#1E293B",
        loseScore: "#475569",
        connector: "rgba(15, 23, 42, 0.22)",
      }
    : {
        bg: "#07090E",
        gradMid: "rgba(255, 255, 255, 0.04)",
        title: "#F4F6F8",
        muted: "#9A9FA8",
        brand: "#CBD2DC",
        divider: "rgba(255, 255, 255, 0.08)",
        cardBg: "#12151E",
        cardBorder: "rgba(255, 255, 255, 0.12)",
        winBg: "rgba(255, 255, 255, 0.05)",
        winBar: "#34D399",
        scoreBg: "rgba(255, 255, 255, 0.05)",
        winScoreBg: "#F97316",
        winName: "#FFFFFF",
        loseName: "#8C94A2",
        defaultName: "#E2E8F0",
        loseScore: "#9CA3AF",
        connector: "rgba(255, 255, 255, 0.16)",
      };

  // Background
  ctx.fillStyle = palette.bg;
  ctx.fillRect(0, 0, totalW, totalH);

  // Subtle top accent gradient
  const grad = ctx.createLinearGradient(0, 0, totalW, 0);
  grad.addColorStop(0, "rgba(255, 70, 85, 0.14)");
  grad.addColorStop(0.5, palette.gradMid);
  grad.addColorStop(1, "rgba(6, 182, 212, 0.08)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, totalW, 74);

  // Header
  ctx.fillStyle = palette.title;
  ctx.font = "700 22px system-ui, -apple-system, sans-serif";
  ctx.textBaseline = "middle";
  ctx.fillText(truncateText(ctx, tournamentName, totalW - 220), PAD_X, 32);

  ctx.fillStyle = palette.muted;
  ctx.font = "500 12px ui-monospace, SFMono-Regular, monospace";
  ctx.fillText(formatTournamentFormat(format).toUpperCase(), PAD_X, 54);

  ctx.textAlign = "right";
  ctx.fillStyle = palette.brand;
  ctx.font = "700 13px system-ui, -apple-system, sans-serif";
  ctx.fillText("BattleHub", totalW - PAD_X, 40);
  ctx.textAlign = "left";

  // Hairline below header
  ctx.strokeStyle = palette.divider;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(PAD_X, 74);
  ctx.lineTo(totalW - PAD_X, 74);
  ctx.stroke();

  let cursorY = PAD_TOP;

  stages.forEach((stage, sIdx) => {
    if (stage.title) {
      ctx.fillStyle = palette.title;
      ctx.font = "700 15px system-ui, -apple-system, sans-serif";
      ctx.fillText(stage.title, PAD_X, cursorY + 12);
      cursorY += 34;
    }

    const colCenters: Array<Array<{ x: number; y: number }>> = [];
    const maxRows = Math.max(1, ...stage.rounds.map((r) => r.matches.length));
    const stageBodyH = maxRows * CARD_H + (maxRows - 1) * ROW_GAP;
    const roundStartY = cursorY + 26;

    stage.rounds.forEach((roundGroup, colIdx) => {
      const x = PAD_X + colIdx * (CARD_W + COL_GAP);

      // Round header
      ctx.fillStyle = palette.muted;
      ctx.font = "600 11px ui-monospace, SFMono-Regular, monospace";
      const rLabel =
        stage.title === "Grand Final"
          ? "FINAL"
          : colIdx === stage.rounds.length - 1 && stage.rounds.length > 1 && stage.title !== "Lower Bracket"
            ? "FINAL"
            : `ROUND ${roundGroup.round}`;
      ctx.fillText(rLabel, x, cursorY + 8);

      ctx.strokeStyle = palette.divider;
      ctx.beginPath();
      ctx.moveTo(x, cursorY + 18);
      ctx.lineTo(x + CARD_W, cursorY + 18);
      ctx.stroke();

      const n = roundGroup.matches.length;
      const stepY = n > 0 ? stageBodyH / n : stageBodyH;
      const centers: Array<{ x: number; y: number }> = [];

      roundGroup.matches.forEach((m, rowIdx) => {
        const y = roundStartY + rowIdx * stepY + (stepY - CARD_H) / 2;
        const slot = getSlot(m, isTeamTournament);

        // Card container
        roundRect(ctx, x, y, CARD_W, CARD_H, 10);
        ctx.fillStyle = palette.cardBg;
        ctx.fill();
        ctx.strokeStyle = palette.cardBorder;
        ctx.lineWidth = 1;
        ctx.stroke();

        ctx.save();
        roundRect(ctx, x, y, CARD_W, CARD_H, 10);
        ctx.clip();

        const halfH = CARD_H / 2;
        const nameW = CARD_W - SCORE_W - 22;

        // Winner row subtle tint + left green bar
        if (slot.p1Win) {
          ctx.fillStyle = palette.winBg;
          ctx.fillRect(x, y, CARD_W - SCORE_W, halfH);
          ctx.fillStyle = palette.winBar;
          ctx.fillRect(x, y, 3, halfH);
        }
        if (slot.p2Win) {
          ctx.fillStyle = palette.winBg;
          ctx.fillRect(x, y + halfH, CARD_W - SCORE_W, halfH);
          ctx.fillStyle = palette.winBar;
          ctx.fillRect(x, y + halfH, 3, halfH);
        }

        // Score boxes
        ctx.fillStyle = slot.p1Win ? palette.winScoreBg : palette.scoreBg;
        ctx.fillRect(x + CARD_W - SCORE_W, y, SCORE_W, halfH);
        ctx.fillStyle = slot.p2Win ? palette.winScoreBg : palette.scoreBg;
        ctx.fillRect(x + CARD_W - SCORE_W, y + halfH, SCORE_W, halfH);

        // Dividers
        ctx.strokeStyle = palette.divider;
        ctx.beginPath();
        ctx.moveTo(x, y + halfH);
        ctx.lineTo(x + CARD_W, y + halfH);
        ctx.moveTo(x + CARD_W - SCORE_W, y);
        ctx.lineTo(x + CARD_W - SCORE_W, y + CARD_H);
        ctx.stroke();

        // Names
        ctx.textBaseline = "middle";
        ctx.font = `${slot.p1Win ? "600" : "400"} 12px system-ui, -apple-system, sans-serif`;
        ctx.fillStyle = slot.p1Win ? palette.winName : slot.p2Win ? palette.loseName : palette.defaultName;
        ctx.fillText(truncateText(ctx, slot.p1, nameW), x + 12, y + halfH / 2);

        ctx.font = `${slot.p2Win ? "600" : "400"} 12px system-ui, -apple-system, sans-serif`;
        ctx.fillStyle = slot.p2Win ? palette.winName : slot.p1Win ? palette.loseName : palette.defaultName;
        ctx.fillText(truncateText(ctx, slot.p2, nameW), x + 12, y + halfH + halfH / 2);

        // Scores
        ctx.textAlign = "center";
        ctx.font = "600 12px ui-monospace, SFMono-Regular, monospace";
        ctx.fillStyle = slot.p1Win ? "#FFFFFF" : palette.loseScore;
        ctx.fillText(slot.s1, x + CARD_W - SCORE_W / 2, y + halfH / 2);
        ctx.fillStyle = slot.p2Win ? "#FFFFFF" : palette.loseScore;
        ctx.fillText(slot.s2, x + CARD_W - SCORE_W / 2, y + halfH + halfH / 2);
        ctx.textAlign = "left";

        ctx.restore();
        centers.push({ x, y: y + CARD_H / 2 });
      });

      colCenters.push(centers);
    });

    // Connector lines between adjacent rounds
    ctx.strokeStyle = palette.connector;
    ctx.lineWidth = 1.5;
    for (let c = 0; c < colCenters.length - 1; c++) {
      const curr = colCenters[c];
      const next = colCenters[c + 1];
      if (!curr.length || !next.length) continue;
      const ratio = curr.length / next.length;
      if (Math.abs(ratio - 2) < 0.01) {
        next.forEach((dst, i) => {
          const a = curr[i * 2];
          const b = curr[i * 2 + 1];
          const midX = a.x + CARD_W + COL_GAP / 2;
          ctx.beginPath();
          ctx.moveTo(a.x + CARD_W, a.y);
          ctx.lineTo(midX, a.y);
          ctx.lineTo(midX, b.y);
          ctx.lineTo(b.x + CARD_W, b.y);
          ctx.moveTo(midX, dst.y);
          ctx.lineTo(dst.x, dst.y);
          ctx.stroke();
        });
      } else if (curr.length === next.length) {
        curr.forEach((src, i) => {
          const dst = next[i];
          ctx.beginPath();
          ctx.moveTo(src.x + CARD_W, src.y);
          ctx.lineTo(dst.x, dst.y);
          ctx.stroke();
        });
      }
    }

    cursorY = roundStartY + stageBodyH + (sIdx < stages.length - 1 ? STAGE_GAP : 0);
  });

  const link = document.createElement("a");
  link.download = `bracket-${slugify(tournamentName)}.png`;
  link.href = canvas.toDataURL("image/png");
  link.click();
}
