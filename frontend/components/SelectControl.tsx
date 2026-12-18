import { ChevronDown, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

/** Keep the native picker and give its full visible area to the select. */
export function SelectControl({ id, label, value, onChange, disabled, icon: Icon, compactIcon, children }: {
  id?: string;
  label: string;
  value: string | number;
  onChange: (value: string) => void;
  disabled?: boolean;
  icon: LucideIcon;
  compactIcon?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="relative min-w-0">
      <select
        id={id}
        aria-label={label}
        value={value}
        onChange={event => onChange(event.target.value)}
        disabled={disabled}
        className={`block h-11 w-full min-w-0 cursor-pointer appearance-none rounded-md border border-civic-line bg-civic-panel pr-8 text-sm font-medium text-civic-ink shadow-panel transition-shadow focus:border-civic-teal focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal focus-visible:ring-offset-2 focus-visible:ring-offset-civic-panel disabled:cursor-default disabled:bg-civic-surface disabled:text-civic-muted disabled:opacity-100 disabled:shadow-none forced-colors:appearance-auto forced-colors:pr-1 ${compactIcon ? "pl-2 min-[380px]:pl-10" : "pl-10"}`}
      >
        {children}
      </select>
      <Icon aria-hidden="true" className={`pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-civic-muted ${compactIcon ? "hidden min-[380px]:block" : ""}`} />
      {!disabled && <ChevronDown aria-hidden="true" className="pointer-events-none absolute right-2 top-1/2 size-4 -translate-y-1/2 text-civic-muted forced-colors:hidden" />}
    </div>
  );
}
