import { HomeLink } from "./HomeLink";
import { LiveIndicator } from "./LiveIndicator";
import { NavLinks } from "./NavLinks";
import { SignedInOnly } from "./SignedInOnly";
import { ThemeToggle } from "./ThemeToggle";
import { UserMenu } from "./UserMenu";

export function AppHeader() {
  return (
    <header className="border-b border-rule">
      <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-6 px-6">
        <HomeLink className="flex items-baseline gap-3">
          <span className="font-serif text-2xl leading-none font-medium tracking-tight">Qissa</span>
          <span className="hidden text-xs tracking-[0.14em] text-ink-muted uppercase sm:inline">Chapter intake</span>
        </HomeLink>
        <div className="flex items-center gap-6">
          <SignedInOnly>
            <NavLinks />
            <LiveIndicator />
          </SignedInOnly>
          <ThemeToggle />
          <SignedInOnly>
            <UserMenu />
          </SignedInOnly>
        </div>
      </div>
    </header>
  );
}
