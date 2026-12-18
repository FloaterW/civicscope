"use client";

import { useLayoutEffect, useId, useRef, type ReactNode } from "react";
import { X } from "lucide-react";

export const secondaryAction = "inline-flex min-h-11 items-center justify-center gap-2 rounded-md border border-civic-line bg-civic-panel px-3 text-sm font-medium text-civic-ink enabled:hover:bg-civic-subtle disabled:cursor-not-allowed disabled:text-civic-muted focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal";
export const primaryAction = "inline-flex min-h-11 items-center justify-center gap-2 rounded-md bg-civic-teal px-4 text-sm font-semibold text-white enabled:hover:brightness-95 disabled:cursor-not-allowed disabled:bg-civic-subtle disabled:text-civic-muted focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal focus-visible:ring-offset-2 focus-visible:ring-offset-civic-panel dark:text-slate-950";

export function WorkspaceDialog({ title, onDismiss, children }: {
  title: string; onDismiss: () => void; children: ReactNode;
}) {
  const id = useId();
  const ref = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const resumeFocus = useRef<HTMLElement | null>(null);
  // Close while the dialog is still in the document so browsers can restore
  // keyboard focus to the button that opened it, including after a download.
  useLayoutEffect(() => {
    const dialog = ref.current!;
    if (!opener.current && document.activeElement instanceof HTMLElement) {
      opener.current = document.activeElement;
    }
    const trigger = opener.current;
    const before = document.documentElement.style.overflow;
    dialog.showModal();
    document.documentElement.style.overflow = "hidden";
    // An effect restart (including React Strict Mode) can occur after
    // typing has begun. showModal otherwise moves focus to Close.
    if (resumeFocus.current && dialog.contains(resumeFocus.current)) {
      resumeFocus.current.focus({ preventScroll: true });
    }
    return () => {
      const active = document.activeElement;
      resumeFocus.current = active instanceof HTMLElement && dialog.contains(active) ? active : null;
      dialog.close();
      document.documentElement.style.overflow = before;
      if (trigger?.isConnected) trigger.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog ref={ref} aria-labelledby={id} onCancel={onDismiss}
      className="m-auto max-h-[90dvh] w-[min(36rem,calc(100%-1.5rem))] flex-col overflow-hidden rounded-xl border border-civic-line bg-civic-panel text-civic-ink shadow-xl backdrop:bg-slate-950/45 open:flex">
      <div className="flex shrink-0 items-center justify-between border-b border-civic-line bg-civic-panel py-2 pl-5 pr-2">
        <h2 id={id} className="text-lg font-semibold">{title}</h2>
        <button type="button" onClick={onDismiss} aria-label={`Close ${title.toLowerCase()}`}
          className="grid size-11 place-items-center rounded-md text-civic-muted hover:bg-civic-subtle focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal">
          <X className="size-5" aria-hidden="true" />
        </button>
      </div>
      {/* Keep the heading outside the scroll area so it never hides a focused action. */}
      <div className="min-h-0 scroll-py-3 space-y-4 overflow-y-auto overscroll-contain px-5 py-4 text-sm leading-5">{children}</div>
    </dialog>
  );
}
