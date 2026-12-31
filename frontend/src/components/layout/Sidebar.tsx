import { useEffect, useRef } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { LogIn, LogOut, MessageSquare, MessageSquarePlus, Trash2, X } from "lucide-react";
import { SIDEBAR_NAV_ITEMS } from "../../data/navigation";
import { useAuth } from "../../contexts/AuthContext";
import { useToast } from "../../contexts/ToastContext";
import { useWorkspace } from "../../contexts/WorkspaceContext";
import { SarvaLogo } from "../common/SarvaLogo";

interface SidebarProps {
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

function SidebarContent({ onNavigate }: { onNavigate?: () => void }) {
  const navigate = useNavigate();
  const { user, profile, signOut } = useAuth();
  const { pushToast } = useToast();
  const { conversations, activeConversationId, selectConversation, deleteConversation } =
    useWorkspace();

  const handleSignOut = async () => {
    const result = await signOut();
    if (result.error) {
      pushToast({ title: "Sign out failed", description: result.error, variant: "error" });
    } else {
      pushToast({ title: "Signed out", variant: "info" });
      navigate("/login");
    }
    onNavigate?.();
  };

  const displayName =
    profile?.full_name ||
    (user?.user_metadata?.full_name as string | undefined) ||
    user?.email ||
    "Guest";
  const initial = displayName.trim().charAt(0).toUpperCase() || "G";

  const workspaceItems = SIDEBAR_NAV_ITEMS.filter((i) => i.section === "workspace");
  const toolItems = SIDEBAR_NAV_ITEMS.filter((i) => i.section === "tools");
  const libraryItems = SIDEBAR_NAV_ITEMS.filter((i) => i.section === "library");

  const handleNewChat = () => {
    selectConversation(null);
    navigate("/chat");
    onNavigate?.();
  };

  const handleOpenConversation = (id: string) => {
    selectConversation(id);
    navigate("/chat");
    onNavigate?.();
  };

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `group flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors min-h-[38px] ${
      isActive
        ? "bg-brand-soft text-brand-primary"
        : "text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
    }`;

  return (
    <div className="flex h-full flex-col">
      <div className="p-3">
        <button
          type="button"
          onClick={handleNewChat}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-primary px-3.5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-brand-hover transition-colors min-h-[42px]"
        >
          <MessageSquarePlus className="h-4 w-4" aria-hidden="true" />
          New Chat
        </button>
      </div>

      <nav aria-label="Primary" className="flex-1 overflow-y-auto px-3 pb-4 space-y-5">
        <ul className="space-y-0.5">
          {workspaceItems.map((item) => {
            const Icon = item.icon;
            return (
              <li key={item.id}>
                <NavLink
                  to={item.path}
                  end={item.path === "/"}
                  className={navLinkClass}
                  onClick={onNavigate}
                >
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span className="truncate">{item.label}</span>
                </NavLink>
              </li>
            );
          })}
        </ul>

        <div>
          <h2 className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-secondary">
            Recent Chats
          </h2>
          {conversations.length === 0 ? (
            <p className="px-3 py-1.5 text-xs text-ink-secondary">
              No chats yet in this session.
            </p>
          ) : (
            <ul className="space-y-0.5">
              {conversations.slice(0, 8).map((conv) => {
                const isActive = conv.id === activeConversationId;
                return (
                  <li key={conv.id} className="group flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => handleOpenConversation(conv.id)}
                      className={`flex min-w-0 flex-1 items-center gap-2 rounded-lg px-3 py-1.5 text-left text-xs font-medium transition-colors min-h-[34px] ${
                        isActive
                          ? "bg-brand-soft text-brand-primary"
                          : "text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
                      }`}
                    >
                      <MessageSquare className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span className="truncate">{conv.title}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteConversation(conv.id)}
                      aria-label={`Delete conversation ${conv.title}`}
                      className="rounded-md p-1.5 text-ink-secondary opacity-0 transition-opacity hover:bg-surface-subtle hover:text-red-600 focus-visible:opacity-100 group-hover:opacity-100"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div>
          <h2 className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-secondary">
            Explore AI Tools
          </h2>
          <ul className="space-y-0.5">
            {toolItems.map((item) => {
              const Icon = item.icon;
              return (
                <li key={item.id}>
                  <NavLink to={item.path} className={navLinkClass} onClick={onNavigate}>
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">{item.label}</span>
                  </NavLink>
                </li>
              );
            })}
          </ul>
        </div>

        <div>
          <h2 className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-ink-secondary">
            Library &amp; Account
          </h2>
          <ul className="space-y-0.5">
            {libraryItems.map((item) => {
              const Icon = item.icon;
              return (
                <li key={item.id}>
                  <NavLink to={item.path} className={navLinkClass} onClick={onNavigate}>
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">{item.label}</span>
                  </NavLink>
                </li>
              );
            })}
          </ul>
        </div>
      </nav>

      <div className="border-t border-surface-border p-3">
        {user ? (
          <div className="flex items-center gap-2.5 rounded-xl bg-surface-subtle px-3 py-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-primary/15 text-xs font-bold text-brand-primary">
              {initial}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold text-ink-primary">{displayName}</p>
              <p className="truncate text-[11px] text-ink-secondary">{user.email}</p>
            </div>
            <button
              type="button"
              onClick={() => void handleSignOut()}
              aria-label="Sign out"
              className="rounded-lg p-1.5 text-ink-secondary hover:bg-surface-card hover:text-red-600"
            >
              <LogOut className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        ) : (
          <NavLink
            to="/login"
            onClick={onNavigate}
            className="flex w-full items-center justify-center gap-2 rounded-xl border border-surface-border bg-surface-bg px-3 py-2.5 text-xs font-semibold text-ink-primary hover:border-brand-primary/40 hover:text-brand-primary transition-colors"
          >
            <LogIn className="h-4 w-4" aria-hidden="true" />
            Sign in / Register
          </NavLink>
        )}
      </div>
    </div>
  );
}

export function Sidebar({ mobileOpen, onCloseMobile }: SidebarProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (mobileOpen && !dialog.open) {
      dialog.showModal();
    } else if (!mobileOpen && dialog.open) {
      dialog.close();
    }
  }, [mobileOpen]);

  return (
    <>
      {/* Desktop persistent sidebar */}
      <aside
        aria-label="Workspace sidebar"
        className="relative z-20 hidden lg:flex lg:w-64 lg:shrink-0 lg:flex-col border-r border-zinc-200 bg-white/90 backdrop-blur-md dark:border-zinc-800/80 dark:bg-zinc-950/90 sticky top-0 h-dvh"
      >
        <div className="flex h-16 items-center border-b border-zinc-200 px-4 dark:border-zinc-800/80">
          <NavLink to="/" aria-label="SarvaAI Home">
            <SarvaLogo showTagline compact />
          </NavLink>
        </div>
        <div className="min-h-0 flex-1">
          <SidebarContent />
        </div>
      </aside>

      {/* Mobile native modal dialog drawer */}
      <dialog
        ref={dialogRef}
        id="mobile-nav-drawer"
        className="sarva-drawer lg:hidden"
        aria-label="Navigation menu"
        onClose={onCloseMobile}
        onCancel={(e) => {
          e.preventDefault();
          onCloseMobile();
        }}
        onClick={(e) => {
          if (e.target === dialogRef.current) {
            onCloseMobile();
          }
        }}
      >
        <div className="flex h-full flex-col bg-white/95 backdrop-blur-md dark:bg-zinc-950/95">
          <div className="flex h-16 items-center justify-between border-b border-zinc-200 px-4 dark:border-zinc-800/80">
            <NavLink to="/" onClick={onCloseMobile} aria-label="SarvaAI Home">
              <SarvaLogo compact />
            </NavLink>
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="Close navigation menu"
              className="inline-flex h-10 w-10 items-center justify-center rounded-lg text-ink-secondary hover:bg-surface-subtle hover:text-ink-primary"
            >
              <X className="h-5 w-5" aria-hidden="true" />
            </button>
          </div>
          <div className="min-h-0 flex-1">
            <SidebarContent onNavigate={onCloseMobile} />
          </div>
        </div>
      </dialog>
    </>
  );
}
