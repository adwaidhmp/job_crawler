import { Moon, Sun } from "lucide-react";
import { useTheme } from "../contexts/ThemeContext";

/** Switches between light and dark. Settings also offers "same as the device". */
export function ThemeToggle() {
  const { dark, setTheme } = useTheme();
  const label = dark ? "Switch to light mode" : "Switch to dark mode";
  const Icon = dark ? Sun : Moon;
  return (
    <button type="button" onClick={() => setTheme(dark ? "light" : "dark")} aria-label={label} title={label} className="grid size-10 place-items-center rounded-lg text-ink-2 hover:bg-raised hover:text-ink">
      <Icon className="size-[1.125rem]" aria-hidden />
    </button>
  );
}
