export default function Loading() {
  return (
    <div className="space-y-8 pb-4">
      <div className="h-56 animate-pulse rounded-3xl border border-white/[0.08] bg-white/[0.025] sm:h-64" />
      <div className="grid min-w-0 gap-6 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-8">
          <div className="h-8 w-64 animate-pulse rounded-lg bg-white/[0.04]" />
          <div className="h-10 animate-pulse rounded-xl bg-white/[0.03]" />
          <div className="space-y-2.5">
            {[1, 2, 3, 4].map((n) => (
              <div
                key={n}
                className="h-20 animate-pulse rounded-2xl border border-white/[0.08] bg-white/[0.025]"
              />
            ))}
          </div>
        </div>
        <div className="space-y-5 lg:col-span-4">
          <div className="h-52 animate-pulse rounded-2xl border border-white/[0.08] bg-white/[0.025]" />
          <div className="h-44 animate-pulse rounded-2xl border border-white/[0.08] bg-white/[0.025]" />
        </div>
      </div>
    </div>
  );
}
