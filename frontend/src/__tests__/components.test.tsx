import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { BattleHubLogo } from "@/components/BattleHubLogo";
import { BracketTree } from "@/components/BracketTree";
import { GameBadge } from "@/components/GameBadge";
import { HeroArenaWorkspace } from "@/components/HeroArenaWorkspace";
import { PublicTournamentBoard } from "@/components/PublicTournamentBoard";
import { StatusBadge } from "@/components/StatusBadge";
import { formatTournamentFormat, getGameMonogram, getGameTheme } from "@/lib/format";
import { THEME_STORAGE_KEY, ThemeProvider, useTheme } from "@/lib/theme";

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    className,
  }: {
    href: string;
    children: React.ReactNode;
    className?: string;
  }) => (
    <a href={href} className={className}>
      {children}
    </a>
  ),
}));

vi.mock("next/image", () => ({
  default: ({
    src,
    alt,
    width,
    height,
    className,
  }: {
    src: string | { src: string };
    alt: string;
    width?: number;
    height?: number;
    className?: string;
  }) => (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={typeof src === "string" ? src : src.src}
      alt={alt}
      width={width}
      height={height}
      className={className}
    />
  ),
}));

describe("Komponen & Formatter Obsidian Precision", () => {
  it("merender StatusBadge sesuai label dan varian status Fase C", () => {
    const { rerender } = render(<StatusBadge status="ongoing" />);
    expect(screen.getByText("Live")).toBeInTheDocument();

    rerender(<StatusBadge status="open" />);
    expect(screen.getByText("Open")).toBeInTheDocument();

    rerender(<StatusBadge status="pending" />);
    expect(screen.getByText("Pending")).toBeInTheDocument();

    rerender(<StatusBadge status="disputed" />);
    expect(screen.getByText("Disputed")).toBeInTheDocument();

    rerender(<StatusBadge status="cancelled" />);
    expect(screen.getByText("Cancelled")).toBeInTheDocument();

    rerender(<StatusBadge status="approved" />);
    expect(screen.getByText("Approved")).toBeInTheDocument();

    rerender(<StatusBadge status="waitlisted" />);
    expect(screen.getByText("Waitlisted")).toBeInTheDocument();

    rerender(<StatusBadge status="rejected" />);
    expect(screen.getByText("Rejected")).toBeInTheDocument();
  });

  it("memformat nama format turnamen dan monogram game tanpa snake_case", () => {
    expect(formatTournamentFormat("single_elimination")).toBe("Knockout Bracket");
    expect(formatTournamentFormat("round_robin")).toBe("Round-robin League");
    expect(formatTournamentFormat("battle_royale_points")).toBe("Battle Royale");
    expect(getGameMonogram("Mobile Legends: Bang Bang")).toBe("MLBB");
    expect(getGameMonogram("EA FC 26")).toBe("FC26");
    expect(getGameMonogram("Tekken 8")).toBe("T8");
    expect(getGameTheme("Valorant").accentHex).toBe("#FF4655");
    expect(getGameTheme("PUBG Mobile").category).toBe("br");
  });

  it("merender GameBadge dengan logo resmi game dan BattleHubLogo", () => {
    render(
      <>
        <GameBadge name="Mobile Legends: Bang Bang" size="md" />
        <BattleHubLogo size="md" />
      </>
    );
    const mlbbImg = screen.getByAltText("Mobile Legends: Bang Bang");
    expect(mlbbImg).toHaveAttribute("src", "/images/games/mlbb.webp");
    const brandImg = screen.getByAltText("BattleHub Logo");
    expect(brandImg).toHaveAttribute("src", "/images/battlehub-logo.png");
  });

  it("merender BracketTree single elimination dengan kolom ronde dan node match", () => {
    render(
      <BracketTree
        format="single_elimination"
        canInteract={false}
        isOrganizerOrAdmin={false}
        onSelectReport={() => {}}
        onVerify={() => {}}
        matches={[
          {
            id: 1,
            tournament_id: 1,
            round_number: 1,
            match_number: 1,
            team1_id: 1,
            team2_id: 2,
            team1_name: "Garuda Esports",
            team2_name: "Nusantara Five",
            winner_team_id: 1,
            score_p1: 2,
            score_p2: 1,
            status: "verified",
          },
          {
            id: 2,
            tournament_id: 1,
            round_number: 1,
            match_number: 2,
            team1_id: 3,
            team2_id: 4,
            team1_name: "Valkyrie Tactical",
            team2_name: "Shadow Strikers",
            winner_team_id: null,
            status: "pending",
          },
          {
            id: 3,
            tournament_id: 1,
            round_number: 2,
            match_number: 1,
            team1_id: 1,
            team2_id: null,
            team1_name: "Garuda Esports",
            winner_team_id: null,
            status: "pending",
          },
        ]}
      />
    );

    expect(screen.getByText("Semifinal")).toBeInTheDocument();
    expect(screen.getByText("Grand Final")).toBeInTheDocument();
    expect(screen.getAllByText("M#1")).toHaveLength(2);
    expect(screen.getByText("M#2")).toBeInTheDocument();
    expect(screen.getAllByText("Garuda Esports").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Nusantara Five")).toBeInTheDocument();
  });

  it("merender BracketTree aksi kontekstual dan mode Battle Royale", () => {
    const onSelectBr = vi.fn();
    const { rerender } = render(
      <BracketTree
        format="single_elimination"
        tournamentStatus="ongoing"
        canInteract={true}
        isOrganizerOrAdmin={true}
        onSelectReport={() => {}}
        onVerify={() => {}}
        onConfirm={() => {}}
        onReject={() => {}}
        onSelectCorrect={() => {}}
        matches={[
          {
            id: 10,
            tournament_id: 1,
            round_number: 1,
            match_number: 1,
            player1_id: 1,
            player2_id: 2,
            player1_name: "alice",
            player2_name: "bob",
            status: "disputed",
          },
        ]}
      />
    );
    expect(screen.getByRole("button", { name: "Verify" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "WO" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Koreksi" })).toBeInTheDocument();

    rerender(
      <BracketTree
        format="single_elimination"
        tournamentStatus="ongoing"
        canInteract={true}
        isOrganizerOrAdmin={false}
        isMatchOfficial={true}
        canCorrectScore={false}
        onSelectReport={() => {}}
        onVerify={() => {}}
        onEditMeta={() => {}}
        matches={[
          {
            id: 11,
            tournament_id: 1,
            round_number: 2,
            match_number: 2,
            player1_id: 3,
            player2_id: 4,
            player1_name: "charlie",
            player2_name: "dana",
            p1_ready: true,
            p2_ready: false,
            is_third_place: true,
            lobby_info: { room_id: "990011" },
            status: "pending",
          },
        ]}
      />
    );
    expect(screen.queryByText("3rd Place")).not.toBeInTheDocument();
    expect(screen.queryByText("RDY")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ready" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Jadwal" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Input Skor" })).toBeInTheDocument();

    rerender(
      <BracketTree
        format="battle_royale_points"
        tournamentStatus="ongoing"
        canInteract={true}
        isOrganizerOrAdmin={true}
        onSelectReport={() => {}}
        onVerify={() => {}}
        onSelectBattleRoyale={onSelectBr}
        matches={[
          {
            id: 20,
            tournament_id: 2,
            round_number: 1,
            match_number: 1,
            status: "verified",
            br_standings: [
              { participant_id: 1, participant_name: "alice", placement: 1, kills: 5, points: 20 },
            ],
          },
          {
            id: 21,
            tournament_id: 2,
            round_number: 2,
            match_number: 1,
            status: "pending",
          },
        ]}
      />
    );
    expect(screen.getByText("Lobby Ronde 1")).toBeInTheDocument();
    expect(screen.getByText("Lobby Ronde 2")).toBeInTheDocument();
    expect(screen.getByText("alice")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Koreksi Placements" })).toBeInTheDocument();
    const inputBtn = screen.getByRole("button", { name: "Input Placements" });
    fireEvent.click(inputBtn);
    expect(onSelectBr).toHaveBeenCalledTimes(1);
  });

  it("merender PublicTournamentBoard untuk mode SSR dengan daftar turnamen & leaderboard", () => {
    render(
      <PublicTournamentBoard
        mode="SSR"
        renderedAt="2026-12-20T00:00:00Z"
        tournaments={[
          {
            id: 1,
            name: "BattleHub MLBB Cup",
            description: "Turnamen 5v5",
            game_id: 1,
            organizer_id: 2,
            format: "single_elimination",
            status: "ongoing",
            max_participants: 8,
          },
        ]}
        featuredTournament={{
          id: 1,
          name: "BattleHub MLBB Cup",
          game_id: 1,
          organizer_id: 2,
          format: "single_elimination",
          status: "ongoing",
          max_participants: 8,
        }}
        leaderboard={[
          {
            rank: 1,
            participant_id: 10,
            name: "Nova Squad",
            played: 2,
            wins: 2,
            draws: 0,
            losses: 0,
            points: 6,
          },
        ]}
      />
    );

    expect(screen.getByText("Materi 10 — SSR")).toBeInTheDocument();
    expect(screen.getByText("BattleHub MLBB Cup")).toBeInTheDocument();
    expect(screen.getByText("Knockout Bracket")).toBeInTheDocument();
    expect(screen.getByText("Nova Squad")).toBeInTheDocument();
    expect(screen.getByText("#1")).toBeInTheDocument();
  });

  it("memfilter turnamen di HeroArenaWorkspace lewat chip filter dan menampilkan podium", () => {
    const games = [
      {
        id: 1,
        name: "PUBG Mobile",
        participant_type: "individual",
        team_size: 1,
        scoring_type: "battle_royale_points",
        default_best_of: 1,
      },
      {
        id: 2,
        name: "EA Sports FC 26",
        participant_type: "individual",
        team_size: 1,
        scoring_type: "win_loss",
        default_best_of: 1,
      },
    ];
    const tournaments = [
      {
        id: 1,
        name: "PUBG Mobile Solo Showdown",
        game_id: 1,
        organizer_id: 2,
        format: "battle_royale_points",
        status: "ongoing",
        max_participants: 16,
      },
      {
        id: 2,
        name: "EA FC 26 Weekend Open",
        game_id: 2,
        organizer_id: 2,
        format: "single_elimination",
        status: "open",
        max_participants: 16,
      },
    ];

    render(
      <HeroArenaWorkspace
        tournaments={tournaments}
        games={games}
        featured={tournaments[0]}
        leaderboard={[
          {
            rank: 1,
            participant_id: 5,
            name: "player5",
            played: 1,
            wins: 1,
            draws: 0,
            losses: 0,
            points: 20,
          },
        ]}
        posts={[]}
      />
    );

    expect(screen.getByText("player5")).toBeInTheDocument();
    expect(screen.getByText("EA FC 26 Weekend Open")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Berlangsung" }));
    expect(screen.queryByText("EA FC 26 Weekend Open")).not.toBeInTheDocument();
    expect(screen.getAllByText("PUBG Mobile Solo Showdown").length).toBeGreaterThanOrEqual(1);
  });

  it("membatasi tombol Ready, Lapor, dan Confirm di BracketTree hanya untuk peserta match", () => {
    const { rerender } = render(
      <BracketTree
        format="single_elimination"
        tournamentStatus="ongoing"
        canInteract={true}
        isOrganizerOrAdmin={false}
        currentUserId={99}
        myTeamIds={[]}
        onSelectReport={() => {}}
        onVerify={() => {}}
        onConfirm={() => {}}
        matches={[
          {
            id: 50,
            tournament_id: 1,
            round_number: 1,
            match_number: 1,
            player1_id: 1,
            player2_id: 2,
            player1_name: "alice",
            player2_name: "bob",
            status: "reported",
          },
        ]}
      />
    );

    expect(screen.queryByRole("button", { name: "Ready" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lapor" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Laporkan Match" })).not.toBeInTheDocument();

    rerender(
      <BracketTree
        format="single_elimination"
        tournamentStatus="ongoing"
        canInteract={true}
        isOrganizerOrAdmin={false}
        currentUserId={99}
        myTeamIds={[7]}
        onSelectReport={() => {}}
        onVerify={() => {}}
        onConfirm={() => {}}
        matches={[
          {
            id: 51,
            tournament_id: 1,
            round_number: 1,
            match_number: 1,
            team1_id: 7,
            team2_id: 8,
            team1_name: "Garuda",
            team2_name: "Nusantara",
            status: "reported",
          },
        ]}
      />
    );
    expect(screen.getByRole("button", { name: "Lapor" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirm" })).toBeInTheDocument();
  });

  it("membuka popup tim untuk game tim dan mengarah ke profil user untuk game solo", () => {
    const onSelectTeam = vi.fn();
    const { rerender } = render(
      <BracketTree
        format="single_elimination"
        isTeamTournament={true}
        canInteract={false}
        isOrganizerOrAdmin={false}
        onSelectReport={() => {}}
        onVerify={() => {}}
        onSelectTeam={onSelectTeam}
        matches={[
          {
            id: 60,
            tournament_id: 1,
            round_number: 1,
            match_number: 1,
            team1_id: 10,
            team2_id: 20,
            team1_name: "Alpha Squad",
            team2_name: "Beta Squad",
            player1_name: "bukan_nama_user",
            status: "pending",
          },
        ]}
      />
    );

    expect(screen.queryByText("bukan_nama_user")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Alpha Squad" }));
    expect(onSelectTeam).toHaveBeenCalledWith(10);

    rerender(
      <BracketTree
        format="single_elimination"
        isTeamTournament={false}
        canInteract={false}
        isOrganizerOrAdmin={false}
        onSelectReport={() => {}}
        onVerify={() => {}}
        onSelectTeam={onSelectTeam}
        matches={[
          {
            id: 61,
            tournament_id: 2,
            round_number: 1,
            match_number: 1,
            player1_id: 42,
            player2_id: 43,
            player1_name: "solo_satu",
            player2_name: "solo_dua",
            status: "pending",
          },
        ]}
      />
    );

    expect(screen.getByRole("link", { name: "solo_satu" })).toHaveAttribute("href", "/profile/42");
    expect(screen.getByRole("link", { name: "solo_dua" })).toHaveAttribute("href", "/profile/43");
  });

  it("mengganti tema dark/light dan menyimpan preferensi di localStorage", () => {
    window.localStorage.removeItem(THEME_STORAGE_KEY);
    document.documentElement.classList.remove("light", "dark");

    function ThemeConsumer() {
      const { theme, toggleTheme } = useTheme();
      return (
        <button type="button" onClick={toggleTheme}>
          Tema: {theme}
        </button>
      );
    }

    render(
      <ThemeProvider>
        <ThemeConsumer />
      </ThemeProvider>
    );

    const btn = screen.getByRole("button", { name: "Tema: dark" });
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.documentElement.classList.contains("light")).toBe(false);

    fireEvent.click(btn);
    expect(screen.getByRole("button", { name: "Tema: light" })).toBeInTheDocument();
    expect(document.documentElement.classList.contains("light")).toBe(true);
    expect(document.documentElement.classList.contains("dark")).toBe(false);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");

    fireEvent.click(screen.getByRole("button", { name: "Tema: light" }));
    expect(screen.getByRole("button", { name: "Tema: dark" })).toBeInTheDocument();
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
  });
});
