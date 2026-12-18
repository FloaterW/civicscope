import type { ReactNode } from "react";

/** The same 44px control and focus treatment in the toolbar and detail panel. */
export function SelectControl({ id, label, value, onChange, disabled, icon, children }: {
  id?: string;
  label: string;
  value: string | number;
  onChange: (value: string) => void;
  disabled?: boolean;
  icon: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className={`flex h-11 min-w-0 items-center gap-2 rounded-md border border-civic-line p-1 transition focus-within:border-civic-teal ${disabled ? "bg-civic-surface" : "bg-civic-panel shadow-panel"}`}>
      {icon}
      <select id={id} value={value} onChange={event => onChange(event.target.value)} disabled={disabled} aria-label={label}
        className="h-full min-w-0 flex-1 rounded-sm border-0 bg-civic-panel px-1 text-sm font-medium text-civic-ink focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal focus-visible:ring-offset-2 focus-visible:ring-offset-civic-panel disabled:cursor-default disabled:appearance-none disabled:bg-transparent disabled:text-civic-muted disabled:opacity-100">
        {children}
      </select>
    </div>
  );
}
