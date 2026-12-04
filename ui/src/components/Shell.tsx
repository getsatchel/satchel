import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { endpoints } from "@/api/endpoints";
import { DEV_AUTH, devAuth, logout } from "@/api/client";
import { atLeast } from "@/lib/role";
import { useTheme } from "@/lib/theme";
import { Dropdown, Icon, ICONS, Kbd, type MenuItem } from "@/components/ui";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Logo } from "@/components/Logo";
import { docsUrl, navFor, pagesFor, type NavItem } from "@/components/nav";
import { CommandPaletteProvider, MOD_KEY, useCommandPalette } from "@/components/CommandPalette";

function NavRow({ n, badge }: { n: NavItem; badge?: number }) {
  return (
    <NavLink
      to={n.to}
      className={({ isActive }) =>
        `flex h-10 shrink-0 items-center gap-2.5 rounded-md px-2.5 text-sm transition-colors md:h-8 ${
          isActive ? "bg-surface font-medium text-ink shadow-xs ring-1 ring-line" : "text-ink/75 hover:bg-sunken hover:text-ink"
        }`
      }
    >
      {({ isActive }) => (
        <>
          <Icon d={n.icon} size={16} className={isActive ? "text-accent" : "text-muted"} />
          <span className="min-w-0 flex-1 truncate">{n.label}</span>
          {badge != null && badge > 0 && (
            <span className="rounded-full bg-sunken px-1.5 py-px font-mono text-2xs font-medium tabular-nums text-ink/80">
              {badge}
            </span>
          )}
        </>
      )}
    </NavLink>
  );
}

function initials(s: string | null | undefined) {
  const t = (s ?? "").trim();
  if (!t) return "?";
  const parts = t.split(/[\s@._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "?";
}

function SearchRow({ onOpen }: { onOpen: () => void }) {
  const open = useCommandPalette();
  return (
    <button
      type="button"
      onClick={() => {
        onOpen();
        open();
      }}
      className="flex h-10 w-full items-center gap-2.5 rounded-md border border-line bg-surface px-2.5 text-sm text-muted transition-colors hover:border-ink/20 hover:text-ink md:h-8"
      aria-label="Search pages and actions"
      aria-keyshortcuts="Meta+K Control+K"
    >
      <Icon d={ICONS.search} size={15} />
      <span className="flex-1 text-left">Search</span>
      <Kbd>{MOD_KEY === "⌘" ? "⌘K" : "Ctrl K"}</Kbd>
    </button>
  );
}

function ShellBody() {
  const me = useQuery({ queryKey: ["me"], queryFn: endpoints.me, staleTime: 60_000 });
  const isCurator = atLeast(me.data?.role, "curator");
  const sug = useQuery({
    queryKey: ["suggestions", "open", "evidence"],
    queryFn: () => endpoints.listSuggestions({ status: "open", sort: "evidence" }),
    enabled: isCurator,
  });
  const props = useQuery({
    queryKey: ["proposals"],
    queryFn: endpoints.listProposals,
    enabled: isCurator,
  });
  const changes = useQuery({
    queryKey: ["changes"],
    queryFn: endpoints.listChanges,
    enabled: isCurator,
  });

  const inboxCount = (sug.data?.total ?? 0) + (props.data?.proposals.length ?? 0);
  const releasesCount = changes.data?.changes.length ?? 0;

  const [theme, toggleTheme] = useTheme();
  const [menu, setMenu] = useState(false);
  const loc = useLocation();
  const m = me.data;
  const nav = navFor(m?.role);
  const here = pagesFor(m?.role).find((n) => !n.to.includes("?") && loc.pathname.startsWith(n.to));
  const fullBleedMain = loc.pathname === "/inbox";

  const openBtn = useRef<HTMLButtonElement>(null);
  const closeBtn = useRef<HTMLButtonElement>(null);
  const drawer = useRef<HTMLElement>(null);

  useEffect(() => setMenu(false), [loc.pathname]);
  // The phone drawer is modal: focus moves in, Tab stays inside, Escape closes it and focus goes
  // back to the menu button (unless a link inside moved it to a new page).
  useEffect(() => {
    if (!menu) return;
    closeBtn.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenu(false);
      if (e.key !== "Tab" || !drawer.current) return;
      const els = [...drawer.current.querySelectorAll<HTMLElement>("a[href], button:not([disabled])")].filter((el) => el.offsetParent !== null);
      const first = els[0];
      const last = els[els.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last?.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const opener = openBtn.current;
    const panel = drawer.current;
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
      if (!document.activeElement || document.activeElement === document.body || panel?.contains(document.activeElement)) opener?.focus();
    };
  }, [menu]);

  const who = m ? (m.name ?? m.email ?? "dev (no user)") : "...";
  const userItems: MenuItem[] = [
    { label: theme === "dark" ? "Light theme" : "Dark theme", icon: theme === "dark" ? ICONS.sun : ICONS.moon, onSelect: toggleTheme },
    DEV_AUTH
      ? {
          label: "Switch dev workspace",
          icon: ICONS.logout,
          onSelect: () => {
            devAuth.clear();
            location.reload();
          },
        }
      : { label: "Sign out", icon: ICONS.logout, onSelect: () => void logout() },
  ];

  const badgeFor = (to: string): number | undefined => {
    if (to === "/inbox") return inboxCount;
    if (to === "/releases") return releasesCount;
    return undefined;
  };

  return (
    <div className="flex h-dvh flex-col bg-bg md:flex-row">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-1.5">
        Skip to content
      </a>

      <header className="flex h-12 shrink-0 items-center gap-3 border-b border-line bg-bg px-3 pt-[env(safe-area-inset-top)] md:hidden">
        <button ref={openBtn} className="btn btn-ghost px-2.5" onClick={() => setMenu(true)} aria-label="Open navigation" aria-expanded={menu} aria-controls="sidenav">
          <Icon d="M4 6h16M4 12h16M4 18h16" size={18} />
        </button>
        <Logo />
        {here && <span className="truncate text-sm text-muted">/ {here.label}</span>}
      </header>

      {menu && <div className="fixed inset-0 z-30 bg-black/40 md:hidden" onClick={() => setMenu(false)} aria-hidden />}

      <aside
        ref={drawer}
        id="sidenav"
        aria-label="Navigation"
        className={`fixed inset-y-0 left-0 z-40 flex w-72 flex-col bg-rail transition-transform duration-200 md:static md:w-56 md:shrink-0 md:translate-x-0 md:border-r md:border-line md:transition-none lg:w-60 ${
          menu ? "translate-x-0 shadow-xl" : "invisible -translate-x-full md:visible"
        }`}
      >
        <div className="flex h-14 shrink-0 items-center justify-between px-4 pt-[env(safe-area-inset-top)] md:pt-0">
          <Logo />
          <button ref={closeBtn} className="btn btn-ghost px-2.5 md:hidden" onClick={() => setMenu(false)} aria-label="Close navigation">
            <Icon d={ICONS.close} size={16} strokeWidth={2} />
          </button>
        </div>

        <div className="space-y-2.5 px-3 pb-2">
          <div className="flex h-9 items-center gap-2.5 px-2" title={m?.workspace_slug}>
            <span className="grid h-6 w-6 shrink-0 place-items-center rounded-md bg-accent text-2xs font-semibold text-accent-ink" aria-hidden>
              {initials(m?.workspace_name)}
            </span>
            <span className="min-w-0 flex-1 truncate text-sm font-medium">{m?.workspace_name ?? "..."}</span>
            {m?.auth === "dev" && <span className="badge badge-warn">dev</span>}
          </div>
          {/* The palette replaces the phone drawer rather than stacking on it. */}
          <SearchRow onOpen={() => setMenu(false)} />
        </div>

        <nav aria-label="Main" className="flex flex-1 flex-col overflow-y-auto px-3 pb-2 pt-1">
          <NavRow n={nav.home} />
          {nav.groups.map((g) => (
            <div key={g.label} className="mt-3" role="group" aria-labelledby={`nav-${g.label}`}>
              <div className="mb-1 px-2.5">
                <span id={`nav-${g.label}`} className="text-[11px] font-medium text-muted">
                  {g.label}
                </span>
              </div>
              <div className="flex flex-col gap-0.5">
                {g.items.map((n) => (
                  <NavRow key={n.to} n={n} badge={badgeFor(n.to)} />
                ))}
              </div>
            </div>
          ))}
        </nav>

        <div className="shrink-0 space-y-1 border-t border-line px-3 pt-2.5 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
          <a
            href={docsUrl()}
            target="_blank"
            rel="noreferrer"
            className="flex h-10 items-center gap-2.5 rounded-md px-2.5 text-sm text-ink/75 hover:bg-sunken hover:text-ink md:h-8"
          >
            <Icon d="M4 5.5A1.5 1.5 0 0 1 5.5 4H11v16H5.5A1.5 1.5 0 0 1 4 18.5zM20 5.5A1.5 1.5 0 0 0 18.5 4H13v16h5.5a1.5 1.5 0 0 0 1.5-1.5z" size={16} className="text-muted" />
            <span className="flex-1">Docs</span>
            <Icon d="M7 17 17 7M9 7h8v8" size={13} className="text-muted" />
            <span className="sr-only">(opens in a new tab)</span>
          </a>
          <Dropdown
            label="Account menu"
            up
            align="left"
            className="w-full"
            menuClassName="flex h-10 w-full items-center gap-2.5 rounded-md px-2.5 text-left text-sm hover:bg-sunken"
            items={userItems}
            header={
              <div className="min-w-0">
                <div className="truncate text-sm font-medium">{who}</div>
                <div className="truncate text-xs text-muted">{m ? `${m.email ?? "no email"} · ${m.role}` : ""}</div>
              </div>
            }
            trigger={
              <>
                <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-sunken text-2xs font-semibold text-ink ring-1 ring-line" aria-hidden>
                  {initials(m?.name ?? m?.email)}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{who}</span>
                </span>
                <Icon d={ICONS.upDown} size={14} className="text-muted" />
              </>
            }
          />
        </div>
      </aside>

      <main
        id="main"
        tabIndex={-1}
        className={
          fullBleedMain
            ? "flex min-w-0 flex-1 flex-col overflow-y-auto overflow-x-hidden outline-none lg:overflow-hidden"
            : "min-w-0 flex-1 overflow-y-auto overflow-x-hidden outline-none"
        }
      >
        <ErrorBoundary resetKey={loc.pathname + loc.search}>
          {fullBleedMain ? (
            <Outlet />
          ) : (
            <div className="mx-auto w-full max-w-[1160px] px-4 py-6 sm:px-7 md:px-10 md:py-8">
              <Outlet />
            </div>
          )}
        </ErrorBoundary>
      </main>
    </div>
  );
}

export function Shell() {
  return (
    <CommandPaletteProvider>
      <ShellBody />
    </CommandPaletteProvider>
  );
}
