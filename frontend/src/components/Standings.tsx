import type { LeaderboardRow, MatchOut } from "@/lib/types";

const RANK_COLOR: Record<number, string> = { 1: "text-[#FBBF24]", 2: "text-[#E2E8F0]", 3: "text-[#F59E0B]" };

type Select = (teamId: number) => void;

function Table({ rows, group, swiss, onSelectTeam }: { rows: LeaderboardRow[]; group?: boolean; swiss?: boolean; onSelectTeam?: Select }) {
  return (
    <div className="surface-panel overflow-x-auto">
      <table className="w-full text-left text-sm tabular-nums">
        <thead className="border-b border-white/[0.07] font-mono text-[11px] uppercase text-[#636A75]">
          <tr>
            <th className="px-4 py-3">Rank</th>
            <th className="px-4 py-3">Peserta</th>
            <th className="px-4 py-3">Main</th>
            <th className="px-4 py-3">W - D - L</th>
            {swiss ? <th className="px-4 py-3" title="Total poin semua lawan yang sudah dihadapi">Buchholz</th> : null}
            <th className="px-4 py-3 text-right">{group ? "Poin grup" : "Points"}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-white/[0.05]">
          {rows.map((row) => {
            const rank = group ? row.group_rank! : row.rank;
            return (
              <tr key={row.participant_id} className="transition-colors hover:bg-white/[0.025]">
                <td className={`px-4 py-3 font-mono font-semibold ${group ? "" : (RANK_COLOR[rank] ?? "text-[#636A75]")}`}>#{rank}</td>
                <td className="px-4 py-3 font-medium text-[#F4F6F8]">
                  {row.team_id && onSelectTeam ? (
                    <button type="button" className="hover:underline" onClick={() => onSelectTeam(row.team_id!)}>{row.name}</button>
                  ) : (
                    row.name
                  )}
                  {group && rank <= 2 ? <span className="badge ml-2 text-[#34D399]">Zona lolos</span> : null}
                </td>
                <td className="px-4 py-3 text-[#9A9FA8]">{row.played}</td>
                <td className="px-4 py-3 text-[#9A9FA8]">{row.wins} - {row.draws} - {row.losses}</td>
                {swiss ? <td className="px-4 py-3 text-[#9A9FA8]">{row.buchholz ?? 0}</td> : null}
                <td className="px-4 py-3 text-right font-semibold">{group ? row.group_points : row.points}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function Standings({ rows, format, matches, onSelectTeam }: { rows: LeaderboardRow[]; format: string; matches: MatchOut[]; onSelectTeam?: Select }) {
  if (rows.length === 0) {
    return (
      <div className="surface-panel p-8 text-center text-sm text-[#636A75]">
        Belum ada data klasemen.
      </div>
    );
  }
  if (format === "multistage") {
    const groups = [...new Set(rows.flatMap((r) => (r.group_no ? [r.group_no] : [])))].sort((a, b) => a - b);
    const playoff = matches.filter((m) => m.bracket === "playoff");
    const done = playoff.length > 0 && playoff.every((m) => m.status === "verified");
    return (
      <div className="space-y-5">
        {done ? (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold">Peringkat akhir</h3>
            <Table onSelectTeam={onSelectTeam} rows={[...rows].sort((a, b) => a.rank - b.rank)} />
          </section>
        ) : null}
        {groups.map((g) => (
          <section key={g} className="space-y-2">
            <h3 className="text-sm font-semibold">Grup {String.fromCharCode(64 + g)}</h3>
            <Table onSelectTeam={onSelectTeam} group rows={rows.filter((r) => r.group_no === g).sort((a, b) => a.group_rank! - b.group_rank!)} />
          </section>
        ))}
      </div>
    );
  }
  const swiss = format === "swiss_system";
  const round = Math.max(0, ...matches.map((m) => m.round_number));
  return (
    <div className="space-y-2">
      {swiss && round > 0 ? (
        <p className="text-sm text-[#9A9FA8]">Ronde {round} dari {Math.ceil(Math.log2(rows.length))}</p>
      ) : null}
      <Table onSelectTeam={onSelectTeam} rows={rows} swiss={swiss} />
    </div>
  );
}
