"use client";

import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

interface ModalPortalProps {
  children: ReactNode;
  onClose?: () => void;
  lockScroll?: boolean;
}

export function ModalPortal({
  children,
  onClose,
  lockScroll = true,
}: ModalPortalProps) {
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!mounted) return;
    const prevOverflow = lockScroll ? document.body.style.overflow : "";
    if (lockScroll) {
      document.body.style.overflow = "hidden";
    }

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && onClose) {
        onClose();
      }
    };

    if (onClose) {
      window.addEventListener("keydown", onKeyDown);
    }

    return () => {
      if (lockScroll) {
        document.body.style.overflow = prevOverflow;
      }
      if (onClose) {
        window.removeEventListener("keydown", onKeyDown);
      }
    };
  }, [mounted, lockScroll, onClose]);

  if (!mounted || typeof document === "undefined") return null;
  return createPortal(children, document.body);
}
