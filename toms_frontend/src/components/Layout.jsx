import { useEffect, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext.jsx";
import { syncPushSubscription } from "../push.js";
import { useTheme } from "../theme/ThemeContext.jsx";
import Icon from "./Icon.jsx";
import MessagesButton from "./MessagesButton.jsx";
import NotificationBell from "./NotificationBell.jsx";
import OnlineNow from "./OnlineNow.jsx";
import { Badge, Button } from "./ui.jsx";

const NAV_GROUPS = [
  {
    label: "OPERATIONS",
    items: [
      { to: "/", label: "Dashboard", end: true, icon: "dashboard" },
      {
        to: "/missions/ground",
        label: "Ground Mission",
        icon: "missions",
        permission: "can_view_missions",
      },
      {
        to: "/missions/air",
        label: "Air Mission",
        icon: "missions",
        permission: "can_view_missions",
      },
    ],
  },
  {
    label: "GIS",
    items: [
      {
        to: "/operational-mapping",
        label: "Operational Mapping",
        icon: "map",
        permission: "maintain_aor",
      },
      { to: "/aor", label: "AOR / GIS", icon: "map", permission: "can_view_aor" },
    ],
  },
  {
    label: "SAFETY",
    items: [
      { to: "/risk", label: "Mission Risk Management", icon: "risk" },
      {
        to: "/hazards",
        label: "Hazard Registry",
        icon: "shield",
        permission: "can_view_hazards",
      },
      { to: "/feedback", label: "Safety Feedback", icon: "feedback" },
      {
        to: "/safety-audit",
        label: "Safety Audit",
        icon: "audit",
        permission: "can_view_safety_audit",
      },
    ],
  },
  {
    label: "MANAGEMENT",
    items: [
      { to: "/units", label: "Units", icon: "units", capability: "system_config" },
      {
        to: "/personnel",
        label: "Personnel",
        icon: "personnel",
        capability: "view_resources",
      },
      // The office registry is Administrator-only; Admin Officers assign people
      // to their unit's offices from the Personnel page instead.
      {
        to: "/offices",
        label: "Office & Sections",
        icon: "offices",
        capability: "system_config",
      },
      {
        to: "/inventory",
        label: "Inventory",
        icon: "inventory",
        capability: "view_resources",
      },
      { to: "/pol", label: "POL", icon: "fuel", capability: "view_resources" },
      {
        to: "/armory",
        label: "Armory",
        icon: "armory",
        capability: "view_own_armory",
      },
      {
        to: "/air-assets",
        label: "Air Assets",
        icon: "aircraft",
        capability: "view_resources",
      },
      {
        to: "/mobility-assets",
        label: "Mobility Assets",
        icon: "vehicles",
        capability: "view_resources",
      },
    ],
  },
  {
    label: "COMMAND",
    items: [
      { to: "/instructions", label: "Instruction", icon: "instructions" },
      { to: "/reports", label: "Report", icon: "reports" },
      { to: "/audit", label: "Audit Trail", icon: "audit", permission: "view_audit_log" },
      { to: "/admin/users", label: "User Management", icon: "users", permission: "manage_users" },
      {
        to: "/admin/mobile-devices",
        label: "Android Devices",
        icon: "shield",
        permission: "manage_users",
      },
      {
        to: "/admin/unit-changes",
        label: "Unit Change Request",
        icon: "users",
        permission: "manage_users",
      },
    ],
  },
];

export default function Layout() {
  const { user, logout, permissions } = useAuth();
  const { resolvedTheme, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);

  // Refresh the browser-push subscription on sign-in. This only runs after the
  // person already granted notification permission on the Messages page, so it
  // never prompts; it keeps closed-tab alerts working across deployments.
  useEffect(() => {
    syncPushSubscription();
  }, []);

  useEffect(() => {
    setMenuOpen(false);
  }, [navigate]);

  async function handleLogout() {
    await logout();
    navigate("/login", { replace: true });
  }

  const groups = NAV_GROUPS.map((group) => ({
    ...group,
    items: group.items.filter(
      (item) =>
        (!item.permission || permissions[item.permission]) &&
        (!item.capability || permissions.capabilities?.[item.capability])
    ),
  })).filter((group) => group.items.length);

  return (
    <div className="shell">
      <aside className={`sidebar ${menuOpen ? "open" : ""}`} aria-label="Main navigation">
        <div className="brand">
          <span className="brand-mark">
            TOWEMS
            <span className="brand-status" aria-hidden="true" />
          </span>
          <span className="brand-sub">Tactical Operations Wings</span>
        </div>
        <nav>
          {groups.map((group) => (
            <div className="nav-group" key={group.label}>
              <span className="nav-group-label">{group.label}</span>
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  onClick={() => setMenuOpen(false)}
                  className={({ isActive }) => (isActive ? "nav-item active" : "nav-item")}
                >
                  <Icon name={item.icon} className="nav-icon" />
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="user-chip">
            {user?.avatar_url ? (
              <img
                className="user-avatar user-avatar-photo"
                src={user.avatar_url}
                alt=""
                aria-hidden="true"
              />
            ) : (
              <span className="user-avatar" aria-hidden="true">
                {(user?.full_name || user?.username || "?").trim().slice(0, 1).toUpperCase()}
              </span>
            )}
            <div className="user-chip-text">
              <span className="user-name">{user?.full_name || user?.username}</span>
              <span className="user-handle">@{user?.username}</span>
              {/* Every role in force - account role plus units posts - so the
                  shell reflects what the server will actually allow. */}
              <Badge tone="info">
                {permissions.role_labels?.length
                  ? permissions.role_labels.slice(0, 2).join(" · ") +
                    (permissions.role_labels.length > 2
                      ? ` +${permissions.role_labels.length - 2}`
                      : "")
                  : user?.authority}
              </Badge>
            </div>
          </div>
          <div className="btn-row">
            <NavLink className="btn btn-ghost btn-sm" to="/profile" onClick={() => setMenuOpen(false)}>
              My profile
            </NavLink>
            <Button variant="ghost" size="sm" onClick={handleLogout}>
              Sign out
            </Button>
          </div>
        </div>
      </aside>

      {menuOpen && <div className="sidebar-scrim" onClick={() => setMenuOpen(false)} />}

      <div className="main">
        <header className="topbar">
          <button
            className="icon-btn menu-toggle"
            onClick={() => setMenuOpen((open) => !open)}
            aria-label="Toggle navigation"
            aria-expanded={menuOpen}
          >
            <Icon name={menuOpen ? "close" : "menu"} size={20} />
          </button>
          <div className="topbar-meta">
            <span className="unit-label">
              {user?.unit_acronym || user?.unit_name || "Unassigned unit"}
            </span>
            {user?.password_change_required && <Badge tone="warning">Password change due</Badge>}
            <button
              className="icon-btn"
              onClick={toggleTheme}
              aria-label={`Switch to ${resolvedTheme === "dark" ? "light" : "dark"} appearance`}
              title={`Switch to ${resolvedTheme === "dark" ? "light" : "dark"} appearance`}
            >
              <Icon name={resolvedTheme === "dark" ? "sun" : "moon"} size={19} />
            </button>
            {/* Messages and who is on the system, before the system bell: a
                private chat is not a system notice. */}
            <MessagesButton />
            <OnlineNow />
            <NavLink
              className="icon-btn"
              to="/settings"
              aria-label="Settings"
              title="Settings"
            >
              <Icon name="settings" size={19} />
            </NavLink>
            <NotificationBell />
          </div>
        </header>
        <main className="content">
          {user?.mfa_enrollment_required && !user?.mfa_enabled && (
            <div className="alert alert-warning" role="status">
              <div className="inline-row" style={{ justifyContent: "space-between", gap: 12 }}>
                <span>
                  <strong>Two-factor authentication is required for this account.</strong>{" "}
                  {typeof user.mfa_grace_days_remaining === "number"
                    ? `${user.mfa_grace_days_remaining} day${
                        user.mfa_grace_days_remaining === 1 ? "" : "s"
                      } left to enrol.`
                    : "Enrol before the grace period ends."}
                </span>
                <NavLink className="btn btn-primary btn-sm" to="/mfa-setup">
                  Set up authenticator
                </NavLink>
              </div>
            </div>
          )}
          <Outlet />
        </main>
      </div>
    </div>
  );
}
