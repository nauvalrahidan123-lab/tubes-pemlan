"use client";

import { ModalPortal } from "@/components/ModalPortal";

export interface Confirmation {
  title: string;
  body: string;
  action: string;
  run: () => void;
}

export function ConfirmDialog({ value, onClose }: { value: Confirmation | null; onClose: () => void }) {
  if (!value) return null;
  return (
    <ModalPortal onClose={onClose}>
      <div
        role="alertdialog"
        aria-modal="true"
        aria-label={value.title}
        onMouseDown={(e) => {
          if (e.target === e.currentTarget) onClose();
        }}
        className="fixed inset-0 z-[110] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      >
        <div className="card-elevated w-full max-w-sm space-y-4 p-5">
          <div className="space-y-1.5">
            <h2 className="text-sm font-semibold text-[#F4F6F8]">{value.title}</h2>
            <p className="text-xs leading-relaxed text-[#9A9FA8]">{value.body}</p>
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" autoFocus onClick={onClose} className="btn-secondary text-xs">
              Batal
            </button>
            <button
              type="button"
              onClick={() => {
                onClose();
                value.run();
              }}
              className="btn-crimson px-3.5 py-1.5 text-xs"
            >
              {value.action}
            </button>
          </div>
        </div>
      </div>
    </ModalPortal>
  );
}
