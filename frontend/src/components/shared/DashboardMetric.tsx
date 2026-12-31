import type { ReactNode } from "react";
import "./dashboardMetric.css";

export function DashboardMetric({ label, value, icon, action, onClick, tone = "primary" }: {
  label: string; value: string | number; icon: ReactNode; action: string;
  onClick: () => void; tone?: "primary" | "warning" | "danger";
}) {
  return <button type="button" className={`dashboard-metric dashboard-metric--${tone}`} onClick={onClick}>
    <span className="dashboard-metric-top"><span>{label}</span><span className="dashboard-metric-icon" aria-hidden="true">{icon}</span></span>
    <strong>{value}</strong>
    <span className="dashboard-metric-action">{action} <span aria-hidden="true">&#8594;</span></span>
  </button>;
}