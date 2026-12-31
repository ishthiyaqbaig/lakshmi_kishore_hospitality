import type { HTMLAttributes } from "react";
import type { LucideIcon } from "lucide-react";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import "./governance.css";

export function GovernanceCard({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <Card className={cn("governance-card", className)} {...props} />;
}

export function GovernanceHeading({ eyebrow, title, description, icon: Icon }: {
  eyebrow: string; title: string; description: string; icon: LucideIcon;
}) {
  return <header className="governance-heading">
    <div className="governance-heading-icon"><Icon size={22} strokeWidth={1.7} aria-hidden="true" /></div>
    <div className="governance-heading-copy">
      <p className="governance-eyebrow">{eyebrow}</p>
      <h2>{title}</h2>
      <p className="governance-description">{description}</p>
    </div>
  </header>;
}

export function GovernanceSectionHeading({ icon: Icon, title, description }: {
  icon: LucideIcon; title: string; description: string;
}) {
  return <div className="account-section-heading">
    <span className="account-section-icon"><Icon size={19} strokeWidth={1.7} aria-hidden="true" /></span>
    <div><h2>{title}</h2><p>{description}</p></div>
  </div>;
}
