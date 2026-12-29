"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Check, ChevronDown, Search, X } from "lucide-react";
import { getGameTheme } from "@/lib/format";
import { ModalPortal } from "./ModalPortal";

export interface FilterOption {
  value: string;
  label: string;
  gameLogoName?: string;
  sublabel?: string;
}

interface FilterDropdownProps {
  ariaLabel: string;
  title: string;
  value: string;
  onChange: (value: string) => void;
  options: FilterOption[];
  icon: ReactNode;
  iconOnlyMobile?: boolean;
  isActive?: boolean;
  searchable?: boolean;
  align?: "left" | "right";
  compact?: boolean;
  className?: string;
}

function renderGameLogo(name: string) {
  const theme = getGameTheme(name);
  if (!theme.logoSrc) return null;
  return (
    /* eslint-disable-next-line @next/next/no-img-element */
    <img
      src={theme.logoSrc}
      alt=""
      loading="lazy"
      className={`h-4 w-4 shrink-0 ${
        theme.fullBleedLogo ? "rounded-[4px] object-cover" : "object-contain"
      } ${theme.invertLogo ? "game-logo-invert" : ""}`}
    />
  );
}

export function FilterDropdown({
  ariaLabel,
  title,
  value,
  onChange,
  options,
  icon,
  iconOnlyMobile = false,
  isActive = false,
  searchable = false,
  align = "right",
  compact = false,
  className = "",
}: FilterDropdownProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [isMobile, setIsMobile] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(max-width: 639px)");
    const sync = () => setIsMobile(mq.matches);
    sync();
    if (typeof mq.addEventListener === "function") {
      mq.addEventListener("change", sync);
      return () => mq.removeEventListener("change", sync);
    }
    mq.addListener(sync);
    return () => mq.removeListener(sync);
  }, []);

  useEffect(() => {
    if (!open || isMobile) return;
    const handlePointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
        setSearch("");
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        setSearch("");
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open, isMobile]);

  const selectedOption = useMemo(
    () => options.find((opt) => opt.value === value) ?? options[0],
    [options, value]
  );

  const showSearch = searchable && options.length > 8;

  const filteredOptions = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!showSearch || !q) return options;
    return options.filter(
      (opt) =>
        opt.label.toLowerCase().includes(q) ||
        (opt.sublabel ? opt.sublabel.toLowerCase().includes(q) : false)
    );
  }, [options, search, showSearch]);

  const closeMenu = () => {
    setOpen(false);
    setSearch("");
  };

  const handleSelect = (nextValue: string) => {
    onChange(nextValue);
    closeMenu();
  };

  const renderOptionsList = (listClassName: string) => (
    <div className="space-y-1.5">
      {showSearch ? (
        <div className="relative px-2 pt-2">
          <Search
            className="pointer-events-none absolute left-4.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 pt-0 text-[#636A75]"
            style={{ left: "1rem", top: "calc(50% + 0.25rem)" }}
            aria-hidden="true"
          />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Cari..."
            aria-label={`Cari ${title}`}
            className="input-field h-8 w-full rounded-lg pl-8 pr-7 text-xs"
          />
          {search ? (
            <button
              type="button"
              aria-label="Hapus pencarian"
              onClick={() => setSearch("")}
              className="absolute right-4 text-[#636A75] hover:text-white"
              style={{ top: "calc(50% + 0.25rem)", transform: "translateY(-50%)" }}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          ) : null}
        </div>
      ) : null}

      <div
        role="listbox"
        aria-label={ariaLabel}
        className={`overflow-y-auto p-1.5 [scrollbar-width:thin] ${listClassName}`}
      >
        {filteredOptions.length === 0 ? (
          <p className="px-3 py-4 text-center text-xs text-[#636A75]">Tidak ada opsi yang cocok.</p>
        ) : (
          filteredOptions.map((opt) => {
            const active = opt.value === value;
            return (
              <button
                key={opt.value}
                type="button"
                role="option"
                aria-selected={active}
                onClick={() => handleSelect(opt.value)}
                className={`filter-dropdown-option flex w-full items-center justify-between gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs transition-colors ${
                  active ? "filter-dropdown-option-active font-semibold" : "font-medium"
                }`}
              >
                <span className="flex min-w-0 items-center gap-2.5">
                  {opt.gameLogoName ? (
                    renderGameLogo(opt.gameLogoName)
                  ) : (
                    <span className="flex h-4 w-4 shrink-0 items-center justify-center opacity-75">
                      {icon}
                    </span>
                  )}
                  <span className="min-w-0">
                    <span className="block truncate">{opt.label}</span>
                    {opt.sublabel ? (
                      <span className="block truncate text-[10px] font-normal opacity-65">
                        {opt.sublabel}
                      </span>
                    ) : null}
                  </span>
                </span>
                {active ? <Check className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> : null}
              </button>
            );
          })
        )}
      </div>
    </div>
  );

  const selectedLogo = selectedOption?.gameLogoName
    ? renderGameLogo(selectedOption.gameLogoName)
    : null;

  return (
    <div ref={containerRef} className={`relative shrink-0 ${className}`}>
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        title={title}
        onClick={() => setOpen((prev) => !prev)}
        className={`filter-dropdown-trigger inline-flex items-center justify-center gap-2 rounded-xl border text-xs font-medium transition-colors ${
          isActive ? "filter-dropdown-trigger-active" : ""
        } ${
          iconOnlyMobile
            ? `${compact ? "h-8 w-8 sm:w-auto sm:px-3" : "h-10 w-10 sm:w-full sm:justify-between sm:px-3"}`
            : `${compact ? "h-8 px-3" : "h-10 w-full justify-between px-3"}`
        }`}
      >
        <span className="flex min-w-0 items-center gap-2">
          <span className="relative flex h-4 w-4 shrink-0 items-center justify-center">
            {selectedLogo ?? icon}
            {iconOnlyMobile && isActive ? (
              <span
                aria-hidden="true"
                className="absolute -right-1 -top-1 h-2 w-2 rounded-full bg-[#818CF8] ring-2 ring-[#0B0D14] sm:hidden"
              />
            ) : null}
          </span>
          <span className={iconOnlyMobile ? "hidden truncate sm:inline" : "truncate"}>
            {selectedOption?.label ?? title}
          </span>
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 opacity-70 transition-transform duration-150 ${
            open ? "rotate-180" : ""
          } ${iconOnlyMobile ? "hidden sm:block" : ""}`}
          aria-hidden="true"
        />
      </button>

      {open && !isMobile ? (
        <div
          className={`filter-dropdown-panel absolute top-full z-50 mt-1.5 min-w-[220px] max-w-[300px] overflow-hidden rounded-xl border shadow-2xl ${
            align === "left" ? "left-0" : "right-0"
          }`}
        >
          {renderOptionsList("max-h-72")}
        </div>
      ) : null}

      {open && isMobile ? (
        <ModalPortal onClose={closeMenu}>
          <div className="fixed inset-0 z-[95] flex items-end justify-center sm:hidden">
            <button
              type="button"
              aria-label={`Tutup ${title}`}
              onClick={closeMenu}
              className="fixed inset-0 bg-black/60 backdrop-blur-[2px]"
            />
            <div
              role="dialog"
              aria-modal="true"
              aria-label={title}
              className="filter-dropdown-sheet relative z-10 w-full overflow-hidden rounded-t-2xl border-t pb-[max(0.75rem,env(safe-area-inset-bottom))] shadow-2xl"
            >
              <div className="mx-auto mt-2.5 h-1 w-9 rounded-full bg-white/20" />
              <div className="flex items-center justify-between border-b border-white/[0.08] px-4 py-3">
                <h2 className="text-sm font-semibold">{title}</h2>
                <button
                  type="button"
                  aria-label="Tutup"
                  onClick={closeMenu}
                  className="rounded-full p-1 text-[#9A9FA8] transition-colors hover:bg-white/[0.08] hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              {renderOptionsList("max-h-[60vh]")}
            </div>
          </div>
        </ModalPortal>
      ) : null}
    </div>
  );
}
