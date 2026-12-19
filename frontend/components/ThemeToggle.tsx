"use client";

import { Moon, Sun } from "lucide-react";
import { useRef, useSyncExternalStore } from "react";

type Theme = "light" | "dark";

function subscribeToTheme(onStoreChange: () => void) {
  const observer = new MutationObserver(onStoreChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observer.disconnect();
}

function getThemeSnapshot(): Theme {
  return document.documentElement.classList.contains("dark") ? "dark" : "light";
}

function getServerThemeSnapshot(): null {
  return null;
}

export function ThemeToggle() {
  const theme = useSyncExternalStore(subscribeToTheme, getThemeSnapshot, getServerThemeSnapshot);
  const restoreTransitions = useRef<number | null>(null);

  function toggle() {
    const root = document.documentElement;
    const next = !root.classList.contains("dark");
    root.classList.add("theme-changing");
    root.classList.toggle("dark", next);
    try {
      localStorage.setItem("civicscope-theme", next ? "dark" : "light");
    } catch {
      // Storage can be unavailable in hardened/private contexts; the in-page
      // theme change should still complete normally.
    }
    // The first callback runs before paint. Keep transitions disabled through
    // that paint, including when another click arrives before the next frame.
    if (restoreTransitions.current !== null) {
      window.cancelAnimationFrame(restoreTransitions.current);
    }
    restoreTransitions.current = window.requestAnimationFrame(() => {
      restoreTransitions.current = window.requestAnimationFrame(() => {
        root.classList.remove("theme-changing");
        restoreTransitions.current = null;
      });
    });
  }

  const isDark = theme === "dark";
  const actionLabel = theme === null
    ? "Loading theme control…"
    : `Switch to ${isDark ? "light" : "dark"} theme`;

  // The server snapshot precedes both the click handler and the browser's
  // theme. Expose an actionable toggle only when both are available.
  return (
    <button
      type="button"
      disabled={theme === null}
      onClick={toggle}
      className="grid h-11 w-11 shrink-0 place-items-center rounded-md border border-civic-line text-civic-muted transition enabled:hover:bg-civic-subtle enabled:hover:text-civic-ink disabled:cursor-wait disabled:opacity-60 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-civic-teal focus-visible:ring-offset-2 focus-visible:ring-offset-civic-surface"
      aria-label="Dark theme"
      aria-pressed={theme === null ? undefined : isDark}
      title={actionLabel}
    >
      <Sun className="hidden h-4 w-4 dark:block" aria-hidden="true" />
      <Moon className="h-4 w-4 dark:hidden" aria-hidden="true" />
    </button>
  );
}
