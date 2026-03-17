"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import { Button } from "@/components/ui/button";
import { useEffect, useState } from "react";

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  // Always render the button — just suppress the icon until mounted
  // to avoid hydration mismatch. This ensures the DOM element is always present.
  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={() => setTheme(resolvedTheme === "light" ? "dark" : "light")}
      className="h-9 w-9 border border-border/50 hover:bg-muted/50"
      aria-label="Toggle theme"
    >
      {mounted ? (
        resolvedTheme === "light" ? (
          <Moon className="h-4 w-4" />
        ) : (
          <Sun className="h-4 w-4" />
        )
      ) : (
        <Sun className="h-4 w-4 opacity-50" />
      )}
      <span className="sr-only">Toggle theme</span>
    </Button>
  );
}
